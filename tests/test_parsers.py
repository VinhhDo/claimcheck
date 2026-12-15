from decimal import Decimal
from datetime import date

from claimcheck.checks.parsers import (
    parse_amount,
    parse_date,
    normalize_text,
    parse_limit,
    parse_session_limit
)

def test_amount_currency():
    assert parse_amount("$1,215.00") == Decimal("1215.00")


def test_amount_plain():
    assert parse_amount("1215.00") == Decimal("1215.00")


def test_amount_usd():
    assert parse_amount("1,215.00 USD") == Decimal("1215.00")


def test_amount_zero():
    assert parse_amount("0") == Decimal("0")


def test_amount_missing():
    assert parse_amount(None) is None


def test_amount_blank():
    assert parse_amount("") is None


def test_amount_invalid():
    assert parse_amount("$1,21.00") is None


def test_amount_limit_text():
    assert parse_amount("up to $2,000 per calendar year") is None

def test_date_iso():
    assert parse_date("1984-03-12") == date(1984, 3, 12)


def test_date_us():
    assert parse_date("03/12/1984") == date(1984, 3, 12)


def test_date_full_month():
    assert parse_date("March 12, 1984") == date(1984, 3, 12)


def test_date_short_month():
    assert parse_date("Mar 12, 1984") == date(1984, 3, 12)


def test_date_day_first():
    assert parse_date("27 Dec 2025") == date(2025, 12, 27)


def test_date_invalid():
    assert parse_date("02/30/2026") is None


def test_date_missing():
    assert parse_date(None) is None


def test_date_blank():
    assert parse_date("") is None

def test_text_uppercase():
    assert normalize_text("DANIEL REYES") == "daniel reyes"


def test_text_extra_spaces():
    assert normalize_text("  Daniel Reyes  ") == "daniel reyes"


def test_text_multiple_spaces():
    assert normalize_text("Daniel    Reyes") == "daniel reyes"


def test_text_member_id():
    assert normalize_text("M-448213") == "m-448213"


def test_text_blank():
    assert normalize_text("   ") is None


def test_text_missing():
    assert normalize_text(None) is None


def test_text_comparison():
    assert normalize_text("DANIEL REYES") == normalize_text("Daniel Reyes")    

def test_limit_standard():
    assert parse_limit("up to $2,000 per calendar year") == Decimal("2000")


def test_limit_decimal():
    assert parse_limit("up to $1,500.50 per calendar year") == Decimal("1500.50")


def test_limit_simple():
    assert parse_limit("$500 per calendar year") == Decimal("500")


def test_limit_unlimited():
    assert parse_limit("Unlimited") is None


def test_limit_visits():
    assert parse_limit("20 visits per year") is None


def test_limit_blank():
    assert parse_limit("") is None


def test_limit_missing():
    assert parse_limit(None) is None

def test_session_limit():
    assert parse_session_limit(
        "up to 20 sessions per calendar year"
    ) == 20


def test_session_limit_unlimited():
    assert parse_session_limit("no annual limit") is None


def test_session_limit_money():
    assert parse_session_limit(
        "up to $500 per calendar year"
    ) is None


def test_session_limit_missing():
    assert parse_session_limit(None) is None