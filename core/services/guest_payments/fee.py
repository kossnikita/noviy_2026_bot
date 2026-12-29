from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Optional

from moneyed import Currency, CurrencyDoesNotExist, Money, get_currency

_CURRENCY_SYMBOLS = {
    "KZT": "₸",
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "JPY": "¥",
    "RUB": "₽",
}


class FeeConfigError(ValueError):
    pass


def currency_exponent(currency: Currency) -> int:
    sub = int(getattr(currency, "sub_unit", 1) or 1)
    if sub <= 1:
        return 0
    exponent = 0
    while sub > 1 and sub % 10 == 0:
        sub //= 10
        exponent += 1
    if sub != 1:
        raise FeeConfigError("Unsupported currency sub_unit")
    return exponent


def resolve_currency(raw: str) -> Currency:
    code = (raw or "").strip().upper()
    if len(code) != 3 or not code.isalpha():
        raise FeeConfigError("GUEST_FEE_CURRENCY must be a 3-letter code")
    try:
        currency = get_currency(code=code)
    except CurrencyDoesNotExist as exc:
        raise FeeConfigError(
            f"GUEST_FEE_CURRENCY: unknown currency code {code}"
        ) from exc
    if code == "XXX":
        raise FeeConfigError("Currency code must be a real currency")
    return currency


def _parse_decimal_strict(raw: str, *, allow_percent: bool) -> Decimal:
    text = (raw or "").strip()
    if not text:
        raise FeeConfigError("Value is empty")
    if allow_percent:
        if text.endswith("%"):
            text = text[:-1].strip()
        elif "%" in text:
            raise FeeConfigError("Percent sign is allowed only at the end")
    if any(ch.isspace() for ch in text):
        text = "".join(ch for ch in text if not ch.isspace())
    if not text:
        raise FeeConfigError("Value is empty")
    if "," in text and "." in text:
        raise FeeConfigError("Use either comma or dot as decimal separator")
    text = text.replace(",", ".")
    if text.count(".") > 1:
        raise FeeConfigError("Invalid decimal value")
    if not all(ch.isdigit() or ch == "." for ch in text):
        raise FeeConfigError("Only digits and separators are allowed")
    if text.startswith(".") or text.endswith("."):
        raise FeeConfigError("Invalid decimal value")
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise FeeConfigError("Invalid decimal value") from exc
    if not value.is_finite():
        raise FeeConfigError("Value must be finite")
    return value


def parse_amount_minor(amount: Decimal, currency: Currency) -> int:
    exponent = currency_exponent(currency)
    scaled = amount * (Decimal(10) ** exponent)
    if scaled != scaled.to_integral_value():
        raise FeeConfigError(
            "Amount has more decimal places than the currency supports"
        )
    if scaled <= 0:
        raise FeeConfigError("Amount must be positive")
    return int(scaled)


@dataclass(frozen=True)
class FeeConfig:
    amount: Decimal
    currency: Currency
    tolerance_percent: Decimal
    amount_minor: int

    @classmethod
    def from_minor(
        cls,
        amount_minor: int,
        currency_code: str,
        tolerance_percent: Decimal | str,
    ) -> "FeeConfig":
        minor = int(amount_minor)
        if minor <= 0:
            raise FeeConfigError("Amount must be positive")
        currency = resolve_currency(currency_code)
        tolerance = _parse_decimal_strict(
            format(tolerance_percent, "f")
            if isinstance(tolerance_percent, Decimal)
            else str(tolerance_percent),
            allow_percent=False,
        )
        if tolerance < 0 or tolerance >= Decimal(50):
            raise FeeConfigError(
                "GUEST_FEE_TOLERANCE_PERCENT must be in [0, 50)"
            )
        amount = Decimal(minor) / (Decimal(10) ** currency_exponent(currency))
        return cls(
            amount=amount,
            currency=currency,
            tolerance_percent=tolerance,
            amount_minor=minor,
        )

    @property
    def currency_code(self) -> str:
        return self.currency.code

    @property
    def exponent(self) -> int:
        return currency_exponent(self.currency)

    def range_for(self, guests_covered: int) -> tuple[Decimal, Decimal]:
        factor = self.tolerance_percent / Decimal(100)
        base = self.amount * Decimal(int(guests_covered))
        return base * (Decimal(1) - factor), base * (Decimal(1) + factor)

    def match_guests_covered(self, amount: Decimal) -> Optional[int]:
        for guests_covered in (1, 2):
            low, high = self.range_for(guests_covered)
            if low <= amount <= high:
                return guests_covered
        return None

    def amount_money(self) -> Money:
        return Money(self.amount, self.currency)

    def to_minor(self, amount: Decimal) -> Optional[int]:
        exponent = self.exponent
        scaled = amount * (Decimal(10) ** exponent)
        if scaled != scaled.to_integral_value():
            return None
        return int(scaled)

    def format_fee(self) -> str:
        tolerance = format_decimal_plain(self.tolerance_percent)
        return f"{format_money_amount(self.amount, self.currency)} (±{tolerance}%)"

    def format_amount(self, amount: Decimal) -> str:
        return format_money_amount(amount, self.currency)


def parse_fee_config(
    amount_raw: str,
    currency_raw: str,
    tolerance_raw: str,
) -> FeeConfig:
    if not (amount_raw or "").strip():
        raise FeeConfigError("GUEST_FEE_AMOUNT is not configured")
    amount = _parse_decimal_strict(amount_raw, allow_percent=False)
    if amount <= 0:
        raise FeeConfigError("GUEST_FEE_AMOUNT must be positive")
    currency = resolve_currency(currency_raw)
    tolerance = _parse_decimal_strict(tolerance_raw, allow_percent=True)
    if tolerance < 0 or tolerance >= Decimal(50):
        raise FeeConfigError(
            "GUEST_FEE_TOLERANCE_PERCENT must be in [0, 50)"
        )
    amount_minor = parse_amount_minor(amount, currency)
    return FeeConfig(
        amount=amount,
        currency=currency,
        tolerance_percent=tolerance,
        amount_minor=amount_minor,
    )


def fee_error_detail(exc: FeeConfigError) -> str:
    text = str(exc)
    if "TOLERANCE" in text:
        return "Допустимое отклонение должно быть числом от 0 до 49,99%."
    if "CURRENCY" in text or "currency" in text.lower():
        return "Укажите корректный трёхбуквенный код валюты."
    if "AMOUNT" in text or "amount" in text.lower() or "decimal" in text.lower():
        return "Сумма взноса должна быть положительным числом."
    return "Проверьте параметры взноса."


def format_decimal_plain(value: Decimal) -> str:
    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",") or "0"


def _group_digits(digits: str) -> str:
    parts: list[str] = []
    while digits:
        parts.append(digits[-3:])
        digits = digits[:-3]
    return " ".join(reversed(parts))


def format_money_amount(amount: Decimal, currency: Currency) -> str:
    code = currency.code
    symbol = _CURRENCY_SYMBOLS.get(code, code)
    exponent = currency_exponent(currency)
    value = abs(amount)
    if exponent > 0:
        quant = Decimal(1).scaleb(-exponent)
        try:
            value = value.quantize(quant)
        except InvalidOperation:
            pass
        raw = format(value, f".{exponent}f")
        whole, frac = raw.split(".", 1)
        if frac.strip("0") == "":
            frac = ""
    else:
        value = value.quantize(Decimal(1)) if value == value.to_integral_value() else value
        raw = format(value, "f")
        if "." in raw:
            whole, frac = raw.split(".", 1)
            if frac.strip("0") == "":
                frac = ""
        else:
            whole, frac = raw, ""
    grouped = _group_digits(whole.lstrip("0") or "0")
    body = grouped + (f",{frac}" if frac else "")
    prefix = "-" if amount < 0 else ""
    return f"{prefix}{body} {symbol}"


def format_minor_units(amount_minor: int, currency_code: str) -> str:
    try:
        currency = resolve_currency(currency_code)
    except FeeConfigError:
        return f"{int(amount_minor)} {str(currency_code or '').upper()}".strip()
    exponent = currency_exponent(currency)
    amount = Decimal(int(amount_minor)) / (Decimal(10) ** exponent)
    return format_money_amount(amount, currency)
