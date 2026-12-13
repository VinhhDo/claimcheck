"""ADK function tools for ClaimCheck coverage judgment.

Return descriptive dicts with a ``status`` key (ADK convention). Claim-scoped
inputs come from ``tool_context`` state, not from LLM-invented amounts or IDs.

``tool_context`` may be a real ADK ToolContext or a plain dict in unit tests.
"""

from __future__ import annotations

from typing import Any

from claimcheck.adk.state import (
    STATE_CONFIG,
    STATE_EXTRACTED,
    STATE_SUPPLIED_CLAUSES,
    as_state_mapping,
    require_state,
)
from claimcheck.llm.rag import RulebookRAG, default_rag
from claimcheck.schemas import Config


def _rag_from_state(tool_context: Any) -> RulebookRAG:
    state = as_state_mapping(tool_context)
    rag = state.get("rag")
    if isinstance(rag, RulebookRAG):
        return rag
    return default_rag()


def _line_description(extracted: dict, line_no: int) -> str | None:
    for item in extracted.get("invoice", {}).get("line_items", []) or []:
        if int(item.get("line_no", -1)) == line_no:
            desc = item.get("description") or {}
            return desc.get("value")
    return None


def _plan_id(extracted: dict) -> str | None:
    for path in ("plan", "claim_form"):
        value = (extracted.get(path) or {}).get("plan_id") or {}
        if value.get("value"):
            return value["value"]
    return None


def get_policy_context(line_no: int, tool_context: Any) -> dict:
    """Return policy clauses for one invoice line (RAG top-k or full rulebook).

    Looks up the verified service description and plan id from claim state,
    then retrieves clauses. Same interface for Config.RAG and
    Config.FULL_RULEBOOK; only the clause set differs.
    """
    extracted = require_state(tool_context, STATE_EXTRACTED)
    if not isinstance(extracted, dict):
        extracted = extracted.model_dump()

    description = _line_description(extracted, line_no)
    if not description:
        return {
            "status": "error",
            "error_message": f"no verified description for invoice line {line_no}",
            "line_no": line_no,
            "clauses": [],
        }

    config_value = require_state(tool_context, STATE_CONFIG)
    mode = config_value if isinstance(config_value, str) else getattr(config_value, "value", str(config_value))
    rag = _rag_from_state(tool_context)

    if mode == Config.FULL_RULEBOOK.value:
        retrieved = rag.all_clauses()
    else:
        k = int(as_state_mapping(tool_context).get("rag_k", 5))
        retrieved = rag.retrieve(description, k=k)

    clauses = [r.as_tool_dict() for r in retrieved]
    state = as_state_mapping(tool_context)
    supplied = dict(state.get(STATE_SUPPLIED_CLAUSES) or {})
    supplied[line_no] = [c["clause_id"] for c in clauses]
    state[STATE_SUPPLIED_CLAUSES] = supplied

    return {
        "status": "success",
        "line_no": line_no,
        "service_description": description,
        "plan_id": _plan_id(extracted),
        "mode": mode,
        "clauses": clauses,
    }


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
