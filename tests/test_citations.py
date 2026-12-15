import pytest

from claimcheck.schemas import CoverageJudgment
from claimcheck.checks.citations import validate_coverage_judgments


@pytest.fixture
def sample_judgment():
    return CoverageJudgment(
        line_no=2,
        category="COVERED",
        clause_id="C-003",
        line_quote="MRI of right knee",
        clause_quote="Medically necessary MRI",
        citation_valid=False
    )


def validate_sample(judgment):
    return validate_coverage_judgments(
        [judgment],
        supplied_clauses={
            2: ["C-003", "C-004", "C-005"]
        },
        invoice_line_text={
            2: "MRI of right knee, without contrast"
        },
        clause_text={
            "C-003": "Medically necessary MRI is covered.",
            "C-004": "Routine screening requires authorization.",
            "C-005": "Annual imaging limits apply.",
            "C-006": "Medically necessary MRI is covered."
        }
    )[0]


def test_valid_citation(sample_judgment):
    result = validate_sample(sample_judgment)
    assert result.citation_valid is True


def test_fabricated_clause(sample_judgment):
    sample_judgment.clause_id = "C-999"

    result = validate_sample(sample_judgment)
    assert result.citation_valid is False


def test_incorrect_invoice_quote(sample_judgment):
    sample_judgment.line_quote = "Dental cleaning"

    result = validate_sample(sample_judgment)
    assert result.citation_valid is False


def test_incorrect_policy_quote(sample_judgment):
    sample_judgment.clause_quote = "All services are covered"

    result = validate_sample(sample_judgment)
    assert result.citation_valid is False


def test_missing_clause_id(sample_judgment):
    sample_judgment.clause_id = None

    result = validate_sample(sample_judgment)
    assert result.citation_valid is False


def test_unclear_judgment(sample_judgment):
    sample_judgment.category = "UNCLEAR"

    result = validate_sample(sample_judgment)
    assert result.citation_valid is False


def test_wrong_invoice_line(sample_judgment):
    sample_judgment.line_no = 5

    result = validate_sample(sample_judgment)
    assert result.citation_valid is False


def test_clause_not_supplied(sample_judgment):
    sample_judgment.clause_id = "C-006"

    result = validate_sample(sample_judgment)
    assert result.citation_valid is False


def test_ai_false_verification(sample_judgment):
    sample_judgment.citation_valid = True
    sample_judgment.clause_id = "C-999"

    result = validate_sample(sample_judgment)
    assert result.citation_valid is False


def test_empty_policy_quote(sample_judgment):
    sample_judgment.clause_quote = ""

    result = validate_sample(sample_judgment)
    assert result.citation_valid is False