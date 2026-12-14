# Pipeline output files

This page describes the files that the pipeline writes and that
`scripts/compute_metrics.py` reads. The pipeline must write exactly these
shapes. The types are those of `claimcheck/schemas.py`; the rules come from
`claimcheck/evaluation/metrics.py`. `tests/test_docs.py` checks the examples
on this page against the code.

## Where the files go

All files are in `results/<split>/`, where `<split>` is `dev` or `test`.
Every file is JSON Lines: one JSON object per line, UTF-8. The examples below
are spread over several lines to make them readable; in a file each row is
one line.

| File | One row is | Written by | Needed |
|---|---|---|---|
| `baseline.jsonl` | one claim: a `ClaimResult` | the baseline run | for the baseline metrics |
| `full_rulebook.jsonl` | one claim: a `ClaimResult` | the full-rulebook run | for its metrics |
| `rag.jsonl` | one claim: a `ClaimResult` | the RAG run with 5 clauses | for its metrics |
| `rag_top2.jsonl` | one claim: a `ClaimResult` | the RAG run with 2 clauses | for its metrics |
| `extraction.jsonl` | one claim: an `ExtractedClaim` | the extraction, once | for extraction accuracy |
| `retrieval.jsonl` | one invoice line of one claim | retrieval, once | for retrieval recall |
| `llm_calls.jsonl` | one LLM call | the LLM client | for cost and latency |

A file that is missing makes its metrics "not available". Nothing is guessed.

## The four setups

| Setup (`config`) | File | What the judge is given |
|---|---|---|
| `baseline` | `baseline.jsonl` | one prompt does everything; no judge |
| `full_rulebook` | `full_rulebook.jsonl` | all 55 clauses |
| `rag` | `rag.jsonl` | the first 5 clauses of the ranked list |
| `rag_top2` | `rag_top2.jsonl` | the first 2 clauses of the same ranked list |

`rag` and `rag_top2` must use the same retrieval: the same query, the same
embedding model and the same ranked list. `rag_top2` takes the first two
clauses of the list that `rag` takes five from. This is why one
`retrieval.jsonl` serves both.

## `baseline.jsonl`, `full_rulebook.jsonl`, `rag.jsonl`, `rag_top2.jsonl`

One row per claim: a `ClaimResult`. Write a row for every claim of the split.
A claim without a row counts as `NEEDS_REVIEW` with no findings. When a run
fails for a claim, still write its row, with the label `NEEDS_REVIEW` and a
message in `errors`.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `claim_id` | string | yes | The folder name of the claim, for example `dev_0004`. |
| `config` | string | yes | `baseline`, `full_rulebook`, `rag` or `rag_top2`: the setup of this file. |
| `label` | string | yes | `NEEDS_REVIEW` or `NO_ISSUES_DETECTED`. |
| `findings` | list of findings | no, default `[]` | The faults the run reports. |
| `judgments` | list of judgments | no, default `[]` | One coverage judgment per invoice line. Empty for the baseline. |
| `unverified_fields` | list of strings | no, default `[]` | Extracted fields that failed verification, for example `invoice.patient_dob`. Not read by the metrics. |
| `errors` | list of strings | no, default `[]` | For example invalid output after one retry. A row with errors is counted. |

A finding:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `fault_type` | string | yes | `missing_field`, `identity_mismatch`, `line_total_error`, `invoice_form_mismatch`, `date_outside_coverage`, `limit_exceeded`, `excluded_service` or `unmet_condition`. |
| `line_no` | integer or null | no, default null | The line number printed on the invoice. Give it for `date_outside_coverage`, `excluded_service` and `unmet_condition`; without the right line the fault counts as missed. For the other five types it is ignored. |
| `message` | string | yes | What was found, for the reviewer. |
| `evidence` | list of evidence | no, default `[]` | A finding counts as backed when it has at least one piece of evidence and every quote is found in the document it names. |

A piece of evidence:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `source` | string | yes | `claim_form`, `invoice` or `plan_schedule`. |
| `quote` | string | yes | Text copied from that document. Runs of spaces are compared as one space. |

A judgment:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `line_no` | integer | yes | The line number printed on the invoice. One judgment per line: a line without a judgment counts as wrong, and so does a line with two judgments that disagree. |
| `category` | string | yes | Exactly one of `COVERED`, `EXCLUDED`, `CONDITION_NOT_MET` and `UNCLEAR`. |
| `clause_id` | string or null | no, default null | The cited clause, for example `C-012`. Null for `UNCLEAR`. |
| `line_quote` | string | yes | Text copied from the invoice line. May be empty for `UNCLEAR`. |
| `clause_quote` | string | yes | Text copied from the cited clause. May be empty for `UNCLEAR`. |
| `citation_valid` | boolean | no, default false | Set by code, never by the LLM: the quotes exist and the clause was given to the judge. |

The decision step turns a judgment into a finding: `EXCLUDED` gives a finding
of type `excluded_service` with that `line_no`, and `CONDITION_NOT_MET` gives
`unmet_condition` with that `line_no`. The fault metrics read `findings`
only. The line metrics read `judgments` only.

Example row:

```json
{
  "claim_id": "dev_0004",
  "config": "rag",
  "label": "NEEDS_REVIEW",
  "findings": [
    {
      "fault_type": "excluded_service",
      "line_no": 2,
      "message": "Line 2 is excluded by clause C-015.",
      "evidence": [{"source": "invoice", "quote": "Whole-body MRI, health screening package"}]
    }
  ],
  "judgments": [
    {
      "line_no": 1,
      "category": "COVERED",
      "clause_id": "C-001",
      "line_quote": "Office visit, follow-up",
      "clause_quote": "A follow-up office visit for the same problem is covered as well.",
      "citation_valid": true
    },
    {
      "line_no": 2,
      "category": "EXCLUDED",
      "clause_id": "C-015",
      "line_quote": "Whole-body MRI, health screening package",
      "clause_quote": "A whole-body MRI and a whole-body CT scan are excluded",
      "citation_valid": true
    }
  ],
  "unverified_fields": [],
  "errors": []
}
```

## `extraction.jsonl`

One row per claim: an `ExtractedClaim`. It is written once, because all
pipeline setups share the same extraction. A claim without a row has every
field wrong.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `claim_id` | string | yes | The folder name of the claim. |
| `claim_form` | object | yes | `plan_id`, `member_id`, `member_name`, `date_of_birth`, `provider_name`, `service_from`, `service_to`, `total_claimed`. Each is an extracted value, and all eight are required. |
| `invoice` | object | yes | `invoice_number`, `patient_name`, `patient_dob`, `total_charges` (extracted values, all required) and `line_items` (a list, default `[]`). |
| `plan` | object | yes | `plan_id`, `member_id`, `member_name`, `coverage_start`, `coverage_end` (extracted values, all required) and `limits` (a list, default `[]`). |

An item of `line_items`: `line_no` (integer, required) and `service_date`,
`description`, `amount` (extracted values, all required).

An item of `limits`: `category` and `limit` (extracted values, both
required). The rows are matched by the category text, so their order is
free. A row with the category `Annual maximum benefit` is ignored.

An extracted value:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `value` | string or null | no, default null | The value, either normalised (`2026-09-14`, `1215.00`) or as written in the document. Null or empty for a blank field. |
| `quote` | string | no, default `""` | Text copied from the source document. Checked for every field that has a value. |
| `verified` | boolean | no, default false | Set by code after checking the quote, never by the LLM. |

Example row:

```json
{
  "claim_id": "dev_0004",
  "claim_form": {
    "plan_id": {"value": "HP-GOLD-2026", "quote": "Plan ID: HP-GOLD-2026", "verified": true},
    "member_id": {"value": "M-448213", "quote": "Member ID: M-448213", "verified": true},
    "member_name": {"value": "Daniel Reyes", "quote": "Member name: Daniel Reyes", "verified": true},
    "date_of_birth": {"value": "1984-03-12", "quote": "Date of birth: 1984-03-12", "verified": true},
    "provider_name": {"value": "Riverside Medical Group", "quote": "Provider name: Riverside Medical Group", "verified": true},
    "service_from": {"value": "2026-09-14", "quote": "2026-09-14 to 2026-09-28", "verified": true},
    "service_to": {"value": "2026-09-28", "quote": "2026-09-14 to 2026-09-28", "verified": true},
    "total_claimed": {"value": "1215.00", "quote": "Total amount claimed: $1,215.00", "verified": true}
  },
  "invoice": {
    "invoice_number": {"value": "RMG-2026-0917", "quote": "Invoice number: RMG-2026-0917", "verified": true},
    "patient_name": {"value": "Daniel Reyes", "quote": "Patient: Daniel Reyes", "verified": true},
    "patient_dob": {"value": "1984-03-12", "quote": "Date of birth: 03/12/1984", "verified": true},
    "total_charges": {"value": "1215.00", "quote": "Total charges: $1,215.00", "verified": true},
    "line_items": [
      {
        "line_no": 1,
        "service_date": {"value": "2026-09-14", "quote": "2026-09-14", "verified": true},
        "description": {"value": "Office visit, evaluation of right knee pain", "quote": "Office visit, evaluation of right knee pain", "verified": true},
        "amount": {"value": "180.00", "quote": "$180.00", "verified": true}
      }
    ]
  },
  "plan": {
    "plan_id": {"value": "HP-GOLD-2026", "quote": "Plan ID: HP-GOLD-2026", "verified": true},
    "member_id": {"value": "M-448213", "quote": "Member ID: M-448213", "verified": true},
    "member_name": {"value": "Daniel Reyes", "quote": "Member name: Daniel Reyes", "verified": true},
    "coverage_start": {"value": "2026-01-01", "quote": "Coverage start date: 2026-01-01", "verified": true},
    "coverage_end": {"value": "2026-12-31", "quote": "Coverage end date: 2026-12-31", "verified": true},
    "limits": [
      {
        "category": {"value": "Imaging (MRI, CT)", "quote": "Imaging (MRI, CT)", "verified": true},
        "limit": {"value": "up to $2,000 per calendar year", "quote": "up to $2,000 per calendar year", "verified": true}
      }
    ]
  }
}
```

## `retrieval.jsonl`

One row per invoice line of every claim. It is written once and serves both
RAG setups.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `claim_id` | string | yes | The folder name of the claim. |
| `line_no` | integer | yes | The line number printed on the invoice. |
| `clause_ids` | list of strings | yes | The retrieved clause IDs **in rank order, best first**. At least 5. |

- **The order matters.** Recall at 1, 2, 3 and 5 is computed from the first
  1, 2, 3 and 5 clauses of this list. A list in another order gives wrong
  numbers without any error.
- The first 5 clauses are what the `rag` judge was given, and the first 2 are
  what the `rag_top2` judge was given.
- A list with fewer than 5 clauses makes recall at 5 "not available".
- A line without a row counts as not retrieved.
- An ordinary line counts as retrieved when at least one of its acceptable
  clauses is among the first k. An ambiguous line counts only when all of its
  acceptable clauses are there.

Example row:

```json
{"claim_id": "dev_0004", "line_no": 2, "clause_ids": ["C-015", "C-009", "C-016", "C-012", "C-011"]}
```

## `llm_calls.jsonl`

One row per LLM call, retries included.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `claim_id` | string | yes | The claim the call was made for. |
| `config` | string | yes | `baseline`, `full_rulebook`, `rag` or `rag_top2`. Use `pipeline` for a call that all pipeline setups share (the extraction); it is counted for `full_rulebook`, `rag` and `rag_top2`, and not for `baseline`. |
| `input_tokens` | integer | yes | Tokens sent. |
| `output_tokens` | integer | yes | Tokens received. |
| `latency_s` | number | yes | Seconds of the live call. The cache must store it, so that a replay logs the same number. |
| `stage` | string | no | `extraction`, `judge` or `baseline`. Not read by the metrics. |
| `model` | string | no | The model name. Not read by the metrics. |
| `cached` | boolean | no | True when the answer came from the cache. Not read by the metrics. |

Example row:

```json
{"claim_id": "dev_0004", "config": "rag_top2", "stage": "judge", "model": "example-model", "input_tokens": 420, "output_tokens": 150, "latency_s": 1.25, "cached": false}
```

## What the metrics read from the claim data

These files are written by the generator, not by the pipeline. The pipeline
must never read them.

- `data/claims/<split>/answers.jsonl`: the right answers.
- `data/claims/<split>/meta.jsonl`: how each claim was made. The metrics use
  `variations` and `reworded_lines` from it. A reworded line names its
  service in a provider's own words; the line metrics are reported for all
  lines, for the plain lines and for the reworded lines.
