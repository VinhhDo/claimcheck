"""Google ADK multitool stubs for coverage judgment (stretch).

See docs/adk-overview.md. These modules define the agent/tool surface without
depending on google-adk at import time. Implementations raise
NotImplementedError until the stretch path is wired.
"""

from claimcheck.adk.agent import AGENT_INSTRUCTION, build_coverage_agent
from claimcheck.adk.tools import compare_invoice_amounts, get_policy_context

__all__ = [
    "AGENT_INSTRUCTION",
    "build_coverage_agent",
    "compare_invoice_amounts",
    "get_policy_context",
]
