"""Factory for the ClaimCheck coverage ADK agent.

Does not import google-adk at module load time. Call build_coverage_agent()
only when the stretch dependency is installed.

Reading rules come from the rulebook ``#`` header via
``claimcheck.llm.rulebook.reading_rules_prompt_block`` — never from
``data/answer_key/``.
"""

from __future__ import annotations

from typing import Any

from claimcheck.adk.tools import compare_invoice_amounts, get_policy_context
from claimcheck.llm.rulebook import reading_rules_prompt_block

AGENT_NAME = "claimcheck_coverage"

_CORE_INSTRUCTION = (
    "For each invoice line, call get_policy_context, then answer with exactly "
    "one of COVERED, EXCLUDED, CONDITION_NOT_MET, or UNCLEAR. Cite a clause "
    "that was returned (clause_id null only for UNCLEAR), and quote the "
    "invoice line and the cited clause verbatim. Call compare_invoice_amounts "
    "when totals may disagree. Do not set the claim label; Python sets "
    "NEEDS_REVIEW or NO_ISSUES_DETECTED after validating evidence. Do not use "
    "any answer key, service table, or clause-type labels outside the clauses "
    "and reading rules given to you."
)


def build_agent_instruction(*, rulebook_path: Any = None) -> str:
    """Judge instruction: six reading rules from the rulebook + core task."""
    rules = reading_rules_prompt_block(rulebook_path)
    return f"{rules}\n\n{_CORE_INSTRUCTION}"


# Built at import from the on-disk rulebook header (not answer_key).
AGENT_INSTRUCTION = build_agent_instruction()


def build_coverage_agent(model: str, *, rulebook_path: Any = None) -> Any:
    """Build the Google ADK Agent with the two ClaimCheck tools.

    Requires ``google-adk`` (listed in requirements.txt).
    """
    try:
        from google.adk.agents import Agent
    except ImportError as exc:  # pragma: no cover
        raise ImportError(
            "google-adk is not installed. Run: pip install -r requirements.txt"
        ) from exc

    instruction = (
        build_agent_instruction(rulebook_path=rulebook_path)
        if rulebook_path is not None
        else AGENT_INSTRUCTION
    )
    return Agent(
        name=AGENT_NAME,
        model=model,
        instruction=instruction,
        tools=[get_policy_context, compare_invoice_amounts],
    )
