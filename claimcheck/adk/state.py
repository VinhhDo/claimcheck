"""Claim-scoped keys stored in ADK ToolContext.state (or a plain dict in tests).

The runner loads verified extraction, config, and stage-2 findings into state
before the agent runs. Tools read these keys; they must not trust
model-supplied member ids or dollar amounts.
"""

from __future__ import annotations

from typing import Any, Mapping, MutableMapping

# Keys written by the Python runner, read by tools.
STATE_CLAIM_ID = "claim_id"
STATE_CONFIG = "config"  # claimcheck.schemas.Config value
STATE_EXTRACTED = "extracted"  # ExtractedClaim as dict or model
STATE_FINDINGS = "findings"  # list[Finding] as dicts
STATE_UNVERIFIED_FIELDS = "unverified_fields"
STATE_SUPPLIED_CLAUSES = "supplied_clauses"  # line_no -> list[clause_id] shown to judge
STATE_RETRIEVAL_IDS = "retrieval_clause_ids"  # line_no -> ranked pool (>=5) for retrieval.jsonl


def as_state_mapping(tool_context: Any) -> MutableMapping[str, Any]:
    """Return a writable mapping from an ADK ToolContext or a plain dict."""
    if isinstance(tool_context, Mapping):
        return tool_context  # type: ignore[return-value]
    state = getattr(tool_context, "state", None)
    if state is None:
        raise TypeError("tool_context must be a Mapping or expose .state")
    return state


def require_state(tool_context: Any, key: str) -> Any:
    state = as_state_mapping(tool_context)
    if key not in state:
        raise KeyError(f"missing claim state key: {key}")
    return state[key]
