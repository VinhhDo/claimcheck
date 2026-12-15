from claimcheck.schemas import ExtractedValue

from claimcheck.checks.quotes import (
    verify_quote,
    verify_field,
    verify_extraction
)

def test_valid_quote():
    source = "Patient: Daniel Reyes"
    assert verify_quote("Daniel Reyes", source) is True


def test_invalid_quote():
    source = "Patient: Daniel Reyes"
    assert verify_quote("John Smith", source) is False


def test_amount_quote():
    source = "Total charges: $1,215.00"
    assert verify_quote("$1,215.00", source) is True


def test_incorrect_amount():
    source = "Total charges: $1,215.00"
    assert verify_quote("$1,500.00", source) is False


def test_extra_spaces():
    source = "Patient: Daniel    Reyes"
    assert verify_quote("Daniel Reyes", source) is True


def test_empty_quote():
    assert verify_quote("", "Patient: Daniel Reyes") is False


def test_missing_quote():
    assert verify_quote(None, "Patient: Daniel Reyes") is False


def test_missing_source():
    assert verify_quote("Daniel Reyes", None) is False


def test_whitespace_quote():
    assert verify_quote("   ", "Patient: Daniel Reyes") is False

def test_valid_field():
    field = ExtractedValue(
        value="Daniel Reyes",
        quote="Patient: Daniel Reyes"
    )

    source = "Patient: Daniel Reyes"

    assert verify_field(field, source, "patient_name") is True
    assert field.verified is True


def test_wrong_value():
    field = ExtractedValue(
        value="John Smith",
        quote="Patient: Daniel Reyes"
    )

    source = "Patient: Daniel Reyes"

    assert verify_field(field, source, "patient_name") is False


def test_valid_amount():
    field = ExtractedValue(
        value="1215.00",
        quote="Total charges: $1,215.00"
    )

    source = "Total charges: $1,215.00"

    assert verify_field(field, source, "total_charges") is True


def test_valid_usd_amount():
    field = ExtractedValue(
        value="1,215.00 USD",
        quote="Total charges: 1,215.00 USD"
    )

    source = "Total charges: 1,215.00 USD"

    assert verify_field(field, source, "total_charges") is True


def test_wrong_amount():
    field = ExtractedValue(
        value="1500.00",
        quote="Total charges: $1,215.00"
    )

    source = "Total charges: $1,215.00"

    assert verify_field(field, source, "total_charges") is False


def test_valid_date():
    field = ExtractedValue(
        value="1984-03-12",
        quote="Date of birth: 03/12/1984"
    )

    source = "Date of birth: 03/12/1984"

    assert verify_field(field, source, "patient_dob") is True


def test_valid_day_first_date():
    field = ExtractedValue(
        value="2025-12-27",
        quote="27 Dec 2025"
    )

    source = "1     27 Dec 2025 Office visit, follow-up    $120.00"

    assert verify_field(field, source, "service_date") is True


def test_missing_value():
    field = ExtractedValue(value=None, quote="")

    assert verify_field(field, "Patient: Daniel Reyes", "patient_name") is False


def test_fabricated_quote():
    field = ExtractedValue(
        value="1500.00",
        quote="Total charges: $1,500.00"
    )

    source = "Total charges: $1,215.00"

    assert verify_field(field, source, "total_charges") is False