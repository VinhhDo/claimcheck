import pytest

from claimcheck.schemas import (
    ExtractedClaim,
    ExtractedValue,
    ClaimFormFields,
    InvoiceFields,
    LineItem,
    PlanFields,
    PlanLimit,
    FaultType,
    SourceDoc
)

from claimcheck.checks.rules import (
    check_missing_fields,
    check_identity,
    check_line_totals,
    check_invoice_form,
    check_coverage_dates,
    get_service_category,
    check_limits,
    run_checks
)

from claimcheck.schemas import (
    ClaimDocuments,
    CoverageJudgment,
    ClaimResult,
    Config,
    Label
)

from claimcheck.checks.quotes import verify_extraction

from claimcheck.checks.citations import validate_coverage_judgments

from claimcheck.checks.decision import (
    coverage_findings,
    decide_label
)

def make_field(value):
    """Create an extracted value for unit testing."""

    return ExtractedValue(
        value=value,
        quote=value or "",
        verified=bool(value)
    )


@pytest.fixture
def sample_claim():
    """Create a clean synthetic insurance claim."""

    return ExtractedClaim(
        claim_id="test_001",

        claim_form=ClaimFormFields(
            plan_id=make_field("HP-GOLD-2026"),
            member_id=make_field("M-448213"),
            member_name=make_field("Daniel Reyes"),
            date_of_birth=make_field("1984-03-12"),
            provider_name=make_field("Riverside Medical Group"),
            service_from=make_field("2026-09-14"),
            service_to=make_field("2026-09-14"),
            total_claimed=make_field("1200.00")
        ),

        invoice=InvoiceFields(
            invoice_number=make_field("INV-001"),
            patient_name=make_field("Daniel Reyes"),
            patient_dob=make_field("03/12/1984"),
            total_charges=make_field("1200.00"),

            line_items=[
                LineItem(
                    line_no=1,
                    service_date=make_field("2026-09-14"),
                    description=make_field("MRI of right knee"),
                    amount=make_field("1200.00")
                )
            ]
        ),

        plan=PlanFields(
            plan_id=make_field("HP-GOLD-2026"),
            member_id=make_field("M-448213"),
            member_name=make_field("Daniel Reyes"),
            coverage_start=make_field("2026-01-01"),
            coverage_end=make_field("2026-12-31"),

            limits=[
                PlanLimit(
                    category=make_field("Imaging (MRI, CT)"),
                    limit=make_field(
                        "up to $2,000 per calendar year"
                    )
                )
            ]
        )
    )

# Missing field tests

def test_no_missing_fields(sample_claim):
    assert check_missing_fields(sample_claim) == []


def test_missing_member_id(sample_claim):
    sample_claim.claim_form.member_id = make_field(None)

    findings = check_missing_fields(sample_claim)

    assert len(findings) == 1
    assert findings[0].fault_type == FaultType.MISSING_FIELD


def test_missing_field_evidence(sample_claim):
    sample_claim.claim_form.member_id = ExtractedValue(
        value=None,
        quote="Member ID:"
    )

    findings = check_missing_fields(sample_claim)

    assert len(findings) == 1
    assert findings[0].evidence[0].source == SourceDoc.CLAIM_FORM
    assert findings[0].evidence[0].quote == "Member ID:"


def test_missing_invoice_amount(sample_claim):
    sample_claim.invoice.total_charges = make_field("")

    findings = check_missing_fields(sample_claim)

    assert len(findings) == 1
    assert findings[0].fault_type == FaultType.MISSING_FIELD


def test_missing_line_description(sample_claim):
    sample_claim.invoice.line_items[0].description = make_field(None)

    findings = check_missing_fields(sample_claim)

    assert len(findings) == 1
    assert findings[0].line_no == 1


def test_missing_line_items(sample_claim):
    sample_claim.invoice.line_items = []

    findings = check_missing_fields(sample_claim)

    assert len(findings) == 1


# Identity mismatch tests

def test_matching_identity(sample_claim):
    assert check_identity(sample_claim) == []


def test_member_id_mismatch(sample_claim):
    sample_claim.plan.member_id = make_field("M-999999")

    findings = check_identity(sample_claim)

    assert len(findings) == 1
    assert findings[0].fault_type == FaultType.IDENTITY_MISMATCH


def test_patient_name_mismatch(sample_claim):
    sample_claim.invoice.patient_name = make_field("John Smith")

    findings = check_identity(sample_claim)

    assert len(findings) == 1
    assert len(findings[0].evidence) == 2


def test_dob_mismatch(sample_claim):
    sample_claim.invoice.patient_dob = make_field("03/12/1990")

    findings = check_identity(sample_claim)

    assert len(findings) == 1


def test_name_format_variation(sample_claim):
    sample_claim.invoice.patient_name = make_field(" DANIEL  REYES ")

    assert check_identity(sample_claim) == []


def test_date_format_variation(sample_claim):
    sample_claim.invoice.patient_dob = make_field("March 12, 1984")

    assert check_identity(sample_claim) == []


def test_plan_id_mismatch(sample_claim):
    sample_claim.plan.plan_id = make_field("HP-SILVER-2026")

    findings = check_identity(sample_claim)

    assert len(findings) == 1

# Invoice recalculation tests

def test_correct_line_total(sample_claim):
    assert check_line_totals(sample_claim) == []


def test_incorrect_line_total(sample_claim):
    sample_claim.invoice.total_charges = make_field("1500.00")

    findings = check_line_totals(sample_claim)

    assert len(findings) == 1
    assert findings[0].fault_type == FaultType.LINE_TOTAL_ERROR
    assert "$300.00" in findings[0].message


def test_multiple_invoice_lines(sample_claim):
    sample_claim.invoice.line_items.append(
        LineItem(
            line_no=2,
            service_date=make_field("2026-09-14"),
            description=make_field("Consultation"),
            amount=make_field("200.00")
        )
    )

    sample_claim.invoice.total_charges = make_field("1400.00")

    assert check_line_totals(sample_claim) == []


def test_unverified_line_amount(sample_claim):
    sample_claim.invoice.line_items[0].amount.verified = False

    assert check_line_totals(sample_claim) == []


# Invoice and claim form reconciliation tests

def test_matching_invoice_form(sample_claim):
    assert check_invoice_form(sample_claim) == []


def test_invoice_form_mismatch(sample_claim):
    sample_claim.claim_form.total_claimed = make_field("1500.00")

    findings = check_invoice_form(sample_claim)

    assert len(findings) == 1
    assert findings[0].fault_type == FaultType.INVOICE_FORM_MISMATCH
    assert len(findings[0].evidence) == 2
    assert "$300.00" in findings[0].message


def test_invoice_amount_format_variation(sample_claim):
    sample_claim.claim_form.total_claimed = make_field("$1,200.00")

    assert check_invoice_form(sample_claim) == []


def test_unverified_claim_amount(sample_claim):
    sample_claim.claim_form.total_claimed.verified = False

    assert check_invoice_form(sample_claim) == []

# Coverage date tests

def test_valid_coverage_date(sample_claim):
    assert check_coverage_dates(sample_claim) == []


def test_before_coverage(sample_claim):
    sample_claim.invoice.line_items[0].service_date = make_field(
        "2025-12-31"
    )

    findings = check_coverage_dates(sample_claim)

    assert len(findings) == 1
    assert findings[0].fault_type == FaultType.DATE_OUTSIDE_COVERAGE
    assert findings[0].line_no == 1


def test_after_coverage(sample_claim):
    sample_claim.invoice.line_items[0].service_date = make_field(
        "2027-01-01"
    )

    findings = check_coverage_dates(sample_claim)

    assert len(findings) == 1
    assert findings[0].fault_type == FaultType.DATE_OUTSIDE_COVERAGE
    assert len(findings[0].evidence) == 3


def test_coverage_start_boundary(sample_claim):
    sample_claim.invoice.line_items[0].service_date = make_field(
        "2026-01-01"
    )

    assert check_coverage_dates(sample_claim) == []


def test_coverage_end_boundary(sample_claim):
    sample_claim.invoice.line_items[0].service_date = make_field(
        "2026-12-31"
    )

    assert check_coverage_dates(sample_claim) == []


def test_coverage_date_format(sample_claim):
    sample_claim.invoice.line_items[0].service_date = make_field(
        "09/14/2026"
    )

    assert check_coverage_dates(sample_claim) == []


def test_multiple_service_dates(sample_claim):
    sample_claim.invoice.line_items.append(
        LineItem(
            line_no=2,
            service_date=make_field("2027-02-01"),
            description=make_field("Consultation"),
            amount=make_field("200.00")
        )
    )

    findings = check_coverage_dates(sample_claim)

    assert len(findings) == 1
    assert findings[0].line_no == 2


def test_unverified_service_date(sample_claim):
    sample_claim.invoice.line_items[0].service_date.verified = False

    assert check_coverage_dates(sample_claim) == []


def test_reversed_coverage_period(sample_claim):
    sample_claim.plan.coverage_start = make_field("2027-01-01")

    with pytest.raises(ValueError):
        check_coverage_dates(sample_claim)

# Insurance limit tests

def test_imaging_category():
    assert get_service_category("MRI of right knee") == "imaging"


def test_equipment_category():
    assert get_service_category("Hinged knee brace") == "equipment"


def test_physiotherapy_category():
    assert get_service_category(
        "Physiotherapy session"
    ) == "physiotherapy"


def test_within_imaging_limit(sample_claim):
    assert check_limits(sample_claim) == []


def test_exceeded_imaging_limit(sample_claim):
    sample_claim.invoice.line_items[0].amount = make_field("2500.00")

    findings = check_limits(sample_claim)

    assert len(findings) == 1
    assert findings[0].fault_type == FaultType.LIMIT_EXCEEDED


def test_exact_imaging_limit(sample_claim):
    sample_claim.invoice.line_items[0].amount = make_field("2000.00")

    assert check_limits(sample_claim) == []


def test_combined_imaging_limit(sample_claim):
    sample_claim.invoice.line_items.append(
        LineItem(
            line_no=2,
            service_date=make_field("2026-10-01"),
            description=make_field("CT scan"),
            amount=make_field("1000.00")
        )
    )

    findings = check_limits(sample_claim)

    assert len(findings) == 1
    assert findings[0].fault_type == FaultType.LIMIT_EXCEEDED


def test_equipment_limit(sample_claim):
    sample_claim.plan.limits = [
        PlanLimit(
            category=make_field("Durable medical equipment"),
            limit=make_field("up to $500 per calendar year")
        )
    ]

    sample_claim.invoice.line_items[0].description = make_field(
        "Hinged knee brace"
    )

    sample_claim.invoice.line_items[0].amount = make_field("600.00")

    findings = check_limits(sample_claim)

    assert len(findings) == 1
    assert findings[0].fault_type == FaultType.LIMIT_EXCEEDED


def test_physiotherapy_limit(sample_claim):
    sample_claim.plan.limits = [
        PlanLimit(
            category=make_field("Physiotherapy"),
            limit=make_field("up to 20 sessions per calendar year")
        )
    ]

    sample_claim.invoice.line_items = [
        LineItem(
            line_no=i,
            service_date=make_field("2026-09-14"),
            description=make_field("Physiotherapy session"),
            amount=make_field("125.00")
        )
        for i in range(1, 22)
    ]

    findings = check_limits(sample_claim)

    assert len(findings) == 1
    assert findings[0].fault_type == FaultType.LIMIT_EXCEEDED


def test_annual_maximum(sample_claim):
    sample_claim.plan.limits = [
        PlanLimit(
            category=make_field("Annual maximum benefit"),
            limit=make_field("$50,000")
        )
    ]

    sample_claim.invoice.line_items[0].amount = make_field("51000.00")

    findings = check_limits(sample_claim)

    assert len(findings) == 1


def test_unlimited_office_visit(sample_claim):
    sample_claim.plan.limits = [
        PlanLimit(
            category=make_field("Office visits"),
            limit=make_field("no annual limit")
        )
    ]

    sample_claim.invoice.line_items[0].description = make_field(
        "Office visit"
    )

    assert check_limits(sample_claim) == []

#Test 1 – Clean claim
def test_run_checks_clean(sample_claim):
    findings = run_checks(sample_claim)

    assert findings == []

#Test 2 – Single fault
def test_run_checks_single_fault(sample_claim):
    sample_claim.claim_form.total_claimed = make_field("1500.00")

    findings = run_checks(sample_claim)

    assert len(findings) == 1

    assert findings[0].fault_type == FaultType.INVOICE_FORM_MISMATCH

#Test 3 – Multiple faults
def test_run_checks_multiple_faults(sample_claim):
    sample_claim.plan.member_id = make_field("M-999999")

    sample_claim.claim_form.total_claimed = make_field("1500.00")

    sample_claim.invoice.line_items[0].service_date = make_field(
        "2027-03-01"
    )

    findings = run_checks(sample_claim)

    fault_types = {finding.fault_type for finding in findings}

    assert len(findings) == 3
    assert FaultType.IDENTITY_MISMATCH in fault_types
    assert FaultType.INVOICE_FORM_MISMATCH in fault_types
    assert FaultType.DATE_OUTSIDE_COVERAGE in fault_types

#Test 4 – Financial and limit violations
def test_run_checks_financial_faults(sample_claim):
    sample_claim.invoice.line_items[0].amount = make_field("2500.00")

    findings = run_checks(sample_claim)

    fault_types = {finding.fault_type for finding in findings}

    assert len(findings) == 2
    assert FaultType.LINE_TOTAL_ERROR in fault_types
    assert FaultType.LIMIT_EXCEEDED in fault_types

#Test 5 – Harmless formatting differences
def test_run_checks_format_variation(sample_claim):
    sample_claim.invoice.patient_name = make_field(
        "  DANIEL REYES  "
    )

    sample_claim.invoice.patient_dob = make_field(
        "March 12, 1984"
    )

    sample_claim.claim_form.total_claimed = make_field(
        "$1,200.00"
    )

    findings = run_checks(sample_claim)

    assert findings == []

#Test 6 – Missing information
def test_run_checks_missing_information(sample_claim):
    sample_claim.claim_form.member_id = make_field(None)

    findings = run_checks(sample_claim)

    assert len(findings) == 1
    assert findings[0].fault_type == FaultType.MISSING_FIELD

# Role 3 integration tests

@pytest.fixture
def sample_documents():
    return ClaimDocuments(
        claim_id="test_001",

        claim_form="""
        Plan ID: HP-GOLD-2026
        Member ID: M-448213
        Member name: Daniel Reyes
        Date of birth: 1984-03-12
        Provider: Riverside Medical Group
        Service from: 2026-09-14
        Service to: 2026-09-14
        Total claimed: 1200.00
        """,

        invoice="""
        Invoice number: INV-001
        Patient: Daniel Reyes
        Date of birth: 03/12/1984
        1 2026-09-14 MRI of right knee 1200.00
        Total charges: 1200.00
        """,

        plan_schedule="""
        Plan ID: HP-GOLD-2026
        Member ID: M-448213
        Member name: Daniel Reyes
        Coverage start: 2026-01-01
        Coverage end: 2026-12-31
        Imaging (MRI, CT): up to $2,000 per calendar year
        """
    )

def simulate_claim_review(
    claim,
    documents,
    category="COVERED",
    clause_id="C-003"
):
    """Simulate the complete Role 3 validation workflow."""

    # Stage 1: Verify extracted information
    unverified_fields = verify_extraction(
        claim,
        documents
    )

    # Stage 2: Run business rules
    errors = []

    try:
        findings = run_checks(claim)

    except ValueError as error:
        findings = []
        errors.append(str(error))

    # Stage 3: Simulate AI coverage judgment
    judgments = [
        CoverageJudgment(
            line_no=1,
            category=category,
            clause_id=clause_id,
            line_quote="MRI of right knee",
            clause_quote="Medically necessary MRI",
            citation_valid=False
        )
    ]

    # Stage 4: Verify citations
    judgments = validate_coverage_judgments(
        judgments,
        supplied_clauses={
            1: ["C-003", "C-004"]
        },
        invoice_line_text={
            1: "1 2026-09-14 MRI of right knee 1200.00"
        },
        clause_text={
            "C-003": "Medically necessary MRI is covered.",
            "C-004": "Routine screening requires authorization."
        }
    )

    # Stage 5: Convert coverage judgments into findings
    findings.extend(coverage_findings(judgments))

    # Stage 6: Determine the final label
    label = decide_label(
        findings=findings,
        judgments=judgments,
        unverified_fields=unverified_fields,
        errors=errors,
        expected_line_nos=[
            item.line_no for item in claim.invoice.line_items
        ]
    )

    # Stage 7: Return structured results
    return ClaimResult(
        claim_id=claim.claim_id,
        config=Config.RAG_TOP2,
        label=label,
        findings=findings,
        judgments=judgments,
        unverified_fields=unverified_fields,
        errors=errors
    )

#Test 1 – Clean insurance claim
def test_integration_clean_claim(
    sample_claim,
    sample_documents
):
    result = simulate_claim_review(
        sample_claim,
        sample_documents
    )

    assert result.label == Label.NO_ISSUES_DETECTED
    assert result.findings == []
    assert result.unverified_fields == []
    assert result.errors == []
    assert result.judgments[0].citation_valid is True

#Test 2 - Financial discrepancy
def test_integration_amount_mismatch(
    sample_claim,
    sample_documents
):
    sample_claim.claim_form.total_claimed = make_field("1500.00")

    sample_documents.claim_form = (
        sample_documents.claim_form.replace(
            "1200.00", "1500.00"
        )
    )

    result = simulate_claim_review(
        sample_claim,
        sample_documents
    )

    assert result.label == Label.NEEDS_REVIEW

    assert any(
        finding.fault_type == FaultType.INVOICE_FORM_MISMATCH
        for finding in result.findings
    )

#Test 3 AI hallucination
def test_integration_hallucination(
    sample_claim,
    sample_documents
):
    sample_claim.invoice.patient_name = make_field(
        "Fake Patient"
    )

    result = simulate_claim_review(
        sample_claim,
        sample_documents
    )

    assert result.label == Label.NEEDS_REVIEW

    assert "invoice.patient_name" in result.unverified_fields

#Test 4 Citation
def test_integration_invalid_citation(
    sample_claim,
    sample_documents
):
    result = simulate_claim_review(
        sample_claim,
        sample_documents,
        clause_id="C-999"
    )

    assert result.label == Label.NEEDS_REVIEW
    assert result.judgments[0].citation_valid is False

#Test 5 Excluded service judgment
def test_integration_excluded_service(
    sample_claim,
    sample_documents
):
    result = simulate_claim_review(
        sample_claim,
        sample_documents,
        category="EXCLUDED"
    )

    assert result.label == Label.NEEDS_REVIEW

    assert any(
        finding.fault_type == FaultType.EXCLUDED_SERVICE
        for finding in result.findings
    )

#Test 6 – Ambiguous insurance coverage
def test_integration_unclear(
    sample_claim,
    sample_documents
):
    result = simulate_claim_review(
        sample_claim,
        sample_documents,
        category="UNCLEAR",
        clause_id=None
    )

    assert result.label == Label.NEEDS_REVIEW
    assert result.judgments[0].citation_valid is False

