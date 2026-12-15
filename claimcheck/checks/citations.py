"""Verify coverage citations against invoice lines and policy clauses."""

from claimcheck.schemas import CoverageJudgment, UNCLEAR
from claimcheck.checks.quotes import verify_quote


def validate_coverage_judgments(
    judgments: list[CoverageJudgment],
    *,
    supplied_clauses: dict[int, list[str]],
    invoice_line_text: dict[int, str],
    clause_text: dict[str, str],
) -> list[CoverageJudgment]:
    """Validate citations independently of the LLM."""

    for judgment in judgments:

        # Reset any verification supplied by the AI
        judgment.citation_valid = False

        # Unclear judgments require human review
        if judgment.category == UNCLEAR:
            continue

        if not judgment.clause_id:
            continue

        # Retrieve the relevant invoice line and clauses
        line_no = judgment.line_no
        clause_id = judgment.clause_id

        available_clauses = supplied_clauses.get(line_no, [])

        invoice_text = invoice_line_text.get(line_no, "")

        policy_text = clause_text.get(clause_id, "")

        # Check 1: Clause was supplied to the AI
        if clause_id not in available_clauses:
            continue

        # Check 2: Invoice quotation exists
        if not verify_quote(judgment.line_quote, invoice_text):
            continue

        # Check 3: Policy quotation exists
        if not verify_quote(judgment.clause_quote, policy_text):
            continue

        # All checks passed
        judgment.citation_valid = True

    return judgments