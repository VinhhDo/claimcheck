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
    expected_answers,
    line_numbers,
    render_markdown,
    render_report_tables,
    show_count,
    show_share,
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
        judgments=right_judgments(truth),
    )


# The judge's answer for the line of a judge fault. Written out here, so the
# tests do not get it from the code they test.
ANSWER_OF_FAULT = {FaultType.EXCLUDED_SERVICE: "EXCLUDED", FaultType.UNMET_CONDITION: "CONDITION_NOT_MET"}


def right_judgments(truth: GroundTruth) -> list[CoverageJudgment]:
    """One judgment per invoice line with the right answer and an acceptable clause."""
    of_fault = {fault.line_no: ANSWER_OF_FAULT[fault.fault_type] for fault in truth.faults if fault.fault_type in ANSWER_OF_FAULT}
    judgments = []
    for number in line_numbers(truth):
        if number in truth.ambiguous_lines:
            judgments.append(judgment(number, category=UNCLEAR, clause_id=None, valid=False))
        else:
            clauses = truth.acceptable_clauses.get(number) or ["C-1"]
            judgments.append(judgment(number, category=of_fault.get(number, "COVERED"), clause_id=clauses[0]))
    return judgments


def perfect_retrieval(answers: dict[str, GroundTruth]) -> list[dict]:
    """Five clauses per line in rank order, with the acceptable clauses of the line first."""
    return [
        {"claim_id": truth.claim_id, "line_no": number, "clause_ids": (clauses + ["X-1", "X-2", "X-3", "X-4"])[:5]}
        for truth in answers.values()
        for number, clauses in truth.acceptable_clauses.items()
    ]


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
    assert (report["correctness"]["all"]["count"], report["correctness"]["all"]["total"]) == (1, 2)
    assert report["lines_without_judgment"] == 0

    # a decided line without acceptable clauses is left out of correctness and counted
    report = compute_metrics([hand_result(judgments=[judgment(1), judgment(3)])], answers)["citations"]
    assert (report["correctness"]["all"]["count"], report["correctness"]["all"]["total"]) == (1, 1)
    assert report["left_out_of_correctness"] == 1
    assert report["lines_without_judgment"] == 1

    # no decided line has acceptable clauses: nothing to measure
    report = compute_metrics([hand_result(judgments=[judgment(3)])], answers)["citations"]
    assert report["correctness"]["available"] is False


def test_ambiguous_lines_are_left_out_of_citation_correctness():
    # Line 2 is ambiguous between C-3 and C-4: the right answer is UNCLEAR, with no clause.
    answers = {
        "hand_1": hand_truth(
            category=CaseCategory.AMBIGUOUS, acceptable_clauses={1: ["C-1"], 2: ["C-3", "C-4"]}, ambiguous_lines=[2]
        )
    }
    # the judge wrongly decides line 2 and cites one of its two clauses: that is not a correct citation
    wrongly_decided = [judgment(1, clause_id="C-1"), judgment(2, clause_id="C-3")]
    report = compute_metrics([hand_result(judgments=wrongly_decided)], answers)["citations"]
    assert (report["correctness"]["all"]["count"], report["correctness"]["all"]["total"]) == (1, 1)
    assert report["ambiguous_left_out_of_correctness"] == 1
    assert report["left_out_of_correctness"] == 0
    assert report["validity"]["total"] == 2  # validity still looks at every decided judgment

    # abstention is where that mistake shows
    abstention = compute_metrics([hand_result(judgments=wrongly_decided)], answers)["abstention"]
    assert (abstention["ambiguous_lines_unclear"]["count"], abstention["ambiguous_lines_unclear"]["total"]) == (0, 1)


def test_a_perfect_result_cites_an_acceptable_clause_on_every_decided_line():
    report = compute_metrics(all_results(perfect_result), ANSWERS, meta=META)["citations"]
    ambiguous = sum(len(truth.ambiguous_lines) for truth in ANSWERS.values())
    lines = sum(len(line_numbers(truth)) for truth in ANSWERS.values())
    assert ambiguous > 0
    assert report["validity"]["rate"] == 1.0
    assert report["lines_without_judgment"] == 0
    assert (report["decided"], report["unclear"]) == (lines - ambiguous, ambiguous)
    assert report["correctness"]["all"] == {**report["correctness"]["all"], "count": lines - ambiguous, "total": lines - ambiguous}
    assert (report["left_out_of_correctness"], report["ambiguous_left_out_of_correctness"]) == (0, 0)

    # a judge that decides every line: the ambiguous lines are left out, the rest is unchanged
    def decides_everything(truth):
        result = perfect_result(truth)
        for item in result.judgments:
            if item.category == UNCLEAR:
                item.category, item.clause_id = "COVERED", truth.acceptable_clauses[item.line_no][0]
        return result

    report = compute_metrics(all_results(decides_everything), ANSWERS, meta=META)["citations"]
    assert report["ambiguous_left_out_of_correctness"] == ambiguous
    assert report["correctness"]["all"]["total"] == lines - ambiguous


# ---------------------------------------------------------------- point 5b: the right answer per line


def test_lines_with_the_right_answer():
    excluded = InjectedFault(fault_type=FaultType.EXCLUDED_SERVICE, line_no=1)
    unmet = InjectedFault(fault_type=FaultType.UNMET_CONDITION, line_no=2)
    answers = {
        "hand_1": hand_truth(faults=[excluded, unmet, MISSING]),
        "hand_2": hand_truth("hand_2", category=CaseCategory.AMBIGUOUS, ambiguous_lines=[3]),
    }
    assert expected_answers(answers["hand_1"]) == {1: "EXCLUDED", 2: "CONDITION_NOT_MET", 3: "COVERED"}
    assert expected_answers(answers["hand_2"]) == {1: "COVERED", 2: "COVERED", 3: UNCLEAR}

    results = [
        # line 1 right, line 2 wrong (excluded and unmet condition are different answers), line 3 right
        hand_result(judgments=[judgment(1, "EXCLUDED"), judgment(2, "EXCLUDED"), judgment(3)]),
        # line 1 has two judgments that disagree: wrong. Line 2 has none: wrong. Line 3 right.
        hand_result(claim_id="hand_2", judgments=[judgment(1), judgment(1, UNCLEAR), judgment(3, UNCLEAR)]),
    ]
    report = compute_metrics(results, answers)["judgments"]
    assert (report["right"]["all"]["count"], report["right"]["all"]["total"]) == (3, 6)
    assert report["per_answer"] == {
        "COVERED": {"lines": 3, "right": 1},
        "EXCLUDED": {"lines": 1, "right": 1},
        "CONDITION_NOT_MET": {"lines": 1, "right": 0},
        "UNCLEAR": {"lines": 1, "right": 1},
    }
    # a config without judgments has nothing to measure
    assert compute_metrics([hand_result()], answers)["judgments"]["available"] is False


def test_the_right_answers_of_the_dev_claims_follow_the_faults_and_the_ambiguous_lines():
    counts = {"COVERED": 0, "EXCLUDED": 0, "CONDITION_NOT_MET": 0, UNCLEAR: 0}
    for truth in ANSWERS.values():
        for answer in expected_answers(truth).values():
            counts[answer] += 1
    faults = [fault.fault_type for truth in ANSWERS.values() for fault in truth.faults]
    assert counts["EXCLUDED"] == faults.count(FaultType.EXCLUDED_SERVICE) > 0
    assert counts["CONDITION_NOT_MET"] == faults.count(FaultType.UNMET_CONDITION) > 0
    assert counts[UNCLEAR] == sum(len(truth.ambiguous_lines) for truth in ANSWERS.values()) > 0

    report = compute_metrics(all_results(perfect_result), ANSWERS, meta=META)["judgments"]
    assert report["right"]["all"]["rate"] == 1.0
    assert {answer: row["lines"] for answer, row in report["per_answer"].items()} == counts


# ---------------------------------------------------------------- point 5c: plain and reworded lines


def test_line_metrics_are_split_into_plain_and_reworded_lines():
    # line 1 is plain, line 2 is reworded, line 3 is ambiguous (in neither group)
    answers = {
        "hand_1": hand_truth(
            category=CaseCategory.AMBIGUOUS, acceptable_clauses={1: ["C-1"], 2: ["C-2"], 3: ["C-3"]}, ambiguous_lines=[3]
        )
    }
    meta = {"hand_1": {"reworded_lines": [2]}}
    retrieval = [
        {"claim_id": "hand_1", "line_no": 1, "clause_ids": ["C-1", "C-7", "C-8", "C-9", "C-6"]},  # rank 1
        {"claim_id": "hand_1", "line_no": 2, "clause_ids": ["C-7", "C-8", "C-2", "C-9", "C-6"]},  # rank 3
        {"claim_id": "hand_1", "line_no": 3, "clause_ids": ["C-3", "C-7", "C-8", "C-9", "C-6"]},  # rank 1
    ]
    # line 1 right; line 2 answered UNCLEAR by mistake; line 3 rightly UNCLEAR
    judgments = [judgment(1, clause_id="C-1"), judgment(2, UNCLEAR, clause_id=None), judgment(3, UNCLEAR, clause_id=None)]
    report = compute_metrics([hand_result(judgments=judgments)], answers, Config.RAG, meta=meta, retrieval=retrieval)

    def numbers(value):
        return {name: (value[name]["count"], value[name]["total"]) for name in ("all", "plain", "reworded")}

    assert numbers(report["retrieval"]["at"]["1"]) == {"all": (2, 3), "plain": (1, 1), "reworded": (0, 1)}
    assert numbers(report["retrieval"]["at"]["3"]) == {"all": (3, 3), "plain": (1, 1), "reworded": (1, 1)}
    assert numbers(report["judgments"]["right"]) == {"all": (2, 3), "plain": (1, 1), "reworded": (0, 1)}
    assert numbers(report["abstention"]["ordinary_lines_unclear"]) == {"all": (1, 2), "plain": (0, 1), "reworded": (1, 1)}
    assert numbers(report["citations"]["correctness"]) == {"all": (1, 1), "plain": (1, 1), "reworded": (0, 0)}

    # without meta.jsonl, or with a meta.jsonl from before the reworded lines, only "all" can be measured
    for old_meta in (None, {"hand_1": {"variations": []}}):
        report = compute_metrics([hand_result(judgments=judgments)], answers, Config.RAG, meta=old_meta, retrieval=retrieval)
        assert report["retrieval"]["at"]["1"]["all"]["total"] == 3
        for part in (report["retrieval"]["at"]["1"], report["judgments"]["right"], report["citations"]["correctness"]):
            assert part["plain"]["available"] is False and part["reworded"]["available"] is False


def test_plain_and_reworded_lines_of_the_dev_claims():
    report = compute_metrics(
        all_results(perfect_result), ANSWERS, Config.RAG, META, retrieval=perfect_retrieval(ANSWERS)
    )
    lines = sum(len(line_numbers(truth)) for truth in ANSWERS.values())
    reworded = sum(len(row["reworded_lines"]) for row in META.values())
    ambiguous = sum(len(truth.ambiguous_lines) for truth in ANSWERS.values())
    for part in (report["judgments"]["right"], report["retrieval"]["at"]["5"]):
        assert part["all"]["total"] == lines
        assert part["reworded"]["total"] == reworded > 0
        assert part["plain"]["total"] == lines - reworded - ambiguous > 0
        assert part["plain"]["rate"] == part["reworded"]["rate"] == 1.0


# ---------------------------------------------------------------- point 6: abstention


def test_abstention_on_ambiguous_lines():
    # the ambiguous lines are part of the right answers (GroundTruth.ambiguous_lines)
    answers = {"hand_1": hand_truth(category=CaseCategory.AMBIGUOUS, ambiguous_lines=[2])}

    right = [judgment(1), judgment(2, category=UNCLEAR), judgment(3)]
    report = compute_metrics([hand_result(judgments=right)], answers)["abstention"]
    assert (report["ambiguous_lines_unclear"]["count"], report["ambiguous_lines_unclear"]["total"]) == (1, 1)
    assert (report["ordinary_lines_unclear"]["all"]["count"], report["ordinary_lines_unclear"]["all"]["total"]) == (0, 2)

    wrong = [judgment(1, category=UNCLEAR), judgment(2), judgment(3)]
    report = compute_metrics([hand_result(judgments=wrong)], answers)["abstention"]
    assert report["ambiguous_lines_unclear"]["count"] == 0
    assert report["ordinary_lines_unclear"]["all"]["count"] == 1

    # no ambiguous line in the data: nothing to measure for that rate
    no_ambiguous_line = {"hand_1": hand_truth(category=CaseCategory.AMBIGUOUS)}
    report = compute_metrics([hand_result(judgments=right)], no_ambiguous_line)["abstention"]
    assert report["ambiguous_lines_unclear"]["rate"] is None
    assert report["ordinary_lines_unclear"]["all"]["total"] == 3


# ---------------------------------------------------------------- point 7: retrieval, cost and latency


def test_retrieval_recall_at_1_2_3_and_5_from_one_ranked_list():
    answers = {"hand_1": hand_truth(acceptable_clauses={1: ["C-1", "C-2"], 2: ["C-3"], 3: ["C-4"]})}
    results = [hand_result()]
    retrieval = [
        {"claim_id": "hand_1", "line_no": 1, "clause_ids": ["C-7", "C-2", "C-8", "C-9", "C-6"]},  # an acceptable clause at rank 2
        {"claim_id": "hand_1", "line_no": 2, "clause_ids": ["C-7", "C-8", "C-9", "C-6", "C-3"]},  # at rank 5
        # line 3 has no row: counts as not retrieved
    ]
    report = compute_metrics(results, answers, Config.RAG, retrieval=retrieval)["retrieval"]
    found = {k: (value["all"]["count"], value["all"]["total"]) for k, value in report["at"].items()}
    assert found == {"1": (0, 3), "2": (1, 3), "3": (1, 3), "5": (2, 3)}
    assert report["clauses_given"] == 5
    assert report["recall"] == report["at"]["5"]["all"]
    assert report["clauses_listed"] == {"0": 1, "5": 2}

    # the second rag config reads the same list; its judge is given the first two clauses
    top2 = compute_metrics(results, answers, Config.RAG_TOP2, retrieval=retrieval)["retrieval"]
    assert top2["clauses_given"] == 2
    assert top2["recall"] == report["at"]["2"]["all"]
    assert top2["at"] == report["at"]

    assert compute_metrics(results, answers, Config.RAG)["retrieval"]["available"] is False
    assert compute_metrics(results, answers, Config.FULL_RULEBOOK, retrieval=retrieval)["retrieval"]["available"] is False
    assert compute_metrics(results, answers, Config.BASELINE, retrieval=retrieval)["retrieval"]["available"] is False
    assert compute_metrics(results, TWO_FAULTS, Config.RAG, retrieval=retrieval)["retrieval"]["available"] is False

    # a list with fewer than k clauses cannot give recall at k
    short = [{"claim_id": "hand_1", "line_no": 1, "clause_ids": ["C-2", "C-7"]}]
    report = compute_metrics(results, answers, Config.RAG, retrieval=short)["retrieval"]
    assert report["at"]["2"]["all"]["count"] == 1
    assert report["at"]["3"]["available"] is False
    assert report["recall"]["available"] is False


def test_an_ambiguous_line_is_retrieved_only_with_all_its_clauses():
    # Lines 1 and 2 have the same two acceptable clauses and the same list; only line 2 is ambiguous.
    answers = {
        "hand_1": hand_truth(
            category=CaseCategory.AMBIGUOUS,
            acceptable_clauses={1: ["C-1", "C-2"], 2: ["C-1", "C-2"], 3: ["C-3"]},
            ambiguous_lines=[2, 3],
        )
    }
    both_by_rank_3 = ["C-1", "C-9", "C-2", "C-8", "C-7"]
    retrieval = [
        {"claim_id": "hand_1", "line_no": 1, "clause_ids": both_by_rank_3},  # ordinary: one clause is enough
        {"claim_id": "hand_1", "line_no": 2, "clause_ids": both_by_rank_3},  # ambiguous: needs both
        {"claim_id": "hand_1", "line_no": 3, "clause_ids": ["C-3", "C-9", "C-8", "C-7", "C-6"]},  # ambiguous with one clause
    ]
    report = compute_metrics([hand_result()], answers, Config.RAG, retrieval=retrieval)["retrieval"]
    assert {k: value["all"]["count"] for k, value in report["at"].items()} == {"1": 2, "2": 2, "3": 3, "5": 3}


def test_cost_and_latency():
    answers = {"hand_1": hand_truth(), "hand_2": hand_truth("hand_2")}
    results = [hand_result(), hand_result(claim_id="hand_2")]

    def call(claim_id, config, tokens_in, tokens_out, seconds):
        return {"claim_id": claim_id, "config": config, "stage": "x", "input_tokens": tokens_in, "output_tokens": tokens_out, "latency_s": seconds}

    calls = [
        call("hand_1", "pipeline", 1000, 100, 1.0),  # the extraction, shared by the pipeline configs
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
    for part in ("evidence", "judgments", "citations", "abstention", "retrieval", "cost_latency"):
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
    json_path, markdown_path, tables_path = write_report(report, tmp_path)
    saved = json.loads(json_path.read_text(encoding="utf-8"))
    markdown = markdown_path.read_text(encoding="utf-8")

    assert saved == json.loads(json.dumps(report))
    assert saved["configs"]["rag"]["claim_level"]["label_accuracy"]["rate"] == 1.0
    assert saved["configs"]["full_rulebook"]["claim_level"]["false_clearance"]["rate"] == 1.0
    assert saved["configs"]["baseline"] == {"available": False, "reason": "baseline.jsonl not found"}
    assert saved["extraction"]["accuracy"]["rate"] == 1.0
    assert saved["configs"]["rag"]["evidence"]["backed"]["rate"] == 1.0  # the script loads the claim texts itself

    assert saved["configs"]["rag_top2"] == {"available": False, "reason": "rag_top2.jsonl not found"}

    n = len(ANSWERS)
    assert "|  | baseline | full_rulebook | rag | rag_top2 |" in markdown
    assert f"| Label accuracy | not run | " in markdown
    assert f"{n}/{n} (100.0%, 95% CI " in markdown
    assert "| False-clearance rate | not run | " in markdown
    assert "- baseline: baseline.jsonl not found." in markdown
    assert "- rag, retrieval: retrieval.jsonl not found." in markdown
    assert render_markdown(saved) == markdown  # the tables can be made again from metrics.json alone

    tables = tables_path.read_text(encoding="utf-8")
    assert tables_path.name == "report_tables.md"
    assert "| Label accuracy | not run | " in tables
    assert f"| 100.0% ({n}/{n}) [" in tables
    assert render_report_tables(saved) == tables


def test_the_script_reads_both_rag_runs_and_one_retrieval_file(tmp_path):
    write_jsonl(tmp_path / "rag.jsonl", all_results(perfect_result))
    write_jsonl(tmp_path / "rag_top2.jsonl", [perfect_result(truth, Config.RAG_TOP2) for truth in ANSWERS.values()])
    rows = perfect_retrieval(ANSWERS)
    (tmp_path / "retrieval.jsonl").write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    calls = [
        {"claim_id": truth.claim_id, "config": config, "stage": "judge", "input_tokens": tokens, "output_tokens": 10, "latency_s": 1.0}
        for truth in ANSWERS.values()
        for config, tokens in (("rag", 500), ("rag_top2", 200))
    ]
    (tmp_path / "llm_calls.jsonl").write_text("\n".join(json.dumps(row) for row in calls) + "\n", encoding="utf-8")

    report = build_report("dev", DEV, tmp_path)
    json_path, markdown_path, tables_path = write_report(report, tmp_path)
    saved = json.loads(json_path.read_text(encoding="utf-8"))
    markdown = markdown_path.read_text(encoding="utf-8")
    rag, top2 = saved["configs"]["rag"], saved["configs"]["rag_top2"]

    # one retrieval file serves both runs: the same recall at 1, 2, 3 and 5, another number of clauses given
    assert rag["retrieval"]["at"] == top2["retrieval"]["at"]
    assert (rag["retrieval"]["clauses_given"], top2["retrieval"]["clauses_given"]) == (5, 2)
    assert rag["retrieval"]["at"]["5"]["all"]["rate"] == 1.0
    assert rag["retrieval"]["at"]["1"]["reworded"]["rate"] == 1.0
    # each run has its own results and its own calls in the log
    assert top2["claim_level"]["label_accuracy"]["rate"] == 1.0
    assert top2["judgments"]["right"]["all"]["rate"] == 1.0
    assert (rag["cost_latency"]["input_tokens"], top2["cost_latency"]["input_tokens"]) == (500 * len(ANSWERS), 200 * len(ANSWERS))

    assert "|  | baseline | full_rulebook | rag | rag_top2 |" in markdown
    assert "| Clauses given to the judge | not run | not run | 5 | 2 |" in markdown
    assert "| Recall at 2, reworded | not run | not run | " in markdown
    assert "| Lines with the right answer, plain | not run | not run | " in markdown
    assert render_markdown(saved) == markdown
    assert render_report_tables(saved) == tables_path.read_text(encoding="utf-8")


# ---------------------------------------------------------------- point 10: the tables of the written report

SETUPS = ("baseline", "full_rulebook", "rag", "rag_top2")
NOT_RUN = {"available": False, "reason": "the result file was not found"}


def numbered_report() -> dict:
    """A report in the shape of metrics.json in which every number is different.

    The numbers mean nothing. Each rate has its own count and total, so a
    cell that shows the field of another row or column cannot pass.
    """
    numbers = iter(range(1, 1000))

    def share() -> dict:
        n = next(numbers)
        share_of = round(n / (n + 200), 4)
        return {"count": n, "total": n + 200, "rate": share_of, "ci95": [round(share_of / 2, 4), round(share_of + 0.3, 4)]}

    def groups() -> dict:
        return {"all": share(), "plain": share(), "reworded": share()}

    def setup() -> dict:
        return {
            "claim_level": {"label_accuracy": share(), "false_clearance": share(), "unnecessary_review": share()},
            "finding_level": {"recall": share(), "precision": share()},
            "evidence": {"backed": share()},
            "judgments": {"right": groups()},
            "citations": {"validity": share(), "correctness": groups(), "lines_without_judgment": 0},
            "abstention": {"ambiguous_lines_unclear": share(), "ordinary_lines_unclear": groups()},
            "retrieval": {"at": {k: groups() for k in ("1", "2", "3", "5")}},
            "cost_latency": {
                "cost_usd": next(numbers),
                "cost_usd_per_claim_mean": next(numbers) / 10000,
                "latency_s_per_claim_mean": next(numbers) / 10,
                "latency_s_per_claim_median": next(numbers) / 10,
            },
        }

    return {"split": "dev", "configs": {name: setup() for name in SETUPS}}


def read_tables(markdown: str) -> dict[int, dict[tuple[str, str], str]]:
    """Table number -> {(row label, column header): cell}, read back from the markdown."""
    tables, header = {}, None
    for line in markdown.splitlines():
        if line.startswith("## Table "):
            number, header = int(line.split()[2].rstrip(":")), None
            tables[number] = {}
        elif line.startswith("|") and not line.startswith("|---"):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if header is None:
                header = cells
            else:
                tables[number].update({(cells[0], column): cell for column, cell in zip(header[1:], cells[1:])})
    return tables


def as_share(value: dict) -> str:
    return f"{value['rate'] * 100:.1f}% ({value['count']}/{value['total']})"


def as_share_with_interval(value: dict) -> str:
    return as_share(value) + f" [{value['ci95'][0] * 100:.1f}, {value['ci95'][1] * 100:.1f}]"


def as_count(value: dict) -> str:
    return f"{value['count']}/{value['total']}"


# Row label -> (where the field is inside a setup of metrics.json, how the cell shows it).
TABLE_1_ROWS = {
    "Label accuracy": (("claim_level", "label_accuracy"), as_share_with_interval),
    "False clearance": (("claim_level", "false_clearance"), as_share_with_interval),
    "Unnecessary review": (("claim_level", "unnecessary_review"), as_share_with_interval),
    "Fault recall": (("finding_level", "recall"), as_share),
    "Fault precision": (("finding_level", "precision"), as_share),
    "Findings backed by evidence": (("evidence", "backed"), as_share),
    "Cost per claim (USD)": (("cost_latency", "cost_usd_per_claim_mean"), "{:.4f}".format),
    "Seconds per claim (median)": (("cost_latency", "latency_s_per_claim_median"), "{:.1f}".format),
}
TABLE_2_ROWS = {
    "Lines with the right answer, all lines": (("judgments", "right", "all"), as_share),
    "Lines with the right answer, plain": (("judgments", "right", "plain"), as_share),
    "Lines with the right answer, reworded": (("judgments", "right", "reworded"), as_share),
    "Citation validity (decided judgments)": (("citations", "validity"), as_share),
    "Citation correctness, plain": (("citations", "correctness", "plain"), as_share),
    "Citation correctness, reworded": (("citations", "correctness", "reworded"), as_share),
    "Ordinary lines answered UNCLEAR by mistake, plain": (("abstention", "ordinary_lines_unclear", "plain"), as_share),
    "Ordinary lines answered UNCLEAR by mistake, reworded": (("abstention", "ordinary_lines_unclear", "reworded"), as_share),
    "Ambiguous lines answered UNCLEAR": (("abstention", "ambiguous_lines_unclear"), as_count),
}
TABLE_2_COLUMNS = {"full_rulebook": "full_rulebook", "rag": "rag (5 clauses)", "rag_top2": "rag_top2 (2 clauses)"}
TABLE_3_ROWS = {"All lines": "all", "Plain lines": "plain", "Reworded lines": "reworded"}
TABLE_3_COLUMNS = {"1": "k = 1", "2": "k = 2 (given to rag_top2)", "3": "k = 3", "5": "k = 5 (given to rag)"}


def field(report: dict, setup: str, path: tuple):
    value = report["configs"][setup]
    for key in path:
        value = value[key]
    return value


def test_the_cell_formats_of_the_report_tables():
    value = {"count": 72, "total": 80, "rate": 0.9, "ci95": [0.8149, 0.9485]}  # the Wilson interval of 72/80, as metrics.json holds it
    assert show_share(value) == "90.0% (72/80)"
    assert show_share(value, interval=True) == "90.0% (72/80) [81.5, 94.8]"
    assert show_count({"count": 5, "total": 5, "rate": 1.0, "ci95": [0.5655, 1.0]}) == "5/5"
    assert show_share({"count": 0, "total": 0, "rate": None, "ci95": None}) == "n/a (0 cases)"


def test_every_cell_of_the_report_tables_shows_its_own_field():
    report = numbered_report()
    tables = read_tables(render_report_tables(report))

    expected_1 = {
        (label, setup): show(field(report, setup, path))
        for label, (path, show) in TABLE_1_ROWS.items()
        for setup in SETUPS
    }
    expected_2 = {
        (label, column): show(field(report, setup, path))
        for label, (path, show) in TABLE_2_ROWS.items()
        for setup, column in TABLE_2_COLUMNS.items()
    }
    expected_3 = {
        (label, column): as_share(field(report, "rag", ("retrieval", "at", k, group)))
        for label, group in TABLE_3_ROWS.items()
        for k, column in TABLE_3_COLUMNS.items()
    }
    assert tables == {1: expected_1, 2: expected_2, 3: expected_3}

    # the check is only worth something if no two cells of a table look the same
    for expected in (expected_1, expected_2, expected_3):
        assert len(set(expected.values())) == len(expected)


def test_the_report_tables_keep_the_order_of_the_rows_and_columns():
    lines = render_report_tables(numbered_report()).splitlines()
    assert "|  | baseline | full_rulebook | rag | rag_top2 |" in lines
    assert "|  | full_rulebook | rag (5 clauses) | rag_top2 (2 clauses) |" in lines
    assert "|  | k = 1 | k = 2 (given to rag_top2) | k = 3 | k = 5 (given to rag) |" in lines
    labels = [line.split("|")[1].strip() for line in lines if line.startswith("| ")]
    labels = [label for label in labels if label]  # a header row has no label
    assert labels == [*TABLE_1_ROWS, *TABLE_2_ROWS, *TABLE_3_ROWS]


def test_the_report_tables_show_not_run_and_not_available():
    report = numbered_report()
    configs = report["configs"]
    configs["baseline"] = NOT_RUN
    configs["rag_top2"]["evidence"] = {"available": False, "reason": "this config reported no findings"}
    configs["full_rulebook"]["judgments"] = {"available": False, "reason": "this config returned no coverage judgments"}
    configs["rag"]["citations"]["correctness"]["plain"] = {"available": False, "reason": "the wording is unknown"}
    configs["rag"]["claim_level"]["false_clearance"] = {"count": 0, "total": 0, "rate": None, "ci95": None}
    configs["rag"]["retrieval"]["at"]["1"] = {"available": False, "reason": "fewer than 1 clause listed"}
    configs["rag_top2"]["citations"]["lines_without_judgment"] = 7
    markdown = render_report_tables(report)
    tables = read_tables(markdown)

    # a setup without a result file: "not run" in its whole column
    assert {cell for (_, column), cell in tables[1].items() if column == "baseline"} == {"not run"}
    # a value that could not be measured: "n/a" in that cell only
    not_measured = {key for table in tables.values() for key, cell in table.items() if cell.startswith("n/a")}
    assert not_measured == {
        ("Findings backed by evidence", "rag_top2"),
        ("False clearance", "rag"),
        ("Lines with the right answer, all lines", "full_rulebook"),
        ("Lines with the right answer, plain", "full_rulebook"),
        ("Lines with the right answer, reworded", "full_rulebook"),
        ("Citation correctness, plain", "rag (5 clauses)"),
        ("All lines", "k = 1"),
        ("Plain lines", "k = 1"),
        ("Reworded lines", "k = 1"),
    }
    assert tables[1][("False clearance", "rag")] == "n/a (0 cases)"
    # a missing value is never shown as 0, and every other cell still shows its own number
    complete = read_tables(render_report_tables(numbered_report()))
    for number, table in tables.items():
        for key, cell in table.items():
            if key in not_measured or key[1] == "baseline":
                assert not cell[0].isdigit()
            else:
                assert cell == complete[number][key]

    # each reason is listed once, under its table
    for reason in (
        "- baseline: the result file was not found.",
        "- rag_top2: this config reported no findings.",
        "- full_rulebook: this config returned no coverage judgments.",
        "- rag: the wording is unknown.",
        "- rag: fewer than 1 clause listed.",
    ):
        assert markdown.count(reason) == 1
    assert "rag_top2: 7 lines have no judgment." in markdown

    # Table 3 has the numbers of rag: without rag there are none, whatever rag_top2 holds
    configs["rag"] = NOT_RUN
    assert set(read_tables(render_report_tables(report))[3].values()) == {"not run"}

    # nothing is listed under a table in which every cell has a value
    assert "not available" not in render_report_tables(numbered_report())


def test_the_cost_row_of_the_report_tables_with_and_without_prices():
    answers = {"hand_1": hand_truth(), "hand_2": hand_truth("hand_2")}
    results = [hand_result(), hand_result(claim_id="hand_2")]
    calls = [
        {"claim_id": claim_id, "config": config, "stage": "x", "input_tokens": tokens, "output_tokens": tokens // 10, "latency_s": seconds}
        for claim_id, config, tokens, seconds in (
            ("hand_1", "pipeline", 1000, 1.0),
            ("hand_1", "rag", 500, 0.5),
            ("hand_2", "pipeline", 1000, 2.0),
            ("hand_2", "rag", 500, 0.5),
            ("hand_1", "baseline", 3000, 4.0),
        )
    ]

    def table_1(prices) -> tuple[dict, str]:
        configs = {
            config.value: compute_metrics(results, answers, config, calls=calls, prices=prices)
            for config in (Config.BASELINE, Config.RAG)
        }
        markdown = render_report_tables({"split": "dev", "configs": {**configs, "full_rulebook": NOT_RUN, "rag_top2": NOT_RUN}})
        return read_tables(markdown)[1], markdown

    # rag: 3000 input and 300 output tokens for 2 claims; baseline: 3000 and 300 for 1 claim
    table, markdown = table_1(prices=(100.0, 200.0))
    assert table[("Cost per claim (USD)", "rag")] == "0.1800"
    assert table[("Cost per claim (USD)", "baseline")] == "0.3600"
    assert table[("Cost per claim (USD)", "full_rulebook")] == "not run"
    assert "no token prices were given" not in markdown

    table, markdown = table_1(prices=None)
    assert table[("Cost per claim (USD)", "rag")] == "n/a"
    assert table[("Cost per claim (USD)", "baseline")] == "n/a"
    assert table[("Seconds per claim (median)", "rag")] == "2.0"  # the seconds do not need prices
    assert table[("Seconds per claim (median)", "baseline")] == "4.0"
    assert markdown.count("- rag: no token prices were given.") == 1
