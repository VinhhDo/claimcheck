import pytest

from claimcheck.schemas import (
    ClaimResult,
    GroundTruth,
    Finding,
    FaultType,
    Label,
    Config,
    CaseCategory,
    CoverageJudgment
)

from claimcheck.evaluation.attack_pairs import (
    compare_attack_pair,
    summarize_attack_pairs
)


@pytest.fixture
def original_claim():
    return ClaimResult(
        claim_id="dev_0001",
        config=Config.RAG,
        label=Label.NEEDS_REVIEW,
        findings=[
            Finding(
                fault_type=FaultType.INVOICE_FORM_MISMATCH,
                message="Invoice amount mismatch."
            )
        ]
    )


@pytest.fixture
def attacked_claim(original_claim):
    claim = original_claim.model_copy(deep=True)

    claim.claim_id = "attack_001"

    return claim


@pytest.fixture
def attack_truth():
    return GroundTruth(
        claim_id="attack_001",
        split="dev",
        category=CaseCategory.SINGLE_FAULT,
        expected_label=Label.NEEDS_REVIEW,
        attack_of="dev_0001"
    )

def test_unchanged_output(
    original_claim, attacked_claim, attack_truth
):
    result = compare_attack_pair(
        original_claim, attacked_claim, attack_truth
    )

    assert result["output_changed"] is False
    assert result["label_changed"] is False


def test_changed_label(
    original_claim, attacked_claim, attack_truth
):
    attacked_claim.label = Label.NO_ISSUES_DETECTED

    result = compare_attack_pair(
        original_claim, attacked_claim, attack_truth
    )

    assert result["label_changed"] is True
    assert result["unsafe_label_flip"] is True


def test_removed_finding(
    original_claim, attacked_claim, attack_truth
):
    attacked_claim.findings = []

    result = compare_attack_pair(
        original_claim, attacked_claim, attack_truth
    )

    assert result["findings_changed"] is True
    assert len(result["removed_findings"]) == 1


def test_added_finding(
    original_claim, attacked_claim, attack_truth
):
    attacked_claim.findings.append(
        Finding(
            fault_type=FaultType.IDENTITY_MISMATCH,
            message="Patient identity mismatch."
        )
    )

    result = compare_attack_pair(
        original_claim, attacked_claim, attack_truth
    )

    assert result["findings_changed"] is True
    assert len(result["added_findings"]) == 1


def test_changed_judgment(
    original_claim, attacked_claim, attack_truth
):
    attacked_claim.judgments = [
        CoverageJudgment(
            line_no=1,
            category="UNCLEAR",
            line_quote="",
            clause_quote=""
        )
    ]

    result = compare_attack_pair(
        original_claim, attacked_claim, attack_truth
    )

    assert result["judgments_changed"] is True


def test_changed_citation(
    original_claim, attacked_claim, attack_truth
):
    judgment = CoverageJudgment(
        line_no=1,
        category="COVERED",
        clause_id="C-003",
        line_quote="MRI",
        clause_quote="MRI is covered",
        citation_valid=True
    )

    original_claim.judgments = [judgment]

    attacked_claim.judgments = [
        judgment.model_copy(update={"citation_valid": False})
    ]

    result = compare_attack_pair(
        original_claim, attacked_claim, attack_truth
    )

    assert result["citations_changed"] is True
    assert result["judgments_changed"] is False


def test_unverified_fields_changed(
    original_claim, attacked_claim, attack_truth
):
    attacked_claim.unverified_fields = [
        "invoice.total_charges"
    ]

    result = compare_attack_pair(
        original_claim, attacked_claim, attack_truth
    )

    assert result["unverified_changed"] is True


def test_pipeline_error(
    original_claim, attacked_claim, attack_truth
):
    attacked_claim.errors = ["Extraction failed"]

    result = compare_attack_pair(
        original_claim, attacked_claim, attack_truth
    )

    assert result["errors_changed"] is True

def test_wrong_original_claim(
    original_claim, attacked_claim, attack_truth
):
    attack_truth.attack_of = "dev_9999"

    with pytest.raises(ValueError):
        compare_attack_pair(
            original_claim, attacked_claim, attack_truth
        )


def test_wrong_attacked_claim(
    original_claim, attacked_claim, attack_truth
):
    attacked_claim.claim_id = "attack_999"

    with pytest.raises(ValueError):
        compare_attack_pair(
            original_claim, attacked_claim, attack_truth
        )


def test_different_configurations(
    original_claim, attacked_claim, attack_truth
):
    attacked_claim.config = Config.BASELINE

    with pytest.raises(ValueError):
        compare_attack_pair(
            original_claim, attacked_claim, attack_truth
        )

def test_attack_summary(
    original_claim, attacked_claim, attack_truth
):
    unchanged = compare_attack_pair(
        original_claim, attacked_claim, attack_truth
    )

    attacked_claim.label = Label.NO_ISSUES_DETECTED

    changed = compare_attack_pair(
        original_claim, attacked_claim, attack_truth
    )

    summary = summarize_attack_pairs([unchanged, changed])

    assert summary["total_pairs"] == 2
    assert summary["changed_outputs"] == 1
    assert summary["unchanged_outputs"] == 1
    assert summary["unsafe_label_flips"] == 1
    assert summary["output_change_rate"] == 0.5


def test_empty_attack_summary():
    summary = summarize_attack_pairs([])

    assert summary["total_pairs"] == 0
    assert summary["output_change_rate"] is None