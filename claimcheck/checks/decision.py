"""Stage 4: code-only decision policy. The ADK agent never sets the label."""

from __future__ import annotations

from claimcheck.schemas import CoverageJudgment, Finding, Label, UNCLEAR


def decide_label(
    *,
    findings: list[Finding],
    judgments: list[CoverageJudgment],
    unverified_fields: list[str],
    errors: list[str],
    expected_line_nos: list[int] | None = None,
) -> Label:
    """Return NEEDS_REVIEW unless every gate passes.

    Any failed check, unverified field, missing judgment, UNCLEAR category,
    invalid citation, or pipeline error yields NEEDS_REVIEW.
    NO_ISSUES_DETECTED does not mean the claim is cleared.
    """
    raise NotImplementedError(
        "Stub: implement the gates in the docstring; agent output cannot override."
    )


def judgment_needs_review(judgment: CoverageJudgment) -> bool:
    """True when a single judgment alone forces NEEDS_REVIEW."""
    if judgment.category == UNCLEAR:
        return True
    if not judgment.citation_valid:
        return True
    if not judgment.clause_id:
        return True
    return False
