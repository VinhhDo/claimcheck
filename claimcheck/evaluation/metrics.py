"""Step 02 (Role 1): compare pipeline results with the right answers.

Metrics to report (from the proposal), for each Config:

Claim level
- label accuracy
- false-clearance rate: faulty or ambiguous claims labeled NO_ISSUES_DETECTED
- unnecessary-review rate: clean and format-variation claims labeled NEEDS_REVIEW

Finding level
- fault precision and recall (missed-fault and false-flag rates),
  matched on fault type and line number; per fault type as raw counts only

Other
- extraction accuracy (against GroundTruth.field_values)
- evidence validity, citation validity, citation correctness
  (cited clause is in GroundTruth.acceptable_clauses for that line)
- retrieval recall@k (RAG config only)
- abstention on ambiguous cases
- cost and latency (from the LLM client's log)

Aggregate rates get counts and 95% confidence intervals (Wilson interval).
"""

from __future__ import annotations

import math

from claimcheck.schemas import ClaimResult, GroundTruth


def wilson_interval(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95% confidence interval for a rate. Returns (0, 0) when total is 0."""
    if total == 0:
        return (0.0, 0.0)
    p = successes / total
    denom = 1 + z**2 / total
    center = (p + z**2 / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z**2 / (4 * total**2)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def compute_metrics(
    results: list[ClaimResult],
    answers: dict[str, GroundTruth],
) -> dict:
    """Return every metric above for one config's results."""
    raise NotImplementedError("Step 02: implement the metrics listed in this module's docstring.")
