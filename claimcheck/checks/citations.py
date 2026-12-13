"""Validate agent-proposed coverage judgments against supplied clause context."""

from __future__ import annotations

from claimcheck.schemas import CoverageJudgment


def validate_coverage_judgments(
    judgments: list[CoverageJudgment],
    *,
    supplied_clauses: dict[int, list[str]],
    invoice_line_text: dict[int, str],
    clause_text: dict[str, str],
) -> list[CoverageJudgment]:
    """Set citation_valid on each judgment; do not trust the LLM flag.

    A citation is valid only when:
    - clause_id was in the exact clause set returned for that line
    - line_quote is a verbatim substring of the invoice line text
    - clause_quote is a verbatim substring of the cited clause text
    """
    raise NotImplementedError(
        "Stub: set citation_valid from supplied_clauses and verbatim quote checks."
    )
