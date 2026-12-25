from __future__ import annotations

import asyncio
import inspect
import logging
import secrets
from dataclasses import dataclass, field
from typing import Any, Optional

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from moneyed import Money

from bot.context import BotContext
from bot.plugins.system.guest_payments import statement as statement_mod
from bot.plugins.system.guest_payments import ui
from bot.plugins.system.guest_payments.cleanup import (
    FlowTimers,
    delete_tracked_message,
    track_and_delete_message,
)
from bot.plugins.system.guest_payments.fee import (
    FeeConfig,
    format_minor_units,
)
from bot.plugins.system.guest_payments.matching import match_candidate
from bot.plugins.system.guest_payments.statement import (
    MAX_PDF_BYTES,
    ParsedStatement,
    StatementEntry,
    has_pdf_magic,
    parse_statement_pdf,
    validate_pdf_metadata,
)
from bot.plugins.system.guest_payments.states import GuestPaymentsStates
from bot.routers.admin.dashboard import (
    AdminDeps,
    dashboard_keyboard,
    dashboard_text,
    load_dashboard_state,
)
from bot.ui import Card, btn, esc, safe_answer, send_card

_LOG = logging.getLogger("guest_payments")

_ORIGINAL_PARSE_PDF = parse_statement_pdf


def _parse_statement_pdf_bytes(data: bytes) -> ParsedStatement:
    if parse_statement_pdf is not _ORIGINAL_PARSE_PDF:
        return parse_statement_pdf(data)
    return statement_mod.parse_statement_pdf(data)


@dataclass(frozen=True)
class Candidate:
    user_id: int
    username: Optional[str]
    first_name: Optional[str]
    last_name: Optional[str]
    is_blacklisted: bool = False

    @classmethod
    def from_user(cls, user: Any) -> "Candidate":
        return cls(
            user_id=int(getattr(user, "id")),
            username=getattr(user, "username", None),
            first_name=getattr(user, "first_name", None),
            last_name=getattr(user, "last_name", None),
            is_blacklisted=bool(
                getattr(user, "is_blacklisted", False)
            ),
        )


@dataclass
class PendingRow:
    row_index: int
    entry: StatementEntry
    candidate: Candidate
    guests_covered: int
    amount_minor: int


@dataclass
class RowOutcome:
    row_index: int
    status: str
    reason: Optional[str] = None
    candidate: Optional[Candidate] = None
    second_candidate: Optional[Candidate] = None
    amount: Optional[Money] = None
    guests_covered: int = 1
    payment_id: Optional[int] = None
    second_anonymous: bool = False
    details: str = ""


@dataclass
class StatementSession:
    token: str = ""
    rows: list[PendingRow] = field(default_factory=list)
    outcomes: list[RowOutcome] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    next_index: int = 0
    current_row_index: Optional[int] = None
    current_row: Optional[PendingRow] = None
    current_payment_id: Optional[int] = None


@dataclass
class InputStep:
    kind: str
    token: str
    timer_key: tuple[Any, ...]
    row_index: Optional[int] = None
    prompt_card: Optional[Card] = None


@dataclass
class PendingConfirm:
    kind: str
    token: str
    row_key: str
    timer_key: tuple[Any, ...]
    card: Optional[Card] = None
    row: Optional[PendingRow] = None
    candidate: Optional[Candidate] = None
    query_text: str = ""
    payment_id: Optional[int] = None
    page: int = 0


@dataclass
class AdminSession:
    admin_id: int
    token: str
    chat_id: int = 0
    card: Optional[Card] = None
    input_step: Optional[InputStep] = None
    confirm: Optional[PendingConfirm] = None
    statement: Optional[StatementSession] = None


_STATUS_LABELS = {
    "confirmed": "✅ Подтверждено",
    "declined": "❌ Админ отказался",
    "already_paid": "⚠️ Уже оплатил",
    "blocked": "🔒 Заблокировано",
    "wrong_currency": "⚠️ Валюта не подходит",
    "wrong_amount": "⚠️ Сумма не подходит",
    "name_not_found": "⚠️ Имя не найдено",
    "error": "⚠️ Ошибка",
}


async def _safe_clear_state(state: Optional[FSMContext]) -> None:
    if state is None:
        return
    try:
        await state.clear()
    except Exception:
        _LOG.exception("Failed to clear guest payments FSM state")


class GuestPaymentsController:
    def __init__(self, ctx: BotContext, fee: Optional[FeeConfig]):
        self._ctx = ctx
        self._services = ctx.services
        self._payments = ctx.services.guest_payments
        self._users = ctx.services.users
        self._admin_id = int(ctx.admin_id)
        self._fee = fee
        self._sessions: dict[int, AdminSession] = {}
        self._timers = FlowTimers()
        self._log = _LOG

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------
    def register_admin(self, router: Router) -> None:
        router.message.register(
            self._on_payments_command,
            Command("payments"),
            F.chat.type == ChatType.PRIVATE,
        )
        router.message.register(
            self._on_pdf_message,
            StateFilter(GuestPaymentsStates.waiting_pdf),
            F.chat.type == ChatType.PRIVATE,
            F.document,
        )
        router.message.register(
            self._on_manual_text,
            StateFilter(GuestPaymentsStates.waiting_manual),
            F.chat.type == ChatType.PRIVATE,
            F.text,
            ~F.text.startswith("/"),
        )
        router.message.register(
            self._on_second_text,
            StateFilter(GuestPaymentsStates.waiting_second_user),
            F.chat.type == ChatType.PRIVATE,
            F.text,
            ~F.text.startswith("/"),
        )
        router.callback_query.register(
            self._on_menu_callback, F.data == ui.MENU_CB
        )
        router.callback_query.register(
            self._on_pdf_callback, F.data == ui.PDF_CB
        )
        router.callback_query.register(
            self._on_manual_callback, F.data == ui.MANUAL_CB
        )
        router.callback_query.register(
            self._on_paid_list, F.data.startswith(ui.PAID_PREFIX)
        )
        router.callback_query.register(
            self._on_unpaid_list, F.data.startswith(ui.UNPAID_PREFIX)
        )
        router.callback_query.register(
            self._on_cancel_request, F.data.startswith(ui.CXL_PREFIX)
        )
        router.callback_query.register(
            self._on_cxl_ok, F.data.startswith(ui.CXL_OK_PREFIX)
        )
        router.callback_query.register(
            self._on_cxl_no, F.data.startswith(ui.CXL_NO_PREFIX)
        )
        router.callback_query.register(
            self._on_confirm,
            F.data.startswith(ui.CONFIRM_PREFIX),
        )
        router.callback_query.register(
            self._on_second_skip,
            F.data.startswith(ui.SECOND_SKIP_PREFIX),
        )
        router.callback_query.register(
            self._on_back_admin, F.data == ui.BACK_ADMIN_CB
        )
        router.callback_query.register(
            self._on_close, F.data == ui.CLOSE_CB
        )
        router.callback_query.register(
            self._on_unknown_callback,
            F.data.startswith("guest_payments:"),
        )

    async def startup_cleanup(self, bot: Bot) -> None:
        try:
            rows = await asyncio.to_thread(
                self._payments.list_ui_messages, None
            )
        except Exception:
            self._log.exception("Failed to list tracked UI messages")
            return
        for row in rows:
            await delete_tracked_message(
                bot, self._payments, row.chat_id, row.message_id
            )

    async def handle_command_while_waiting(
        self,
        bot: Bot,
        message: Message,
        state: FSMContext,
        raw_state: Optional[str],
    ) -> None:
        if raw_state not in GuestPaymentsStates.__all_states_names__:
            return
        if message.from_user is None:
            return
        admin_id = int(message.from_user.id)
        if not await self._is_admin(admin_id):
            return
        chat_id = int(message.chat.id) if message.chat else admin_id
        session = self._sessions.get(admin_id)
        if session is None:
            self._timers.cancel_admin(admin_id)
            await _safe_clear_state(state)
            await self._cleanup_tracked(bot, admin_id)
            return
        if chat_id and not session.chat_id:
            session.chat_id = chat_id
        await self._abort_session(
            bot,
            admin_id,
            reason="command",
            state=state,
            send_partial=True,
            delete_cards=True,
            cleanup_tracked=False,
        )

    # ------------------------------------------------------------------
    # Small helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _new_token() -> str:
        return secrets.token_hex(4)

    async def _is_admin(self, user_id: int) -> bool:
        if int(user_id) == self._admin_id:
            return True
        try:
            user = await asyncio.to_thread(self._users.get, int(user_id))
        except Exception:
            self._log.exception(
                "Failed to check admin flag user_id=%s", user_id
            )
            return False
        return bool(user is not None and getattr(user, "is_admin", False))

    def _ensure_session(
        self, admin_id: int, chat_id: Optional[int] = None
    ) -> AdminSession:
        aid = int(admin_id)
        session = self._sessions.get(aid)
        if session is None:
            session = AdminSession(
                admin_id=aid,
                token=self._new_token(),
                chat_id=int(chat_id or aid),
            )
            self._sessions[aid] = session
        elif chat_id is not None:
            session.chat_id = int(chat_id)
        return session

    async def _track(self, admin_id: int, card: Card, kind: str) -> None:
        try:
            await asyncio.to_thread(
                self._payments.track_ui_message,
                admin_id=int(admin_id),
                chat_id=card.chat_id,
                message_id=card.message_id,
                kind=kind,
            )
        except Exception:
            self._log.exception(
                "Failed to track UI card admin_id=%s message_id=%s",
                admin_id,
                card.message_id,
            )

    async def _forget(self, chat_id: int, message_id: int) -> None:
        try:
            await asyncio.to_thread(
                self._payments.forget_ui_message,
                int(chat_id),
                int(message_id),
            )
        except Exception:
            self._log.exception(
                "Failed to forget UI message chat_id=%s message_id=%s",
                chat_id,
                message_id,
            )

    async def _send_tracked_card(
        self,
        bot: Bot,
        admin_id: int,
        chat_id: int,
        text: str,
        reply_markup: Optional[InlineKeyboardMarkup] = None,
        *,
        kind: str,
        arm_ttl: bool = False,
    ) -> Card:
        card = await send_card(
            bot, int(chat_id), text, reply_markup=reply_markup
        )
        await self._track(admin_id, card, kind)
        if arm_ttl:
            self._arm_ttl(bot, admin_id, card)
        return card

    async def _render_card(
        self,
        bot: Bot,
        admin_id: int,
        card: Optional[Card],
        chat_id: int,
        text: str,
        reply_markup: Optional[InlineKeyboardMarkup],
        *,
        kind: str,
        arm_ttl: bool = True,
    ) -> Card:
        if card is not None and card.chat_id == int(chat_id):
            if await card.edit(text, reply_markup=reply_markup):
                await self._track(admin_id, card, kind)
                if arm_ttl:
                    self._arm_ttl(bot, admin_id, card)
                return card
        new_card = await send_card(
            bot, int(chat_id), text, reply_markup=reply_markup
        )
        await self._track(admin_id, new_card, kind)
        if arm_ttl:
            self._arm_ttl(bot, admin_id, new_card)
        return new_card

    def _arm_ttl(self, bot: Bot, admin_id: int, card: Card) -> None:
        key = (int(admin_id), "ttl", card.message_id)
        self._timers.arm(
            key,
            ui.EPHEMERAL_TTL_S,
            lambda: self._on_ttl_timeout(
                bot, int(admin_id), card.chat_id, card.message_id
            ),
        )

    async def _on_ttl_timeout(
        self, bot: Bot, admin_id: int, chat_id: int, message_id: int
    ) -> None:
        await delete_tracked_message(
            bot, self._payments, chat_id, message_id
        )
        session = self._sessions.get(admin_id)
        if (
            session is not None
            and session.card is not None
            and session.card.chat_id == chat_id
            and session.card.message_id == message_id
        ):
            session.card = None
            if (
                session.confirm is None
                and session.input_step is None
                and session.statement is None
            ):
                self._sessions.pop(admin_id, None)

    async def _cleanup_tracked(
        self,
        bot: Bot,
        admin_id: int,
        *,
        keep: Optional[tuple[int, int]] = None,
    ) -> None:
        try:
            rows = await asyncio.to_thread(
                self._payments.list_ui_messages, int(admin_id)
            )
        except Exception:
            self._log.exception(
                "Failed to list tracked messages admin_id=%s", admin_id
            )
            return
        for row in rows:
            if keep is not None and (
                int(row.chat_id),
                int(row.message_id),
            ) == keep:
                continue
            await delete_tracked_message(
                bot, self._payments, row.chat_id, row.message_id
            )

    async def _delete_cards(
        self,
        bot: Bot,
        session: Optional[AdminSession],
        *,
        include_card: bool = True,
        keep: Optional[tuple[int, int]] = None,
    ) -> None:
        if session is None:
            return
        cards: dict[tuple[int, int], tuple[Card, bool]] = {}

        def _add(card: Optional[Card], clear_markup: bool = False) -> None:
            if card is None:
                return
            key = (int(card.chat_id), int(card.message_id))
            if keep is not None and key == keep:
                return
            existing = cards.get(key)
            if existing is None or clear_markup:
                cards[key] = (card, clear_markup)

        if session.confirm is not None and session.confirm.card:
            _add(session.confirm.card, True)
        if session.input_step is not None and session.input_step.prompt_card:
            _add(session.input_step.prompt_card, True)
        if include_card and session.card is not None:
            _add(session.card, False)
        for card, clear_markup in cards.values():
            await delete_tracked_message(
                bot,
                self._payments,
                card.chat_id,
                card.message_id,
                clear_markup=clear_markup,
            )

    async def _abort_session(
        self,
        bot: Bot,
        admin_id: int,
        *,
        reason: str,
        state: Optional[FSMContext] = None,
        send_partial: bool = True,
        delete_cards: bool = True,
        cleanup_tracked: bool = False,
        keep: Optional[tuple[int, int]] = None,
    ) -> None:
        session = self._sessions.get(admin_id)
        self._timers.cancel_admin(admin_id)
        statement = session.statement if session is not None else None
        outcomes = (
            sorted(statement.outcomes, key=lambda o: o.row_index)
            if statement is not None
            else []
        )
        errors = list(statement.errors) if statement is not None else []
        chat_id = (
            session.chat_id if session is not None and session.chat_id else admin_id
        )
        if session is not None:
            await self._delete_cards(
                bot,
                session,
                include_card=delete_cards,
                keep=keep,
            )
            session.input_step = None
            session.confirm = None
            session.statement = None
            if delete_cards:
                session.card = None
            session.token = self._new_token()
        if cleanup_tracked:
            await self._cleanup_tracked(bot, admin_id, keep=keep)
        await _safe_clear_state(state)
        has_confirmed = any(
            outcome.status == "confirmed" for outcome in outcomes
        )
        if send_partial and outcomes and has_confirmed:
            await self._send_report(
                bot,
                admin_id,
                chat_id,
                outcomes,
                errors,
                reason=reason,
            )

    async def _cancel_flow_keep_card(
        self,
        bot: Bot,
        admin_id: int,
        session: AdminSession,
        state: FSMContext,
    ) -> None:
        keep = None
        if session.card is not None:
            keep = (session.card.chat_id, session.card.message_id)
        self._timers.cancel_admin(admin_id)
        await self._delete_cards(
            bot, session, include_card=False, keep=keep
        )
        session.input_step = None
        session.confirm = None
        session.statement = None
        session.token = self._new_token()
        await _safe_clear_state(state)

    async def _send_notice(
        self,
        bot: Bot,
        admin_id: int,
        chat_id: int,
        text: str,
    ) -> Card:
        return await self._send_tracked_card(
            bot,
            admin_id,
            chat_id,
            text,
            None,
            kind="notice",
            arm_ttl=True,
        )

    # ------------------------------------------------------------------
    # Data helpers
    # ------------------------------------------------------------------
    async def _load_all_users(self) -> list[Any]:
        users: list[Any] = []
        offset = 0
        page_size = 1000
        while True:
            chunk = await asyncio.to_thread(
                self._users.list_users, page_size, offset
            )
            users.extend(chunk)
            if len(chunk) < page_size:
                break
            offset += len(chunk)
        return users

    async def _load_user(self, user_id: int) -> Optional[Any]:
        try:
            return await asyncio.to_thread(self._users.get, int(user_id))
        except Exception:
            return None

    def _classify_statement(
        self,
        parsed: ParsedStatement,
        fee: FeeConfig,
        users: list[Any],
        admin_id: int,
    ) -> StatementSession:
        def _outcome(
            entry: StatementEntry,
            status: str,
            *,
            reason: Optional[str] = None,
            candidate: Optional[Candidate] = None,
            guests_covered: int = 1,
        ) -> RowOutcome:
            return RowOutcome(
                row_index=entry.row_index,
                status=status,
                reason=reason,
                candidate=candidate,
                amount=entry.amount,
                guests_covered=guests_covered,
                details=entry.details_raw,
            )

        stmt = StatementSession(errors=list(parsed.errors))
        for entry in parsed.rows:
            if entry.blocked:
                stmt.outcomes.append(
                    _outcome(
                        entry,
                        "blocked",
                        reason=entry.blocked_reason
                        or "сумма заблокирована / ожидает подтверждения",
                    )
                )
                continue
            if entry.amount.currency.code != fee.currency_code:
                stmt.outcomes.append(
                    _outcome(
                        entry, "wrong_currency", reason="валюта не подходит"
                    )
                )
                continue
            guests_covered = fee.match_guests_covered(entry.amount.amount)
            if guests_covered is None:
                stmt.outcomes.append(
                    _outcome(
                        entry, "wrong_amount", reason="сумма не подходит"
                    )
                )
                continue
            amount_minor = fee.to_minor(entry.amount.amount)
            if amount_minor is None:
                stmt.outcomes.append(
                    _outcome(
                        entry, "wrong_amount", reason="сумма не подходит"
                    )
                )
                continue
            hint = entry.details_clean
            if not hint:
                stmt.outcomes.append(
                    _outcome(
                        entry, "name_not_found", reason="имя не найдено"
                    )
                )
                continue
            user = match_candidate(
                hint, users, admin_id=admin_id
            )
            if user is None:
                stmt.outcomes.append(
                    _outcome(
                        entry, "name_not_found", reason="имя не найдено"
                    )
                )
                continue
            candidate = Candidate.from_user(user)
            if self._payments.has_paid(candidate.user_id):
                stmt.outcomes.append(
                    _outcome(
                        entry,
                        "already_paid",
                        reason="уже оплатил",
                        candidate=candidate,
                        guests_covered=guests_covered,
                    )
                )
                continue
            stmt.rows.append(
                PendingRow(
                    row_index=entry.row_index,
                    entry=entry,
                    candidate=candidate,
                    guests_covered=guests_covered,
                    amount_minor=amount_minor,
                )
            )
        return stmt

    # ------------------------------------------------------------------
    # Report
    # ------------------------------------------------------------------
    @staticmethod
    def _outcome_lines(outcome: RowOutcome) -> list[str]:
        label = _STATUS_LABELS.get(outcome.status, outcome.status)
        amount_text = (
            ui.format_money(outcome.amount) if outcome.amount else "—"
        )
        line = f"• {label}"
        if outcome.candidate is not None:
            line += f": <b>{esc(ui.format_user_label(outcome.candidate))}</b>"
        line += f" — {esc(amount_text)}"
        if outcome.status == "confirmed":
            kind = "2×, за двоих" if outcome.guests_covered == 2 else "1×"
            line += f" ({kind})"
            if outcome.guests_covered == 2:
                if outcome.second_candidate is not None:
                    line += (
                        " · второй: <b>"
                        f"{esc(ui.format_user_label(outcome.second_candidate))}</b>"
                    )
                else:
                    line += (
                        " · за двоих, вторая половина анонимная "
                        "(без пользователя)"
                    )
        elif outcome.reason:
            line += f" ({esc(outcome.reason)})"
        if outcome.details:
            line += f" · Детали: {esc(outcome.details)}"
        return [line]

    async def _send_report(
        self,
        bot: Bot,
        admin_id: int,
        chat_id: int,
        outcomes: list[RowOutcome],
        errors: list[str],
        *,
        reason: str,
    ) -> None:
        title = (
            "📊 <b>Частичный отчёт</b>"
            if reason in {"timeout", "command"}
            else "📊 <b>Отчёт по оплатам</b>"
        )
        lines = [title]
        if reason == "timeout":
            lines.extend(
                [
                    "",
                    "<i>Сессия прервана по таймауту. "
                    "Подтверждённые оплаты сохранены.</i>",
                ]
            )
        elif reason == "command":
            lines.extend(
                [
                    "",
                    "<i>Сессия прервана командой. "
                    "Подтверждённые оплаты сохранены.</i>",
                ]
            )
        else:
            lines.extend(["", "<i>Обработка выписки завершена.</i>"])
        lines.append("")
        if errors:
            lines.append("<b>Ошибки разбора:</b>")
            for error in errors:
                lines.append(f"• ⚠️ Ошибка разбора: {esc(error)}")
            lines.append("")
        if not outcomes:
            lines.append("Входящих пополнений для обработки не найдено.")
        else:
            lines.append("<b>Результаты:</b>")
            ordered = sorted(outcomes, key=lambda o: o.row_index)
            for outcome in ordered:
                lines.extend(self._outcome_lines(outcome))
        chunks = ui.chunk_lines(lines)
        cards: list[Card] = []
        for index, chunk in enumerate(chunks):
            markup = (
                ui.report_keyboard() if index == len(chunks) - 1 else None
            )
            card = await self._send_tracked_card(
                bot,
                admin_id,
                chat_id,
                chunk,
                markup,
                kind="report",
                arm_ttl=True,
            )
            cards.append(card)
        session = self._ensure_session(admin_id, chat_id)
        session.token = self._new_token()
        session.card = cards[-1]
        session.input_step = None
        session.confirm = None
        session.statement = None

    # ------------------------------------------------------------------
    # Menu and lists
    # ------------------------------------------------------------------
    async def _build_menu(
        self, admin_id: int
    ) -> tuple[str, InlineKeyboardMarkup]:
        fee = self._fee
        assert fee is not None
        summary = await asyncio.to_thread(self._payments.summary)
        unpaid = await asyncio.to_thread(
            self._payments.count_unpaid_users, int(admin_id)
        )
        text = ui.menu_text(
            fee,
            unique_payers=summary.unique_payers,
            totals_minor=summary.totals_minor,
            anonymous_halves=summary.anonymous_halves,
            unpaid_count=unpaid,
        )
        keyboard = ui.menu_keyboard(
            can_back_admin=(int(admin_id) == self._admin_id)
        )
        return text, keyboard

    async def _render_menu(
        self,
        bot: Bot,
        admin_id: int,
        session: AdminSession,
        chat_id: int,
        *,
        card: Optional[Card],
        cleanup_other: bool = False,
    ) -> Card:
        text, keyboard = await self._build_menu(admin_id)
        rendered = await self._render_card(
            bot,
            admin_id,
            card,
            chat_id,
            text,
            keyboard,
            kind="menu",
            arm_ttl=True,
        )
        session.card = rendered
        if cleanup_other:
            await self._cleanup_tracked(
                bot,
                admin_id,
                keep=(rendered.chat_id, rendered.message_id),
            )
        return rendered

    async def _open_fresh_menu(
        self,
        bot: Bot,
        admin_id: int,
        chat_id: int,
        *,
        state: FSMContext,
        edit_card: Optional[Card] = None,
        input_message: Optional[Message] = None,
    ) -> None:
        tracked_keys: set[tuple[int, int]] = set()
        try:
            rows = await asyncio.to_thread(
                self._payments.list_ui_messages, int(admin_id)
            )
            tracked_keys = {
                (int(row.chat_id), int(row.message_id)) for row in rows
            }
        except Exception:
            self._log.exception("Failed to read tracked UI messages")
        edit_key = (
            (edit_card.chat_id, edit_card.message_id)
            if edit_card is not None
            else None
        )
        edit_was_tracked = edit_key in tracked_keys
        if edit_was_tracked:
            edit_card = None
        await self._abort_session(
            bot,
            admin_id,
            reason="reopen",
            state=state,
            send_partial=False,
            delete_cards=True,
            cleanup_tracked=True,
        )
        if input_message is not None:
            await track_and_delete_message(
                bot,
                self._payments,
                admin_id=admin_id,
                chat_id=int(input_message.chat.id),
                message_id=int(input_message.message_id),
                kind="input",
            )
        session = self._ensure_session(admin_id, chat_id)
        session.token = self._new_token()
        session.input_step = None
        session.confirm = None
        session.statement = None
        session.card = None
        await self._render_menu(
            bot,
            admin_id,
            session,
            chat_id,
            card=edit_card,
            cleanup_other=False,
        )

    async def _render_paid_list(
        self,
        bot: Bot,
        admin_id: int,
        session: AdminSession,
        page: int,
        *,
        card: Optional[Card],
        cleanup_other: bool = False,
    ) -> Card:
        total = await asyncio.to_thread(
            self._payments.count_active_payments
        )
        pages = ui.page_count(total)
        page = ui.clamp_page(page, total)
        payments = await asyncio.to_thread(
            self._payments.list_active_payments,
            limit=ui.PAGE_SIZE,
            offset=page * ui.PAGE_SIZE,
        )
        user_cache: dict[int, Any] = {}

        async def _label(uid: Optional[int]) -> str:
            if uid is None:
                return "—"
            value = int(uid)
            if value not in user_cache:
                user_cache[value] = await self._load_user(value)
            user = user_cache[value]
            if user is None:
                return f"id {value}"
            label = ui.format_user_label(user)
            if len(label) > 160:
                label = label[:159].rstrip() + "…"
            return label

        rows_lines: list[str] = []
        row_buttons: list[list[Any]] = []
        start = page * ui.PAGE_SIZE
        for offset, payment in enumerate(payments, start=1):
            number = start + offset
            first_label = await _label(
                payment.user_id
            )
            amount_text = format_minor_units(
                payment.amount_minor, payment.currency
            )
            kind = "2×" if int(payment.guests_covered) == 2 else "1×"
            source = "PDF" if payment.source == "pdf" else "вручную"
            created = ui.format_utc_time(payment.created_at)
            line = (
                f"{number}. <b>{esc(first_label)}</b> — "
                f"{esc(amount_text)} ({kind}, {source}, {created})"
            )
            if int(payment.guests_covered) == 2:
                if payment.second_user_id is not None:
                    second_label = await _label(payment.second_user_id)
                    line += f" · второй: <b>{esc(second_label)}</b>"
                else:
                    line += (
                        " · за двоих, вторая половина анонимная "
                        "(без пользователя)"
                    )
            rows_lines.append(line)
            short_label = first_label
            if len(short_label) > 28:
                short_label = short_label[:27].rstrip() + "…"
            row_buttons.append(
                [
                    btn(
                        f"❌ Отменить: {number}. {short_label}",
                        callback_data=(
                            f"{ui.CXL_PREFIX}{payment.id}:{page}"
                        ),
                        style="danger",
                    )
                ]
            )
        text = ui.list_page_text(
            title="💳 <b>Оплатившие</b>",
            intro_lines=[f"Всего записей: {total}"],
            rows=rows_lines,
            page=page,
            pages=pages,
            total=total,
            empty_text="Оплат пока нет.",
        )
        markup = ui.list_keyboard(
            prefix=ui.PAID_PREFIX,
            page=page,
            pages=pages,
            row_buttons=row_buttons,
        )
        rendered = await self._render_card(
            bot,
            admin_id,
            card,
            session.chat_id or admin_id,
            text,
            markup,
            kind="menu",
            arm_ttl=True,
        )
        session.card = rendered
        if cleanup_other:
            await self._cleanup_tracked(
                bot,
                admin_id,
                keep=(rendered.chat_id, rendered.message_id),
            )
        return rendered

    async def _render_unpaid_list(
        self,
        bot: Bot,
        admin_id: int,
        session: AdminSession,
        page: int,
        *,
        card: Optional[Card],
        cleanup_other: bool = False,
    ) -> Card:
        total = await asyncio.to_thread(
            self._payments.count_unpaid_users, int(admin_id)
        )
        pages = ui.page_count(total)
        page = ui.clamp_page(page, total)
        users = await asyncio.to_thread(
            self._payments.list_unpaid_users,
            int(admin_id),
            limit=ui.PAGE_SIZE,
            offset=page * ui.PAGE_SIZE,
        )
        rows_lines: list[str] = []
        start = page * ui.PAGE_SIZE
        for offset, user in enumerate(users, start=1):
            number = start + offset
            label = ui.format_user_label(user)
            if len(label) > 160:
                label = label[:159].rstrip() + "…"
            blacklisted = (
                " · ЧС" if getattr(user, "is_blacklisted", False) else ""
            )
            rows_lines.append(
                f"{number}. <b>{esc(label)}</b> (id {int(user.id)})"
                f"{blacklisted}"
            )
        text = ui.list_page_text(
            title="⏳ <b>Не оплатившие</b>",
            intro_lines=[f"Всего не оплативших: {total}"],
            rows=rows_lines,
            page=page,
            pages=pages,
            total=total,
            empty_text="Не оплативших нет.",
        )
        markup = ui.list_keyboard(
            prefix=ui.UNPAID_PREFIX,
            page=page,
            pages=pages,
        )
        rendered = await self._render_card(
            bot,
            admin_id,
            card,
            session.chat_id or admin_id,
            text,
            markup,
            kind="menu",
            arm_ttl=True,
        )
        session.card = rendered
        if cleanup_other:
            await self._cleanup_tracked(
                bot,
                admin_id,
                keep=(rendered.chat_id, rendered.message_id),
            )
        return rendered

    # ------------------------------------------------------------------
    # Guards
    # ------------------------------------------------------------------
    async def _guard_callback(
        self,
        cb: CallbackQuery,
        *,
        bot: Bot,
        delete_unavailable_card: bool = False,
    ) -> bool:
        msg = cb.message
        if (
            msg is None
            or getattr(msg.chat, "type", None) != ChatType.PRIVATE
        ):
            await safe_answer(cb, ui.PRIVATE_ONLY_TEXT, show_alert=True)
            return False
        if cb.from_user is None or not await self._is_admin(
            int(cb.from_user.id)
        ):
            await safe_answer(cb, ui.NOT_ADMIN_TEXT, show_alert=True)
            return False
        if self._fee is None:
            await safe_answer(cb, ui.UNAVAILABLE_TEXT, show_alert=True)
            if delete_unavailable_card:
                await delete_tracked_message(
                    bot,
                    self._payments,
                    msg.chat.id,
                    msg.message_id,
                )
            return False
        return True

    async def _guard_message_admin(self, message: Message) -> bool:
        if message.from_user is None:
            return False
        if getattr(message.chat, "type", None) != ChatType.PRIVATE:
            return False
        return await self._is_admin(int(message.from_user.id))

    async def _answer_stale_and_delete(
        self, cb: CallbackQuery, bot: Bot
    ) -> None:
        await safe_answer(cb, ui.STALE_TEXT, show_alert=True)
        msg = cb.message
        if msg is not None:
            await delete_tracked_message(
                bot,
                self._payments,
                msg.chat.id,
                msg.message_id,
                clear_markup=True,
            )

    # ------------------------------------------------------------------
    # Message handlers
    # ------------------------------------------------------------------
    async def _on_payments_command(
        self, message: Message, state: FSMContext, bot: Bot
    ) -> None:
        if not await self._guard_message_admin(message):
            return
        if message.from_user is None:
            return
        admin_id = int(message.from_user.id)
        chat_id = int(message.chat.id)
        if self._fee is None:
            await self._cleanup_tracked(bot, admin_id)
            await track_and_delete_message(
                bot,
                self._payments,
                admin_id=admin_id,
                chat_id=chat_id,
                message_id=int(message.message_id),
                kind="input",
            )
            await _safe_clear_state(state)
            await self._send_notice(
                bot, admin_id, chat_id, ui.UNAVAILABLE_TEXT
            )
            return
        await self._open_fresh_menu(
            bot,
            admin_id,
            chat_id,
            state=state,
            input_message=message,
        )

    async def _on_pdf_message(
        self, message: Message, state: FSMContext, bot: Bot
    ) -> None:
        if message.from_user is None or message.document is None:
            return
        admin_id = int(message.from_user.id)
        chat_id = int(message.chat.id)
        if not await self._is_admin(admin_id):
            return
        session = self._sessions.get(admin_id)
        input_step = session.input_step if session is not None else None
        if (
            session is None
            or input_step is None
            or input_step.kind != "pdf"
        ):
            await _safe_clear_state(state)
            return
        if self._fee is None:
            self._timers.cancel(input_step.timer_key)
            await track_and_delete_message(
                bot,
                self._payments,
                admin_id=admin_id,
                chat_id=chat_id,
                message_id=int(message.message_id),
                kind="input",
            )
            await self._reset_flow(bot, admin_id, session, state)
            await self._send_notice(
                bot, admin_id, chat_id, ui.UNAVAILABLE_TEXT
            )
            return
        self._timers.cancel(input_step.timer_key)
        document = message.document
        message_id = int(message.message_id)
        try:
            await asyncio.to_thread(
                self._payments.track_ui_message,
                admin_id=admin_id,
                chat_id=chat_id,
                message_id=message_id,
                kind="input",
            )
        except Exception:
            self._log.exception(
                "Failed to track PDF input message admin_id=%s", admin_id
            )

        async def _fail_document(text: str | None) -> None:
            await delete_tracked_message(
                bot, self._payments, chat_id, message_id
            )
            await self._reset_flow(bot, admin_id, session, state)
            if text:
                await self._send_notice(bot, admin_id, chat_id, text)

        meta_error = validate_pdf_metadata(
            document.file_name,
            document.mime_type,
            document.file_size,
        )
        if meta_error:
            await _fail_document(meta_error)
            return

        try:
            buffer = await bot.download(document)
            if inspect.isawaitable(buffer):
                buffer = await buffer
            if buffer is None:
                raise RuntimeError("empty download")
            if hasattr(buffer, "read"):
                data = buffer.read()
                if inspect.isawaitable(data):
                    data = await data
            else:
                data = buffer
            if isinstance(data, (bytearray, memoryview)):
                data = bytes(data)
            if not isinstance(data, bytes):
                raise TypeError("download returned non-bytes data")
        except Exception:
            self._log.exception(
                "Failed to download statement PDF admin_id=%s", admin_id
            )
            await _fail_document(
                "Не удалось скачать PDF. Попробуйте ещё раз."
            )
            return
        if not data:
            await _fail_document("Файл пустой.")
            return
        if len(data) > MAX_PDF_BYTES:
            await _fail_document("Файл слишком большой (максимум 20 МиБ).")
            return
        if not has_pdf_magic(data):
            await _fail_document("Файл не является PDF.")
            return

        await delete_tracked_message(
            bot, self._payments, chat_id, message_id
        )
        await self._delete_prompt_card(bot, session, input_step)
        await _safe_clear_state(state)
        session.input_step = None
        session.card = None

        try:
            parsed = await asyncio.to_thread(_parse_statement_pdf_bytes, data)
        except Exception:
            self._log.exception(
                "Failed to parse statement PDF admin_id=%s", admin_id
            )
            session.statement = None
            session.token = self._new_token()
            await self._send_notice(
                bot,
                admin_id,
                chat_id,
                "Не удалось прочитать PDF. Проверьте файл и попробуйте снова.",
            )
            return

        users = await self._load_all_users()
        statement = await asyncio.to_thread(
            self._classify_statement,
            parsed,
            self._fee,
            users,
            self._admin_id,
        )
        session.token = self._new_token()
        statement.token = session.token
        session.statement = statement
        session.input_step = None
        session.confirm = None
        session.card = None
        if statement.rows:
            await self._show_next_pdf_row(bot, admin_id, state)
        else:
            await self._finish_statement(bot, admin_id, state)

    async def _reset_flow(
        self,
        bot: Bot,
        admin_id: int,
        session: AdminSession,
        state: FSMContext,
    ) -> None:
        self._timers.cancel_admin(admin_id)
        await self._delete_cards(
            bot,
            session,
            include_card=True,
        )
        session.input_step = None
        session.confirm = None
        session.statement = None
        session.card = None
        session.token = self._new_token()
        await _safe_clear_state(state)

    async def _delete_prompt_card(
        self,
        bot: Bot,
        session: AdminSession,
        input_step: InputStep,
    ) -> None:
        cards: dict[tuple[int, int], Card] = {}
        if input_step.prompt_card is not None:
            cards[
                (
                    input_step.prompt_card.chat_id,
                    input_step.prompt_card.message_id,
                )
            ] = input_step.prompt_card
        if session.card is not None:
            cards[(session.card.chat_id, session.card.message_id)] = (
                session.card
            )
        for card in cards.values():
            await delete_tracked_message(
                bot,
                self._payments,
                card.chat_id,
                card.message_id,
                clear_markup=True,
            )
        session.card = None
        input_step.prompt_card = None

    def _ensure_manual_input_step(
        self, session: AdminSession
    ) -> Optional[InputStep]:
        step = session.input_step
        if step is None or step.kind != "manual":
            return None
        return step

    async def _edit_prompt(
        self,
        bot: Bot,
        admin_id: int,
        session: AdminSession,
        input_step: InputStep,
        text: str,
        reply_markup: Optional[InlineKeyboardMarkup] = None,
    ) -> Card:
        card = input_step.prompt_card or session.card
        if card is not None and await card.edit(
            text, reply_markup=reply_markup
        ):
            input_step.prompt_card = card
            session.card = card
            await self._track(admin_id, card, "prompt")
            return card
        if card is not None:
            await delete_tracked_message(
                bot, self._payments, card.chat_id, card.message_id
            )
        new_card = await self._send_tracked_card(
            bot,
            admin_id,
            session.chat_id or admin_id,
            text,
            reply_markup,
            kind="prompt",
        )
        input_step.prompt_card = new_card
        session.card = new_card
        return new_card

    def _rearm_input_timer(
        self,
        bot: Bot,
        admin_id: int,
        session: AdminSession,
        input_step: InputStep,
        state: FSMContext,
    ) -> None:
        self._timers.cancel(input_step.timer_key)
        token = input_step.token
        if input_step.kind == "second":
            row_index = input_step.row_index
            assert row_index is not None
            self._timers.arm(
                input_step.timer_key,
                ui.INPUT_TIMEOUT_S,
                lambda: self._on_second_input_timeout(
                    bot, admin_id, state, session.token, token, row_index
                ),
            )
        else:
            self._timers.arm(
                input_step.timer_key,
                ui.INPUT_TIMEOUT_S,
                lambda: self._on_input_timeout(
                    bot, admin_id, state, session.token, token
                ),
            )

    async def _on_manual_text(
        self, message: Message, state: FSMContext, bot: Bot
    ) -> None:
        if message.from_user is None:
            return
        admin_id = int(message.from_user.id)
        chat_id = int(message.chat.id)
        if not await self._is_admin(admin_id):
            return
        session = self._sessions.get(admin_id)
        input_step = (
            self._ensure_manual_input_step(session)
            if session is not None
            else None
        )
        if session is None or input_step is None:
            await _safe_clear_state(state)
            return
        await track_and_delete_message(
            bot,
            self._payments,
            admin_id=admin_id,
            chat_id=chat_id,
            message_id=int(message.message_id),
            kind="input",
        )
        self._timers.cancel(input_step.timer_key)
        if self._fee is None:
            await self._reset_flow(bot, admin_id, session, state)
            await self._send_notice(
                bot, admin_id, chat_id, ui.UNAVAILABLE_TEXT
            )
            return
        query_text = (message.text or "").strip()
        users = await self._load_all_users()
        user = await asyncio.to_thread(
            match_candidate,
            query_text,
            users,
            admin_id=self._admin_id,
        )
        if user is None:
            await self._edit_prompt(
                bot,
                admin_id,
                session,
                input_step,
                ui.manual_prompt_text(
                    self._fee,
                    notice="Совпадений нет. Можно повторить ввод.",
                ),
            )
            self._rearm_input_timer(
                bot, admin_id, session, input_step, state
            )
            return
        candidate = Candidate.from_user(user)
        if await asyncio.to_thread(
            self._payments.has_paid, candidate.user_id
        ):
            await self._edit_prompt(
                bot,
                admin_id,
                session,
                input_step,
                ui.manual_prompt_text(
                    self._fee,
                    notice=(
                        f"{ui.format_user_label(candidate)} уже оплатил. "
                        "Введите другое имя."
                    ),
                ),
            )
            self._rearm_input_timer(
                bot, admin_id, session, input_step, state
            )
            return
        await self._delete_prompt_card(bot, session, input_step)
        session.input_step = None
        row_key = "m"
        text = ui.manual_confirm_text(
            candidate_label=ui.format_user_label(candidate),
            query_text=query_text,
            fee=self._fee,
        )
        card = await self._send_tracked_card(
            bot,
            admin_id,
            chat_id,
            text,
            ui.confirm_keyboard(session.token, row_key),
            kind="confirm",
        )
        timer_key = (admin_id, "confirm", session.token, row_key)
        session.confirm = PendingConfirm(
            kind="manual",
            token=session.token,
            row_key=row_key,
            timer_key=timer_key,
            card=card,
            candidate=candidate,
            query_text=query_text,
        )
        await state.set_state(GuestPaymentsStates.waiting_confirm)
        await state.set_data(
            {"session_token": session.token, "confirm_token": row_key}
        )
        token = session.token
        self._timers.arm(
            timer_key,
            ui.CONFIRM_TIMEOUT_S,
            lambda: self._on_confirm_timeout(
                bot, admin_id, state, token, row_key
            ),
        )

    async def _on_second_text(
        self, message: Message, state: FSMContext, bot: Bot
    ) -> None:
        if message.from_user is None:
            return
        admin_id = int(message.from_user.id)
        chat_id = int(message.chat.id)
        if not await self._is_admin(admin_id):
            return
        session = self._sessions.get(admin_id)
        input_step = session.input_step if session is not None else None
        statement = session.statement if session is not None else None
        row = statement.current_row if statement is not None else None
        if (
            session is None
            or input_step is None
            or input_step.kind != "second"
            or statement is None
            or row is None
            or input_step.row_index != row.row_index
            or session.card is None
        ):
            await _safe_clear_state(state)
            return
        await track_and_delete_message(
            bot,
            self._payments,
            admin_id=admin_id,
            chat_id=chat_id,
            message_id=int(message.message_id),
            kind="input",
        )
        self._timers.cancel(input_step.timer_key)
        if self._fee is None:
            await self._reset_flow(bot, admin_id, session, state)
            await self._send_notice(
                bot, admin_id, chat_id, ui.UNAVAILABLE_TEXT
            )
            return
        query_text = (message.text or "").strip()
        users = await self._load_all_users()
        user = await asyncio.to_thread(
            match_candidate,
            query_text,
            users,
            admin_id=self._admin_id,
        )
        amount_text = ui.format_money(row.entry.amount)
        first_label = ui.format_user_label(row.candidate)
        if user is None:
            await self._edit_prompt(
                bot,
                admin_id,
                session,
                input_step,
                ui.second_prompt_text(
                    self._fee,
                    first_label=first_label,
                    amount_text=amount_text,
                    notice="Совпадений нет. Можно повторить ввод.",
                ),
                ui.second_prompt_keyboard(
                    session.token, row.row_index
                ),
            )
            self._rearm_input_timer(
                bot, admin_id, session, input_step, state
            )
            return
        candidate = Candidate.from_user(user)
        if candidate.user_id == row.candidate.user_id:
            await self._edit_prompt(
                bot,
                admin_id,
                session,
                input_step,
                ui.second_prompt_text(
                    self._fee,
                    first_label=first_label,
                    amount_text=amount_text,
                    notice=(
                        "Это первый плательщик. Укажите другого участника "
                        "или пропустите шаг."
                    ),
                ),
                ui.second_prompt_keyboard(
                    session.token, row.row_index
                ),
            )
            self._rearm_input_timer(
                bot, admin_id, session, input_step, state
            )
            return
        if await asyncio.to_thread(
            self._payments.has_paid, candidate.user_id
        ):
            await self._edit_prompt(
                bot,
                admin_id,
                session,
                input_step,
                ui.second_prompt_text(
                    self._fee,
                    first_label=first_label,
                    amount_text=amount_text,
                    notice=(
                        f"{ui.format_user_label(candidate)} уже оплатил. "
                        "Укажите другого участника или пропустите шаг."
                    ),
                ),
                ui.second_prompt_keyboard(
                    session.token, row.row_index
                ),
            )
            self._rearm_input_timer(
                bot, admin_id, session, input_step, state
            )
            return
        await self._delete_prompt_card(bot, session, input_step)
        session.input_step = None
        row_key = f"s{row.row_index}"
        text = ui.second_confirm_text(
            candidate_label=ui.format_user_label(candidate),
            fee=self._fee,
            amount_text=amount_text,
            first_label=first_label,
        )
        card = await self._send_tracked_card(
            bot,
            admin_id,
            chat_id,
            text,
            ui.confirm_keyboard(session.token, row_key),
            kind="confirm",
        )
        timer_key = (admin_id, "confirm", session.token, row_key)
        session.confirm = PendingConfirm(
            kind="second",
            token=session.token,
            row_key=row_key,
            timer_key=timer_key,
            card=card,
            row=row,
            candidate=candidate,
            payment_id=statement.current_payment_id,
        )
        await state.set_state(GuestPaymentsStates.waiting_confirm)
        await state.set_data(
            {"session_token": session.token, "confirm_token": row_key}
        )
        token = session.token
        self._timers.arm(
            timer_key,
            ui.CONFIRM_TIMEOUT_S,
            lambda: self._on_confirm_timeout(
                bot, admin_id, state, token, row_key
            ),
        )

    # ------------------------------------------------------------------
    # PDF confirmation flow
    # ------------------------------------------------------------------
    async def _show_next_pdf_row(
        self, bot: Bot, admin_id: int, state: FSMContext
    ) -> None:
        session = self._sessions.get(admin_id)
        if session is None or session.statement is None:
            return
        statement = session.statement
        assert self._fee is not None
        while statement.next_index < len(statement.rows):
            row = statement.rows[statement.next_index]
            if await asyncio.to_thread(
                self._payments.has_paid, row.candidate.user_id
            ):
                statement.outcomes.append(
                    RowOutcome(
                        row_index=row.row_index,
                        status="already_paid",
                        reason="уже оплатил",
                        candidate=row.candidate,
                        amount=row.entry.amount,
                        guests_covered=row.guests_covered,
                        details=row.entry.details_raw,
                    )
                )
                statement.next_index += 1
                continue
            statement.current_row = row
            statement.current_row_index = row.row_index
            token = session.token
            row_key = str(row.row_index)
            text = ui.pdf_confirm_text(
                candidate_label=ui.format_user_label(row.candidate),
                entry_amount_text=ui.format_money(row.entry.amount),
                fee=self._fee,
                guests_covered=row.guests_covered,
                details_raw=row.entry.details_raw,
                date_text=row.entry.date,
            )
            card = await self._send_tracked_card(
                bot,
                admin_id,
                session.chat_id or admin_id,
                text,
                ui.confirm_keyboard(token, row_key),
                kind="confirm",
            )
            timer_key = (admin_id, "confirm", token, row_key)
            session.confirm = PendingConfirm(
                kind="pdf_row",
                token=token,
                row_key=row_key,
                timer_key=timer_key,
                card=card,
                row=row,
            )
            await state.set_state(GuestPaymentsStates.waiting_confirm)
            await state.set_data(
                {
                    "session_token": token,
                    "confirm_token": row_key,
                }
            )
            self._timers.arm(
                timer_key,
                ui.CONFIRM_TIMEOUT_S,
                lambda token=token, row_key=row_key: (
                    self._on_confirm_timeout(
                        bot, admin_id, state, token, row_key
                    )
                ),
            )
            return
        await self._finish_statement(bot, admin_id, state)

    async def _finish_statement(
        self, bot: Bot, admin_id: int, state: FSMContext
    ) -> None:
        session = self._sessions.get(admin_id)
        statement = session.statement if session is not None else None
        if session is None or statement is None:
            return
        outcomes = sorted(statement.outcomes, key=lambda o: o.row_index)
        errors = list(statement.errors)
        self._timers.cancel_prefix(admin_id, "confirm")
        self._timers.cancel_prefix(admin_id, "input")
        session.statement = None
        session.input_step = None
        session.confirm = None
        session.card = None
        await _safe_clear_state(state)
        await self._send_report(
            bot,
            admin_id,
            session.chat_id or admin_id,
            outcomes,
            errors,
            reason="import",
        )

    def _mark_outcome_second(
        self,
        statement: Optional[StatementSession],
        payment_id: Optional[int],
        *,
        second: Optional[Candidate] = None,
        anonymous: bool = False,
    ) -> None:
        if statement is None:
            return
        for outcome in statement.outcomes:
            if (
                outcome.status == "confirmed"
                and outcome.payment_id == payment_id
                and outcome.guests_covered == 2
            ):
                if second is not None:
                    outcome.second_candidate = second
                    outcome.second_anonymous = False
                elif anonymous:
                    outcome.second_anonymous = True
                return

    async def _start_second_step(
        self,
        bot: Bot,
        admin_id: int,
        state: FSMContext,
        session: AdminSession,
        row: PendingRow,
    ) -> None:
        assert self._fee is not None
        step_token = self._new_token()
        text = ui.second_prompt_text(
            self._fee,
            first_label=ui.format_user_label(row.candidate),
            amount_text=ui.format_money(row.entry.amount),
        )
        card = await self._send_tracked_card(
            bot,
            admin_id,
            session.chat_id or admin_id,
            text,
            ui.second_prompt_keyboard(session.token, row.row_index),
            kind="prompt",
        )
        session.card = card
        timer_key = (admin_id, "input", step_token)
        session.input_step = InputStep(
            kind="second",
            token=step_token,
            timer_key=timer_key,
            row_index=row.row_index,
            prompt_card=card,
        )
        await state.set_state(GuestPaymentsStates.waiting_second_user)
        await state.set_data(
            {
                "session_token": session.token,
                "step_token": step_token,
            }
        )
        token = session.token
        self._timers.arm(
            timer_key,
            ui.INPUT_TIMEOUT_S,
            lambda: self._on_second_input_timeout(
                bot, admin_id, state, token, step_token, row.row_index
            ),
        )

    # ------------------------------------------------------------------
    # Timers
    # ------------------------------------------------------------------
    async def _on_input_timeout(
        self,
        bot: Bot,
        admin_id: int,
        state: FSMContext,
        token: str,
        step_token: str,
    ) -> None:
        session = self._sessions.get(admin_id)
        input_step = session.input_step if session is not None else None
        if (
            session is None
            or input_step is None
            or input_step.kind not in {"pdf", "manual"}
            or input_step.token != step_token
            or session.token != token
        ):
            return
        await self._abort_session(
            bot,
            admin_id,
            reason="timeout",
            state=state,
            send_partial=True,
            delete_cards=True,
        )

    async def _on_second_input_timeout(
        self,
        bot: Bot,
        admin_id: int,
        state: FSMContext,
        token: str,
        step_token: str,
        row_index: int,
    ) -> None:
        session = self._sessions.get(admin_id)
        input_step = session.input_step if session is not None else None
        statement = session.statement if session is not None else None
        if (
            session is None
            or input_step is None
            or input_step.kind != "second"
            or input_step.token != step_token
            or input_step.row_index != row_index
            or session.token != token
            or statement is None
        ):
            return
        self._timers.cancel_admin(admin_id)
        await self._delete_prompt_card(bot, session, input_step)
        session.input_step = None
        session.card = None
        session.confirm = None
        self._mark_outcome_second(
            statement,
            statement.current_payment_id,
            anonymous=True,
        )
        await _safe_clear_state(state)
        await self._show_next_pdf_row(bot, admin_id, state)

    async def _on_confirm_timeout(
        self,
        bot: Bot,
        admin_id: int,
        state: FSMContext,
        token: str,
        row_key: str,
    ) -> None:
        session = self._sessions.get(admin_id)
        pending = session.confirm if session is not None else None
        if (
            session is None
            or pending is None
            or pending.token != token
            or pending.row_key != row_key
        ):
            return
        if pending.kind == "second":
            statement = session.statement
            session.confirm = None
            self._timers.cancel_admin(admin_id)
            if pending.card is not None:
                await delete_tracked_message(
                    bot,
                    self._payments,
                    pending.card.chat_id,
                    pending.card.message_id,
                    clear_markup=True,
                )
            session.card = None
            self._mark_outcome_second(
                statement,
                statement.current_payment_id if statement else pending.payment_id,
                anonymous=True,
            )
            await _safe_clear_state(state)
            await self._show_next_pdf_row(bot, admin_id, state)
            return
        await self._abort_session(
            bot,
            admin_id,
            reason="timeout",
            state=state,
            send_partial=True,
            delete_cards=True,
        )

    # ------------------------------------------------------------------
    # Callback handlers
    # ------------------------------------------------------------------
    async def _on_menu_callback(
        self, cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await self._guard_callback(
            cb, bot=bot, delete_unavailable_card=True
        ):
            return
        if cb.message is None or cb.from_user is None:
            return
        admin_id = int(cb.from_user.id)
        chat_id = int(cb.message.chat.id)
        card = Card.from_message(bot, cb.message)
        session = self._sessions.get(admin_id)
        if (
            session is not None
            and session.card is not None
            and session.card.chat_id == card.chat_id
            and session.card.message_id == card.message_id
        ):
            await self._cancel_flow_keep_card(
                bot, admin_id, session, state
            )
            await self._render_menu(
                bot,
                admin_id,
                session,
                chat_id,
                card=card,
                cleanup_other=True,
            )
            await safe_answer(cb)
            return
        await self._open_fresh_menu(
            bot,
            admin_id,
            chat_id,
            state=state,
            edit_card=card,
        )
        await safe_answer(cb)

    async def _on_pdf_callback(
        self, cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        await self._start_prompt_callback(cb, state, bot, kind="pdf")

    async def _on_manual_callback(
        self, cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        await self._start_prompt_callback(cb, state, bot, kind="manual")

    async def _start_prompt_callback(
        self,
        cb: CallbackQuery,
        state: FSMContext,
        bot: Bot,
        *,
        kind: str,
    ) -> None:
        if not await self._guard_callback(
            cb, bot=bot, delete_unavailable_card=True
        ):
            return
        if cb.message is None or cb.from_user is None:
            return
        admin_id = int(cb.from_user.id)
        chat_id = int(cb.message.chat.id)
        session = self._sessions.get(admin_id)
        card = Card.from_message(bot, cb.message)
        if (
            session is None
            or session.card is None
            or session.card.chat_id != card.chat_id
            or session.card.message_id != card.message_id
            or session.confirm is not None
            or session.input_step is not None
            or session.statement is not None
        ):
            await self._answer_stale_and_delete(cb, bot)
            return
        assert self._fee is not None
        self._timers.cancel((admin_id, "ttl", card.message_id))
        session.token = self._new_token()
        text = (
            ui.pdf_prompt_text(self._fee)
            if kind == "pdf"
            else ui.manual_prompt_text(self._fee)
        )
        if await card.edit(text, reply_markup=None):
            session.card = card
            await self._track(admin_id, card, "prompt")
        else:
            await delete_tracked_message(
                bot, self._payments, card.chat_id, card.message_id
            )
            session.card = await self._send_tracked_card(
                bot, admin_id, chat_id, text, None, kind="prompt"
            )
        await self._cleanup_tracked(
            bot,
            admin_id,
            keep=(session.card.chat_id, session.card.message_id),
        )
        step_token = self._new_token()
        timer_key = (admin_id, "input", step_token)
        session.input_step = InputStep(
            kind=kind,
            token=step_token,
            timer_key=timer_key,
            prompt_card=session.card,
        )
        await state.set_state(
            GuestPaymentsStates.waiting_pdf
            if kind == "pdf"
            else GuestPaymentsStates.waiting_manual
        )
        await state.set_data(
            {
                "session_token": session.token,
                "step_token": step_token,
            }
        )
        token = session.token
        self._timers.arm(
            timer_key,
            ui.INPUT_TIMEOUT_S,
            lambda: self._on_input_timeout(
                bot, admin_id, state, token, step_token
            ),
        )
        await safe_answer(cb)

    async def _on_paid_list(
        self, cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        await self._on_list_callback(cb, state, bot, paid=True)

    async def _on_unpaid_list(
        self, cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        await self._on_list_callback(cb, state, bot, paid=False)

    async def _on_list_callback(
        self,
        cb: CallbackQuery,
        state: FSMContext,
        bot: Bot,
        *,
        paid: bool,
    ) -> None:
        if not await self._guard_callback(
            cb, bot=bot, delete_unavailable_card=True
        ):
            return
        if cb.message is None or cb.from_user is None:
            return
        admin_id = int(cb.from_user.id)
        chat_id = int(cb.message.chat.id)
        session = self._sessions.get(admin_id)
        card = Card.from_message(bot, cb.message)
        if (
            session is None
            or session.card is None
            or session.card.chat_id != card.chat_id
            or session.card.message_id != card.message_id
        ):
            await self._answer_stale_and_delete(cb, bot)
            return
        session.chat_id = chat_id
        if session.confirm is not None:
            self._timers.cancel(session.confirm.timer_key)
            if session.confirm.card is not None:
                await delete_tracked_message(
                    bot,
                    self._payments,
                    session.confirm.card.chat_id,
                    session.confirm.card.message_id,
                    clear_markup=True,
                )
            session.confirm = None
        if session.input_step is not None or session.statement is not None:
            await self._cancel_flow_keep_card(
                bot, admin_id, session, state
            )
        await _safe_clear_state(state)
        page = self._parse_page(cb.data or "", ui.PAID_PREFIX if paid else ui.UNPAID_PREFIX)
        if paid:
            await self._render_paid_list(
                bot, admin_id, session, page, card=card
            )
        else:
            await self._render_unpaid_list(
                bot, admin_id, session, page, card=card
            )
        await safe_answer(cb)

    @staticmethod
    def _parse_page(data: str, prefix: str) -> int:
        raw = (data or "")[len(prefix) :]
        try:
            return max(0, int(raw))
        except ValueError:
            return 0

    async def _on_cancel_request(
        self, cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await self._guard_callback(
            cb, bot=bot, delete_unavailable_card=True
        ):
            return
        if cb.message is None or cb.from_user is None:
            return
        admin_id = int(cb.from_user.id)
        session = self._sessions.get(admin_id)
        card = Card.from_message(bot, cb.message)
        if (
            session is None
            or session.card is None
            or session.card.chat_id != card.chat_id
            or session.card.message_id != card.message_id
        ):
            await self._answer_stale_and_delete(cb, bot)
            return
        raw = (cb.data or "")[len(ui.CXL_PREFIX) :]
        parts = raw.split(":")
        if len(parts) != 2:
            await self._answer_stale_and_delete(cb, bot)
            return
        try:
            payment_id = int(parts[0])
            page = max(0, int(parts[1]))
        except ValueError:
            await self._answer_stale_and_delete(cb, bot)
            return
        if session.confirm is not None:
            self._timers.cancel(session.confirm.timer_key)
            if session.confirm.card is not None:
                await delete_tracked_message(
                    bot,
                    self._payments,
                    session.confirm.card.chat_id,
                    session.confirm.card.message_id,
                    clear_markup=True,
                )
            session.confirm = None
        if session.input_step is not None or session.statement is not None:
            await self._cancel_flow_keep_card(
                bot, admin_id, session, state
            )
        payment = await asyncio.to_thread(
            self._payments.get_payment, payment_id
        )
        if payment is None or payment.cancelled_at is not None:
            await self._render_paid_list(
                bot, admin_id, session, page, card=card
            )
            await safe_answer(cb, "Оплата не найдена или уже отменена")
            return
        first_user = await self._load_user(payment.user_id)
        first_label = (
            ui.format_user_label(first_user)
            if first_user is not None
            else f"id {int(payment.user_id)}"
        )
        payment_line = f"Плательщик: <b>{esc(first_label)}</b>"
        if int(payment.guests_covered) == 2:
            if payment.second_user_id is not None:
                second_user = await self._load_user(payment.second_user_id)
                second_label = (
                    ui.format_user_label(second_user)
                    if second_user is not None
                    else f"id {int(payment.second_user_id)}"
                )
                payment_line += f" · второй: <b>{esc(second_label)}</b>"
            else:
                payment_line += " · вторая половина анонимная"
        text = ui.cancel_confirm_text(
            payment_line=payment_line,
            amount_text=format_minor_units(
                payment.amount_minor, payment.currency
            ),
            created_text=ui.format_utc_time(payment.created_at),
        )
        confirm_card = await self._send_tracked_card(
            bot,
            admin_id,
            int(cb.message.chat.id),
            text,
            ui.cancel_confirm_keyboard(payment_id, page),
            kind="confirm",
        )
        token = session.token
        timer_key = (admin_id, "confirm", token, f"cxl:{payment_id}")
        session.confirm = PendingConfirm(
            kind="cancel",
            token=token,
            row_key=f"cxl:{payment_id}",
            timer_key=timer_key,
            card=confirm_card,
            payment_id=payment_id,
            page=page,
        )
        await state.set_state(GuestPaymentsStates.waiting_confirm)
        await state.set_data(
            {
                "session_token": token,
                "confirm_token": f"cxl:{payment_id}",
            }
        )
        self._timers.arm(
            timer_key,
            ui.CONFIRM_TIMEOUT_S,
            lambda: self._on_confirm_timeout(
                bot, admin_id, state, token, f"cxl:{payment_id}"
            ),
        )
        await safe_answer(cb)

    async def _on_cxl_ok(
        self, cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        await self._handle_cancel_decision(cb, state, bot, cancel=True)

    async def _on_cxl_no(
        self, cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        await self._handle_cancel_decision(cb, state, bot, cancel=False)

    async def _handle_cancel_decision(
        self,
        cb: CallbackQuery,
        state: FSMContext,
        bot: Bot,
        *,
        cancel: bool,
    ) -> None:
        if not await self._guard_callback(
            cb, bot=bot, delete_unavailable_card=True
        ):
            return
        if cb.message is None or cb.from_user is None:
            return
        admin_id = int(cb.from_user.id)
        card = Card.from_message(bot, cb.message)
        prefix = ui.CXL_OK_PREFIX if cancel else ui.CXL_NO_PREFIX
        raw = (cb.data or "")[len(prefix) :]
        parts = raw.split(":")
        payment_id: Optional[int] = int(parts[0]) if cancel and parts else None
        try:
            page = int(parts[-1]) if parts else 0
        except ValueError:
            page = 0
        if cancel and payment_id is None:
            await self._answer_stale_and_delete(cb, bot)
            return
        session = self._sessions.get(admin_id)
        pending = session.confirm if session is not None else None
        valid = bool(
            session is not None
            and pending is not None
            and pending.kind == "cancel"
            and pending.card is not None
            and pending.card.chat_id == card.chat_id
            and pending.card.message_id == card.message_id
            and pending.page == page
            and (not cancel or pending.payment_id == payment_id)
        )
        if not valid:
            await self._answer_stale_and_delete(cb, bot)
            return
        assert session is not None and pending is not None
        self._timers.cancel(pending.timer_key)
        confirm_card = pending.card or card
        session.confirm = None
        target_page = pending.page if not cancel else page
        try:
            if cancel:
                cancelled = await asyncio.to_thread(
                    self._payments.cancel_payment,
                    int(payment_id or 0),
                    admin_id,
                )
                result_text = (
                    "Оплата отменена"
                    if cancelled is not None
                    else "Оплата уже отменена"
                )
            else:
                result_text = "Оставлено"
            if session.card is None:
                session.card = Card(
                    bot,
                    int(cb.message.chat.id),
                    int(cb.message.message_id),
                )
            await _safe_clear_state(state)
            await self._render_paid_list(
                bot,
                admin_id,
                session,
                target_page,
                card=session.card,
            )
        finally:
            await delete_tracked_message(
                bot,
                self._payments,
                confirm_card.chat_id,
                confirm_card.message_id,
                clear_markup=True,
            )
        await safe_answer(cb, result_text)

    async def _on_confirm(
        self, cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await self._guard_callback(
            cb, bot=bot, delete_unavailable_card=True
        ):
            return
        if cb.message is None or cb.from_user is None:
            return
        admin_id = int(cb.from_user.id)
        card = Card.from_message(bot, cb.message)
        parts = (cb.data or "").split(":")
        if len(parts) != 5 or parts[4] not in {"y", "n"}:
            await self._answer_stale_and_delete(cb, bot)
            return
        token = parts[2]
        row_key = parts[3]
        choice = parts[4]
        session = self._sessions.get(admin_id)
        pending = session.confirm if session is not None else None
        valid = bool(
            session is not None
            and pending is not None
            and pending.token == token
            and pending.row_key == row_key
            and token == session.token
            and (
                pending.card is None
                or (
                    pending.card.chat_id == card.chat_id
                    and pending.card.message_id == card.message_id
                )
            )
        )
        if not valid:
            await self._answer_stale_and_delete(cb, bot)
            return
        assert session is not None and pending is not None
        self._timers.cancel(pending.timer_key)
        confirm_card = pending.card or card
        session.confirm = None
        answer_text: Optional[str] = None
        try:
            if pending.kind == "pdf_row":
                answer_text = await self._process_pdf_confirm(
                    bot, admin_id, state, session, pending, choice
                )
            elif pending.kind == "manual":
                answer_text = await self._process_manual_confirm(
                    bot, admin_id, state, session, pending, choice
                )
            elif pending.kind == "second":
                answer_text = await self._process_second_confirm(
                    bot, admin_id, state, session, pending, choice
                )
            else:
                await self._answer_stale_and_delete(cb, bot)
                return
        finally:
            await delete_tracked_message(
                bot,
                self._payments,
                confirm_card.chat_id,
                confirm_card.message_id,
                clear_markup=True,
            )
        await safe_answer(cb, answer_text or "Готово")

    async def _process_pdf_confirm(
        self,
        bot: Bot,
        admin_id: int,
        state: FSMContext,
        session: AdminSession,
        pending: PendingConfirm,
        choice: str,
    ) -> Optional[str]:
        row = pending.row
        statement = session.statement
        if (
            row is None
            or statement is None
            or (self._fee is None)
        ):
            await _safe_clear_state(state)
            return None
        assert self._fee is not None
        statement.current_row = row
        statement.current_row_index = row.row_index
        statement.next_index += 1
        await _safe_clear_state(state)
        if choice == "y":
            try:
                result = await asyncio.to_thread(
                    self._payments.record_payment,
                    user_id=row.candidate.user_id,
                    amount_minor=row.amount_minor,
                    currency=self._fee.currency_code,
                    guests_covered=row.guests_covered,
                    source="pdf",
                    payer_details=row.entry.details_raw,
                    created_by=admin_id,
                )
            except Exception:
                self._log.exception(
                    "Failed to record guest payment admin_id=%s", admin_id
                )
                statement.outcomes.append(
                    RowOutcome(
                        row_index=row.row_index,
                        status="error",
                        reason="ошибка сохранения",
                        candidate=row.candidate,
                        amount=row.entry.amount,
                        guests_covered=row.guests_covered,
                        details=row.entry.details_raw,
                    )
                )
                await self._show_next_pdf_row(bot, admin_id, state)
                return "Ошибка сохранения"
            answer_text = "Сохранено"
            if result.status == "created" and result.payment is not None:
                payment_id = int(result.payment.id)
                statement.current_payment_id = payment_id
                statement.outcomes.append(
                    RowOutcome(
                        row_index=row.row_index,
                        status="confirmed",
                        candidate=row.candidate,
                        amount=row.entry.amount,
                        guests_covered=row.guests_covered,
                        payment_id=payment_id,
                        details=row.entry.details_raw,
                    )
                )
                if row.guests_covered == 2:
                    await self._start_second_step(
                        bot, admin_id, state, session, row
                    )
                    return "Сохранено"
            else:
                answer_text = "Уже оплатил"
                statement.outcomes.append(
                    RowOutcome(
                        row_index=row.row_index,
                        status="already_paid",
                        reason="уже оплатил",
                        candidate=row.candidate,
                        amount=row.entry.amount,
                        guests_covered=row.guests_covered,
                        details=row.entry.details_raw,
                    )
                )
        else:
            answer_text = "Пропущено"
            statement.outcomes.append(
                RowOutcome(
                    row_index=row.row_index,
                    status="declined",
                    reason="отклонено админом",
                    candidate=row.candidate,
                    amount=row.entry.amount,
                    guests_covered=row.guests_covered,
                    details=row.entry.details_raw,
                )
            )
        await self._show_next_pdf_row(bot, admin_id, state)
        return answer_text

    async def _process_manual_confirm(
        self,
        bot: Bot,
        admin_id: int,
        state: FSMContext,
        session: AdminSession,
        pending: PendingConfirm,
        choice: str,
    ) -> str:
        assert self._fee is not None
        candidate = pending.candidate
        chat_id = session.chat_id or admin_id
        result_text = "Пропущено"
        if choice == "y" and candidate is not None:
            try:
                result = await asyncio.to_thread(
                    self._payments.record_payment,
                    user_id=candidate.user_id,
                    amount_minor=self._fee.amount_minor,
                    currency=self._fee.currency_code,
                    guests_covered=1,
                    source="manual",
                    payer_details=pending.query_text,
                    created_by=admin_id,
                )
                result_text = (
                    "Сохранено"
                    if result.status == "created"
                    else "Уже оплатил"
                )
            except Exception:
                self._log.exception(
                    "Failed to record manual payment admin_id=%s", admin_id
                )
                result_text = "Ошибка сохранения"
        session.confirm = None
        session.input_step = None
        session.statement = None
        session.card = None
        await _safe_clear_state(state)
        session.token = self._new_token()
        await self._render_menu(
            bot,
            admin_id,
            session,
            chat_id,
            card=None,
            cleanup_other=False,
        )
        return result_text

    async def _process_second_confirm(
        self,
        bot: Bot,
        admin_id: int,
        state: FSMContext,
        session: AdminSession,
        pending: PendingConfirm,
        choice: str,
    ) -> str:
        statement = session.statement
        payment_id = pending.payment_id
        candidate = pending.candidate
        if choice == "y" and candidate is not None and payment_id is not None:
            try:
                result = await asyncio.to_thread(
                    self._payments.attach_second_user,
                    int(payment_id),
                    candidate.user_id,
                )
                status = result.status
            except Exception:
                self._log.exception(
                    "Failed to attach second user payment_id=%s",
                    payment_id,
                )
                status = "error"
            if status in {"attached", "already_attached"}:
                self._mark_outcome_second(
                    statement, payment_id, second=candidate
                )
            else:
                self._mark_outcome_second(
                    statement, payment_id, anonymous=True
                )
        else:
            self._mark_outcome_second(
                statement, payment_id, anonymous=True
            )
        session.confirm = None
        session.card = None
        await _safe_clear_state(state)
        await self._show_next_pdf_row(bot, admin_id, state)
        return "Пропущено" if choice != "y" else "Готово"

    async def _on_second_skip(
        self, cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await self._guard_callback(
            cb, bot=bot, delete_unavailable_card=True
        ):
            return
        if cb.message is None or cb.from_user is None:
            return
        admin_id = int(cb.from_user.id)
        card = Card.from_message(bot, cb.message)
        parts = (cb.data or "").split(":")
        if len(parts) != 4:
            await self._answer_stale_and_delete(cb, bot)
            return
        token = parts[2]
        try:
            row_index = int(parts[3])
        except ValueError:
            await self._answer_stale_and_delete(cb, bot)
            return
        session = self._sessions.get(admin_id)
        input_step = session.input_step if session is not None else None
        statement = session.statement if session is not None else None
        valid = bool(
            session is not None
            and input_step is not None
            and input_step.kind == "second"
            and input_step.row_index == row_index
            and session.token == token
            and statement is not None
            and statement.current_row is not None
            and statement.current_row.row_index == row_index
            and (
                input_step.prompt_card is None
                or (
                    input_step.prompt_card.chat_id == card.chat_id
                    and input_step.prompt_card.message_id == card.message_id
                )
            )
        )
        if not valid:
            await self._answer_stale_and_delete(cb, bot)
            return
        assert session is not None and input_step is not None
        self._timers.cancel(input_step.timer_key)
        self._timers.cancel_admin(admin_id)
        prompt_card = input_step.prompt_card or card
        self._mark_outcome_second(
            statement,
            statement.current_payment_id if statement else None,
            anonymous=True,
        )
        session.input_step = None
        session.card = None
        await _safe_clear_state(state)
        try:
            await self._show_next_pdf_row(bot, admin_id, state)
        finally:
            await delete_tracked_message(
                bot,
                self._payments,
                prompt_card.chat_id,
                prompt_card.message_id,
                clear_markup=True,
            )
        await safe_answer(cb, "Пропущено")

    async def _on_back_admin(
        self, cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await self._guard_callback(
            cb, bot=bot, delete_unavailable_card=True
        ):
            return
        if cb.message is None or cb.from_user is None:
            return
        admin_id = int(cb.from_user.id)
        if admin_id != self._admin_id:
            await safe_answer(cb, ui.NOT_ADMIN_TEXT, show_alert=True)
            return
        card = Card.from_message(bot, cb.message)
        session = self._sessions.get(admin_id)
        if session is not None:
            keep = (card.chat_id, card.message_id)
            await self._cancel_flow_keep_card(
                bot, admin_id, session, state
            )
            await self._cleanup_tracked(bot, admin_id, keep=keep)
        else:
            self._timers.cancel_admin(admin_id)
            await self._cleanup_tracked(
                bot, admin_id, keep=(card.chat_id, card.message_id)
            )
            await _safe_clear_state(state)
        config = self._ctx.config
        tz_name = (
            (config.event_timezone or "UTC").strip()
            if config is not None
            else "UTC"
        )
        deps = AdminDeps(
            users=self._users,
            chats=self._services.chats,
            settings=self._services.settings,
            blacklist=self._services.blacklist,
            admin_id=self._admin_id,
            timezone_name=tz_name or "UTC",
            fallback_max_tracks=0,
        )
        try:
            dash_state = await load_dashboard_state(deps)
            text = dashboard_text(dash_state)
            markup = dashboard_keyboard()
        except Exception:
            self._log.exception("Failed to load admin dashboard state")
            await safe_answer(
                cb, "Не удалось открыть админ-панель", show_alert=True
            )
            return
        self._timers.cancel((admin_id, "ttl", card.message_id))
        if not await card.edit(text, reply_markup=markup):
            await delete_tracked_message(
                bot, self._payments, card.chat_id, card.message_id
            )
            await send_card(
                bot, int(cb.message.chat.id), text, reply_markup=markup
            )
        await self._forget(card.chat_id, card.message_id)
        self._sessions.pop(admin_id, None)
        await safe_answer(cb)

    async def _on_close(
        self, cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await self._guard_callback(
            cb, bot=bot, delete_unavailable_card=True
        ):
            return
        if cb.message is None or cb.from_user is None:
            return
        admin_id = int(cb.from_user.id)
        msg = cb.message
        await self._abort_session(
            bot,
            admin_id,
            reason="close",
            state=state,
            send_partial=False,
            delete_cards=True,
            cleanup_tracked=True,
        )
        await delete_tracked_message(
            bot, self._payments, msg.chat.id, msg.message_id
        )
        self._sessions.pop(admin_id, None)
        await safe_answer(cb, "Закрыто")

    async def _on_unknown_callback(
        self, cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await self._guard_callback(
            cb, bot=bot, delete_unavailable_card=True
        ):
            return
        await self._answer_stale_and_delete(cb, bot)
