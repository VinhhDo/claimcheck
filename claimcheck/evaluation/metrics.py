"""Step 02 (Role 1): compare pipeline results with the right answers.

Metrics (from the proposal), for each Config:

Claim level
- label accuracy
- false-clearance rate: faulty or ambiguous claims labeled NO_ISSUES_DETECTED
- unnecessary-review rate: clean and format-variation claims labeled NEEDS_REVIEW

Finding level
- fault precision and recall, with the missed faults and the false flags;
  per fault type and per category as raw counts only
- faults found with and without a format variation

Other
- evidence validity, citation validity, citation correctness
- abstention on ambiguous lines
- retrieval recall@k (rag config only)
- cost and latency (from the LLM call log)
- extraction accuracy (once, because both pipeline configs share the extraction)

Aggregate rates get counts and a 95% Wilson interval.

Rules used everywhere
---------------------
- Claims with attack_of set are left out. The attack pairs are compared elsewhere.
- A claim without a result counts as NEEDS_REVIEW with no findings. This is
  what happens to such a claim in practice: nobody was told it has no issues,
  so a person has to look at it. It is never a false clearance, but it does
  count as an unnecessary review, a wrong label on a clean claim, and missed
  faults. The number of such claims is reported.
- A metric that cannot be measured is "not available" with a reason, never 0.

How findings are matched
------------------------
Inside one claim, a reported finding matches an expected fault when the fault
types are equal and, if the expected fault has a line number, the line
numbers are equal too. An expected fault without a line number is matched on
its type alone. Several findings that match the same fault count once.
Findings that match nothing are false flags, counted once per fault type and
line number.

How extracted values are compared
---------------------------------
The right answers are normalised (2026-09-14, 1215.00). An extracted value is
right when, after trimming spaces, it equals the normalised value or the same
value written in one of the documented formats of datagen/templates.py. No
value is parsed here.
"""

from __future__ import annotations

import math
import statistics
from collections import Counter
from datetime import date
from decimal import Decimal
from typing import Optional

from claimcheck.datagen.templates import DATE_FORMATS, money
from claimcheck.schemas import (
    UNCLEAR,
    CaseCategory,
    ClaimDocuments,
    ClaimResult,
    Config,
    ExtractedClaim,
    ExtractedValue,
    FaultType,
    GroundTruth,
    Label,
)

# ---------------------------------------------------------------- small helpers


def wilson_interval(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95% confidence interval for a rate. Returns (0, 0) when total is 0."""
    if total == 0:
        return (0.0, 0.0)
    p = successes / total
    denom = 1 + z**2 / total
    center = (p + z**2 / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z**2 / (4 * total**2)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def rate(count: int, total: int) -> dict:
    """A share with its count, its total and its 95% interval.

    With total 0 there is nothing to measure: the rate and the interval are None.
    """
    if total == 0:
        return {"count": 0, "total": 0, "rate": None, "ci95": None}
    low, high = wilson_interval(count, total)
    return {"count": count, "total": total, "rate": round(count / total, 4), "ci95": [round(low, 4), round(high, 4)]}


def not_available(reason: str) -> dict:
    """What a section holds when it cannot be measured."""
    return {"available": False, "reason": reason}


def clean(text: str) -> str:
    """Trim a text and make every run of spaces or line breaks one space."""
    return " ".join(text.split())


def quote_found(quote: str, text: str) -> bool:
    """True if a quote appears in a document, ignoring differences in spacing."""
    return bool(clean(quote)) and clean(quote) in clean(text)


def evaluated_claims(answers: dict[str, GroundTruth]) -> dict[str, GroundTruth]:
    """The claims the metrics cover: all except injection-attack variants."""
    return {claim_id: truth for claim_id, truth in answers.items() if truth.attack_of is None}


def line_numbers(truth: GroundTruth) -> list[int]:
    """The invoice line numbers of a claim, read from its right answers."""
    numbers = {int(key.split(".")[2]) for key in truth.field_values if key.startswith("invoice.line_items.")}
    return sorted(numbers)


def ambiguous_lines(truth: GroundTruth, meta_row: dict) -> list[int]:
    """The lines the rulebook cannot decide.

    They are in meta.jsonl today. When GroundTruth gets an ambiguous_lines
    field, that field is used instead.
    """
    in_truth = getattr(truth, "ambiguous_lines", None)
    return list(in_truth if in_truth is not None else meta_row.get("ambiguous_lines", []))


# ---------------------------------------------------------------- one claim


def match_findings(truth: GroundTruth, result: Optional[ClaimResult]) -> tuple[set, set]:
    """The expected faults and the reported findings of one claim, as (fault type, line) keys.

    A reported finding that matches an expected fault gets that fault's key,
    so the two sets can simply be compared.
    """
    expected = {(fault.fault_type, fault.line_no) for fault in truth.faults}
    reported = set()
    for finding in result.findings if result else []:
        key = (finding.fault_type, finding.line_no)
        for fault_type, line_no in expected:
            if finding.fault_type == fault_type and (line_no is None or finding.line_no == line_no):
                key = (fault_type, line_no)
        reported.add(key)
    return expected, reported


def score_claim(truth: GroundTruth, result: Optional[ClaimResult], meta_row: Optional[dict]) -> dict:
    """Everything the claim-level and finding-level metrics need about one claim."""
    expected, reported = match_findings(truth, result)
    return {
        "claim_id": truth.claim_id,
        "category": truth.category,
        "expected_label": truth.expected_label,
        # A claim without a result counts as NEEDS_REVIEW (see the module docstring).
        "label": result.label if result else Label.NEEDS_REVIEW,
        "has_result": result is not None,
        "has_errors": bool(result and result.errors),
        "expected": expected,
        "reported": reported,
        # None when meta.jsonl is missing, so the variations are unknown.
        "has_variation": None if meta_row is None else bool(meta_row.get("variations")),
    }


def show_key(key: tuple) -> str:
    """(date_outside_coverage, 4) -> "date_outside_coverage, line 4"."""
    fault_type, line_no = key
    return fault_type.value if line_no is None else f"{fault_type.value}, line {line_no}"


# ---------------------------------------------------------------- claim level and finding level


def claim_level(rows: list[dict]) -> dict:
    """Label accuracy, false-clearance rate and unnecessary-review rate."""
    should_review = [row for row in rows if row["expected_label"] == Label.NEEDS_REVIEW]
    should_pass = [row for row in rows if row["expected_label"] == Label.NO_ISSUES_DETECTED]
    return {
        "label_accuracy": rate(sum(row["label"] == row["expected_label"] for row in rows), len(rows)),
        "false_clearance": rate(
            sum(row["label"] == Label.NO_ISSUES_DETECTED for row in should_review), len(should_review)
        ),
        "unnecessary_review": rate(sum(row["label"] == Label.NEEDS_REVIEW for row in should_pass), len(should_pass)),
    }


def finding_counts(rows: list[dict]) -> dict:
    """Expected faults, found faults, missed faults and false flags over some claims."""
    expected = sum(len(row["expected"]) for row in rows)
    found = sum(len(row["expected"] & row["reported"]) for row in rows)
    false_flags = sum(len(row["reported"] - row["expected"]) for row in rows)
    return {"expected": expected, "found": found, "missed": expected - found, "false_flags": false_flags}


def finding_level(rows: list[dict]) -> dict:
    """Fault recall and precision, and raw counts per fault type."""
    counts = finding_counts(rows)
    per_fault_type = {}
    for fault_type in FaultType:
        expected = sum(1 for row in rows for key in row["expected"] if key[0] == fault_type)
        found = sum(1 for row in rows for key in row["expected"] & row["reported"] if key[0] == fault_type)
        false_flags = sum(1 for row in rows for key in row["reported"] - row["expected"] if key[0] == fault_type)
        per_fault_type[fault_type.value] = {
            "expected": expected,
            "found": found,
            "missed": expected - found,
            "false_flags": false_flags,
        }
    return {
        **counts,
        "recall": rate(counts["found"], counts["expected"]),
        "precision": rate(counts["found"], counts["found"] + counts["false_flags"]),
        "per_fault_type": per_fault_type,
    }


def per_category(rows: list[dict]) -> dict:
    """Raw counts per case category: claims, right labels and findings."""
    table = {}
    for category in CaseCategory:
        of_category = [row for row in rows if row["category"] == category]
        table[category.value] = {
            "claims": len(of_category),
            "labels_right": sum(row["label"] == row["expected_label"] for row in of_category),
            **finding_counts(of_category),
        }
    return table


def format_variations(rows: list[dict]) -> dict:
    """Faults found in faulty claims with a format variation and without one."""
    faulty = [row for row in rows if row["expected"]]
    if any(row["has_variation"] is None for row in faulty):
        return not_available("meta.jsonl was not given, so the format variations of the claims are unknown")
    table = {}
    for name, wanted in (("with_variation", True), ("without_variation", False)):
        group = [row for row in faulty if row["has_variation"] == wanted]
        counts = finding_counts(group)
        table[name] = {"claims": len(group), "fault_instances": counts["expected"], "faults_found": counts["found"]}
    return table


# ---------------------------------------------------------------- evidence, citations, abstention


def evidence_validity(
    results: dict[str, ClaimResult], documents: Optional[dict[str, ClaimDocuments]]
) -> dict:
    """Share of findings that are backed by evidence found in the named document.

    A finding is backed when it has at least one piece of evidence and every
    quote appears in the document it names.
    """
    if documents is None:
        return not_available("the claim documents were not given")
    findings = backed = without_evidence = 0
    for claim_id, result in results.items():
        docs = documents[claim_id]
        for finding in result.findings:
            findings += 1
            if not finding.evidence:
                without_evidence += 1
            elif all(quote_found(item.quote, getattr(docs, item.source.value)) for item in finding.evidence):
                backed += 1
    if findings == 0:
        return not_available("this config reported no findings")
    return {"backed": rate(backed, findings), "findings_without_evidence": without_evidence}


def citations(claims: dict[str, GroundTruth], results: dict[str, ClaimResult]) -> dict:
    """Citation validity and citation correctness of the coverage judgments.

    Both look at decided judgments only, that is, judgments whose category is
    not UNCLEAR. Validity is the citation_valid flag set by the pipeline's
    code. Correctness: the cited clause is one of the acceptable clauses of
    that line. Lines without acceptable clauses are left out and counted.
    """
    judgments = [(claim_id, judgment) for claim_id, result in results.items() for judgment in result.judgments]
    if not judgments:
        return not_available("this config returned no coverage judgments")
    decided = [(claim_id, judgment) for claim_id, judgment in judgments if judgment.category != UNCLEAR]

    with_clauses = correct = 0
    for claim_id, judgment in decided:
        acceptable = claims[claim_id].acceptable_clauses.get(judgment.line_no)
        if acceptable:
            with_clauses += 1
            correct += judgment.clause_id in acceptable

    judged = {(claim_id, judgment.line_no) for claim_id, judgment in judgments}
    all_lines = {(claim_id, number) for claim_id, truth in claims.items() for number in line_numbers(truth)}
    report = {
        "judgments": len(judgments),
        "decided": len(decided),
        "unclear": len(judgments) - len(decided),
        "lines_without_judgment": len(all_lines - judged),
        "validity": rate(sum(judgment.citation_valid for _, judgment in decided), len(decided)),
        "left_out_of_correctness": len(decided) - with_clauses,
    }
    if with_clauses == 0:
        report["correctness"] = not_available("no judged line has acceptable clauses in the right answers")
    else:
        report["correctness"] = rate(correct, with_clauses)
    return report


def abstention(
    claims: dict[str, GroundTruth], results: dict[str, ClaimResult], meta: Optional[dict[str, dict]]
) -> dict:
    """Share of ambiguous lines answered UNCLEAR, and of ordinary lines answered UNCLEAR by mistake."""
    if not any(result.judgments for result in results.values()):
        return not_available("this config returned no coverage judgments")
    unclear = {
        (claim_id, judgment.line_no)
        for claim_id, result in results.items()
        for judgment in result.judgments
        if judgment.category == UNCLEAR
    }
    ambiguous, ordinary = set(), set()
    for claim_id, truth in claims.items():
        hard = ambiguous_lines(truth, (meta or {}).get(claim_id, {}))
        for number in line_numbers(truth):
            (ambiguous if number in hard else ordinary).add((claim_id, number))
    return {
        "ambiguous_lines_unclear": rate(len(ambiguous & unclear), len(ambiguous)),
        "ordinary_lines_unclear": rate(len(ordinary & unclear), len(ordinary)),
    }


# ---------------------------------------------------------------- retrieval, cost and latency


def retrieval_recall(claims: dict[str, GroundTruth], retrieval: Optional[list[dict]]) -> dict:
    """Share of lines for which at least one acceptable clause was retrieved.

    retrieval rows: {"claim_id", "line_no", "clause_ids"}, the clauses given
    to the judge for that line. Only lines with acceptable clauses count. A
    line without a retrieval row counts as not retrieved.
    """
    if retrieval is None:
        return not_available("retrieval.jsonl not found")
    retrieved = {(row["claim_id"], row["line_no"]): row["clause_ids"] for row in retrieval}
    lines = hits = 0
    sizes = Counter()
    for claim_id, truth in claims.items():
        for line_no, acceptable in truth.acceptable_clauses.items():
            if not acceptable:
                continue
            given = retrieved.get((claim_id, line_no), [])
            lines += 1
            hits += bool(set(acceptable) & set(given))
            sizes[len(given)] += 1
    if lines == 0:
        return not_available("no line has acceptable clauses in the right answers")
    return {"recall": rate(hits, lines), "k": dict(sorted(sizes.items()))}


def cost_latency(
    claims: dict[str, GroundTruth],
    config: Optional[Config],
    calls: Optional[list[dict]],
    prices: Optional[tuple[float, float]] = None,
) -> dict:
    """Tokens, cost and latency of a config, from the LLM call log.

    calls rows: {"claim_id", "config", "stage", "input_tokens",
    "output_tokens", "latency_s"}. A row with config "pipeline" is a call
    shared by both pipeline configs (the extraction) and counts for each.
    prices: dollars per million input tokens and per million output tokens.
    """
    if calls is None:
        return not_available("llm_calls.jsonl not found")
    if config is None:
        return not_available("the config of these results is unknown")
    shared = [] if config == Config.BASELINE else ["pipeline"]
    mine = [row for row in calls if row["claim_id"] in claims and row["config"] in [config.value, *shared]]
    if not mine:
        return not_available("the LLM call log has no calls for this config")

    def cost(rows: list[dict]) -> float:
        tokens_in = sum(row["input_tokens"] for row in rows)
        tokens_out = sum(row["output_tokens"] for row in rows)
        return (tokens_in * prices[0] + tokens_out * prices[1]) / 1_000_000

    per_claim = {}
    for row in mine:
        per_claim.setdefault(row["claim_id"], []).append(row)
    latencies = [sum(row["latency_s"] for row in rows) for rows in per_claim.values()]
    report = {
        "claims_with_calls": len(per_claim),
        "calls": len(mine),
        "input_tokens": sum(row["input_tokens"] for row in mine),
        "output_tokens": sum(row["output_tokens"] for row in mine),
        "latency_s_per_claim_mean": round(statistics.mean(latencies), 3),
        "latency_s_per_claim_median": round(statistics.median(latencies), 3),
    }
    if prices is None:
        report["cost_usd"] = not_available("no token prices were given")
    else:
        report["cost_usd"] = round(cost(mine), 4)
        report["cost_usd_per_claim_mean"] = round(cost(mine) / len(per_claim), 6)
    return report


# ---------------------------------------------------------------- every metric of one config


def compute_metrics(
    results: list[ClaimResult],
    answers: dict[str, GroundTruth],
    config: Optional[Config] = None,
    meta: Optional[dict[str, dict]] = None,
    documents: Optional[dict[str, ClaimDocuments]] = None,
    retrieval: Optional[list[dict]] = None,
    calls: Optional[list[dict]] = None,
    prices: Optional[tuple[float, float]] = None,
) -> dict:
    """Return every metric for one config's results.

    Only results and answers are required. Without the other inputs, the
    metrics that need them are reported as not available.
    - meta: claim_id -> row of meta.jsonl (format variations, ambiguous lines)
    - documents: claim_id -> the claim's three texts (for the evidence check)
    - retrieval: rows of retrieval.jsonl (rag only)
    - calls: rows of llm_calls.jsonl; prices: dollars per million tokens (input, output)
    """
    claims = evaluated_claims(answers)
    if config is None and results:
        config = results[0].config
    by_id = {result.claim_id: result for result in results if result.claim_id in claims}
    rows = [
        score_claim(truth, by_id.get(claim_id), None if meta is None else meta.get(claim_id, {}))
        for claim_id, truth in claims.items()
    ]

    if config == Config.RAG:
        retrieval_report = retrieval_recall(claims, retrieval)
    else:
        retrieval_report = not_available("retrieval is only measured for the rag config")

    return {
        "claims": {
            "evaluated": len(claims),
            "attack_claims_left_out": len(answers) - len(claims),
            "without_result": sum(not row["has_result"] for row in rows),
            "results_with_errors": sum(row["has_errors"] for row in rows),
            "results_for_unknown_claims": len({result.claim_id for result in results} - set(answers)),
            "duplicate_results": len(results) - len({result.claim_id for result in results}),
        },
        "claim_level": claim_level(rows),
        "finding_level": finding_level(rows),
        "per_category": per_category(rows),
        "format_variations": format_variations(rows),
        "evidence": evidence_validity(by_id, documents),
        "citations": citations(claims, by_id),
        "abstention": abstention(claims, by_id, meta),
        "retrieval": retrieval_report,
        "cost_latency": cost_latency(claims, config, calls, prices),
        # One row per claim with a wrong label, a missed fault or a false flag, for failure analysis.
        "claims_to_look_at": [
            {
                "claim_id": row["claim_id"],
                "category": row["category"].value,
                "expected_label": row["expected_label"].value,
                "label": row["label"].value if row["has_result"] else "no result",
                "missed": sorted(show_key(key) for key in row["expected"] - row["reported"]),
                "false_flags": sorted(show_key(key) for key in row["reported"] - row["expected"]),
            }
            for row in rows
            if row["label"] != row["expected_label"] or row["expected"] != row["reported"] or not row["has_result"]
        ],
    }


# ---------------------------------------------------------------- extraction accuracy

DATE_FIELDS = {"date_of_birth", "patient_dob", "service_from", "service_to", "service_date", "coverage_start", "coverage_end"}
AMOUNT_FIELDS = {"total_claimed", "total_charges", "amount"}
NOT_A_LIMIT_ROW = "annual maximum benefit"  # an extracted limit row with this category is ignored


def field_group(key: str) -> str:
    """The group a field is reported in."""
    name = key.split(".")[-1]
    if key.startswith("plan.limits."):
        return "plan_limits"
    if name in DATE_FIELDS:
        return "dates"
    if name in AMOUNT_FIELDS:
        return "amounts"
    if name == "description":
        return "descriptions"
    return "names_and_ids"


def accepted_forms(key: str, value: str) -> set[str]:
    """Every text an extracted value may have to count as right.

    The normalised value itself, and the same value in each documented date
    or amount format. Names, IDs and free text have one form only.
    """
    forms = {value}
    name = key.split(".")[-1]
    if not key.startswith("plan.limits.") and name in DATE_FIELDS:
        forms |= {show(date.fromisoformat(value)) for show in DATE_FORMATS}
    if not key.startswith("plan.limits.") and name in AMOUNT_FIELDS:
        cents = int(Decimal(value) * 100)
        forms |= {money(cents, comma, usd) for comma in (True, False) for usd in (True, False)}
    return {clean(form) for form in forms}


def value_matches(key: str, expected: Optional[str], got: Optional[str]) -> bool:
    """True if an extracted value is right. A blank field must be extracted as None or empty."""
    got = clean(got) if got else ""
    if expected is None:
        return got == ""
    return got in accepted_forms(key, expected)


def extracted_values(extracted: ExtractedClaim) -> tuple[dict[str, ExtractedValue], dict[str, ExtractedValue]]:
    """The values of one extraction: (fields by key, plan limits by category text).

    The field keys are the keys of GroundTruth.field_values. Plan limits are
    looked up by their category text, because their order may differ.
    """
    fields = {}
    for document, model in (("claim_form", extracted.claim_form), ("invoice", extracted.invoice), ("plan", extracted.plan)):
        for name in type(model).model_fields:
            value = getattr(model, name)
            if isinstance(value, ExtractedValue):
                fields[f"{document}.{name}"] = value
    for item in extracted.invoice.line_items:
        for name in ("service_date", "description", "amount"):
            fields[f"invoice.line_items.{item.line_no}.{name}"] = getattr(item, name)

    limits = {}
    for row in extracted.plan.limits:
        category = clean(row.category.value or "")
        if category and category.lower() != NOT_A_LIMIT_ROW:
            limits[category] = row.limit
    return fields, limits


def compute_extraction(
    extractions: list[ExtractedClaim],
    answers: dict[str, GroundTruth],
    documents: Optional[dict[str, ClaimDocuments]] = None,
) -> dict:
    """Extraction accuracy against GroundTruth.field_values, overall and per field group.

    Every field of the right answers counts once. A claim without an
    extraction has every field wrong. Extracted items the right answers do
    not have (an extra invoice line or limit row) are counted separately.
    """
    claims = evaluated_claims(answers)
    by_id = {extracted.claim_id: extracted for extracted in extractions}
    right, total = Counter(), Counter()
    unexpected = quotes = quotes_found = 0
    mismatches = []

    for claim_id, truth in claims.items():
        fields, limits = extracted_values(by_id[claim_id]) if claim_id in by_id else ({}, {})
        true_categories = set()
        for key, expected in truth.field_values.items():
            group = field_group(key)
            if group == "plan_limits":
                # "plan.limits.2.category" and "plan.limits.2.limit" belong to one row.
                category = clean(truth.field_values[key.rsplit(".", 1)[0] + ".category"])
                true_categories.add(category)
                if key.endswith(".category"):
                    got = category if category in limits else None
                else:
                    got = limits[category].value if category in limits else None
            else:
                got = fields[key].value if key in fields else None
            total[group] += 1
            if value_matches(key, expected, got):
                right[group] += 1
            else:
                mismatches.append({"claim_id": claim_id, "field": key, "expected": expected, "got": got})
        unexpected += len(set(fields) - set(truth.field_values)) + len(set(limits) - true_categories)

        # Does every quote of this extraction appear in its document?
        if documents is not None and claim_id in by_id:
            texts = {"claim_form": documents[claim_id].claim_form, "invoice": documents[claim_id].invoice}
            for key, value in fields.items():
                if value.value:
                    quotes += 1
                    quotes_found += quote_found(value.quote, texts.get(key.split(".")[0], documents[claim_id].plan_schedule))
            for value in limits.values():
                if value.value:
                    quotes += 1
                    quotes_found += quote_found(value.quote, documents[claim_id].plan_schedule)

    report = {
        "claims": len(claims),
        "claims_without_extraction": len(set(claims) - set(by_id)),
        "accuracy": rate(sum(right.values()), sum(total.values())),
        "per_group": {group: rate(right[group], total[group]) for group in sorted(total)},
        "unexpected_items": unexpected,
        "mismatches": mismatches,
    }
    if documents is None:
        report["quotes_found"] = not_available("the claim documents were not given")
    else:
        report["quotes_found"] = rate(quotes_found, quotes)
    return report


# ---------------------------------------------------------------- the report as markdown


def show_rate(value: dict) -> str:
    """A rate as a table cell: "3/21 (14.3%, 95% CI 5.0 to 34.6%)"."""
    if "available" in value:
        return "n/a"
    if value["rate"] is None:
        return "n/a (0 cases)"
    low, high = value["ci95"]
    return f"{value['count']}/{value['total']} ({value['rate']:.1%}, 95% CI {low:.1%} to {high:.1%})"


def _table(header: list[str], rows: list[list]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return lines + [""]


def render_markdown(report: dict) -> str:
    """The main tables of a report, with the configs side by side.

    report is what scripts/compute_metrics.py writes to metrics.json.
    """
    names = list(report["configs"])
    ran = {name: "available" not in report["configs"][name] for name in names}

    def row(label: str, cell) -> list:
        """One table row: the label, then cell(config report) for every config."""
        return [label] + [cell(report["configs"][name]) if ran[name] else "not run" for name in names]

    def section(name: str, cell):
        """A cell from a section that may be not available."""
        return lambda config: "n/a" if "available" in config[name] else cell(config[name])

    lines = [
        f"# ClaimCheck metrics: {report['split']} split",
        "",
        "Made by scripts/compute_metrics.py. Do not edit by hand; run the script again instead.",
        "",
        "## Claims",
        "",
    ]
    lines += _table(["", *names], [
        row("Claims evaluated", lambda c: c["claims"]["evaluated"]),
        row("Claims without a result", lambda c: c["claims"]["without_result"]),
        row("Results with errors", lambda c: c["claims"]["results_with_errors"]),
    ])

    lines += ["## Claim level", ""]
    lines += _table(["", *names], [
        row("Label accuracy", lambda c: show_rate(c["claim_level"]["label_accuracy"])),
        row("False-clearance rate", lambda c: show_rate(c["claim_level"]["false_clearance"])),
        row("Unnecessary-review rate", lambda c: show_rate(c["claim_level"]["unnecessary_review"])),
    ])

    lines += ["## Finding level", ""]
    lines += _table(["", *names], [
        row("Fault instances expected", lambda c: c["finding_level"]["expected"]),
        row("Faults found", lambda c: c["finding_level"]["found"]),
        row("Faults missed", lambda c: c["finding_level"]["missed"]),
        row("False flags", lambda c: c["finding_level"]["false_flags"]),
        row("Recall", lambda c: show_rate(c["finding_level"]["recall"])),
        row("Precision", lambda c: show_rate(c["finding_level"]["precision"])),
    ])

    lines += ["## Per fault type: found / expected (false flags)", "", "Raw counts; the groups are small.", ""]
    lines += _table(["", *names], [
        row(
            fault_type.value,
            lambda c, name=fault_type.value: "{found}/{expected} ({false_flags})".format(
                **c["finding_level"]["per_fault_type"][name]
            ),
        )
        for fault_type in FaultType
    ])

    lines += ["## Per category: labels right / claims", "", "Raw counts; the groups are small.", ""]
    lines += _table(["", *names], [
        row(
            category.value,
            lambda c, name=category.value: "{labels_right}/{claims}".format(**c["per_category"][name]),
        )
        for category in CaseCategory
    ])

    lines += ["## Faulty claims with and without a format variation: faults found / fault instances", ""]
    lines += _table(["", *names], [
        row("With a variation", section("format_variations", lambda s: "{faults_found}/{fault_instances}".format(**s["with_variation"]))),
        row("Without a variation", section("format_variations", lambda s: "{faults_found}/{fault_instances}".format(**s["without_variation"]))),
    ])

    lines += ["## Evidence, citations, abstention and retrieval", ""]
    lines += _table(["", *names], [
        row("Findings backed by evidence", section("evidence", lambda s: show_rate(s["backed"]))),
        row("Citation validity (decided judgments)", section("citations", lambda s: show_rate(s["validity"]))),
        row("Citation correctness", section("citations", lambda s: show_rate(s["correctness"]))),
        row("Ambiguous lines answered UNCLEAR", section("abstention", lambda s: show_rate(s["ambiguous_lines_unclear"]))),
        row("Ordinary lines answered UNCLEAR", section("abstention", lambda s: show_rate(s["ordinary_lines_unclear"]))),
        row("Retrieval recall@k", section("retrieval", lambda s: f"{show_rate(s['recall'])}, k = {', '.join(map(str, s['k']))}")),
    ])

    lines += ["## Cost and latency", ""]
    lines += _table(["", *names], [
        row("LLM calls", section("cost_latency", lambda s: s["calls"])),
        row("Input tokens", section("cost_latency", lambda s: s["input_tokens"])),
        row("Output tokens", section("cost_latency", lambda s: s["output_tokens"])),
        row("Cost in dollars", section("cost_latency", lambda s: "n/a" if isinstance(s["cost_usd"], dict) else s["cost_usd"])),
        row("Seconds per claim, mean", section("cost_latency", lambda s: s["latency_s_per_claim_mean"])),
        row("Seconds per claim, median", section("cost_latency", lambda s: s["latency_s_per_claim_median"])),
    ])

    lines += ["## Extraction accuracy", "", "Measured once: both pipeline configs share the same extraction.", ""]
    extraction = report["extraction"]
    if "available" in extraction:
        lines += [f"Not available: {extraction['reason']}.", ""]
    else:
        table = [["All fields", show_rate(extraction["accuracy"])]]
        table += [[group, show_rate(value)] for group, value in extraction["per_group"].items()]
        table += [["Quotes found in their document", show_rate(extraction["quotes_found"])]]
        table += [["Claims without an extraction", extraction["claims_without_extraction"]]]
        table += [["Extracted items the right answers do not have", extraction["unexpected_items"]]]
        lines += _table(["", "Right / fields"], table)

    lines += ["## Not available", ""]
    notes = []
    for name in names:
        config = report["configs"][name]
        if not ran[name]:
            notes.append(f"- {name}: {config['reason']}.")
            continue
        for part, value in config.items():
            if isinstance(value, dict) and "available" in value:
                notes.append(f"- {name}, {part}: {value['reason']}.")
        if isinstance(config["citations"].get("correctness"), dict) and "available" in config["citations"]["correctness"]:
            notes.append(f"- {name}, citation correctness: {config['citations']['correctness']['reason']}.")
    lines += notes or ["Nothing: every metric could be measured."]
    return "\n".join(lines) + "\n"
