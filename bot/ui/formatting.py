from __future__ import annotations

from datetime import UTC, datetime
from html import escape
from typing import Optional

from aiogram.types import (
    CopyTextButton,
    DisabledButton,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    WebAppInfo,
)

DISABLED_PREVIEW = LinkPreviewOptions(is_disabled=True)


def esc(value: object) -> str:
    return escape(str(value if value is not None else ""), quote=False)


def esc_attr(value: object) -> str:
    return escape(str(value if value is not None else ""), quote=True)


def local_time_html(ts: int, *, fmt: str = "wdt") -> str:
    """Render a localized date/time using the Bot API date_time entity.

    The fallback text is shown by clients that cannot localize the entity.
    """
    unix = int(ts)
    fallback = datetime.fromtimestamp(unix, tz=UTC).strftime(
        "%d.%m.%Y %H:%M UTC"
    )
    safe_fmt = escape(str(fmt or "wdt"), quote=True)
    return (
        f'<tg-time unix="{unix}" format="{safe_fmt}">'
        f"{escape(fallback, quote=False)}</tg-time>"
    )


def btn(
    text: str,
    *,
    callback_data: Optional[str] = None,
    url: Optional[str] = None,
    web_app: Optional[str] = None,
    style: Optional[str] = None,
    disabled: bool = False,
    copy_text: Optional[str] = None,
) -> InlineKeyboardButton:
    kwargs: dict = {"text": text}
    if callback_data is not None:
        kwargs["callback_data"] = callback_data
    if url is not None:
        kwargs["url"] = url
    if web_app is not None:
        kwargs["web_app"] = WebAppInfo(url=web_app)
    if style is not None:
        kwargs["style"] = style
    if disabled:
        kwargs["disabled"] = DisabledButton()
    if copy_text is not None:
        kwargs["copy_text"] = CopyTextButton(text=str(copy_text))
    return InlineKeyboardButton(**kwargs)


def kb(*rows: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[row for row in rows if row])
