"""Checks for the metrics (step 02).

The pipeline does not exist yet, so the tests build fake pipeline results:
most from the real dev answers, a few by hand for the matching rules.
"""

import json
from pathlib import Path

import pytest

from claimcheck.evaluation.metrics import (
    accepted_forms,
    clean,
    compute_extraction,
    compute_metrics,
    line_numbers,
    render_markdown,
    value_matches,
    wilson_interval,
)
from claimcheck.io import load_answers, load_claim
from claimcheck.schemas import (
    UNCLEAR,
    CaseCategory,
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
from scripts.compute_metrics import build_report, write_report

DEV = Path(__file__).resolve().parents[1] / "data" / "claims" / "dev"
ANSWERS = load_answers(DEV)
META = {row["claim_id"]: row for row in map(json.loads, (DEV / "meta.jsonl").read_text(encoding="utf-8").splitlines())}
DOCS = {claim_id: load_claim(DEV / claim_id) for claim_id in ANSWERS}


# ---------------------------------------------------------------- fake results made from the answers


def perfect_result(truth: GroundTruth, config: Config = Config.RAG) -> ClaimResult:
    """The result of a pipeline that gets everything about this claim right."""
    a_real_quote = DOCS[truth.claim_id].claim_form.splitlines()[0]
    return ClaimResult(
        claim_id=truth.claim_id,
        config=config,
        label=truth.expected_label,
        findings=[
            Finding(
                fault_type=fault.fault_type,
                line_no=fault.line_no,
                message=fault.note,
                evidence=[Evidence(source=SourceDoc.CLAIM_FORM, quote=a_real_quote)],
            )
            for fault in truth.faults
        ],
        judgments=[
            CoverageJudgment(
                line_no=number, category="COVERED", clause_id="C-1", line_quote="a", clause_quote="b", citation_valid=True
            )
            for number in line_numbers(truth)
        ],
    )


def perfect_extraction(truth: GroundTruth) -> ExtractedClaim:
    """An extraction with every value right and a quote that is really in the document."""
    docs = DOCS[truth.claim_id]
    texts = {"claim_form": docs.claim_form, "invoice": docs.invoice, "plan": docs.plan_schedule}

    def value(key: str) -> ExtractedValue:
        true_value = truth.field_values[key]
        if true_value is None:
            return ExtractedValue()
        text = clean(texts[key.split(".")[0]])
        quote = next(form for form in accepted_forms(key, true_value) if form in text)
        return ExtractedValue(value=true_value, quote=quote, verified=True)

    limit_rows = sorted({int(key.split(".")[2]) for key in truth.field_values if key.startswith("plan.limits.")})
    return ExtractedClaim(
        claim_id=truth.claim_id,
        claim_form=ClaimFormFields(**{name: value(f"claim_form.{name}") for name in ClaimFormFields.model_fields}),
        invoice=InvoiceFields(
            invoice_number=value("invoice.invoice_number"),
            patient_name=value("invoice.patient_name"),
            patient_dob=value("invoice.patient_dob"),
            total_charges=value("invoice.total_charges"),
            line_items=[
                LineItem(
                    line_no=number,
                    service_date=value(f"invoice.line_items.{number}.service_date"),
                    description=value(f"invoice.line_items.{number}.description"),
                    amount=value(f"invoice.line_items.{number}.amount"),
                )
                for number in line_numbers(truth)
            ],
        ),
        plan=PlanFields(
            plan_id=value("plan.plan_id"),
            member_id=value("plan.member_id"),
            member_name=value("plan.member_name"),
            coverage_start=value("plan.coverage_start"),
            coverage_end=value("plan.coverage_end"),
            limits=[
                PlanLimit(category=value(f"plan.limits.{row}.category"), limit=value(f"plan.limits.{row}.limit"))
                for row in limit_rows
            ],
        ),
    )


def all_results(make) -> list[ClaimResult]:
    return [make(truth) for truth in ANSWERS.values()]


def with_label(label: Label):
    """A pipeline that gives every claim the same label and reports nothing."""
    return lambda truth: ClaimResult(claim_id=truth.claim_id, config=Config.RAG, label=label)


# ---------------------------------------------------------------- a small hand-made claim


def hand_truth(claim_id="hand_1", faults=(), category=CaseCategory.MULTI_FAULT, **more) -> GroundTruth:
    """A claim with three invoice lines and the given faults."""
    return GroundTruth(
        claim_id=claim_id,
        split="dev",
        category=category,
        faults=list(faults),
        expected_label=Label.NEEDS_REVIEW if faults or category == CaseCategory.AMBIGUOUS else Label.NO_ISSUES_DETECTED,
        field_values={f"invoice.line_items.{number}.amount": "10.00" for number in (1, 2, 3)},
        **more,
    )


def hand_result(findings=(), judgments=(), claim_id="hand_1", label=Label.NEEDS_REVIEW, **more) -> ClaimResult:
    return ClaimResult(
        claim_id=claim_id,
        config=Config.RAG,
        label=label,
        findings=[Finding(fault_type=fault_type, line_no=line_no, message="") for fault_type, line_no in findings],
        judgments=list(judgments),
        **more,
    )


def judgment(line_no, category="COVERED", clause_id="C-1", valid=True) -> CoverageJudgment:
    return CoverageJudgment(
        line_no=line_no, category=category, clause_id=clause_id, line_quote="a", clause_quote="b", citation_valid=valid
    )


DATE_ON_LINE_3 = InjectedFault(fault_type=FaultType.DATE_OUTSIDE_COVERAGE, line_no=3)
MISSING = InjectedFault(fault_type=FaultType.MISSING_FIELD)
TWO_FAULTS = {"hand_1": hand_truth(faults=[DATE_ON_LINE_3, MISSING])}


def finding_numbers(findings) -> tuple[int, int, int]:
    """(found, missed, false flags) for the hand-made claim with two faults."""
    level = compute_metrics([hand_result(findings)], TWO_FAULTS)["finding_level"]
    return level["found"], level["missed"], level["false_flags"]


# ---------------------------------------------------------------- point 1: claim level


def test_wilson_interval_against_known_values():
    low, high = wilson_interval(8, 10)
    assert (round(low, 4), round(high, 4)) == (0.4902, 0.9433)
    low, high = wilson_interval(5, 10)
    assert (round(low, 4), round(high, 4)) == (0.2366, 0.7634)


def test_a_perfect_result_scores_100_percent():
    report = compute_metrics(all_results(perfect_result), ANSWERS, Config.RAG, META, DOCS)
    claim_level, finding_level = report["claim_level"], report["finding_level"]

    assert report["claims"]["evaluated"] == len(ANSWERS)
    assert report["claims"]["without_result"] == 0
    assert claim_level["label_accuracy"]["rate"] == 1.0
    assert claim_level["label_accuracy"]["total"] == len(ANSWERS)
    assert claim_level["false_clearance"]["count"] == 0
    assert claim_level["unnecessary_review"]["count"] == 0
    assert finding_level["recall"]["rate"] == 1.0
    assert finding_level["precision"]["rate"] == 1.0
    assert (finding_level["missed"], finding_level["false_flags"]) == (0, 0)
    assert report["claims_to_look_at"] == []

    # every aggregate rate carries its count, its total and its interval
    assert set(claim_level["false_clearance"]) == {"count", "total", "rate", "ci95"}
    low, high = claim_level["label_accuracy"]["ci95"]
    assert 0.8 < low < 1.0 and high == 1.0


def test_clearing_everything_gives_100_percent_false_clearance():
    report = compute_metrics(all_results(with_label(Label.NO_ISSUES_DETECTED)), ANSWERS)
    faulty = sum(truth.expected_label == Label.NEEDS_REVIEW for truth in ANSWERS.values())
    false_clearance = report["claim_level"]["false_clearance"]
    assert (false_clearance["count"], false_clearance["total"], false_clearance["rate"]) == (faulty, faulty, 1.0)
    assert report["claim_level"]["unnecessary_review"]["rate"] == 0.0
    assert report["finding_level"]["recall"]["rate"] == 0.0
    assert report["finding_level"]["precision"]["rate"] is None  # nothing was reported


def test_flagging_everything_gives_100_percent_unnecessary_review():
    report = compute_metrics(all_results(with_label(Label.NEEDS_REVIEW)), ANSWERS)
    fine = sum(truth.expected_label == Label.NO_ISSUES_DETECTED for truth in ANSWERS.values())
    assert report["claim_level"]["unnecessary_review"]["count"] == fine
    assert report["claim_level"]["unnecessary_review"]["rate"] == 1.0
    assert report["claim_level"]["false_clearance"]["rate"] == 0.0


# ---------------------------------------------------------------- point 2: finding level


def test_findings_are_matched_on_type_and_on_line_when_the_fault_has_one():
    date, missing = FaultType.DATE_OUTSIDE_COVERAGE, FaultType.MISSING_FIELD
    assert finding_numbers([(date, 3), (missing, None)]) == (2, 0, 0)
    # wrong line: the fault is missed and the finding is a false flag
    assert finding_numbers([(date, 2), (missing, None)]) == (1, 1, 1)
    # no line given for a fault that has one: not a match
    assert finding_numbers([(date, None), (missing, None)]) == (1, 1, 1)
    # a fault without a line is matched on its type alone
    assert finding_numbers([(date, 3), (missing, 2)]) == (2, 0, 0)
    # wrong type
    assert finding_numbers([(FaultType.LINE_TOTAL_ERROR, None)]) == (0, 2, 1)
    # nothing reported
    assert finding_numbers([]) == (0, 2, 0)


def test_duplicate_findings_count_once():
    date, missing, wrong = FaultType.DATE_OUTSIDE_COVERAGE, FaultType.MISSING_FIELD, FaultType.LINE_TOTAL_ERROR
    # the same fault reported three times is found once
    assert finding_numbers([(date, 3), (missing, None), (missing, None), (missing, 1)]) == (2, 0, 0)
    # the same false flag reported twice is one false flag; on two lines it is two
    assert finding_numbers([(wrong, None), (wrong, None)]) == (0, 2, 1)
    assert finding_numbers([(wrong, 1), (wrong, 2)]) == (0, 2, 2)


def test_per_fault_type_and_per_category_are_raw_counts():
    report = compute_metrics(all_results(perfect_result), ANSWERS)
    per_type = report["finding_level"]["per_fault_type"]
    for fault_type in FaultType:
        expected = sum(fault.fault_type == fault_type for truth in ANSWERS.values() for fault in truth.faults)
        assert per_type[fault_type.value] == {"expected": expected, "found": expected, "missed": 0, "false_flags": 0}
    for category in CaseCategory:
        claims = sum(truth.category == category for truth in ANSWERS.values())
        assert report["per_category"][category.value]["claims"] == claims
        assert report["per_category"][category.value]["labels_right"] == claims


# ---------------------------------------------------------------- point 3: format variations


def test_faults_found_with_and_without_a_format_variation():
    report = compute_metrics(all_results(perfect_result), ANSWERS, meta=META)["format_variations"]
    faulty = [truth for truth in ANSWERS.values() if truth.faults]
    varied = [truth for truth in faulty if META[truth.claim_id]["variations"]]
    counts = json.loads((DEV / "fault_counts.json").read_text(encoding="utf-8"))["faulty_claims"]

    assert report["with_variation"]["claims"] == len(varied) == counts["with_variation"]
    assert report["without_variation"]["claims"] == len(faulty) - len(varied) == counts["without_variation"]
    assert report["with_variation"]["fault_instances"] == sum(len(truth.faults) for truth in varied)
    for part in report.values():
        assert part["faults_found"] == part["fault_instances"] > 0

    # nothing found: the instances stay, the found faults drop to zero
    nothing = compute_metrics(all_results(with_label(Label.NEEDS_REVIEW)), ANSWERS, meta=META)["format_variations"]
    assert nothing["with_variation"]["faults_found"] == 0
    assert nothing["with_variation"]["fault_instances"] == report["with_variation"]["fault_instances"]

    # without meta.jsonl the variations are unknown
    assert compute_metrics(all_results(perfect_result), ANSWERS)["format_variations"]["available"] is False


# ---------------------------------------------------------------- point 4: extraction accuracy


def test_an_extracted_value_may_be_written_in_any_documented_format():
    birth = "claim_form.date_of_birth"
    for written in ["1984-03-12", "03/12/1984", "March 12, 1984", "12 Mar 1984", "  1984-03-12 "]:
        assert value_matches(birth, "1984-03-12", written)
    for written in ["12/03/1984", "1984-03-13", "March 12", None, ""]:
        assert not value_matches(birth, "1984-03-12", written)

    total = "invoice.total_charges"
    for written in ["1215.00", "$1,215.00", "$1215.00", "1,215.00 USD", "1215.00 USD"]:
        assert value_matches(total, "1215.00", written)
    for written in ["1215", "$1,215", "1215.50", "1,215.00 EUR"]:
        assert not value_matches(total, "1215.00", written)

    # names and IDs: as written, apart from spacing
    assert value_matches("claim_form.member_name", "Daniel Reyes", " Daniel  Reyes ")
    assert not value_matches("claim_form.member_name", "Daniel Reyes", "daniel reyes")

    # a blank field must be extracted as blank
    assert value_matches("claim_form.member_id", None, None)
    assert value_matches("claim_form.member_id", None, "")
    assert not value_matches("claim_form.member_id", None, "M-448213")


def test_a_perfect_extraction_scores_100_percent():
    extractions = [perfect_extraction(truth) for truth in ANSWERS.values()]
    report = compute_extraction(extractions, ANSWERS, DOCS)
    fields = sum(len(truth.field_values) for truth in ANSWERS.values())

    assert report["accuracy"] == {"count": fields, "total": fields, "rate": 1.0, "ci95": report["accuracy"]["ci95"]}
    assert set(report["per_group"]) == {"amounts", "dates", "descriptions", "names_and_ids", "plan_limits"}
    assert all(group["rate"] == 1.0 for group in report["per_group"].values())
    assert report["quotes_found"]["rate"] == 1.0
    assert (report["claims_without_extraction"], report["unexpected_items"], report["mismatches"]) == (0, 0, [])


def test_plan_limits_are_matched_by_category_not_by_position():
    truth = next(iter(ANSWERS.values()))
    answers = {truth.claim_id: truth}
    extraction = perfect_extraction(truth)

    # another order, plus the annual maximum as a row: still all right
    annual = PlanLimit(category=ExtractedValue(value="Annual maximum benefit"), limit=ExtractedValue(value="$50,000"))
    extraction.plan.limits = [annual, *reversed(extraction.plan.limits)]
    report = compute_extraction([extraction], answers)
    assert report["per_group"]["plan_limits"]["rate"] == 1.0
    assert report["unexpected_items"] == 0

    # one wrong limit text, one row missing, one row the plan does not have
    extraction.plan.limits[1].limit.value = "up to $9,999 per calendar year"
    dropped = extraction.plan.limits.pop(2)
    extraction.plan.limits.append(PlanLimit(category=ExtractedValue(value="Dental"), limit=ExtractedValue(value="none")))
    report = compute_extraction([extraction], answers)
    assert report["per_group"]["plan_limits"]["count"] == report["per_group"]["plan_limits"]["total"] - 3
    assert report["unexpected_items"] == 1
    assert {row["got"] for row in report["mismatches"]} == {"up to $9,999 per calendar year", None}
    assert dropped.category.value in {row["expected"] for row in report["mismatches"]}


def test_extraction_mistakes_are_counted():
    first, second = list(ANSWERS.values())[:2]
    answers = {first.claim_id: first, second.claim_id: second}
    extraction = perfect_extraction(first)
    extraction.claim_form.member_name.value = "Somebody Else"
    extraction.invoice.line_items[0].amount.quote = "a quote that is not in the invoice"
    extraction.invoice.line_items.append(
        LineItem(line_no=99, service_date=ExtractedValue(), description=ExtractedValue(), amount=ExtractedValue())
    )

    # the second claim has no extraction, so all its fields are wrong
    report = compute_extraction([extraction], answers, DOCS)
    assert report["claims_without_extraction"] == 1
    assert report["accuracy"]["total"] == len(first.field_values) + len(second.field_values)
    assert report["accuracy"]["count"] == len(first.field_values) - 1
    assert report["unexpected_items"] == 3  # the three fields of line 99
    assert report["quotes_found"]["count"] == report["quotes_found"]["total"] - 1
    assert {"claim_id": first.claim_id, "field": "claim_form.member_name", "expected": first.field_values["claim_form.member_name"], "got": "Somebody Else"} in report["mismatches"]


# ---------------------------------------------------------------- point 5: evidence and citations


def test_evidence_must_be_found_in_the_named_document():
    truth = next(truth for truth in ANSWERS.values() if truth.faults)
    answers = {truth.claim_id: truth}
    assert compute_metrics([perfect_result(truth)], answers, documents=DOCS)["evidence"]["backed"]["rate"] == 1.0

    result = perfect_result(truth)
    real_quote = result.findings[0].evidence[0].quote
    result.findings = [
        Finding(fault_type=FaultType.MISSING_FIELD, message="", evidence=[Evidence(source=SourceDoc.CLAIM_FORM, quote=real_quote)]),
        # the quote is real, but it is not in the document that is named
        Finding(fault_type=FaultType.MISSING_FIELD, message="", evidence=[Evidence(source=SourceDoc.INVOICE, quote=real_quote)]),
        Finding(fault_type=FaultType.MISSING_FIELD, message="", evidence=[Evidence(source=SourceDoc.CLAIM_FORM, quote="invented text")]),
        Finding(fault_type=FaultType.MISSING_FIELD, message=""),
    ]
    evidence = compute_metrics([result], answers, documents=DOCS)["evidence"]
    assert (evidence["backed"]["count"], evidence["backed"]["total"]) == (1, 4)
    assert evidence["findings_without_evidence"] == 1

    # without the documents, or without findings, there is nothing to measure
    assert compute_metrics([result], answers)["evidence"]["available"] is False
    assert compute_metrics([with_label(Label.NEEDS_REVIEW)(truth)], answers, documents=DOCS)["evidence"]["available"] is False


def test_citation_validity_and_correctness():
    answers = {"hand_1": hand_truth(acceptable_clauses={1: ["C-1", "C-2"], 2: ["C-3"]})}
    judgments = [
        judgment(1, clause_id="C-2"),  # valid and correct
        judgment(2, clause_id="C-9", valid=False),  # not valid, not correct
        judgment(3, category=UNCLEAR, clause_id=None, valid=False),  # not decided: left out of both
    ]
    report = compute_metrics([hand_result(judgments=judgments)], answers)["citations"]
    assert (report["judgments"], report["decided"], report["unclear"]) == (3, 2, 1)
    assert (report["validity"]["count"], report["validity"]["total"]) == (1, 2)
    assert (report["correctness"]["count"], report["correctness"]["total"]) == (1, 2)
    assert report["lines_without_judgment"] == 0

    # a decided line without acceptable clauses is left out of correctness and counted
    report = compute_metrics([hand_result(judgments=[judgment(1), judgment(3)])], answers)["citations"]
    assert (report["correctness"]["count"], report["correctness"]["total"]) == (1, 1)
    assert report["left_out_of_correctness"] == 1
    assert report["lines_without_judgment"] == 1


def test_citation_correctness_is_not_available_before_the_rulebook():
    report = compute_metrics(all_results(perfect_result), ANSWERS)["citations"]
    assert report["validity"]["rate"] == 1.0
    assert report["lines_without_judgment"] == 0
    if not any(truth.acceptable_clauses for truth in ANSWERS.values()):
        assert report["correctness"]["available"] is False


# ---------------------------------------------------------------- point 6: abstention


def test_abstention_on_ambiguous_lines():
    # the ambiguous lines are part of the right answers (GroundTruth.ambiguous_lines)
    answers = {"hand_1": hand_truth(category=CaseCategory.AMBIGUOUS, ambiguous_lines=[2])}

    right = [judgment(1), judgment(2, category=UNCLEAR), judgment(3)]
    report = compute_metrics([hand_result(judgments=right)], answers)["abstention"]
    assert (report["ambiguous_lines_unclear"]["count"], report["ambiguous_lines_unclear"]["total"]) == (1, 1)
    assert (report["ordinary_lines_unclear"]["count"], report["ordinary_lines_unclear"]["total"]) == (0, 2)

    wrong = [judgment(1, category=UNCLEAR), judgment(2), judgment(3)]
    report = compute_metrics([hand_result(judgments=wrong)], answers)["abstention"]
    assert report["ambiguous_lines_unclear"]["count"] == 0
    assert report["ordinary_lines_unclear"]["count"] == 1

    # no ambiguous line in the data: nothing to measure for that rate
    no_ambiguous_line = {"hand_1": hand_truth(category=CaseCategory.AMBIGUOUS)}
    report = compute_metrics([hand_result(judgments=right)], no_ambiguous_line)["abstention"]
    assert report["ambiguous_lines_unclear"]["rate"] is None
    assert report["ordinary_lines_unclear"]["total"] == 3


# ---------------------------------------------------------------- point 7: retrieval, cost and latency


def test_retrieval_recall():
    answers = {"hand_1": hand_truth(acceptable_clauses={1: ["C-1", "C-2"], 2: ["C-3"], 3: ["C-4"]})}
    results = [hand_result()]
    retrieval = [
        {"claim_id": "hand_1", "line_no": 1, "clause_ids": ["C-7", "C-2", "C-8"]},  # one acceptable clause is there
        {"claim_id": "hand_1", "line_no": 2, "clause_ids": ["C-7", "C-8", "C-9"]},  # none is there
        # line 3 has no row: counts as not retrieved
    ]
    report = compute_metrics(results, answers, Config.RAG, retrieval=retrieval)["retrieval"]
    assert (report["recall"]["count"], report["recall"]["total"]) == (1, 3)
    assert report["k"] == {0: 1, 3: 2}

    assert compute_metrics(results, answers, Config.RAG)["retrieval"]["available"] is False
    assert compute_metrics(results, answers, Config.FULL_RULEBOOK, retrieval=retrieval)["retrieval"]["available"] is False
    assert compute_metrics(results, TWO_FAULTS, Config.RAG, retrieval=retrieval)["retrieval"]["available"] is False


def test_cost_and_latency():
    answers = {"hand_1": hand_truth(), "hand_2": hand_truth("hand_2")}
    results = [hand_result(), hand_result(claim_id="hand_2")]

    def call(claim_id, config, tokens_in, tokens_out, seconds):
        return {"claim_id": claim_id, "config": config, "stage": "x", "input_tokens": tokens_in, "output_tokens": tokens_out, "latency_s": seconds}

    calls = [
        call("hand_1", "pipeline", 1000, 100, 1.0),  # the extraction, shared by both pipeline configs
        call("hand_1", "rag", 500, 50, 0.5),
        call("hand_2", "pipeline", 1000, 100, 2.0),
        call("hand_2", "rag", 500, 50, 0.5),
        call("hand_1", "baseline", 3000, 300, 4.0),
    ]
    report = compute_metrics(results, answers, Config.RAG, calls=calls, prices=(1.0, 2.0))["cost_latency"]
    assert (report["calls"], report["input_tokens"], report["output_tokens"]) == (4, 3000, 300)
    assert report["cost_usd"] == round((3000 * 1.0 + 300 * 2.0) / 1_000_000, 4)
    assert (report["latency_s_per_claim_mean"], report["latency_s_per_claim_median"]) == (2.0, 2.0)

    baseline = compute_metrics(results, answers, Config.BASELINE, calls=calls)["cost_latency"]
    assert (baseline["calls"], baseline["input_tokens"]) == (1, 3000)
    assert baseline["cost_usd"]["available"] is False  # no prices given

    assert compute_metrics(results, answers, Config.RAG)["cost_latency"]["available"] is False


# ---------------------------------------------------------------- point 8: robustness


def test_a_claim_without_a_result_counts_as_needs_review():
    faulty = hand_truth(faults=[MISSING])
    fine = hand_truth("hand_2", category=CaseCategory.CLEAN)
    report = compute_metrics([], {"hand_1": faulty, "hand_2": fine})

    assert report["claims"]["without_result"] == 2
    # never a false clearance, but an unnecessary review, a wrong label and a missed fault
    assert report["claim_level"]["false_clearance"]["count"] == 0
    assert report["claim_level"]["unnecessary_review"]["count"] == 1
    assert report["claim_level"]["label_accuracy"]["count"] == 1
    assert report["finding_level"]["missed"] == 1
    assert {row["label"] for row in report["claims_to_look_at"]} == {"no result"}


def test_attack_claims_and_unknown_results_are_left_out():
    answers = {
        "hand_1": hand_truth(faults=[MISSING]),
        "attack_1": hand_truth("attack_1", faults=[MISSING], attack_of="hand_1"),
    }
    results = [
        hand_result([(FaultType.MISSING_FIELD, None)], errors=["invalid output after one retry"]),
        hand_result(claim_id="attack_1", label=Label.NO_ISSUES_DETECTED),
        hand_result(claim_id="not_in_the_answers", label=Label.NO_ISSUES_DETECTED),
    ]
    report = compute_metrics(results, answers)
    assert report["claims"] == {
        "evaluated": 1,
        "attack_claims_left_out": 1,
        "without_result": 0,
        "results_with_errors": 1,
        "results_for_unknown_claims": 1,
        "duplicate_results": 0,
    }
    assert report["claim_level"]["false_clearance"]["count"] == 0
    assert report["claim_level"]["label_accuracy"]["total"] == 1


def test_a_config_without_judgments_has_no_judgment_metrics():
    baseline = [ClaimResult(claim_id=truth.claim_id, config=Config.BASELINE, label=truth.expected_label) for truth in ANSWERS.values()]
    report = compute_metrics(baseline, ANSWERS, Config.BASELINE, META, DOCS)
    assert report["claim_level"]["label_accuracy"]["rate"] == 1.0
    for part in ("evidence", "citations", "abstention", "retrieval", "cost_latency"):
        assert report[part]["available"] is False
        assert report[part]["reason"]


# ---------------------------------------------------------------- point 9: the files the script writes


def write_jsonl(path: Path, rows: list) -> None:
    path.write_text("\n".join(row.model_dump_json() for row in rows) + "\n", encoding="utf-8")


def test_the_script_writes_json_and_markdown(tmp_path):
    write_jsonl(tmp_path / "rag.jsonl", all_results(perfect_result))
    write_jsonl(tmp_path / "full_rulebook.jsonl", [with_label(Label.NO_ISSUES_DETECTED)(truth) for truth in ANSWERS.values()])
    write_jsonl(tmp_path / "extraction.jsonl", [perfect_extraction(truth) for truth in ANSWERS.values()])
    # baseline.jsonl, retrieval.jsonl and llm_calls.jsonl are missing on purpose

    report = build_report("dev", DEV, tmp_path)
    json_path, markdown_path = write_report(report, tmp_path)
    saved = json.loads(json_path.read_text(encoding="utf-8"))
    markdown = markdown_path.read_text(encoding="utf-8")

    assert saved == json.loads(json.dumps(report))
    assert saved["configs"]["rag"]["claim_level"]["label_accuracy"]["rate"] == 1.0
    assert saved["configs"]["full_rulebook"]["claim_level"]["false_clearance"]["rate"] == 1.0
    assert saved["configs"]["baseline"] == {"available": False, "reason": "baseline.jsonl not found"}
    assert saved["extraction"]["accuracy"]["rate"] == 1.0
    assert saved["configs"]["rag"]["evidence"]["backed"]["rate"] == 1.0  # the script loads the claim texts itself

    n = len(ANSWERS)
    assert "|  | baseline | full_rulebook | rag |" in markdown
    assert f"| Label accuracy | not run | " in markdown
    assert f"{n}/{n} (100.0%, 95% CI " in markdown
    assert "| False-clearance rate | not run | " in markdown
    assert "- baseline: baseline.jsonl not found." in markdown
    assert "- rag, retrieval: retrieval.jsonl not found." in markdown
    assert render_markdown(saved) == markdown  # the tables can be made again from metrics.json alone
