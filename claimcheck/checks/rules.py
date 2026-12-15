from decimal import Decimal
import re

"""Deterministic business rules for insurance claim validation."""

from claimcheck.schemas import (
    ExtractedClaim,
    ExtractedValue,
    Evidence,
    Finding,
    FaultType,
    SourceDoc
)

from claimcheck.checks.parsers import (
    parse_amount,
    parse_date,
    parse_limit,
    parse_session_limit,
    normalize_text
)

def blank_field_evidence(
    source: SourceDoc,
    field: ExtractedValue
) -> list[Evidence]:
    """Quote the printed label of a blank field, if the extraction gave it."""

    if not field.quote.strip():
        return []

    return [Evidence(source=source, quote=field.quote)]

def check_missing_fields(claim: ExtractedClaim) -> list[Finding]:
    """Identify missing required fields across claim documents."""

    findings = []

    sections = [
        ("claim_form", claim.claim_form, SourceDoc.CLAIM_FORM),
        ("invoice", claim.invoice, SourceDoc.INVOICE),
        ("plan", claim.plan, SourceDoc.PLAN_SCHEDULE)
    ]

    for section_name, section, source in sections:
        for field_name in type(section).model_fields:

            field = getattr(section, field_name)

            if not isinstance(field, ExtractedValue):
                continue

            if field.value is None or not field.value.strip():

                findings.append(
                    Finding(
                        fault_type=FaultType.MISSING_FIELD,
                        message=f"Missing field: {section_name}.{field_name}",
                        evidence=blank_field_evidence(source, field)
                    )
                )

    # Check missing invoice line items
    if not claim.invoice.line_items:

        findings.append(
            Finding(
                fault_type=FaultType.MISSING_FIELD,
                message="Invoice has no line items."
            )
        )

    # Check individual invoice line fields
    for item in claim.invoice.line_items:

        for field_name in ["service_date", "description", "amount"]:

            field = getattr(item, field_name)

            if field.value is None or not field.value.strip():

                findings.append(
                    Finding(
                        fault_type=FaultType.MISSING_FIELD,
                        line_no=item.line_no,
                        message=f"Missing invoice line field: {field_name}",
                        evidence=blank_field_evidence(SourceDoc.INVOICE, field)
                    )
                )

    return findings

def check_identity(claim: ExtractedClaim) -> list[Finding]:
    """Compare identity information across the three documents."""

    findings = []

    form = claim.claim_form
    invoice = claim.invoice
    plan = claim.plan

    comparisons = [
        (
            "Member ID",
            form.member_id,
            plan.member_id,
            SourceDoc.CLAIM_FORM,
            SourceDoc.PLAN_SCHEDULE,
            normalize_text
        ),
        (
            "Plan ID",
            form.plan_id,
            plan.plan_id,
            SourceDoc.CLAIM_FORM,
            SourceDoc.PLAN_SCHEDULE,
            normalize_text
        ),
        (
            "Member name",
            form.member_name,
            plan.member_name,
            SourceDoc.CLAIM_FORM,
            SourceDoc.PLAN_SCHEDULE,
            normalize_text
        ),
        (
            "Patient name",
            form.member_name,
            invoice.patient_name,
            SourceDoc.CLAIM_FORM,
            SourceDoc.INVOICE,
            normalize_text
        ),
        (
            "Date of birth",
            form.date_of_birth,
            invoice.patient_dob,
            SourceDoc.CLAIM_FORM,
            SourceDoc.INVOICE,
            parse_date
        )
    ]

    for name, field1, field2, source1, source2, parser in comparisons:

        if not field1.verified or not field2.verified:
            continue

        value1 = parser(field1.value)
        value2 = parser(field2.value)

        if value1 is None or value2 is None:
            continue

        if value1 != value2:

            findings.append(
                Finding(
                    fault_type=FaultType.IDENTITY_MISMATCH,
                    message=f"{name} does not match across documents.",
                    evidence=[
                        Evidence(
                            source=source1,
                            quote=field1.quote
                        ),
                        Evidence(
                            source=source2,
                            quote=field2.quote
                        )
                    ]
                )
            )

    return findings


#INVOICE
def check_line_totals(claim: ExtractedClaim) -> list[Finding]:
    """Compare the sum of invoice line items with total charges."""

    findings = []

    invoice = claim.invoice

    if not invoice.line_items:
        return findings

    if not invoice.total_charges.verified:
        return findings

    invoice_total = parse_amount(invoice.total_charges.value)

    if invoice_total is None:
        return findings

    calculated_total = Decimal("0.00")

    evidence = []

    for item in invoice.line_items:

        if not item.amount.verified:
            return findings

        amount = parse_amount(item.amount.value)

        if amount is None:
            return findings

        calculated_total += amount

        evidence.append(
            Evidence(
                source=SourceDoc.INVOICE,
                quote=item.amount.quote
            )
        )

    if calculated_total != invoice_total:

        difference = abs(calculated_total - invoice_total)

        evidence.append(
            Evidence(
                source=SourceDoc.INVOICE,
                quote=invoice.total_charges.quote
            )
        )

        findings.append(
            Finding(
                fault_type=FaultType.LINE_TOTAL_ERROR,
                message=(
                    f"Invoice line total ${calculated_total:,.2f} "
                    f"does not match reported total "
                    f"${invoice_total:,.2f}. "
                    f"Difference: ${difference:,.2f}."
                ),
                evidence=evidence
            )
        )

    return findings

def check_invoice_form(claim: ExtractedClaim) -> list[Finding]:
    """Compare the claimed amount with the invoice total."""

    findings = []

    form_amount = claim.claim_form.total_claimed
    invoice_amount = claim.invoice.total_charges

    if not form_amount.verified or not invoice_amount.verified:
        return findings

    claimed_total = parse_amount(form_amount.value)
    invoice_total = parse_amount(invoice_amount.value)

    if claimed_total is None or invoice_total is None:
        return findings

    if claimed_total != invoice_total:

        difference = abs(claimed_total - invoice_total)

        findings.append(
            Finding(
                fault_type=FaultType.INVOICE_FORM_MISMATCH,
                message=(
                    f"Claim amount ${claimed_total:,.2f} "
                    f"does not match invoice total "
                    f"${invoice_total:,.2f}. "
                    f"Difference: ${difference:,.2f}."
                ),
                evidence=[
                    Evidence(
                        source=SourceDoc.CLAIM_FORM,
                        quote=form_amount.quote
                    ),
                    Evidence(
                        source=SourceDoc.INVOICE,
                        quote=invoice_amount.quote
                    )
                ]
            )
        )

    return findings

def check_coverage_dates(claim: ExtractedClaim) -> list[Finding]:
    """Check whether invoice service dates fall within coverage."""

    findings = []

    plan = claim.plan

    if not plan.coverage_start.verified:
        return findings

    if not plan.coverage_end.verified:
        return findings

    coverage_start = parse_date(plan.coverage_start.value)
    coverage_end = parse_date(plan.coverage_end.value)

    if coverage_start is None or coverage_end is None:
        return findings

    if coverage_start > coverage_end:
        raise ValueError("Coverage start is after coverage end.")

    for item in claim.invoice.line_items:

        if not item.service_date.verified:
            continue

        service_date = parse_date(item.service_date.value)

        if service_date is None:
            continue

        if not coverage_start <= service_date <= coverage_end:

            findings.append(
                Finding(
                    fault_type=FaultType.DATE_OUTSIDE_COVERAGE,
                    line_no=item.line_no,
                    message=(
                        f"Service date {service_date} is outside "
                        f"the coverage period from {coverage_start} "
                        f"to {coverage_end}."
                    ),
                    evidence=[
                        Evidence(
                            source=SourceDoc.INVOICE,
                            quote=item.service_date.quote
                        ),
                        Evidence(
                            source=SourceDoc.PLAN_SCHEDULE,
                            quote=plan.coverage_start.quote
                        ),
                        Evidence(
                            source=SourceDoc.PLAN_SCHEDULE,
                            quote=plan.coverage_end.quote
                        )
                    ]
                )
            )

    return findings

def get_service_category(description: str | None) -> str | None:
    """Identify a service category from an invoice description."""

    text = normalize_text(description)

    if not text:
        return None

    if re.search(r"\b(mri|ct)\b", text):
        return "imaging"

    if re.search(r"\b(physiotherapy|physical therapy)\b", text):
        return "physiotherapy"

    if re.search(r"\b(brace|braces|crutch|crutches)\b", text):
        return "equipment"

    if "office visit" in text:
        return "office"

    return None

def check_limits(claim: ExtractedClaim) -> list[Finding]:
    """Compare current claim usage against annual plan limits."""

    findings = []

    for plan_limit in claim.plan.limits:

        if not plan_limit.category.verified:
            continue

        if not plan_limit.limit.verified:
            continue

        category = normalize_text(plan_limit.category.value)
        limit_text = normalize_text(plan_limit.limit.value)

        if not category or not limit_text:
            continue

        if limit_text == "no annual limit":
            continue

        # Identify the insurance limit category
        if "imaging" in category:
            service_category = "imaging"

        elif "physiotherapy" in category:
            service_category = "physiotherapy"

        elif "durable medical equipment" in category:
            service_category = "equipment"

        elif "annual maximum benefit" in category:
            service_category = "annual"

        else:
            continue

        # Determine the applicable numerical limit
        if service_category == "physiotherapy":
            limit = parse_session_limit(limit_text)

        elif service_category == "annual":
            limit = parse_amount(limit_text)

            if limit is None:
                limit = parse_limit(limit_text)

        else:
            limit = parse_limit(limit_text)

        if limit is None:
            raise ValueError(
                f"Cannot parse insurance limit: {limit_text}"
            )

        # Group usage by calendar year
        usage_by_year = {}
        evidence_by_year = {}

        for item in claim.invoice.line_items:

            if not item.service_date.verified:
                continue

            service_date = parse_date(item.service_date.value)

            if service_date is None:
                continue

            year = service_date.year

            if service_category != "annual":

                if not item.description.verified:
                    continue

                item_category = get_service_category(
                    item.description.value
                )

                if item_category != service_category:
                    continue

            if year not in usage_by_year:
                usage_by_year[year] = Decimal("0")
                evidence_by_year[year] = []

            # Count physiotherapy sessions
            if service_category == "physiotherapy":

                usage_by_year[year] += 1

                evidence_by_year[year].append(
                    Evidence(
                        source=SourceDoc.INVOICE,
                        quote=item.description.quote
                    )
                )

            # Sum monetary amounts
            else:

                if not item.amount.verified:
                    continue

                amount = parse_amount(item.amount.value)

                if amount is None:
                    continue

                usage_by_year[year] += amount

                evidence_by_year[year].append(
                    Evidence(
                        source=SourceDoc.INVOICE,
                        quote=item.amount.quote
                    )
                )

        # Compare calculated usage with the limit
        for year, usage in usage_by_year.items():

            if usage > limit:

                evidence = evidence_by_year[year]

                evidence.append(
                    Evidence(
                        source=SourceDoc.PLAN_SCHEDULE,
                        quote=plan_limit.limit.quote
                    )
                )

                if service_category == "physiotherapy":
                    message = (
                        f"{category}: {usage} sessions exceed "
                        f"the {year} limit of {limit} sessions."
                    )

                else:
                    message = (
                        f"{category}: ${usage:,.2f} exceeds "
                        f"the {year} limit of ${limit:,.2f}."
                    )

                findings.append(
                    Finding(
                        fault_type=FaultType.LIMIT_EXCEEDED,
                        message=message,
                        evidence=evidence
                    )
                )

    return findings

def run_checks(claim: ExtractedClaim) -> list[Finding]:
    """Run all deterministic claim validation checks."""

    findings = []

    checks = [
        check_missing_fields,
        check_identity,
        check_line_totals,
        check_invoice_form,
        check_coverage_dates,
        check_limits
    ]

    for check in checks:
        findings.extend(check(claim))

    return findings