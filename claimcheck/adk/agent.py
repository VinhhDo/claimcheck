"""Factory stub for the ClaimCheck coverage ADK agent.

Does not import google-adk at module load time. Call build_coverage_agent()
only when the stretch dependency is installed.
"""

from __future__ import annotations

from typing import Any

from claimcheck.adk.tools import compare_invoice_amounts, get_policy_context

AGENT_NAME = "claimcheck_coverage"

AGENT_INSTRUCTION = (
    "For each invoice line, call get_policy_context, cite a clause that was "
    "returned, and quote the invoice line and the clause. Call "
    "compare_invoice_amounts when totals may disagree. Return UNCLEAR when "
    "evidence is missing or conflicting. Do not set the claim label; Python "
    "sets NEEDS_REVIEW or NO_ISSUES_DETECTED after validating evidence."
)


def build_coverage_agent(model: str) -> Any:
    """Build the Google ADK Agent with the two ClaimCheck tools.

    Requires ``google-adk``. Not installed by default; this is a stretch path.
    """
    try:
        from google.adk.agents import Agent
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise ImportError(
            "google-adk is not installed. Install it only when wiring the "
            "stretch ADK path; see docs/adk-overview.md."
        ) from exc

    return Agent(
        name=AGENT_NAME,
        model=model,
        instruction=AGENT_INSTRUCTION,
        tools=[get_policy_context, compare_invoice_amounts],
    )
