from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from bot.plugins.system.guest_payments.fee import (
    FeeConfigError,
    format_minor_units,
    parse_fee_config,
)
from bot.plugins.system.guest_payments.statement import (
    MAX_PDF_BYTES,
    clean_details,
    has_pdf_magic,
    parse_statement_pdf,
    parse_statement_text,
    validate_pdf_metadata,
)

LAYOUT_FIXTURE = """
ВЫПИСКА
по Kaspi Gold за период с 25.11.26 по 25.12.26

    Дата                Сумма                       Операция           Детали
   25.12.26                + 100,00 ₸              Пополнение          Ilia P.
   25.12.26                - 100,00 ₸                  Перевод         Petr A.
   25.12.26              - 6 600,00 ₸                  Перевод         Petr A.
   25.12.26              - 9 200,00 ₸                   Покупка        ТОО "ВЫШИНА"
   25.12.26           + 262 600,00 ₸               Пополнение          PPWallet

    - Сумма заблокирована. Банк ожидает подтверждения от платежной системы.
"""

LAYOUT_WITH_VARIOUS = """
    Дата                Сумма                       Операция           Детали
   25.12.26              + 5 000,00 ₸               Пополнение          Иванов Иван
   25.12.26              + 5 500,00 ₸               Пополнение          Оплата от Петров П.
   25.12.26              + 4 499,99 ₸               Пополнение          Сидоров С.
   25.12.26              + 10 500,00 ₸              Пополнение          Смирнова Анна
   25.12.26              + 500,00 $                 Пополнение          Иностранцев И.
   25.12.26              + 5 000,00 ₸               Пополнение          PPWallet
   25.12.26              + 5 000,00 ₸               Пополнение          +7 (777) 123-45-67 **** 1234 https://kaspi.kz/x Оплата от Кузнецова К.
   25.12.26                - 5 000,00 ₸             Пополнение          Отрицательный
"""


def test_parse_layout_fixture_only_incoming_popолнения():
    parsed = parse_statement_text(LAYOUT_FIXTURE)
    assert parsed.errors == []
    assert len(parsed.rows) == 2
    first, second = parsed.rows
    assert first.operation == "Пополнение"
    assert first.date == "25.12.26"
    assert first.currency == "KZT"
    assert first.amount.amount == Decimal("100.00")
    assert first.details == "Ilia P."
    assert first.name_hint == "Ilia P"
    assert first.blocked is False

    assert second.amount.amount == Decimal("262600.00")
    assert second.details == "PPWallet"
    assert second.name_hint == ""
    # Blocking note attaches to PPWallet and has priority.
    assert second.blocked is True
    assert "заблокирован" in (second.blocked_reason or "")
    assert parsed.transactions == parsed.rows


def test_parse_layout_various_rows_and_negative_ignored():
    parsed = parse_statement_text(LAYOUT_WITH_VARIOUS)
    assert parsed.errors == []
    assert len(parsed.rows) == 7  # negative row filtered out
    assert all(row.amount.amount > 0 for row in parsed.rows)
    assert all(row.operation == "Пополнение" for row in parsed.rows)
    amounts = [row.amount.amount for row in parsed.rows]
    assert Decimal("5000.00") in amounts
    assert Decimal("10500.00") in amounts
    cleaned = parsed.rows[-1].name_hint
    assert "Кузнецова" in cleaned
    assert "777" not in cleaned
    assert "1234" not in cleaned
    assert "https" not in cleaned
    assert "Оплата" not in cleaned


def test_clean_details_removes_service_words_phones_masks_urls():
    assert clean_details("PPWallet") == ""
    assert clean_details("Оплата от Ilia P.") == "Ilia P"
    cleaned = clean_details(
        "Перевод от +7 777 000 00 00, карта **** 5678, "
        "https://example.com/a, Иван Петров"
    )
    tokens = cleaned.split()
    assert "Иван" in tokens and "Петров" in tokens
    assert all(not token.isdigit() for token in tokens)
    assert "example" not in cleaned
    assert "****" not in cleaned


def test_parse_row_errors_do_not_crash_whole_document():
    text = """
   25.12.26              + ??? ₸               Пополнение          Иванов Иван
   25.12.26              + 5 000,00 ₸           Пополнение          Петров Пётр
"""
    parsed = parse_statement_text(text)
    assert len(parsed.errors) == 1
    assert "Не удалось разобрать строку" in parsed.errors[0]
    assert len(parsed.rows) == 1
    assert parsed.rows[0].name_hint == "Петров Пётр"


def test_fee_config_validation_and_precision():
    fee = parse_fee_config("5 000", "kzt", "10%")
    assert fee.amount == Decimal("5000")
    assert fee.currency_code == "KZT"
    assert fee.amount_minor == 500000
    assert fee.format_fee() == "5 000 ₸ (±10%)"
    assert fee.match_guests_covered(Decimal("4500")) == 1
    assert fee.match_guests_covered(Decimal("5500")) == 1
    assert fee.match_guests_covered(Decimal("5500.01")) is None
    assert fee.match_guests_covered(Decimal("9000")) == 2
    assert fee.match_guests_covered(Decimal("11000")) == 2
    assert fee.match_guests_covered(Decimal("11000.01")) is None

    fee_nbsp = parse_fee_config("5\u00a0000,00", "KZT", "10,5")
    assert fee_nbsp.amount == Decimal("5000.00")
    assert fee_nbsp.tolerance_percent == Decimal("10.5")
    assert fee_nbsp.match_guests_covered(Decimal("4475")) == 1

    jpy = parse_fee_config("5000", "JPY", "10")
    assert jpy.amount_minor == 5000
    assert jpy.format_fee() == "5 000 ¥ (±10%)"
    kwd = parse_fee_config("1.234", "KWD", "0")
    assert kwd.amount_minor == 1234
    assert kwd.match_guests_covered(Decimal("1.234")) == 1
    assert kwd.match_guests_covered(Decimal("1.235")) is None

    assert format_minor_units(500000, "KZT") == "5 000 ₸"
    assert format_minor_units(5000, "JPY") == "5 000 ¥"
    assert format_minor_units(1234, "KWD") == "1,234 KWD"

    for amount, currency, tolerance in (
        ("", "KZT", "10"),
        ("0", "KZT", "10"),
        ("-10", "KZT", "10"),
        ("5000 ₸", "KZT", "10"),
        ("abc", "KZT", "10"),
        ("5000.001", "KZT", "10"),
        ("5000", "ZZZ", "10"),
        ("5000", "KZT", "50"),
        ("5000", "KZT", "-1"),
        ("5000", "KZT", "abc"),
        ("5000", "KZT", "10%%"),
    ):
        with pytest.raises(FeeConfigError):
            parse_fee_config(amount, currency, tolerance)


def test_pdf_metadata_and_magic_validation():
    assert validate_pdf_metadata("statement.pdf", "application/pdf", 1024) is None
    assert validate_pdf_metadata("statement.PDF", None, 1) is None
    assert "PDF" in (validate_pdf_metadata("statement.txt", "text/plain", 10) or "")
    assert validate_pdf_metadata("statement.pdf", "text/plain", 10)
    assert "20" in (validate_pdf_metadata("statement.pdf", "application/pdf", MAX_PDF_BYTES + 1) or "")
    assert validate_pdf_metadata("statement.pdf", "application/pdf", 0)
    assert has_pdf_magic(b"%PDF-1.7\n...")
    assert not has_pdf_magic(b"PK\x03\x04")
    assert not has_pdf_magic(b"")


def test_parse_statement_pdf_on_unrelated_gold_file_if_present():
    # Manual check artifact may exist locally but must never be required in CI.
    path = Path("gold_statement.pdf")
    if not path.exists():
        pytest.skip("local gold_statement.pdf not present")
    parsed = parse_statement_pdf(path.read_bytes())
    assert parsed.errors == []
    assert any(row.blocked for row in parsed.rows)
    assert any(row.name_hint == "Ilia P" for row in parsed.rows)
