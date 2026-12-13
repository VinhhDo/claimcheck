"""ADK function-tool stubs for ClaimCheck coverage judgment.

Return descriptive dicts with a ``status`` key (ADK convention). Claim-scoped
inputs come from ``tool_context`` state, not from LLM-invented amounts or IDs.

google-adk is optional: ``tool_context`` may be a real ToolContext or a plain
dict used in unit tests.
"""

from __future__ import annotations

from typing import Any


def get_policy_context(line_no: int, tool_context: Any) -> dict:
    """Return policy clauses for one invoice line (RAG top-k or full rulebook).

    Looks up the verified service description and plan id from claim state,
    then retrieves clauses. Same interface for Config.RAG and
    Config.FULL_RULEBOOK; only the clause set differs.

    Expected success shape::

        {
            "status": "success",
            "line_no": 2,
            "service_description": "...",
            "plan_id": "HP-GOLD-2026",
            "mode": "rag",
            "clauses": [
                {"clause_id": "C-014", "title": "...", "text": "...", "rank": 1}
            ],
        }
    """
    raise NotImplementedError(
        "ADK stub: load verified line/plan from tool_context.state, then "
        "query Chroma (rag) or return all applicable clauses (full_rulebook)."
    )


def compare_invoice_amounts(tool_context: Any) -> dict:
    """Compare line-item sum, invoice total, and claim-form total.

    Uses verified extracted values from claim state only. Do not accept dollar
    amounts as tool arguments from the model.

    Expected success shape::

        {
            "status": "success",
            "line_item_sum": 1215.0,
            "invoice_total": 1215.0,
            "claim_form_total": 1215.0,
            "line_total_ok": true,
            "invoice_form_match": true,
            "evidence": [
                {"source": "invoice", "quote": "Total charges: $1,215.00"},
                {"source": "claim_form", "quote": "Total amount claimed: $1,215.00"}
            ],
        }
    """
    raise NotImplementedError(
        "ADK stub: recompute totals from verified ExtractedClaim in "
        "tool_context.state and return quotes; never take amounts from the LLM."
    )
