from __future__ import annotations

import asyncio
from io import BytesIO
from typing import Any, Optional
from unittest.mock import AsyncMock

import pytest
from aiogram import Bot, Dispatcher, Router
from aiogram.enums import ChatType
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import (
    AnswerCallbackQuery,
    DeleteMessage,
    EditMessageText,
    SendMessage,
)
from aiogram.types import Update

from bot.app import setup_dispatcher
from bot.config import Config
from bot.context import BotContext
from bot.middlewares.guest_payments_commands import (
    ClearGuestPaymentsWaitOnCommandMiddleware,
)
from bot.plugins.system.guest_payments import ui
from bot.plugins.system.guest_payments.plugin import Plugin
from bot.plugins.system.guest_payments.states import GuestPaymentsStates
from core.models import PaymentCollection
from core.services.guest_payments import (
    MAX_PDF_BYTES,
    parse_statement_text,
)
from core.context import build_services


def _message_update(
    update_id: int,
    *,
    chat_id: int,
    user_id: int,
    text: Optional[str] = None,
    document: Optional[dict[str, Any]] = None,
    chat_type: str = ChatType.PRIVATE.value,
) -> Update:
    message: dict[str, Any] = {
        "message_id": update_id,
        "date": 0,
        "chat": {"id": chat_id, "type": chat_type},
        "from": {
            "id": user_id,
            "is_bot": False,
            "first_name": "Admin",
            "username": "admin",
        },
    }
    if text is not None:
        message["text"] = text
    if document is not None:
        message["document"] = document
    return Update.model_validate({"update_id": update_id, "message": message})


def _callback_update(
    update_id: int,
    *,
    chat_id: int,
    message_id: int,
    user_id: int,
    data: str,
    chat_type: str = ChatType.PRIVATE.value,
) -> Update:
    return Update.model_validate(
        {
            "update_id": update_id,
            "callback_query": {
                "id": str(update_id),
                "from": {
                    "id": user_id,
                    "is_bot": False,
                    "first_name": "Admin",
                    "username": "admin",
                },
                "message": {
                    "message_id": message_id,
                    "date": 0,
                    "chat": {"id": chat_id, "type": chat_type},
                    "text": "card",
                },
                "chat_instance": "",
                "data": data,
            },
        }
    )


def _make_ctx(
    db,
    *,
    admin_id: int = 999,
    amount: str = "5000",
    currency: str = "KZT",
    tolerance: str = "10",
    title: str = "Дом",
    reminders_enabled: bool = False,
    create_collection: bool = True,
) -> BotContext:
    services = build_services(db)
    if not services.users.exists(admin_id):
        services.users.create_user(
            user_id=admin_id,
            username="admin",
            first_name="Admin",
            last_name=None,
            is_admin=True,
            is_blacklisted=False,
        )
    cfg = Config(
        bot_token="42:TEST",
        admin_id=admin_id,
        event_timezone="Europe/Moscow",
    )
    if create_collection:
        collection = services.collections.create_collection(
            title=title,
            fee_amount=amount,
            currency=currency,
            tolerance_percent=tolerance,
            reminders_enabled=reminders_enabled,
        )
        services.collections.add_participant(
            int(collection.id), admin_id
        )
    return BotContext(services=services, config=cfg)


def _default_collection(ctx: BotContext):
    stats = ctx.services.collections.list_collections()
    assert stats, "no collection configured"
    return stats[0].collection


def _default_collection_id(ctx: BotContext) -> int:
    return int(_default_collection(ctx).id)


def _create_collection(
    ctx: BotContext,
    *,
    title: str,
    amount: str = "5000",
    currency: str = "KZT",
    tolerance: str = "10",
    reminders_enabled: bool = False,
):
    return ctx.services.collections.create_collection(
        title=title,
        fee_amount=amount,
        currency=currency,
        tolerance_percent=tolerance,
        reminders_enabled=reminders_enabled,
    )


def _make_plugin_stack(
    ctx: BotContext, *, with_middleware: bool = True
) -> tuple[Plugin, Dispatcher]:
    plugin = Plugin(ctx)
    router = Router(name="guest_payments")
    plugin.register_admin(router)
    dp = Dispatcher(storage=MemoryStorage())
    if with_middleware:
        dp.message.middleware(
            ClearGuestPaymentsWaitOnCommandMiddleware(lambda: plugin)
        )
    dp.include_router(router)
    return plugin, dp


def _sent(session, chat_id: int) -> list[tuple[int, Any]]:
    result = []
    for index, request in enumerate(session.requests):
        method = request.method
        if (
            isinstance(method, SendMessage)
            and int(method.chat_id) == int(chat_id)
        ):
            result.append((index + 1, method))
    return result


def _last_sent(session, chat_id: int) -> tuple[int, Any]:
    items = _sent(session, chat_id)
    assert items, "no SendMessage found"
    return items[-1]


def _edited(session, message_id: int) -> list[Any]:
    return [
        request.method
        for request in session.requests
        if isinstance(request.method, EditMessageText)
        and int(request.method.message_id) == int(message_id)
    ]


def _deleted_ids(session) -> list[int]:
    return [
        int(request.method.message_id)
        for request in session.requests
        if isinstance(request.method, DeleteMessage)
    ]


def _answers(session) -> list[Any]:
    return [
        request.method
        for request in session.requests
        if isinstance(request.method, AnswerCallbackQuery)
    ]


def _buttons(markup) -> list[Any]:
    if markup is None:
        return []
    return [button for row in markup.inline_keyboard for button in row]


def _button_by_cb(markup, callback_data: str):
    for button in _buttons(markup):
        if button.callback_data == callback_data:
            return button
    return None


def _button_starting(markup, prefix: str):
    for button in _buttons(markup):
        if (button.callback_data or "").startswith(prefix):
            return button
    return None


def _add_user(
    ctx: BotContext,
    user_id: int,
    *,
    username: Optional[str] = None,
    first_name: Optional[str] = None,
    last_name: Optional[str] = None,
    is_admin: bool = False,
    is_blacklisted: bool = False,
    participant: bool = True,
    collection_id: Optional[int] = None,
):
    user = ctx.services.users.create_user(
        user_id=user_id,
        username=username,
        first_name=first_name,
        last_name=last_name,
        is_admin=is_admin,
        is_blacklisted=is_blacklisted,
    )
    if participant:
        stats = ctx.services.collections.list_collections()
        if stats:
            cid = (
                collection_id
                if collection_id is not None
                else int(stats[0].collection.id)
            )
            ctx.services.collections.add_participant(cid, user_id)
    return user


def _tracked(ctx: BotContext, admin_id: int):
    return ctx.services.guest_payments.list_ui_messages(admin_id)


async def _open_collections(dp: Bot, bot, session, ctx, admin_id=999, chat_id=None, update_id=1):
    chat_id = chat_id or admin_id
    await dp.feed_update(
        bot,
        _message_update(
            update_id,
            chat_id=chat_id,
            user_id=admin_id,
            text="/payments",
        ),
    )
    return _last_sent(session, chat_id)


async def _open_menu(
    dp: Bot,
    bot,
    session,
    ctx,
    admin_id=999,
    chat_id=None,
    update_id=1,
    collection_id: Optional[int] = None,
):
    chat_id = chat_id or admin_id
    cid = (
        int(collection_id)
        if collection_id is not None
        else _default_collection_id(ctx)
    )
    msg_id, _list_message = await _open_collections(
        dp, bot, session, ctx, admin_id=admin_id, chat_id=chat_id, update_id=update_id
    )
    await dp.feed_update(
        bot,
        _callback_update(
            900000 + update_id,
            chat_id=chat_id,
            message_id=msg_id,
            user_id=admin_id,
            data=f"{ui.COLLECTION_PREFIX}{cid}",
        ),
    )
    edits = _edited(session, msg_id)
    assert edits, "collection menu was not rendered"
    return msg_id, edits[-1]


@pytest.mark.asyncio
async def test_menu_button_and_empty_collections(
    db, bot_and_session, admin_id, caplog
):
    bot, session = bot_and_session
    ctx_empty = _make_ctx(
        db, admin_id=admin_id, create_collection=False
    )
    with caplog.at_level("WARNING"):
        empty_plugin = Plugin(ctx_empty)
    assert empty_plugin.admin_menu_button() == (
        "💰 Сборы",
        "guest_payments:menu",
    )
    assert [r for r in caplog.records if r.levelname == "WARNING"] == []

    caplog.clear()
    with caplog.at_level("WARNING"):
        empty_plugin, dp = _make_plugin_stack(ctx_empty)
        assert [r for r in caplog.records if r.levelname == "WARNING"] == []
        await dp.feed_update(
            bot,
            _message_update(
                1, chat_id=admin_id, user_id=admin_id, text="/payments"
            ),
        )
        msg_id, notice = _last_sent(session, admin_id)
        assert ui.NO_COLLECTIONS_TEXT in notice.text
        assert 1 in _deleted_ids(session)
        tracked = _tracked(ctx_empty, admin_id)
        assert any(
            row.kind == "menu" and row.message_id == msg_id
            for row in tracked
        )
        labels = [b.text for b in _buttons(notice.reply_markup)]
        assert "⬅️ В админ-панель" in labels
        assert "✖️ Закрыть" in labels
        # Menu callback re-renders the collections list card.
        await dp.feed_update(
            bot,
            _callback_update(
                2,
                chat_id=admin_id,
                message_id=msg_id,
                user_id=admin_id,
                data=ui.MENU_CB,
            ),
        )
        edits = _edited(session, msg_id)
        assert edits
        assert ui.NO_COLLECTIONS_TEXT in edits[-1].text
    assert [r for r in caplog.records if r.levelname == "WARNING"] == []

    ctx_good = _make_ctx(db, admin_id=admin_id)
    good_plugin = Plugin(ctx_good)
    assert good_plugin.admin_menu_button() == (
        "💰 Сборы",
        "guest_payments:menu",
    )


@pytest.mark.asyncio
async def test_manual_flow_records_payment_and_cleans_chat(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    _add_user(
        ctx,
        10,
        username="amir",
        first_name="Амир",
        last_name="Анасян",
    )
    plugin, dp = _make_plugin_stack(ctx)
    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    assert "5 000 ₸ (±10%)" in menu.text
    assert "Оплатили: <b>0</b>" in menu.text
    labels = [b.text for b in _buttons(menu.reply_markup)]
    assert "📄 Загрузить PDF" in labels
    assert "✏️ Ручной ввод" in labels
    assert "✅ Оплатившие" in labels
    assert "⏳ Не оплатили" in labels
    assert "⬅️ В админ-панель" in labels
    # command message deleted + menu tracked
    assert 1 in _deleted_ids(session)
    assert any(
        row.message_id == menu_id and row.kind == "menu"
        for row in _tracked(ctx, admin_id)
    )

    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=ui.MANUAL_CB,
        ),
    )
    prompt_edits = _edited(session, menu_id)
    assert prompt_edits and "Ручной ввод" in prompt_edits[-1].text
    assert any(
        row.message_id == menu_id and row.kind == "prompt"
        for row in _tracked(ctx, admin_id)
    )
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
    assert await state.get_state() == GuestPaymentsStates.waiting_manual.state

    await dp.feed_update(
        bot,
        _message_update(
            3, chat_id=admin_id, user_id=admin_id, text="Амир"
        ),
    )
    # input text deleted
    assert 3 in _deleted_ids(session)
    # prompt card deleted
    assert menu_id in _deleted_ids(session)
    confirm_id, confirm = _last_sent(session, admin_id)
    assert "Амир Анасян" in confirm.text
    assert "5 000 ₸" in confirm.text
    confirm_btn = _button_starting(
        confirm.reply_markup, "guest_payments:confirm:"
    )
    assert confirm_btn is not None
    assert await state.get_state() == GuestPaymentsStates.waiting_confirm.state

    # confirm card tracked
    assert any(
        row.message_id == confirm_id and row.kind == "confirm"
        for row in _tracked(ctx, admin_id)
    )
    yes_cb = confirm_btn.callback_data
    await dp.feed_update(
        bot,
        _callback_update(
            4,
            chat_id=admin_id,
            message_id=confirm_id,
            user_id=admin_id,
            data=yes_cb,
        ),
    )
    assert confirm_id in _deleted_ids(session)
    assert await state.get_state() is None
    payment = ctx.services.guest_payments.get_active_for_user(
        _default_collection_id(ctx), 10
    )
    assert payment is not None
    assert payment.source == "manual"
    assert payment.amount_minor == 500000
    assert payment.currency == "KZT"
    assert payment.guests_covered == 1
    assert payment.payer_details == "Амир"
    assert payment.created_by == admin_id
    # menu returned as new tracked card; only one card remains tracked
    new_menu_id, new_menu = _last_sent(session, admin_id)
    assert new_menu_id != menu_id
    assert "Оплатили: <b>1</b>" in new_menu.text
    tracked = _tracked(ctx, admin_id)
    assert [row.message_id for row in tracked] == [new_menu_id]
    assert tracked[0].kind == "menu"
    assert any(
        "Сохранено" in (getattr(a, "text", "") or "")
        for a in _answers(session)
    )


@pytest.mark.asyncio
async def test_manual_not_found_reuses_prompt_and_already_paid(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    _add_user(ctx, 10, username="amir", first_name="Амир", last_name="Анасян")
    _add_user(ctx, 11, username="anna", first_name="Анна", last_name="Смирнова")
    ctx.services.guest_payments.record_payment(
        _default_collection_id(ctx),
        user_id=11,
        amount_minor=500000,
        currency="KZT",
        source="manual",
    )
    plugin, dp = _make_plugin_stack(ctx)
    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=ui.MANUAL_CB,
        ),
    )
    sends_before = len(_sent(session, admin_id))

    await dp.feed_update(
        bot,
        _message_update(
            3, chat_id=admin_id, user_id=admin_id, text="Несуществующий"
        ),
    )
    assert len(_sent(session, admin_id)) == sends_before
    edits = _edited(session, menu_id)
    assert "Совпадений нет" in edits[-1].text
    assert any(row.message_id == menu_id and row.kind == "prompt" for row in _tracked(ctx, admin_id))

    await dp.feed_update(
        bot,
        _message_update(
            4, chat_id=admin_id, user_id=admin_id, text="Анна"
        ),
    )
    assert len(_sent(session, admin_id)) == sends_before
    edits = _edited(session, menu_id)
    assert "уже оплатил" in edits[-1].text
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
    assert await state.get_state() == GuestPaymentsStates.waiting_manual.state

    await dp.feed_update(
        bot,
        _message_update(
            5, chat_id=admin_id, user_id=admin_id, text="@amir"
        ),
    )
    assert len(_sent(session, admin_id)) == sends_before + 1
    confirm_id, confirm = _last_sent(session, admin_id)
    assert "Амир Анасян" in confirm.text
    assert await state.get_state() == GuestPaymentsStates.waiting_confirm.state


@pytest.mark.asyncio
async def test_pdf_flow_sequential_confirmations_second_user_and_report(
    db, bot_and_session, admin_id, monkeypatch
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    _add_user(ctx, 20, username="amir", first_name="Амир", last_name="Анасян")
    _add_user(ctx, 21, username="anna", first_name="Анна", last_name="Смирнова")
    _add_user(ctx, 22, username="admin2", first_name="Admin", last_name="Boss", is_admin=True)
    _add_user(ctx, 23, username="ivan", first_name="Иван", last_name="Петров")

    layout = """
   25.12.26              + 5 000,00 ₸               Пополнение          Амир А.
   25.12.26              + 10 000,00 ₸              Пополнение          Смирнова Анна
   25.12.26              + 5 000,00 ₸               Пополнение          Несуществующий
   25.12.26              + 262 600,00 ₸             Пополнение          PPWallet
    - Сумма заблокирована. Банк ожидает подтверждения от платежной системы.
   25.12.26              + 100,00 ₸                 Пополнение          Амир А.
   25.12.26              + 5 000,00 $               Пополнение          Амир А.
   25.12.26                - 5 000,00 ₸             Перевод             Petr A.
"""
    parsed = parse_statement_text(layout)
    import bot.plugins.system.guest_payments.handlers as handlers_mod

    monkeypatch.setattr(
        handlers_mod, "parse_statement_pdf", lambda data: parsed
    )
    bot.download = AsyncMock(return_value=BytesIO(b"%PDF-1.7 fake"))

    plugin, dp = _make_plugin_stack(ctx)
    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=ui.PDF_CB,
        ),
    )
    assert "Загрузка выписки" in _edited(session, menu_id)[-1].text
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
    assert await state.get_state() == GuestPaymentsStates.waiting_pdf.state

    doc_update = _message_update(
        3,
        chat_id=admin_id,
        user_id=admin_id,
        document={
            "file_id": "file-1",
            "file_unique_id": "uniq-1",
            "file_name": "statement.pdf",
            "mime_type": "application/pdf",
            "file_size": 100,
        },
    )
    await dp.feed_update(bot, doc_update)
    bot.download.assert_awaited_once()
    assert 3 in _deleted_ids(session)
    assert menu_id in _deleted_ids(session)
    assert await state.get_state() == GuestPaymentsStates.waiting_confirm.state

    confirm1_id, confirm1 = _last_sent(session, admin_id)
    assert "Амир Анасян" in confirm1.text
    assert "5 000 ₸" in confirm1.text
    btn1 = _button_starting(confirm1.reply_markup, "guest_payments:confirm:")
    assert btn1 is not None
    await dp.feed_update(
        bot,
        _callback_update(
            4,
            chat_id=admin_id,
            message_id=confirm1_id,
            user_id=admin_id,
            data=btn1.callback_data,
        ),
    )
    assert confirm1_id in _deleted_ids(session)
    p1 = ctx.services.guest_payments.get_active_for_user(
        _default_collection_id(ctx), 20
    )
    assert p1 is not None
    assert p1.guests_covered == 1
    assert p1.source == "pdf"
    assert p1.payer_details == "Амир А."

    confirm2_id, confirm2 = _last_sent(session, admin_id)
    assert "Смирнова Анна" in confirm2.text
    assert "10 000 ₸" in confirm2.text
    assert "2×" in confirm2.text
    btn2 = _button_starting(confirm2.reply_markup, "guest_payments:confirm:")
    await dp.feed_update(
        bot,
        _callback_update(
            5,
            chat_id=admin_id,
            message_id=confirm2_id,
            user_id=admin_id,
            data=btn2.callback_data,
        ),
    )
    assert confirm2_id in _deleted_ids(session)
    p2 = ctx.services.guest_payments.get_active_for_user(
        _default_collection_id(ctx), 21
    )
    assert p2 is not None
    assert p2.guests_covered == 2
    assert p2.second_user_id is None
    assert await state.get_state() == GuestPaymentsStates.waiting_second_user.state

    second_prompt_id, second_prompt = _last_sent(session, admin_id)
    assert "Второй участник" in second_prompt.text
    skip_btn = _button_starting(
        second_prompt.reply_markup, "guest_payments:second_skip:"
    )
    assert skip_btn is not None

    sends_before_retry = len(_sent(session, admin_id))
    # Retry: same as first payer -> notice, prompt reused (no new message)
    await dp.feed_update(
        bot,
        _message_update(6, chat_id=admin_id, user_id=admin_id, text="Анна"),
    )
    assert 6 in _deleted_ids(session)
    assert "Это первый плательщик" in _edited(session, second_prompt_id)[-1].text
    # Already paid user -> notice, prompt reused
    await dp.feed_update(
        bot,
        _message_update(7, chat_id=admin_id, user_id=admin_id, text="Амир"),
    )
    assert "уже оплатил" in _edited(session, second_prompt_id)[-1].text
    assert len(_sent(session, admin_id)) == sends_before_retry
    # valid second candidate
    await dp.feed_update(
        bot,
        _message_update(8, chat_id=admin_id, user_id=admin_id, text="Иван"),
    )
    assert second_prompt_id in _deleted_ids(session)
    second_confirm_id, second_confirm = _last_sent(session, admin_id)
    assert "Иван Петров" in second_confirm.text
    assert "10 000 ₸" in second_confirm.text
    btn3 = _button_starting(
        second_confirm.reply_markup, "guest_payments:confirm:"
    )
    assert await state.get_state() == GuestPaymentsStates.waiting_confirm.state
    await dp.feed_update(
        bot,
        _callback_update(
            9,
            chat_id=admin_id,
            message_id=second_confirm_id,
            user_id=admin_id,
            data=btn3.callback_data,
        ),
    )
    assert second_confirm_id in _deleted_ids(session)
    p2 = ctx.services.guest_payments.get_payment(p2.id)
    assert p2.second_user_id == 23
    assert await state.get_state() is None

    report_id, report = _last_sent(session, admin_id)
    assert "Отчёт по оплатам" in report.text
    assert "Амир Анасян" in report.text
    assert "Смирнова Анна" in report.text
    assert "Иван Петров" in report.text
    assert "заблокирована" in report.text
    assert "Имя не найдено" in report.text
    assert "Сумма не подходит" in report.text
    assert "Валюта не подходит" in report.text
    assert "Petr" not in report.text
    assert _button_by_cb(report.reply_markup, ui.MENU_CB) is not None
    assert _button_by_cb(report.reply_markup, ui.CLOSE_CB) is not None
    tracked_ids = {row.message_id for row in _tracked(ctx, admin_id)}
    assert report_id in tracked_ids
    # Only report card(s) remain tracked after cleanup.
    assert all(
        row.message_id == report_id for row in _tracked(ctx, admin_id)
    )


@pytest.mark.asyncio
async def test_lists_and_cancel_payment_with_confirmation(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    _add_user(ctx, 30, username="amir", first_name="Амир", last_name="Анасян")
    ctx.services.guest_payments.record_payment(
        _default_collection_id(ctx),
        user_id=30,
        amount_minor=500000,
        currency="KZT",
        source="manual",
        payer_details="Амир",
        created_by=admin_id,
    )
    plugin, dp = _make_plugin_stack(ctx)
    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    sends_before = len(_sent(session, admin_id))

    paid_btn = _button_by_cb(menu.reply_markup, f"{ui.PAID_PREFIX}0")
    assert paid_btn is not None
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=paid_btn.callback_data,
        ),
    )
    # Navigation edits the same card and does not send a new message.
    assert len(_sent(session, admin_id)) == sends_before
    page = _edited(session, menu_id)[-1]
    assert "Оплатившие" in page.text
    assert "Амир Анасян" in page.text
    assert "5 000 ₸" in page.text
    assert "1×" in page.text
    assert "вручную" in page.text
    cancel_btn = _button_starting(page.reply_markup, ui.CXL_PREFIX)
    assert cancel_btn is not None
    assert len(cancel_btn.callback_data.encode()) <= 64

    await dp.feed_update(
        bot,
        _callback_update(
            3,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=cancel_btn.callback_data,
        ),
    )
    confirm_id, confirm = _last_sent(session, admin_id)
    assert "Отменить эту оплату" in confirm.text
    assert _button_starting(confirm.reply_markup, ui.CXL_OK_PREFIX) is not None
    assert _button_starting(confirm.reply_markup, ui.CXL_NO_PREFIX) is not None
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
    assert await state.get_state() == GuestPaymentsStates.waiting_confirm.state

    no_btn = _button_starting(confirm.reply_markup, ui.CXL_NO_PREFIX)
    await dp.feed_update(
        bot,
        _callback_update(
            4,
            chat_id=admin_id,
            message_id=confirm_id,
            user_id=admin_id,
            data=no_btn.callback_data,
        ),
    )
    assert confirm_id in _deleted_ids(session)
    assert (
        ctx.services.guest_payments.has_paid(
            _default_collection_id(ctx), 30
        )
        is True
    )
    assert await state.get_state() is None
    assert "Амир Анасян" in _edited(session, menu_id)[-1].text

    # Repeat cancel and confirm yes.
    cancel_btn = _button_starting(
        _edited(session, menu_id)[-1].reply_markup, ui.CXL_PREFIX
    )
    await dp.feed_update(
        bot,
        _callback_update(
            5,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=cancel_btn.callback_data,
        ),
    )
    confirm_id2, confirm2 = _last_sent(session, admin_id)
    ok_btn = _button_starting(confirm2.reply_markup, ui.CXL_OK_PREFIX)
    await dp.feed_update(
        bot,
        _callback_update(
            6,
            chat_id=admin_id,
            message_id=confirm_id2,
            user_id=admin_id,
            data=ok_btn.callback_data,
        ),
    )
    assert confirm_id2 in _deleted_ids(session)
    assert (
        ctx.services.guest_payments.has_paid(
            _default_collection_id(ctx), 30
        )
        is False
    )
    payment = ctx.services.guest_payments.list_active_payments(
        _default_collection_id(ctx)
    )
    assert payment == []
    assert "Оплат пока нет" in _edited(session, menu_id)[-1].text
    assert any(
        "отменена" in (getattr(a, "text", "") or "")
        for a in _answers(session)
    )
    # close deletes the card and tracking
    close_btn = _button_by_cb(
        _edited(session, menu_id)[-1].reply_markup, ui.CLOSE_CB
    )
    assert close_btn is not None
    await dp.feed_update(
        bot,
        _callback_update(
            7,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=ui.CLOSE_CB,
        ),
    )
    assert menu_id in _deleted_ids(session)
    assert _tracked(ctx, admin_id) == []
    assert await state.get_state() is None


@pytest.mark.asyncio
async def test_unpaid_list_and_admin_filtering(db, bot_and_session, admin_id):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    _add_user(ctx, 40, first_name="Админ", is_admin=True)
    _add_user(ctx, 41, username="u41", first_name="Петр", is_blacklisted=True)
    _add_user(ctx, 42, username="u42", first_name="Ольга")
    ctx.services.guest_payments.record_payment(
        _default_collection_id(ctx),
        user_id=42,
        amount_minor=500000,
        currency="KZT",
        source="manual",
    )
    plugin, dp = _make_plugin_stack(ctx)
    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    unpaid_btn = _button_by_cb(menu.reply_markup, f"{ui.UNPAID_PREFIX}0")
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=unpaid_btn.callback_data,
        ),
    )
    page = _edited(session, menu_id)[-1]
    assert "Не оплатившие" in page.text
    assert "Петр" in page.text
    assert "ЧС" in page.text
    assert "Ольга" not in page.text
    # Admin is a participant now and therefore appears among unpaid.
    assert "Админ" in page.text


@pytest.mark.asyncio
async def test_stale_callback_does_not_write_and_deletes_card(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    _add_user(ctx, 10, username="amir", first_name="Амир", last_name="Анасян")
    plugin, dp = _make_plugin_stack(ctx)
    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=ui.MANUAL_CB,
        ),
    )
    await dp.feed_update(
        bot,
        _message_update(3, chat_id=admin_id, user_id=admin_id, text="Амир"),
    )
    confirm_id, confirm = _last_sent(session, admin_id)
    yes_btn = _button_starting(confirm.reply_markup, ui.CONFIRM_PREFIX)
    yes_data = yes_btn.callback_data
    await dp.feed_update(
        bot,
        _callback_update(
            4,
            chat_id=admin_id,
            message_id=confirm_id,
            user_id=admin_id,
            data=yes_data,
        ),
    )
    assert (
        ctx.services.guest_payments.count_active_payments(
            _default_collection_id(ctx)
        )
        == 1
    )
    # Duplicate/late callback does not create a second payment.
    answers_before = len(_answers(session))
    deleted_before = len(_deleted_ids(session))
    await dp.feed_update(
        bot,
        _callback_update(
            5,
            chat_id=admin_id,
            message_id=confirm_id,
            user_id=admin_id,
            data=yes_data,
        ),
    )
    assert (
        ctx.services.guest_payments.count_active_payments(
            _default_collection_id(ctx)
        )
        == 1
    )
    assert len(_answers(session)) == answers_before + 1
    assert any(
        "устарела" in (getattr(a, "text", "") or "")
        for a in _answers(session)[answers_before:]
    )
    assert confirm_id in _deleted_ids(session)[deleted_before:]

    # Old token after reopening session is stale and does not mutate DB.
    menu2_id, menu2 = _last_sent(session, admin_id)
    # Discard any prior active payment so the user can be recorded again.
    active = ctx.services.guest_payments.get_active_for_user(
        _default_collection_id(ctx), 10
    )
    ctx.services.guest_payments.cancel_payment(active.id, admin_id)
    await dp.feed_update(
        bot,
        _callback_update(
            6,
            chat_id=admin_id,
            message_id=menu2_id,
            user_id=admin_id,
            data=ui.MANUAL_CB,
        ),
    )
    await dp.feed_update(
        bot,
        _message_update(7, chat_id=admin_id, user_id=admin_id, text="Амир"),
    )
    confirm2_id, confirm2 = _last_sent(session, admin_id)
    old_cb = _button_starting(confirm2.reply_markup, ui.CONFIRM_PREFIX).callback_data
    # reopen menu -> invalidates pending session
    await dp.feed_update(
        bot,
        _message_update(8, chat_id=admin_id, user_id=admin_id, text="/payments"),
    )
    # old callback arrives -> stale + card deletion, no payment
    answers_before = len(_answers(session))
    await dp.feed_update(
        bot,
        _callback_update(
            9,
            chat_id=admin_id,
            message_id=confirm2_id,
            user_id=admin_id,
            data=old_cb,
        ),
    )
    assert (
        ctx.services.guest_payments.count_active_payments(
            _default_collection_id(ctx)
        )
        == 0
    )
    assert any(
        "устарела" in (getattr(a, "text", "") or "")
        for a in _answers(session)[answers_before:]
    )
    assert confirm2_id in _deleted_ids(session)


@pytest.mark.asyncio
async def test_back_admin_and_close_for_admin_variants(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    plugin, dp = _make_plugin_stack(ctx)
    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    back_btn = _button_by_cb(menu.reply_markup, ui.BACK_ADMIN_CB)
    assert back_btn is not None
    assert _button_by_cb(menu.reply_markup, ui.CLOSE_CB) is not None
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=ui.BACK_ADMIN_CB,
        ),
    )
    dashboard = _edited(session, menu_id)[-1]
    assert "Админ-панель" in dashboard.text
    assert _tracked(ctx, admin_id) == []
    assert plugin._controller._sessions.get(admin_id) is None

    # is_admin user: menu also has back_admin.
    _add_user(
        ctx, 555, username="moder", first_name="Moder", is_admin=True
    )
    await dp.feed_update(
        bot,
        _message_update(
            3, chat_id=555, user_id=555, text="/payments"
        ),
    )
    menu_other_id, menu_other = _last_sent(session, 555)
    assert _button_by_cb(menu_other.reply_markup, ui.CLOSE_CB) is not None
    assert _button_by_cb(menu_other.reply_markup, ui.BACK_ADMIN_CB) is not None
    await dp.feed_update(
        bot,
        _callback_update(
            4,
            chat_id=555,
            message_id=menu_other_id,
            user_id=555,
            data=ui.BACK_ADMIN_CB,
        ),
    )
    dashboard_other = _edited(session, menu_other_id)[-1]
    assert "Админ-панель" in dashboard_other.text
    assert _tracked(ctx, 555) == []

    await dp.feed_update(
        bot,
        _message_update(
            5, chat_id=555, user_id=555, text="/payments"
        ),
    )
    menu_close_id, _menu_close = _last_sent(session, 555)
    await dp.feed_update(
        bot,
        _callback_update(
            6,
            chat_id=555,
            message_id=menu_close_id,
            user_id=555,
            data=ui.CLOSE_CB,
        ),
    )
    assert menu_close_id in _deleted_ids(session)
    assert _tracked(ctx, 555) == []


@pytest.mark.asyncio
async def test_access_control_private_only_and_non_admin_ignored(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    _add_user(ctx, 200, username="user", first_name="User")
    plugin, dp = _make_plugin_stack(ctx)
    # non-admin /payments ignored, no deletion or reply
    await dp.feed_update(
        bot,
        _message_update(1, chat_id=200, user_id=200, text="/payments"),
    )
    assert session.requests == []
    # group /payments ignored without answer
    await dp.feed_update(
        bot,
        _message_update(
            2,
            chat_id=-100,
            user_id=admin_id,
            text="/payments",
            chat_type=ChatType.SUPERGROUP.value,
        ),
    )
    # group callback answers "Только в личном чате"
    await dp.feed_update(
        bot,
        _callback_update(
            3,
            chat_id=-100,
            message_id=1,
            user_id=admin_id,
            data=ui.MENU_CB,
            chat_type=ChatType.SUPERGROUP.value,
        ),
    )
    assert any(
        "Только в личном чате" in (getattr(a, "text", "") or "")
        for a in _answers(session)
    )
    # non-admin callback answers insufficient rights
    await dp.feed_update(
        bot,
        _callback_update(
            4,
            chat_id=200,
            message_id=1,
            user_id=200,
            data=ui.MENU_CB,
        ),
    )
    assert any(
        "Недостаточно прав" in (getattr(a, "text", "") or "")
        for a in _answers(session)
    )


@pytest.mark.asyncio
async def test_pdf_validation_limits_and_outside_state(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    plugin, dp = _make_plugin_stack(ctx)
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
    # Document outside waiting_pdf is not downloaded and not deleted.
    bot.download = AsyncMock()
    await dp.feed_update(
        bot,
        _message_update(
            1,
            chat_id=admin_id,
            user_id=admin_id,
            document={
                "file_id": "f",
                "file_unique_id": "u",
                "file_name": "statement.pdf",
                "mime_type": "application/pdf",
                "file_size": 10,
            },
        ),
    )
    bot.download.assert_not_awaited()
    assert 1 not in _deleted_ids(session)

    # too big: rejected before download
    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=ui.PDF_CB,
        ),
    )
    await dp.feed_update(
        bot,
        _message_update(
            3,
            chat_id=admin_id,
            user_id=admin_id,
            document={
                "file_id": "f",
                "file_unique_id": "u",
                "file_name": "statement.pdf",
                "mime_type": "application/pdf",
                "file_size": MAX_PDF_BYTES + 1,
            },
        ),
    )
    bot.download.assert_not_awaited()
    assert 3 in _deleted_ids(session)
    assert menu_id in _deleted_ids(session)
    assert await state.get_state() is None
    notice_id, notice = _last_sent(session, admin_id)
    assert "слишком большой" in notice.text
    assert any(
        row.message_id == notice_id and row.kind == "notice"
        for row in _tracked(ctx, admin_id)
    )

    # bad extension/mime rejected before download
    menu_id, menu = await _open_menu(dp, bot, session, ctx, update_id=10)
    await dp.feed_update(
        bot,
        _callback_update(
            11,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=ui.PDF_CB,
        ),
    )
    await dp.feed_update(
        bot,
        _message_update(
            12,
            chat_id=admin_id,
            user_id=admin_id,
            document={
                "file_id": "f",
                "file_unique_id": "u",
                "file_name": "statement.exe",
                "mime_type": "application/octet-stream",
                "file_size": 10,
            },
        ),
    )
    bot.download.assert_not_awaited()
    assert await state.get_state() is None

    # bad magic bytes rejected after download
    menu_id, menu = await _open_menu(dp, bot, session, ctx, update_id=20)
    await dp.feed_update(
        bot,
        _callback_update(
            21,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=ui.PDF_CB,
        ),
    )
    bot.download = AsyncMock(return_value=BytesIO(b"not a pdf"))
    await dp.feed_update(
        bot,
        _message_update(
            22,
            chat_id=admin_id,
            user_id=admin_id,
            document={
                "file_id": "f",
                "file_unique_id": "u",
                "file_name": "statement.pdf",
                "mime_type": "application/pdf",
                "file_size": 10,
            },
        ),
    )
    bot.download.assert_awaited_once()
    assert await state.get_state() is None
    notice_id, notice = _last_sent(session, admin_id)
    assert "не является PDF" in notice.text
    assert 22 in _deleted_ids(session)


@pytest.mark.asyncio
async def test_startup_cleanup_retries_and_attempts(db, admin_id):
    ctx = _make_ctx(db, admin_id=admin_id)
    plugin = Plugin(ctx)
    payments = ctx.services.guest_payments
    payments.track_ui_message(admin_id, admin_id, 50, "notice")
    failing_bot = AsyncMock(spec=Bot)
    from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
    from aiogram.methods import SendMessage

    retry_exc = TelegramRetryAfter(
        method=SendMessage(chat_id=admin_id, text="x"),
        message="Too Many Requests",
        retry_after=1,
    )
    failing_bot.delete_message = AsyncMock(side_effect=retry_exc)
    await plugin._controller.startup_cleanup(failing_bot)
    rows = payments.list_ui_messages(admin_id)
    assert len(rows) == 1 and rows[0].attempts == 1
    await plugin._controller.startup_cleanup(failing_bot)
    rows = payments.list_ui_messages(admin_id)
    assert len(rows) == 1 and rows[0].attempts == 2
    await plugin._controller.startup_cleanup(failing_bot)
    assert payments.list_ui_messages(admin_id) == []

    # permanent not-found error removes tracking on first attempt
    payments.track_ui_message(admin_id, admin_id, 51, "notice")
    missing_exc = TelegramBadRequest(
        method=SendMessage(chat_id=admin_id, text="x"),
        message="Bad Request: message to delete not found",
    )
    failing_bot.delete_message = AsyncMock(side_effect=missing_exc)
    await plugin._controller.startup_cleanup(failing_bot)
    assert payments.list_ui_messages(admin_id) == []

    # success path + Plugin.start returns a background task
    payments.track_ui_message(admin_id, admin_id, 52, "notice")
    ok_bot = AsyncMock(spec=Bot)
    ok_bot.delete_message = AsyncMock(return_value=True)
    task = plugin.start(ok_bot)
    assert isinstance(task, asyncio.Task)
    await task
    assert payments.list_ui_messages(admin_id) == []


@pytest.mark.asyncio
async def test_timers_ttl_input_and_confirm_independent(
    db, bot_and_session, admin_id, monkeypatch
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    _add_user(ctx, 10, username="amir", first_name="Амир", last_name="Анасян")
    plugin, dp = _make_plugin_stack(ctx)
    monkeypatch.setattr(ui, "EPHEMERAL_TTL_S", 0.05)
    monkeypatch.setattr(ui, "INPUT_TIMEOUT_S", 0.12)
    monkeypatch.setattr(ui, "CONFIRM_TIMEOUT_S", 0.12)

    # Menu TTL deletes card and clears session.
    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    await asyncio.sleep(0.09)
    assert menu_id in _deleted_ids(session)
    assert _tracked(ctx, admin_id) == []
    assert plugin._controller._sessions.get(admin_id) is None

    # Input timer is independent from TTL: prompt survives past TTL.
    monkeypatch.setattr(ui, "EPHEMERAL_TTL_S", 0.03)
    monkeypatch.setattr(ui, "INPUT_TIMEOUT_S", 0.15)
    menu2_id, menu2 = await _open_menu(dp, bot, session, ctx, update_id=2)
    await dp.feed_update(
        bot,
        _callback_update(
            3,
            chat_id=admin_id,
            message_id=menu2_id,
            user_id=admin_id,
            data=ui.MANUAL_CB,
        ),
    )
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
    assert await state.get_state() == GuestPaymentsStates.waiting_manual.state
    await asyncio.sleep(0.07)
    assert menu2_id not in _deleted_ids(session)
    assert await state.get_state() == GuestPaymentsStates.waiting_manual.state
    await asyncio.sleep(0.13)
    assert menu2_id in _deleted_ids(session)
    assert await state.get_state() is None
    assert _tracked(ctx, admin_id) == []

    # Confirm timeout during manual: confirm deleted, no payment, no report.
    monkeypatch.setattr(ui, "INPUT_TIMEOUT_S", 5.0)
    monkeypatch.setattr(ui, "CONFIRM_TIMEOUT_S", 0.05)
    menu3_id, menu3 = await _open_menu(dp, bot, session, ctx, update_id=10)
    await dp.feed_update(
        bot,
        _callback_update(
            11,
            chat_id=admin_id,
            message_id=menu3_id,
            user_id=admin_id,
            data=ui.MANUAL_CB,
        ),
    )
    await dp.feed_update(
        bot,
        _message_update(12, chat_id=admin_id, user_id=admin_id, text="Амир"),
    )
    confirm_id, confirm = _last_sent(session, admin_id)
    sends_before_timeout = len(_sent(session, admin_id))
    await asyncio.sleep(0.09)
    assert confirm_id in _deleted_ids(session)
    assert await state.get_state() is None
    assert (
        ctx.services.guest_payments.count_active_payments(
            _default_collection_id(ctx)
        )
        == 0
    )
    assert len(_sent(session, admin_id)) == sends_before_timeout
    assert _tracked(ctx, admin_id) == []


@pytest.mark.asyncio
async def test_pdf_timeouts_partial_report_and_second_step_skip(
    db, bot_and_session, admin_id, monkeypatch
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    _add_user(ctx, 20, username="amir", first_name="Амир", last_name="Анасян")
    _add_user(ctx, 21, username="anna", first_name="Анна", last_name="Смирнова")
    _add_user(ctx, 22, username="ivan", first_name="Иван", last_name="Петров")
    layout = """
   25.12.26              + 5 000,00 ₸               Пополнение          Амир А.
   25.12.26              + 10 000,00 ₸              Пополнение          Смирнова Анна
   25.12.26              + 5 000,00 ₸               Пополнение          Иван Петров
"""
    parsed = parse_statement_text(layout)
    import bot.plugins.system.guest_payments.handlers as handlers_mod

    monkeypatch.setattr(handlers_mod, "parse_statement_pdf", lambda data: parsed)
    bot.download = AsyncMock(return_value=BytesIO(b"%PDF-1.7 x"))
    plugin, dp = _make_plugin_stack(ctx)
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
    monkeypatch.setattr(ui, "INPUT_TIMEOUT_S", 0.05)
    monkeypatch.setattr(ui, "CONFIRM_TIMEOUT_S", 5.0)

    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=ui.PDF_CB,
        ),
    )
    await dp.feed_update(
        bot,
        _message_update(
            3,
            chat_id=admin_id,
            user_id=admin_id,
            document={
                "file_id": "f",
                "file_unique_id": "u",
                "file_name": "statement.pdf",
                "mime_type": "application/pdf",
                "file_size": 10,
            },
        ),
    )
    confirm1_id, confirm1 = _last_sent(session, admin_id)
    await dp.feed_update(
        bot,
        _callback_update(
            4,
            chat_id=admin_id,
            message_id=confirm1_id,
            user_id=admin_id,
            data=_button_starting(
                confirm1.reply_markup, ui.CONFIRM_PREFIX
            ).callback_data,
        ),
    )
    # Second row is 2x -> confirm it first, then second participant prompt.
    confirm2_id, confirm2 = _last_sent(session, admin_id)
    assert "Анна Смирнова" in confirm2.text
    await dp.feed_update(
        bot,
        _callback_update(
            5,
            chat_id=admin_id,
            message_id=confirm2_id,
            user_id=admin_id,
            data=_button_starting(
                confirm2.reply_markup, ui.CONFIRM_PREFIX
            ).callback_data,
        ),
    )
    prompt_id, prompt = _last_sent(session, admin_id)
    assert "Второй участник" in prompt.text
    assert await state.get_state() == GuestPaymentsStates.waiting_second_user.state
    await asyncio.sleep(0.09)
    assert prompt_id in _deleted_ids(session)
    # First payment remains anonymous half, next row confirmation appears.
    p1 = ctx.services.guest_payments.get_active_for_user(
        _default_collection_id(ctx), 20
    )
    assert p1 is not None
    p2 = ctx.services.guest_payments.get_active_for_user(
        _default_collection_id(ctx), 21
    )
    assert p2 is not None and p2.guests_covered == 2
    assert p2.second_user_id is None
    assert await state.get_state() == GuestPaymentsStates.waiting_confirm.state
    next_id, next_confirm = _last_sent(session, admin_id)
    assert "Иван Петров" in next_confirm.text

    # Confirm the last row to finish normally.
    await dp.feed_update(
        bot,
        _callback_update(
            6,
            chat_id=admin_id,
            message_id=next_id,
            user_id=admin_id,
            data=_button_starting(
                next_confirm.reply_markup, ui.CONFIRM_PREFIX
            ).callback_data,
        ),
    )
    report_id, report = _last_sent(session, admin_id)
    assert "Отчёт по оплатам" in report.text
    assert "вторая половина анонимная" in report.text
    assert (
        ctx.services.guest_payments.get_active_for_user(
            _default_collection_id(ctx), 22
        )
        is not None
    )


@pytest.mark.asyncio
async def test_pdf_confirm_timeout_sends_partial_report(
    db, bot_and_session, admin_id, monkeypatch
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    _add_user(ctx, 20, username="amir", first_name="Амир", last_name="Анасян")
    _add_user(ctx, 21, username="anna", first_name="Анна", last_name="Смирнова")
    layout = """
   25.12.26              + 5 000,00 ₸               Пополнение          Амир А.
   25.12.26              + 5 000,00 ₸               Пополнение          Смирнова Анна
"""
    parsed = parse_statement_text(layout)
    import bot.plugins.system.guest_payments.handlers as handlers_mod

    monkeypatch.setattr(handlers_mod, "parse_statement_pdf", lambda data: parsed)
    bot.download = AsyncMock(return_value=BytesIO(b"%PDF-1.7 x"))
    plugin, dp = _make_plugin_stack(ctx)
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
    monkeypatch.setattr(ui, "INPUT_TIMEOUT_S", 5.0)
    monkeypatch.setattr(ui, "CONFIRM_TIMEOUT_S", 0.25)

    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=ui.PDF_CB,
        ),
    )
    await dp.feed_update(
        bot,
        _message_update(
            3,
            chat_id=admin_id,
            user_id=admin_id,
            document={
                "file_id": "f",
                "file_unique_id": "u",
                "file_name": "statement.pdf",
                "mime_type": "application/pdf",
                "file_size": 10,
            },
        ),
    )
    confirm1_id, confirm1 = _last_sent(session, admin_id)
    await dp.feed_update(
        bot,
        _callback_update(
            4,
            chat_id=admin_id,
            message_id=confirm1_id,
            user_id=admin_id,
            data=_button_starting(
                confirm1.reply_markup, ui.CONFIRM_PREFIX
            ).callback_data,
        ),
    )
    assert (
        ctx.services.guest_payments.has_paid(
            _default_collection_id(ctx), 20
        )
        is True
    )
    confirm2_id, confirm2 = _last_sent(session, admin_id)
    await asyncio.sleep(0.45)
    assert confirm2_id in _deleted_ids(session)
    assert await state.get_state() is None
    assert (
        ctx.services.guest_payments.has_paid(
            _default_collection_id(ctx), 21
        )
        is False
    )
    report_id, report = _last_sent(session, admin_id)
    assert "Частичный отчёт" in report.text
    assert "Амир Анасян" in report.text
    assert "Смирнова Анна" not in report.text
    assert "по таймауту" in report.text


@pytest.mark.asyncio
async def test_repeated_payments_command_interrupts_and_no_duplicate_menu(
    db, bot_and_session, admin_id, monkeypatch
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    _add_user(ctx, 10, username="amir", first_name="Амир", last_name="Анасян")
    plugin, dp = _make_plugin_stack(ctx)
    menu1_id, menu1 = await _open_menu(dp, bot, session, ctx, update_id=1)
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu1_id,
            user_id=admin_id,
            data=ui.MANUAL_CB,
        ),
    )
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
    assert await state.get_state() == GuestPaymentsStates.waiting_manual.state
    # Repeat /payments: command middleware aborts old flow, command handler
    # deletes old prompt/tracked and sends a single fresh menu card.
    await dp.feed_update(
        bot,
        _message_update(
            3, chat_id=admin_id, user_id=admin_id, text="/payments"
        ),
    )
    assert await state.get_state() is None
    assert menu1_id in _deleted_ids(session)
    new_menus = [
        mid
        for mid, method in _sent(session, admin_id)
        if "Выберите сбор." in (method.text or "")
    ]
    assert len(new_menus) == 2  # initial collections list + fresh one only
    assert new_menus[-1] != menu1_id
    tracked = _tracked(ctx, admin_id)
    assert len(tracked) == 1
    assert tracked[0].message_id == new_menus[-1]
    # Fresh menu state default, old input deleted
    assert 3 in _deleted_ids(session)


@pytest.mark.asyncio
async def test_command_middleware_integration_with_real_routers(
    db, bot_and_session, admin_id, monkeypatch
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    from bot.plugins.loader import registry

    for command in ("/start", "/help", "/menu", "/admin"):
        session.requests.clear()
        dp = setup_dispatcher(ctx)
        plugin = next(
            p for p in registry.system_plugins if p.name == "guest_payments"
        )
        # Open /payments collections list and select the collection.
        await dp.feed_update(
            bot,
            _message_update(1, chat_id=admin_id, user_id=admin_id, text="/payments"),
        )
        menu_id, menu = _last_sent(session, admin_id)
        await dp.feed_update(
            bot,
            _callback_update(
                100,
                chat_id=admin_id,
                message_id=menu_id,
                user_id=admin_id,
                data=f"{ui.COLLECTION_PREFIX}{_default_collection_id(ctx)}",
            ),
        )
        await dp.feed_update(
            bot,
            _callback_update(
                2,
                chat_id=admin_id,
                message_id=menu_id,
                user_id=admin_id,
                data=ui.MANUAL_CB,
            ),
        )
        state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
        assert await state.get_state() == GuestPaymentsStates.waiting_manual.state
        before_sends = len(_sent(session, admin_id))
        await dp.feed_update(
            bot,
            _message_update(3, chat_id=admin_id, user_id=admin_id, text=command),
        )
        assert await state.get_state() is None
        assert menu_id in _deleted_ids(session)
        # Command reached its real handler and produced a reply.
        assert len(_sent(session, admin_id)) > before_sends
        session_obj = plugin._controller._sessions.get(admin_id)
        assert session_obj is None or (
            session_obj.input_step is None
            and session_obj.confirm is None
            and session_obj.statement is None
        )


@pytest.mark.asyncio
async def test_command_middleware_preserves_confirmed_and_sends_partial_report(
    db, bot_and_session, admin_id, monkeypatch
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    _add_user(ctx, 20, username="amir", first_name="Амир", last_name="Анасян")
    _add_user(ctx, 21, username="anna", first_name="Анна", last_name="Смирнова")
    layout = """
   25.12.26              + 5 000,00 ₸               Пополнение          Амир А.
   25.12.26              + 5 000,00 ₸               Пополнение          Смирнова Анна
"""
    parsed = parse_statement_text(layout)
    import bot.plugins.system.guest_payments.handlers as handlers_mod

    monkeypatch.setattr(handlers_mod, "parse_statement_pdf", lambda data: parsed)
    bot.download = AsyncMock(return_value=BytesIO(b"%PDF-1.7 x"))
    dp = setup_dispatcher(ctx)
    await dp.feed_update(
        bot,
        _message_update(1, chat_id=admin_id, user_id=admin_id, text="/payments"),
    )
    menu_id, menu = _last_sent(session, admin_id)
    await dp.feed_update(
        bot,
        _callback_update(
            100,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=f"{ui.COLLECTION_PREFIX}{_default_collection_id(ctx)}",
        ),
    )
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=ui.PDF_CB,
        ),
    )
    await dp.feed_update(
        bot,
        _message_update(
            3,
            chat_id=admin_id,
            user_id=admin_id,
            document={
                "file_id": "f",
                "file_unique_id": "u",
                "file_name": "statement.pdf",
                "mime_type": "application/pdf",
                "file_size": 10,
            },
        ),
    )
    confirm1_id, confirm1 = _last_sent(session, admin_id)
    await dp.feed_update(
        bot,
        _callback_update(
            4,
            chat_id=admin_id,
            message_id=confirm1_id,
            user_id=admin_id,
            data=_button_starting(
                confirm1.reply_markup, ui.CONFIRM_PREFIX
            ).callback_data,
        ),
    )
    confirm2_id, confirm2 = _last_sent(session, admin_id)
    assert (
        ctx.services.guest_payments.has_paid(
            _default_collection_id(ctx), 20
        )
        is True
    )
    # /menu during waiting_confirm: partial report + command handler runs.
    await dp.feed_update(
        bot,
        _message_update(5, chat_id=admin_id, user_id=admin_id, text="/menu"),
    )
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
    assert await state.get_state() is None
    assert confirm2_id in _deleted_ids(session)
    assert (
        ctx.services.guest_payments.has_paid(
            _default_collection_id(ctx), 20
        )
        is True
    )
    assert (
        ctx.services.guest_payments.has_paid(
            _default_collection_id(ctx), 21
        )
        is False
    )
    sent_texts = [m.text or "" for _, m in _sent(session, admin_id)]
    assert any("Частичный отчёт" in t and "Амир Анасян" in t for t in sent_texts)
    # old callback after session abort is stale
    answers_before = len(_answers(session))
    await dp.feed_update(
        bot,
        _callback_update(
            6,
            chat_id=admin_id,
            message_id=confirm2_id,
            user_id=admin_id,
            data=_button_starting(
                confirm2.reply_markup, ui.CONFIRM_PREFIX
            ).callback_data,
        ),
    )
    assert (
        ctx.services.guest_payments.has_paid(
            _default_collection_id(ctx), 21
        )
        is False
    )
    assert any(
        "устарела" in (getattr(a, "text", "") or "")
        for a in _answers(session)[answers_before:]
    )


@pytest.mark.asyncio
async def test_pdf_second_step_skip_and_no_keep_first_anonymous(
    db, bot_and_session, admin_id, monkeypatch
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    _add_user(ctx, 20, username="anna", first_name="Анна", last_name="Смирнова")
    _add_user(ctx, 21, username="amir", first_name="Амир", last_name="Анасян")
    _add_user(ctx, 22, username="ivan", first_name="Иван", last_name="Петров")
    layout = """
   25.12.26              + 10 000,00 ₸              Пополнение          Анна Смирнова
   25.12.26              + 10 000,00 ₸              Пополнение          Амир Анасян
"""
    parsed = parse_statement_text(layout)
    import bot.plugins.system.guest_payments.handlers as handlers_mod

    monkeypatch.setattr(handlers_mod, "parse_statement_pdf", lambda data: parsed)
    bot.download = AsyncMock(return_value=BytesIO(b"%PDF-1.7 x"))
    plugin, dp = _make_plugin_stack(ctx)
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=ui.PDF_CB,
        ),
    )
    await dp.feed_update(
        bot,
        _message_update(
            3,
            chat_id=admin_id,
            user_id=admin_id,
            document={
                "file_id": "f",
                "file_unique_id": "u",
                "file_name": "statement.pdf",
                "mime_type": "application/pdf",
                "file_size": 10,
            },
        ),
    )
    confirm1_id, confirm1 = _last_sent(session, admin_id)
    await dp.feed_update(
        bot,
        _callback_update(
            4,
            chat_id=admin_id,
            message_id=confirm1_id,
            user_id=admin_id,
            data=_button_starting(
                confirm1.reply_markup, ui.CONFIRM_PREFIX
            ).callback_data,
        ),
    )
    prompt_id, prompt = _last_sent(session, admin_id)
    skip_btn = _button_starting(
        prompt.reply_markup, ui.SECOND_SKIP_PREFIX
    )
    assert skip_btn is not None
    assert len(skip_btn.callback_data.encode()) <= 64
    await dp.feed_update(
        bot,
        _callback_update(
            5,
            chat_id=admin_id,
            message_id=prompt_id,
            user_id=admin_id,
            data=skip_btn.callback_data,
        ),
    )
    assert prompt_id in _deleted_ids(session)
    p1 = ctx.services.guest_payments.get_active_for_user(
        _default_collection_id(ctx), 20
    )
    assert p1 is not None and p1.second_user_id is None
    # Next row 2x confirm appears.
    confirm2_id, confirm2 = _last_sent(session, admin_id)
    assert "Амир Анасян" in confirm2.text
    await dp.feed_update(
        bot,
        _callback_update(
            6,
            chat_id=admin_id,
            message_id=confirm2_id,
            user_id=admin_id,
            data=_button_starting(
                confirm2.reply_markup, ui.CONFIRM_PREFIX
            ).callback_data,
        ),
    )
    p2 = ctx.services.guest_payments.get_active_for_user(
        _default_collection_id(ctx), 21
    )
    assert p2 is not None and p2.guests_covered == 2
    # Confirm card for second participant -> answer No.
    assert await state.get_state() == GuestPaymentsStates.waiting_second_user.state
    await dp.feed_update(
        bot,
        _message_update(7, chat_id=admin_id, user_id=admin_id, text="Иван"),
    )
    second_confirm_id, second_confirm = _last_sent(session, admin_id)
    no_btn = None
    for b in _buttons(second_confirm.reply_markup):
        if b.callback_data and b.callback_data.endswith(":n"):
            no_btn = b
    assert no_btn is not None
    await dp.feed_update(
        bot,
        _callback_update(
            8,
            chat_id=admin_id,
            message_id=second_confirm_id,
            user_id=admin_id,
            data=no_btn.callback_data,
        ),
    )
    p2 = ctx.services.guest_payments.get_payment(p2.id)
    assert p2.second_user_id is None
    assert await state.get_state() is None
    report_id, report = _last_sent(session, admin_id)
    assert "Отчёт по оплатам" in report.text
    assert report.text.count("вторая половина анонимная") == 2


@pytest.mark.asyncio
async def test_second_confirm_timeout_is_skip_and_continues(
    db, bot_and_session, admin_id, monkeypatch
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    _add_user(ctx, 20, username="anna", first_name="Анна", last_name="Смирнова")
    _add_user(ctx, 21, username="amir", first_name="Амир", last_name="Анасян")
    _add_user(ctx, 22, username="ivan", first_name="Иван", last_name="Петров")
    layout = """
   25.12.26              + 10 000,00 ₸              Пополнение          Анна Смирнова
   25.12.26              + 5 000,00 ₸               Пополнение          Амир Анасян
"""
    parsed = parse_statement_text(layout)
    import bot.plugins.system.guest_payments.handlers as handlers_mod

    monkeypatch.setattr(handlers_mod, "parse_statement_pdf", lambda data: parsed)
    bot.download = AsyncMock(return_value=BytesIO(b"%PDF-1.7 x"))
    plugin, dp = _make_plugin_stack(ctx)
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
    monkeypatch.setattr(ui, "INPUT_TIMEOUT_S", 5.0)
    monkeypatch.setattr(ui, "CONFIRM_TIMEOUT_S", 5.0)
    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=ui.PDF_CB,
        ),
    )
    await dp.feed_update(
        bot,
        _message_update(
            3,
            chat_id=admin_id,
            user_id=admin_id,
            document={
                "file_id": "f",
                "file_unique_id": "u",
                "file_name": "statement.pdf",
                "mime_type": "application/pdf",
                "file_size": 10,
            },
        ),
    )
    confirm1_id, confirm1 = _last_sent(session, admin_id)
    await dp.feed_update(
        bot,
        _callback_update(
            4,
            chat_id=admin_id,
            message_id=confirm1_id,
            user_id=admin_id,
            data=_button_starting(
                confirm1.reply_markup, ui.CONFIRM_PREFIX
            ).callback_data,
        ),
    )
    prompt_id, prompt = _last_sent(session, admin_id)
    assert await state.get_state() == GuestPaymentsStates.waiting_second_user.state
    monkeypatch.setattr(ui, "CONFIRM_TIMEOUT_S", 0.05)
    await dp.feed_update(
        bot,
        _message_update(5, chat_id=admin_id, user_id=admin_id, text="Иван"),
    )
    second_confirm_id, _ = _last_sent(session, admin_id)
    assert await state.get_state() == GuestPaymentsStates.waiting_confirm.state
    await asyncio.sleep(0.1)
    assert second_confirm_id in _deleted_ids(session)
    p1 = ctx.services.guest_payments.get_active_for_user(
        _default_collection_id(ctx), 20
    )
    assert p1 is not None and p1.second_user_id is None
    assert await state.get_state() == GuestPaymentsStates.waiting_confirm.state
    next_id, next_confirm = _last_sent(session, admin_id)
    assert "Амир Анасян" in next_confirm.text


@pytest.mark.asyncio
async def test_menu_callback_from_dashboard_edits_message_and_cleans_tracked(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    plugin, dp = _make_plugin_stack(ctx)
    # Stale tracked message from before restart.
    ctx.services.guest_payments.track_ui_message(
        admin_id, admin_id, 77, "menu"
    )
    dashboard_message_id = 500
    await dp.feed_update(
        bot,
        _callback_update(
            1,
            chat_id=admin_id,
            message_id=dashboard_message_id,
            user_id=admin_id,
            data=ui.MENU_CB,
        ),
    )
    # Old tracked message deleted; dashboard edited in place; no new menu sent.
    assert 77 in _deleted_ids(session)
    edits = _edited(session, dashboard_message_id)
    assert edits and "Сборы" in edits[-1].text
    assert "Дом" in edits[-1].text
    assert not any(
        "Выберите сбор." in (m.text or "")
        for _, m in _sent(session, admin_id)
    )
    tracked = _tracked(ctx, admin_id)
    assert [(r.message_id, r.kind) for r in tracked] == [
        (dashboard_message_id, "menu")
    ]
    # back_admin renders dashboard in the same message and removes tracking.
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=dashboard_message_id,
            user_id=admin_id,
            data=ui.BACK_ADMIN_CB,
        ),
    )
    assert "Админ-панель" in _edited(session, dashboard_message_id)[-1].text
    assert _tracked(ctx, admin_id) == []


@pytest.mark.asyncio
async def test_cancel_confirm_timeout_deletes_confirm_and_card_keeps_payment(
    db, bot_and_session, admin_id, monkeypatch
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    _add_user(ctx, 30, username="amir", first_name="Амир", last_name="Анасян")
    ctx.services.guest_payments.record_payment(
        _default_collection_id(ctx),
        user_id=30,
        amount_minor=500000,
        currency="KZT",
        source="manual",
    )
    plugin, dp = _make_plugin_stack(ctx)
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=f"{ui.PAID_PREFIX}0",
        ),
    )
    page = _edited(session, menu_id)[-1]
    cancel_btn = _button_starting(page.reply_markup, ui.CXL_PREFIX)
    monkeypatch.setattr(ui, "CONFIRM_TIMEOUT_S", 0.05)
    await dp.feed_update(
        bot,
        _callback_update(
            3,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=cancel_btn.callback_data,
        ),
    )
    confirm_id, _ = _last_sent(session, admin_id)
    assert await state.get_state() == GuestPaymentsStates.waiting_confirm.state
    await asyncio.sleep(0.1)
    assert confirm_id in _deleted_ids(session)
    assert menu_id in _deleted_ids(session)
    assert await state.get_state() is None
    assert (
        ctx.services.guest_payments.has_paid(
            _default_collection_id(ctx), 30
        )
        is True
    )
    assert _tracked(ctx, admin_id) == []


@pytest.mark.asyncio
async def test_cancel_on_last_page_moves_to_previous_page(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    payments = ctx.services.guest_payments
    cid = _default_collection_id(ctx)
    ids = []
    for i in range(11):
        user_id = 100 + i
        _add_user(ctx, user_id, username=f"u{user_id}", first_name=f"User{i}")
        row = payments.record_payment(
            cid,
            user_id=user_id,
            amount_minor=500000,
            currency="KZT",
            source="manual",
        ).payment
        ids.append(row.id)
    plugin, dp = _make_plugin_stack(ctx)
    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=f"{ui.PAID_PREFIX}1",
        ),
    )
    page1 = _edited(session, menu_id)[-1]
    assert "Страница 2 из 2" in page1.text
    cancel_btn = _button_starting(page1.reply_markup, ui.CXL_PREFIX)
    assert cancel_btn is not None
    await dp.feed_update(
        bot,
        _callback_update(
            3,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=cancel_btn.callback_data,
        ),
    )
    confirm_id, confirm = _last_sent(session, admin_id)
    ok_btn = _button_starting(confirm.reply_markup, ui.CXL_OK_PREFIX)
    await dp.feed_update(
        bot,
        _callback_update(
            4,
            chat_id=admin_id,
            message_id=confirm_id,
            user_id=admin_id,
            data=ok_btn.callback_data,
        ),
    )
    assert confirm_id in _deleted_ids(session)
    page_after = _edited(session, menu_id)[-1]
    assert "Страница 1 из 1" in page_after.text
    assert "Всего записей: 10" in page_after.text
    assert payments.count_active_payments(cid) == 10


@pytest.mark.asyncio
async def test_pdf_parse_errors_and_no_rows_report(
    db, bot_and_session, admin_id, monkeypatch
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    import bot.plugins.system.guest_payments.handlers as handlers_mod
    from core.services.guest_payments import ParsedStatement

    parsed = ParsedStatement(
        rows=[],
        errors=["Не удалось разобрать строку: 25.12.26 ???"],
    )
    monkeypatch.setattr(handlers_mod, "parse_statement_pdf", lambda data: parsed)
    bot.download = AsyncMock(return_value=BytesIO(b"%PDF-1.7 x"))
    plugin, dp = _make_plugin_stack(ctx)
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=ui.PDF_CB,
        ),
    )
    await dp.feed_update(
        bot,
        _message_update(
            3,
            chat_id=admin_id,
            user_id=admin_id,
            document={
                "file_id": "f",
                "file_unique_id": "u",
                "file_name": "statement.pdf",
                "mime_type": "application/pdf",
                "file_size": 10,
            },
        ),
    )
    report_id, report = _last_sent(session, admin_id)
    assert "Ошибки разбора" in report.text
    assert "Не удалось разобрать строку" in report.text
    assert "Входящих пополнений для обработки не найдено" in report.text
    assert await state.get_state() is None
    assert (
        ctx.services.guest_payments.count_active_payments(
            _default_collection_id(ctx)
        )
        == 0
    )


@pytest.mark.asyncio
async def test_collections_list_selection_and_switch_collection(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    home = _default_collection(ctx)
    home_id = int(home.id)
    _add_user(ctx, 51, username="home_user", first_name="Домашний")
    trip = _create_collection(
        ctx,
        title="Поездка",
        amount="100",
        currency="USD",
        tolerance="5",
    )
    trip_id = int(trip.id)
    ctx.services.collections.add_participant(trip_id, admin_id)
    _add_user(
        ctx,
        50,
        username="rider",
        first_name="Гонщик",
        collection_id=trip_id,
    )
    ctx.services.guest_payments.record_payment(
        home_id,
        user_id=51,
        amount_minor=500000,
        currency="KZT",
        source="manual",
    )
    plugin, dp = _make_plugin_stack(ctx)
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)

    list_id, list_message = await _open_collections(
        dp, bot, session, ctx, update_id=1
    )
    assert "Дом" in list_message.text
    assert "Поездка" in list_message.text
    assert "оплатили <b>1</b> из <b>2</b>" in list_message.text
    assert "оплатили <b>0</b> из <b>2</b>" in list_message.text
    assert (
        _button_by_cb(
            list_message.reply_markup, f"{ui.COLLECTION_PREFIX}{home_id}"
        )
        is not None
    )
    assert (
        _button_by_cb(
            list_message.reply_markup, f"{ui.COLLECTION_PREFIX}{trip_id}"
        )
        is not None
    )

    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=list_id,
            user_id=admin_id,
            data=f"{ui.COLLECTION_PREFIX}{home_id}",
        ),
    )
    menu_message = _edited(session, list_id)[-1]
    assert "Сбор: <b>Дом</b>" in menu_message.text
    assert "Оплатили: <b>1</b>" in menu_message.text
    assert "5 000 ₸ (±10%)" in menu_message.text
    assert _button_by_cb(menu_message.reply_markup, ui.COLLECTIONS_CB)

    # Start manual input then return to the collection list: flow resets.
    await dp.feed_update(
        bot,
        _callback_update(
            3,
            chat_id=admin_id,
            message_id=list_id,
            user_id=admin_id,
            data=ui.MANUAL_CB,
        ),
    )
    assert await state.get_state() == GuestPaymentsStates.waiting_manual.state
    await dp.feed_update(
        bot,
        _callback_update(
            4,
            chat_id=admin_id,
            message_id=list_id,
            user_id=admin_id,
            data=ui.COLLECTIONS_CB,
        ),
    )
    assert await state.get_state() is None
    list_again = _edited(session, list_id)[-1]
    assert "Выберите сбор." in list_again.text
    assert "Поездка" in list_again.text

    # Select the second collection: menu is scoped to it.
    await dp.feed_update(
        bot,
        _callback_update(
            5,
            chat_id=admin_id,
            message_id=list_id,
            user_id=admin_id,
            data=f"{ui.COLLECTION_PREFIX}{trip_id}",
        ),
    )
    trip_menu = _edited(session, list_id)[-1]
    assert "Сбор: <b>Поездка</b>" in trip_menu.text
    assert "Оплатили: <b>0</b>" in trip_menu.text
    assert "Не оплатили: <b>2</b>" in trip_menu.text
    assert "±5%" in trip_menu.text

    await dp.feed_update(
        bot,
        _callback_update(
            6,
            chat_id=admin_id,
            message_id=list_id,
            user_id=admin_id,
            data=ui.MANUAL_CB,
        ),
    )
    await dp.feed_update(
        bot,
        _message_update(
            7, chat_id=admin_id, user_id=admin_id, text="Гонщик"
        ),
    )
    confirm_id, confirm = _last_sent(session, admin_id)
    assert "Гонщик" in confirm.text
    await dp.feed_update(
        bot,
        _callback_update(
            8,
            chat_id=admin_id,
            message_id=confirm_id,
            user_id=admin_id,
            data=_button_starting(
                confirm.reply_markup, ui.CONFIRM_PREFIX
            ).callback_data,
        ),
    )
    payment = ctx.services.guest_payments.get_active_for_user(trip_id, 50)
    assert payment is not None
    assert payment.collection_id == trip_id
    assert payment.amount_minor == 10000
    assert payment.currency == "USD"
    assert (
        ctx.services.guest_payments.get_active_for_user(home_id, 50)
        is None
    )
    assert (await state.get_state()) is None
    assert _tracked(ctx, admin_id)


@pytest.mark.asyncio
async def test_manual_not_participant_and_admin_payment(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    _add_user(
        ctx,
        60,
        username="petr",
        first_name="Пётр",
        participant=False,
    )
    plugin, dp = _make_plugin_stack(ctx)
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=ui.MANUAL_CB,
        ),
    )
    await dp.feed_update(
        bot,
        _message_update(
            3, chat_id=admin_id, user_id=admin_id, text="Пётр"
        ),
    )
    prompt = _edited(session, menu_id)[-1]
    assert "не участник сбора" in prompt.text
    assert await state.get_state() == GuestPaymentsStates.waiting_manual.state

    await dp.feed_update(
        bot,
        _message_update(
            4, chat_id=admin_id, user_id=admin_id, text="Admin"
        ),
    )
    confirm_id, confirm = _last_sent(session, admin_id)
    assert "Admin @admin" in confirm.text
    await dp.feed_update(
        bot,
        _callback_update(
            5,
            chat_id=admin_id,
            message_id=confirm_id,
            user_id=admin_id,
            data=_button_starting(
                confirm.reply_markup, ui.CONFIRM_PREFIX
            ).callback_data,
        ),
    )
    payment = ctx.services.guest_payments.get_active_for_user(
        _default_collection_id(ctx), admin_id
    )
    assert payment is not None
    assert payment.user_id == admin_id
    assert payment.source == "manual"


@pytest.mark.asyncio
async def test_pdf_not_participant_outcome_and_fee_change_rejects_confirm(
    db, bot_and_session, admin_id, monkeypatch
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    cid = _default_collection_id(ctx)
    _add_user(ctx, 80, username="ivan", first_name="Иван", last_name="Петров")
    _add_user(
        ctx, 81, username="petr", first_name="Пётр", participant=False
    )
    import bot.plugins.system.guest_payments.handlers as handlers_mod

    parsed_holder: dict[str, Any] = {
        "value": parse_statement_text(
            "25.12.26 + 5 000,00 ₸ Пополнение Пётр\n"
        )
    }
    monkeypatch.setattr(
        handlers_mod, "parse_statement_pdf", lambda data: parsed_holder["value"]
    )
    bot.download = AsyncMock(
        side_effect=lambda *args, **kwargs: BytesIO(b"%PDF-1.7 x")
    )
    plugin, dp = _make_plugin_stack(ctx)
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
    menu_id, menu = await _open_menu(dp, bot, session, ctx, update_id=1)

    async def _upload(update_id: int) -> None:
        await dp.feed_update(
            bot,
            _callback_update(
                update_id,
                chat_id=admin_id,
                message_id=menu_id,
                user_id=admin_id,
                data=ui.PDF_CB,
            ),
        )
        await dp.feed_update(
            bot,
            _message_update(
                update_id + 1,
                chat_id=admin_id,
                user_id=admin_id,
                document={
                    "file_id": "f",
                    "file_unique_id": "u",
                    "file_name": "statement.pdf",
                    "mime_type": "application/pdf",
                    "file_size": 10,
                },
            ),
        )

    await _upload(2)
    report_id, report = _last_sent(session, admin_id)
    assert "Не участник сбора" in report.text
    assert "Пётр" in report.text
    assert await state.get_state() is None
    assert ctx.services.guest_payments.count_active_payments(cid) == 0

    # Reopen and load a statement with a valid participant row.
    menu_id2, _menu2 = await _open_menu(
        dp, bot, session, ctx, update_id=20
    )
    menu_id = menu_id2
    parsed_holder["value"] = parse_statement_text(
        "25.12.26 + 5 000,00 ₸ Пополнение Иван Петров\n"
    )
    await _upload(31)
    confirm_id, confirm = _last_sent(session, admin_id)
    assert "Иван Петров" in confirm.text
    assert await state.get_state() == GuestPaymentsStates.waiting_confirm.state

    ctx.services.collections.update_collection(cid, fee_amount="6000")
    answers_before = len(_answers(session))
    await dp.feed_update(
        bot,
        _callback_update(
            33,
            chat_id=admin_id,
            message_id=confirm_id,
            user_id=admin_id,
            data=_button_starting(
                confirm.reply_markup, ui.CONFIRM_PREFIX
            ).callback_data,
        ),
    )
    assert confirm_id in _deleted_ids(session)
    assert await state.get_state() is None
    assert ctx.services.guest_payments.count_active_payments(cid) == 0
    assert any(
        "изменились" in (getattr(a, "text", "") or "")
        for a in _answers(session)[answers_before:]
    )
    notifications = [m.text or "" for _, m in _sent(session, admin_id)]
    assert any("Параметры сбора изменились" in text for text in notifications)
    session_obj = plugin._controller._sessions.get(admin_id)
    assert session_obj is not None
    assert session_obj.collection_id == cid
    assert session_obj.statement is None
    assert session_obj.confirm is None


@pytest.mark.asyncio
async def test_unavailable_collection_alert_on_action(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    ctx = _make_ctx(db, admin_id=admin_id)
    cid = _default_collection_id(ctx)
    plugin, dp = _make_plugin_stack(ctx)
    state = dp.fsm.get_context(bot, chat_id=admin_id, user_id=admin_id)
    menu_id, menu = await _open_menu(dp, bot, session, ctx)
    # Simulate a broken collection configuration in DB.
    ctx.services.db.run_tx(
        lambda s: setattr(
            s.get(PaymentCollection, cid), "currency", "ABC"
        )
    )
    answers_before = len(_answers(session))
    edits_before = len(_edited(session, menu_id))
    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=admin_id,
            message_id=menu_id,
            user_id=admin_id,
            data=ui.PDF_CB,
        ),
    )
    assert await state.get_state() is None
    assert len(_edited(session, menu_id)) == edits_before
    assert any(
        ui.COLLECTION_UNAVAILABLE_TEXT
        in (getattr(a, "text", "") or "")
        for a in _answers(session)[answers_before:]
    )
