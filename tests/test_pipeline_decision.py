"""Decision handoff: expected_line_nos must reach decide_label."""

from claimcheck.pipeline import apply_decision_policy, expected_line_nos
from claimcheck.schemas import (
    ClaimFormFields,
    Config,
    CoverageJudgment,
    ExtractedClaim,
    ExtractedValue,
    InvoiceFields,
    Label,
    LineItem,
    PlanFields,
)


def _extracted_with_lines(*line_nos: int) -> ExtractedClaim:
    empty = ExtractedValue(value="x", quote="x", verified=True)
    items = [
        LineItem(
            line_no=n,
            service_date=empty,
            description=ExtractedValue(value=f"Service {n}", quote=f"Service {n}", verified=True),
            amount=ExtractedValue(value="10.00", quote="$10.00", verified=True),
        )
        for n in line_nos
    ]
    return ExtractedClaim(
        claim_id="dev_0001",
        claim_form=ClaimFormFields(
            plan_id=empty,
            member_id=empty,
            member_name=empty,
            date_of_birth=empty,
            provider_name=empty,
            service_from=empty,
            service_to=empty,
            total_claimed=empty,
        ),
        invoice=InvoiceFields(
            invoice_number=empty,
            patient_name=empty,
            patient_dob=empty,
            total_charges=empty,
            line_items=items,
        ),
        plan=PlanFields(
            plan_id=empty,
            member_id=empty,
            member_name=empty,
            coverage_start=empty,
            coverage_end=empty,
            limits=[],
        ),
    )


def test_expected_line_nos_from_extracted():
    assert expected_line_nos(_extracted_with_lines(1, 2, 5)) == [1, 2, 5]


def test_apply_decision_policy_without_line_nos_needs_review():
    judgment = CoverageJudgment(
        line_no=1,
        category="COVERED",
        clause_id="C-001",
        line_quote="Service 1",
        clause_quote="covered",
        citation_valid=True,
    )
    result = apply_decision_policy(
        claim_id="dev_0001",
        config=Config.RAG,
        findings=[],
        judgments=[judgment],
        unverified_fields=[],
        errors=[],
        # omitted / empty -> NEEDS_REVIEW per main decide_label
        expected_line_nos=[],
    )
    assert result.label == Label.NEEDS_REVIEW


def test_apply_decision_policy_with_matching_line_nos_can_clear():
    judgment = CoverageJudgment(
        line_no=1,
        category="COVERED",
        clause_id="C-001",
        line_quote="Service 1",
        clause_quote="covered",
        citation_valid=True,
    )
    result = apply_decision_policy(
        claim_id="dev_0001",
        config=Config.RAG,
        findings=[],
        judgments=[judgment],
        unverified_fields=[],
        errors=[],
        expected_line_nos=[1],
    )
    assert result.label == Label.NO_ISSUES_DETECTED
