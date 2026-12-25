from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from io import BytesIO
from typing import Optional

from moneyed import Currency, Money
from pypdf import PdfReader

from bot.plugins.system.guest_payments.fee import (
    FeeConfigError,
    resolve_currency,
)

MAX_PDF_BYTES = 20 * 1024 * 1024

_CURRENCY_SYMBOLS = {
    "₸": "KZT",
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",
    "₽": "RUB",
}

_BLOCKED_MARKERS = (
    "заблокирован",
    "ожидает подтверждения",
    "банк ожидает",
    "blocked",
    "pending confirmation",
)

_SERVICE_WORDS = {
    "ppwallet",
    "kaspi",
    "gold",
    "wallet",
    "card",
    "visa",
    "mastercard",
    "maestro",
    "pay",
    "payment",
    "transfer",
    "deposit",
    "p2p",
    "оплата",
    "оплаты",
    "перевод",
    "перевода",
    "пополнение",
    "пополнения",
    "зачисление",
    "зачисления",
    "платеж",
    "платёж",
    "платежа",
    "карта",
    "карты",
    "счет",
    "счёта",
    "счёт",
    "отправитель",
    "плательщик",
    "получатель",
    "детали",
    "details",
    "от",
    "из",
    "с",
    "со",
    "на",
    "в",
    "во",
    "за",
    "для",
    "по",
    "и",
}

_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_MASK_RE = re.compile(r"\*{2,}\d*|\d*\*{2,}\*?")
_PHONE_RE = re.compile(r"\+?\d[\d\s().-]{5,}\d")
_WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)

_ROW_START_RE = re.compile(r"^\s*(\d{2}\.\d{2}\.\d{2,4})\s+(.*)$")
_SIGN_RE = re.compile(r"^\s*([+-])\s*(.*)$")
_AMOUNT_RE = re.compile(
    r"^\s*(?P<number>\d[\d\s\u00a0\u202f]*(?:[.,]\d+)?)\s*"
    r"(?P<currency>₸|\$|€|£|¥|₽|[A-Za-z]{3})(?P<after>.*)$"
)


@dataclass
class StatementEntry:
    row_index: int
    date: str
    amount: Money
    operation: str
    details_raw: str
    details_clean: str
    blocked: bool = False
    blocked_reason: Optional[str] = None

    @property
    def currency(self) -> str:
        return self.amount.currency.code

    @property
    def details(self) -> str:
        return self.details_raw

    @property
    def name_hint(self) -> str:
        return self.details_clean


@dataclass
class ParsedStatement:
    rows: list[StatementEntry] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def transactions(self) -> list[StatementEntry]:
        return self.rows


@dataclass
class _RawRow:
    date: str
    sign: str
    amount: Money
    operation: str
    details: str
    notes: list[str] = field(default_factory=list)


def _is_blocked_text(text: str) -> bool:
    lowered = (text or "").casefold()
    return any(marker in lowered for marker in _BLOCKED_MARKERS)


def _looks_like_note(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if re.match(r"^[-–—](?!\s*\d)", stripped):
        return True
    return _is_blocked_text(stripped)


def clean_details(details: str) -> str:
    text = (details or "").strip()
    if not text:
        return ""
    text = _URL_RE.sub(" ", text)
    text = _MASK_RE.sub(" ", text)
    text = _PHONE_RE.sub(" ", text)
    tokens: list[str] = []
    for match in _WORD_RE.finditer(text):
        token = match.group(0)
        plain = unicodedata.normalize("NFKC", token).casefold()
        plain = plain.replace("ё", "е")
        if not plain or plain in _SERVICE_WORDS:
            continue
        tokens.append(token)
    return " ".join(tokens)


def _parse_decimal_number(raw: str) -> Decimal:
    text = "".join(ch for ch in raw if not ch.isspace())
    if not text:
        raise ValueError("empty amount")
    if "," in text and "." in text:
        text = text.replace(".", "")
        text = text.replace(",", ".")
    else:
        text = text.replace(",", ".")
    if text.count(".") > 1:
        raise ValueError(f"invalid amount: {raw!r}")
    value = Decimal(text)
    if not value.is_finite():
        raise ValueError(f"invalid amount: {raw!r}")
    return value


def _parse_currency_token(token: str) -> Currency:
    raw = (token or "").strip()
    code = _CURRENCY_SYMBOLS.get(raw, raw.upper())
    try:
        return resolve_currency(code)
    except FeeConfigError as exc:
        raise ValueError(str(exc)) from exc


def _parse_row_line(line: str) -> Optional[_RawRow]:
    start = _ROW_START_RE.match(line)
    if start is None:
        return None
    date = start.group(1)
    rest = start.group(2)
    sign_match = _SIGN_RE.match(rest)
    if sign_match is None:
        raise ValueError("missing sign")
    sign = sign_match.group(1)
    rest2 = sign_match.group(2)
    amount_match = _AMOUNT_RE.match(rest2)
    if amount_match is None:
        raise ValueError("missing amount/currency")
    number = _parse_decimal_number(amount_match.group("number"))
    currency = _parse_currency_token(amount_match.group("currency"))
    after = amount_match.group("after").strip()
    if not after:
        raise ValueError("missing operation")
    parts = re.split(r"\s{2,}", after, maxsplit=1)
    if len(parts) == 2:
        operation = parts[0].strip()
        details = parts[1].strip()
    else:
        pieces = after.split(None, 1)
        operation = pieces[0].strip()
        details = pieces[1].strip() if len(pieces) > 1 else ""
    if not operation:
        raise ValueError("missing operation")
    signed = number if sign == "+" else -number
    return _RawRow(
        date=date,
        sign=sign,
        amount=Money(signed, currency),
        operation=operation,
        details=details,
    )


def _normalize_operation(operation: str) -> str:
    return (operation or "").strip().casefold().replace("ё", "е")


def parse_statement_text(text: str) -> ParsedStatement:
    raw_rows: list[_RawRow] = []
    errors: list[str] = []
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        try:
            row = _parse_row_line(line)
        except (ValueError, InvalidOperation) as exc:
            if re.match(r"^\s*\d{2}\.\d{2}\.\d{2,4}\b", line):
                snippet = line.strip()[:160]
                errors.append(f"Не удалось разобрать строку: {snippet} ({exc})")
            continue
        if row is not None:
            raw_rows.append(row)
            continue
        if raw_rows and _looks_like_note(line):
            raw_rows[-1].notes.append(line.strip())

    result = ParsedStatement(errors=errors)
    for row in raw_rows:
        incoming = (
            row.sign == "+"
            and _normalize_operation(row.operation) == "пополнение"
            and row.amount.amount > 0
        )
        if not incoming:
            continue
        notes_text = " ".join([row.details, *row.notes])
        blocked = _is_blocked_text(notes_text)
        result.rows.append(
            StatementEntry(
                row_index=len(result.rows),
                date=row.date,
                amount=row.amount,
                operation=row.operation,
                details_raw=row.details,
                details_clean=clean_details(row.details),
                blocked=blocked,
                blocked_reason=(
                    "сумма заблокирована / ожидает подтверждения"
                    if blocked
                    else None
                ),
            )
        )
    return result


def extract_pdf_text(data: bytes) -> str:
    reader = PdfReader(BytesIO(data))
    pages: list[str] = []
    for page in reader.pages:
        try:
            text = page.extract_text(extraction_mode="layout") or ""
        except TypeError:
            text = page.extract_text() or ""
        pages.append(text)
    return "\n".join(pages)


def parse_statement_pdf(data: bytes) -> ParsedStatement:
    return parse_statement_text(extract_pdf_text(data))


def validate_pdf_metadata(
    filename: Optional[str],
    mime_type: Optional[str],
    file_size: Optional[int],
) -> Optional[str]:
    name = (filename or "").strip().lower()
    if not name.endswith(".pdf"):
        return "Файл должен быть PDF."
    if mime_type and mime_type.strip().lower() != "application/pdf":
        return "Недопустимый тип файла (ожидается application/pdf)."
    if file_size is not None and int(file_size) > MAX_PDF_BYTES:
        return "Файл слишком большой (максимум 20 МиБ)."
    if file_size is not None and int(file_size) <= 0:
        return "Файл пустой."
    return None


def has_pdf_magic(data: bytes) -> bool:
    return bool(data) and data[:5] == b"%PDF-"


parse_statement = parse_statement_text
parse_kaspi_statement = parse_statement_pdf
