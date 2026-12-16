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
    STATE_RETRIEVAL_IDS,
    STATE_SUPPLIED_CLAUSES,
    as_state_mapping,
    require_state,
)
from claimcheck.llm.rag import RETRIEVAL_POOL_K, RulebookRAG, default_rag, judge_k_for_config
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
    then retrieves clauses. ``rag`` and ``rag_top2`` share one ranked retrieval
    (pool of at least 5); only the slice shown to the judge differs.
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
    mode = (
        config_value
        if isinstance(config_value, str)
        else getattr(config_value, "value", str(config_value))
    )
    rag = _rag_from_state(tool_context)
    state = as_state_mapping(tool_context)

    if mode == Config.FULL_RULEBOOK.value:
        judge_clauses = rag.all_clauses()
        pool_ids: list[str] | None = None  # retrieval.jsonl is RAG-only
    elif mode == Config.BASELINE.value:
        return {
            "status": "error",
            "error_message": "get_policy_context is not used in baseline config",
            "line_no": line_no,
            "clauses": [],
        }
    else:
        judge_k = judge_k_for_config(mode)
        if judge_k is None:
            return {
                "status": "error",
                "error_message": f"no retrieval slice for config {mode!r}",
                "line_no": line_no,
                "clauses": [],
            }
        pool, judge_slice = rag.ranked_for_judge(
            description,
            judge_k=judge_k,
            pool_k=RETRIEVAL_POOL_K,
        )
        pool_ids = [c.clause_id for c in pool]
        judge_clauses = judge_slice

    clauses = [r.as_tool_dict() for r in judge_clauses]
    supplied = dict(state.get(STATE_SUPPLIED_CLAUSES) or {})
    supplied[line_no] = [c["clause_id"] for c in clauses]
    state[STATE_SUPPLIED_CLAUSES] = supplied

    # One retrieval.jsonl serves rag and rag_top2; do not write it for full_rulebook.
    if pool_ids is not None:
        retrieval = dict(state.get(STATE_RETRIEVAL_IDS) or {})
        retrieval[line_no] = pool_ids
        state[STATE_RETRIEVAL_IDS] = retrieval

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
    """
    raise NotImplementedError(
        "ADK stub: recompute totals from verified ExtractedClaim in "
        "tool_context.state and return quotes; never take amounts from the LLM."
    )
