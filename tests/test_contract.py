"""Checks for the shared contract, the file helpers and the planned data mix."""

from pathlib import Path

from claimcheck.datagen.faults import CHECK_FAULTS, DEV_MIX, JUDGE_FAULTS, TEST_MIX
from claimcheck.evaluation.metrics import wilson_interval
from claimcheck.io import load_answers, load_claim, save_answers, save_claim
from claimcheck.schemas import (
    CaseCategory,
    FaultType,
    GroundTruth,
    InjectedFault,
    Label,
)

SAMPLE = Path(__file__).resolve().parents[1] / "data" / "sample_claim"


def test_sample_claim_loads():
    docs = load_claim(SAMPLE)
    assert docs.claim_id == "sample_claim"
    assert "Plan ID: HP-GOLD-2026" in docs.claim_form
    assert "Total charges: $1,215.00" in docs.invoice
    assert "Coverage end date: 2026-12-31" in docs.plan_schedule


def test_claim_and_answers_round_trip(tmp_path):
    docs = load_claim(SAMPLE, claim_id="dev_0001")
    save_claim(docs, tmp_path)
    assert load_claim(tmp_path / "dev_0001") == docs

    answer = GroundTruth(
        claim_id="dev_0001",
        split="dev",
        category=CaseCategory.SINGLE_FAULT,
        faults=[InjectedFault(fault_type=FaultType.LINE_TOTAL_ERROR, note="total off by $10")],
        expected_label=Label.NEEDS_REVIEW,
        field_values={"claim_form.member_name": "Daniel Reyes"},
        acceptable_clauses={2: ["C-014", "C-015"]},
    )
    save_answers([answer], tmp_path)
    assert load_answers(tmp_path) == {"dev_0001": answer}


def test_planned_mix():
    assert sum(TEST_MIX.values()) == 80
    assert sum(DEV_MIX.values()) == 40
    assert set(CHECK_FAULTS) | set(JUDGE_FAULTS) == set(FaultType)
    assert len(FaultType) == 8


def test_wilson_interval():
    low, high = wilson_interval(8, 10)
    assert 0.0 < low < 0.8 < high < 1.0
    assert wilson_interval(0, 0) == (0.0, 0.0)
