import pytest

from claimcheck.schemas import (
    CoverageJudgment,
    Finding,
    FaultType,
    Label
)

from claimcheck.checks.decision import (
    coverage_findings,
    judgment_needs_review,
    decide_label
)


@pytest.fixture
def sample_judgment():
    return CoverageJudgment(
        line_no=1,
        category="COVERED",
        clause_id="C-003",
        line_quote="MRI of right knee",
        clause_quote="Medically necessary MRI",
        citation_valid=True
    )


def run_decision(judgments, **kwargs):

    parameters = {
        "findings": [],
        "judgments": judgments,
        "unverified_fields": [],
        "errors": [],
        "expected_line_nos": [1]
    }

    parameters.update(kwargs)

    return decide_label(**parameters)


# Coverage finding tests

def test_covered_service(sample_judgment):
    assert coverage_findings([sample_judgment]) == []


def test_excluded_service(sample_judgment):
    sample_judgment.category = "EXCLUDED"

    findings = coverage_findings([sample_judgment])

    assert len(findings) == 1
    assert findings[0].fault_type == FaultType.EXCLUDED_SERVICE
    assert findings[0].line_no == 1


def test_unmet_condition(sample_judgment):
    sample_judgment.category = "CONDITION_NOT_MET"

    findings = coverage_findings([sample_judgment])

    assert len(findings) == 1
    assert findings[0].fault_type == FaultType.UNMET_CONDITION


# Decision policy tests

def test_clean_claim(sample_judgment):
    result = run_decision([sample_judgment])

    assert result == Label.NO_ISSUES_DETECTED


def test_existing_finding(sample_judgment):
    finding = Finding(
        fault_type=FaultType.MISSING_FIELD,
        message="Missing member ID."
    )

    result = run_decision(
        [sample_judgment],
        findings=[finding]
    )

    assert result == Label.NEEDS_REVIEW


def test_unverified_fields(sample_judgment):
    result = run_decision(
        [sample_judgment],
        unverified_fields=["invoice.patient_dob"]
    )

    assert result == Label.NEEDS_REVIEW


def test_pipeline_error(sample_judgment):
    result = run_decision(
        [sample_judgment],
        errors=["Extraction failed"]
    )

    assert result == Label.NEEDS_REVIEW


def test_unclear_coverage(sample_judgment):
    sample_judgment.category = "UNCLEAR"

    result = run_decision([sample_judgment])

    assert result == Label.NEEDS_REVIEW


def test_invalid_citation(sample_judgment):
    sample_judgment.citation_valid = False

    result = run_decision([sample_judgment])

    assert result == Label.NEEDS_REVIEW


def test_missing_clause(sample_judgment):
    sample_judgment.clause_id = None

    result = run_decision([sample_judgment])

    assert result == Label.NEEDS_REVIEW


def test_missing_judgment():
    result = run_decision([])

    assert result == Label.NEEDS_REVIEW


def test_missing_invoice_line(sample_judgment):
    result = run_decision(
        [sample_judgment],
        expected_line_nos=[1, 2]
    )

    assert result == Label.NEEDS_REVIEW


def test_duplicate_judgments(sample_judgment):
    result = run_decision(
        [sample_judgment, sample_judgment]
    )

    assert result == Label.NEEDS_REVIEW


def test_excluded_decision(sample_judgment):
    sample_judgment.category = "EXCLUDED"

    result = run_decision([sample_judgment])

    assert result == Label.NEEDS_REVIEW


def test_condition_not_met_decision(sample_judgment):
    sample_judgment.category = "CONDITION_NOT_MET"

    result = run_decision([sample_judgment])

    assert result == Label.NEEDS_REVIEW


def test_unknown_category(sample_judgment):
    sample_judgment.category = "UNKNOWN"

    assert judgment_needs_review(sample_judgment) is True