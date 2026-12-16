"""Google ADK multitool surface for coverage judgment (stretch).

See docs/adk-overview.md. ``get_policy_context`` is wired to the rulebook RAG;
``compare_invoice_amounts`` and full agent runs still need implementation.
``build_coverage_agent`` imports google-adk only when called.
"""

from claimcheck.adk.agent import (
    AGENT_INSTRUCTION,
    build_agent_instruction,
    build_coverage_agent,
)
from claimcheck.adk.tools import compare_invoice_amounts, get_policy_context

__all__ = [
    "AGENT_INSTRUCTION",
    "build_agent_instruction",
    "build_coverage_agent",
    "compare_invoice_amounts",
    "get_policy_context",
]
