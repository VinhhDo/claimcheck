"""Checks that docs/pipeline_output_files.md says what the code reads.

The page tells the pipeline which files to write. These checks keep its
example rows and its field names in step with claimcheck/schemas.py and
claimcheck/evaluation/metrics.py.
"""

import json
import re
from pathlib import Path

from claimcheck.evaluation.metrics import CLAUSES_GIVEN, COVERED, EXCLUDED, compute_extraction, compute_metrics
from claimcheck.schemas import (
    ClaimFormFields,
    ClaimResult,
    Config,
    CoverageJudgment,
    Evidence,
    ExtractedClaim,
    ExtractedValue,
    FaultType,
    Finding,
    GroundTruth,
    InjectedFault,
    InvoiceFields,
    Label,
    LineItem,
    PlanFields,
    PlanLimit,
    SourceDoc,
)

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / "docs" / "pipeline_output_files.md").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")
RULEBOOK = (ROOT / "data" / "rulebook" / "gold_2026.txt").read_text(encoding="utf-8")

# The example rows of the page, in the order of its sections.
EXAMPLES = [json.loads(block) for block in re.findall(r"```json\n(.*?)```", PAGE, flags=re.S)]
RESULT_ROW, EXTRACTION_ROW, RETRIEVAL_ROW, CALL_ROW = EXAMPLES


def test_the_page_has_one_file_for_every_setup_and_the_three_other_files():
    for config in Config:
        assert f"`{config.value}.jsonl`" in PAGE
    for name in ("extraction.jsonl", "retrieval.jsonl", "llm_calls.jsonl"):
        assert f"`{name}`" in PAGE
    assert "results/<split>/" in PAGE
    assert "in rank order, best first" in PAGE


def test_the_page_names_every_field_of_the_schemas():
    models = [
        ClaimResult, Finding, Evidence, CoverageJudgment,
        ExtractedClaim, ClaimFormFields, InvoiceFields, LineItem, PlanFields, PlanLimit, ExtractedValue,
    ]
    for model in models:
        for field in model.model_fields:
            assert f"`{field}`" in PAGE, (model.__name__, field)
    for value in [*FaultType, *Label, *SourceDoc, *Config]:
        assert f"`{value.value}`" in PAGE, value


def test_the_example_rows_are_read_by_the_metrics():
    result = ClaimResult.model_validate(RESULT_ROW)
    extraction = ExtractedClaim.model_validate(EXTRACTION_ROW)
    assert set(RETRIEVAL_ROW) == {"claim_id", "line_no", "clause_ids"}
    assert len(RETRIEVAL_ROW["clause_ids"]) >= max(CLAUSES_GIVEN.values())
    assert {"claim_id", "config", "input_tokens", "output_tokens", "latency_s"} <= set(CALL_ROW)
    assert CALL_ROW["config"] in {config.value for config in Config} | {"pipeline"}

    # the right answers that the example result describes: line 1 covered, line 2 excluded
    truth = GroundTruth(
        claim_id=result.claim_id,
        split="dev",
        category="single_fault",
        faults=[InjectedFault(fault_type=FaultType.EXCLUDED_SERVICE, line_no=2)],
        expected_label=Label.NEEDS_REVIEW,
        field_values={"invoice.line_items.1.amount": "150.00", "invoice.line_items.2.amount": "700.00"},
        acceptable_clauses={1: ["C-001"], 2: ["C-015"]},
    )
    answers = {truth.claim_id: truth}
    for config in CLAUSES_GIVEN:
        report = compute_metrics(
            [result], answers, config, meta={truth.claim_id: {"reworded_lines": []}},
            retrieval=[RETRIEVAL_ROW], calls=[{**CALL_ROW, "config": config.value}], prices=(1.0, 2.0),
        )
        assert report["claim_level"]["label_accuracy"]["rate"] == 1.0
        assert report["finding_level"]["recall"]["rate"] == 1.0
        assert report["judgments"]["per_answer"][COVERED] == {"lines": 1, "right": 1}
        assert report["judgments"]["per_answer"][EXCLUDED] == {"lines": 1, "right": 1}
        assert report["citations"]["correctness"]["all"]["rate"] == 1.0
        assert report["retrieval"]["clauses_given"] == CLAUSES_GIVEN[config]
        assert report["retrieval"]["at"]["1"]["all"] == {**report["retrieval"]["at"]["1"]["all"], "count": 1, "total": 2}
        assert report["cost_latency"]["calls"] == 1

    # the example extraction is scored without an error (its claim is not this one, so only the shape counts)
    assert compute_extraction([extraction], answers)["claims"] == 1


def test_the_quotes_of_the_example_result_are_in_the_rulebook():
    clauses = " ".join(line.strip() for line in RULEBOOK.splitlines() if not line.startswith("#"))
    for judgment in RESULT_ROW["judgments"]:
        assert judgment["clause_quote"] in clauses, judgment["clause_id"]
        assert f"### {judgment['clause_id']} |" in RULEBOOK


def test_the_readme_gives_the_rulebook_format_the_reading_rules_and_the_page():
    assert "docs/pipeline_output_files.md" in README
    assert "### C-009 | Imaging (MRI, CT)" in README and "### C-009 | Imaging (MRI, CT)" in RULEBOOK
    # the six reading rules of the README are the six of the rulebook header, word for word
    header = " ".join(line.lstrip("# ").strip() for line in RULEBOOK.split("### C-001")[0].splitlines())
    rules = re.findall(r"^(\d)\. (.*?)(?=^\d\. |^\S)", README.split("six reading rules")[1], flags=re.S | re.M)
    assert [number for number, _ in rules][:6] == ["1", "2", "3", "4", "5", "6"]
    for number, text in rules[:6]:
        rule = " ".join(text.replace("`", "").split())
        assert f"{number}. {rule}" in header, number
    for config in Config:
        assert f"`{config.value}`" in README
    assert "data/answer_key/" in README and "clause_types.json" in README and "service_table.json" in README
