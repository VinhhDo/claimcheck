import re

from claimcheck.schemas import (
    ClaimDocuments,
    ExtractedClaim,
    ExtractedValue
)

from claimcheck.checks.parsers import (
    parse_amount,
    parse_date,
    normalize_text
)
"""Verify extracted quotations against original documents."""


def verify_quote(quote: str | None, source_text: str | None) -> bool:
    """Check whether a non-empty quote exists in the source."""

    if not quote or not source_text:
        return False

    clean_quote = " ".join(quote.split())
    clean_source = " ".join(source_text.split())

    if not clean_quote:
        return False

    return clean_quote in clean_source

def verify_field(
    field: ExtractedValue,
    source_text: str,
    field_name: str
) -> bool:
    """Verify a quotation and its extracted value."""

    field.verified = False

    if not field.value or not field.value.strip():
        return False

    if not verify_quote(field.quote, source_text):
        return False

    amount_fields = {
        "total_claimed",
        "total_charges",
        "amount"
    }

    date_fields = {
        "date_of_birth",
        "patient_dob",
        "service_from",
        "service_to",
        "service_date",
        "coverage_start",
        "coverage_end"
    }

    if field_name in amount_fields:
        value = parse_amount(field.value)

        amounts = re.findall(
            r"(?<![\d.,])\$?\d[\d,]*(?:\.\d{1,2})?(?![\d.,])",
            field.quote
        )

        field.verified = (
            value is not None
            and any(parse_amount(x) == value for x in amounts)
        )

    elif field_name in date_fields:
        value = parse_date(field.value)

        dates = re.findall(
            r"\b(?:\d{4}-\d{2}-\d{2}"
            r"|\d{1,2}/\d{1,2}/\d{4}"
            r"|[A-Za-z]+ \d{1,2}, \d{4}"
            r"|\d{1,2} [A-Za-z]+ \d{4})\b",
            field.quote
        )

        field.verified = (
            value is not None
            and any(parse_date(x) == value for x in dates)
        )

    else:
        value = normalize_text(field.value)
        quote = normalize_text(field.quote)

        field.verified = bool(
            value and quote
            and re.search(
                rf"(?<!\w){re.escape(value)}(?!\w)",
                quote
            )
        )

    return field.verified

def verify_extraction(
    claim: ExtractedClaim,
    documents: ClaimDocuments
) -> list[str]:
    """Verify extracted fields across all three documents."""

    if claim.claim_id != documents.claim_id:
        raise ValueError("Claim IDs do not match.")

    unverified_fields = []

    # 1. Verify claim form
    for name in type(claim.claim_form).model_fields:
        field = getattr(claim.claim_form, name)

        if not verify_field(field, documents.claim_form, name):
            unverified_fields.append(f"claim_form.{name}")

    # 2. Verify invoice
    for name in type(claim.invoice).model_fields:
        if name == "line_items":
            continue

        field = getattr(claim.invoice, name)

        if not verify_field(field, documents.invoice, name):
            unverified_fields.append(f"invoice.{name}")

    # 3. Verify invoice line items
    for item in claim.invoice.line_items:
        for name in ["service_date", "description", "amount"]:
            field = getattr(item, name)

            if not verify_field(field, documents.invoice, name):
                unverified_fields.append(
                    f"invoice.line_items.{item.line_no}.{name}"
                )

    # 4. Verify plan schedule
    for name in type(claim.plan).model_fields:
        if name == "limits":
            continue

        field = getattr(claim.plan, name)

        if not verify_field(field, documents.plan_schedule, name):
            unverified_fields.append(f"plan.{name}")

    # 5. Verify insurance limits
    for index, limit in enumerate(claim.plan.limits):
        for name in ["category", "limit"]:
            field = getattr(limit, name)

            if not verify_field(field, documents.plan_schedule, name):
                unverified_fields.append(
                    f"plan.limits.{index}.{name}"
                )

    return unverified_fields