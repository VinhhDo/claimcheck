"""Connect the four stages. ADK stretch path is stubbed for stage 3.

Flow:
    ClaimDocuments
        -> ExtractedClaim          (stage 1: LLM extraction + quote verify)
        -> list[Finding]           (stage 2: deterministic checks, always run)
        -> ADK agent + tools       (stage 3 stretch: coverage judgment)
        -> list[CoverageJudgment]  (validated by code)
        -> ClaimResult             (stage 4: decision policy in code)

Result file shapes: docs/pipeline_output_files.md
"""

from __future__ import annotations

from claimcheck.adk.state import (
    STATE_CLAIM_ID,
    STATE_CONFIG,
    STATE_EXTRACTED,
    STATE_FINDINGS,
    STATE_UNVERIFIED_FIELDS,
)
from claimcheck.checks.decision import coverage_findings, decide_label
from claimcheck.schemas import (
    ClaimDocuments,
    ClaimResult,
    Config,
    CoverageJudgment,
    ExtractedClaim,
    Finding,
)


def expected_line_nos(extracted: ExtractedClaim) -> list[int]:
    """Invoice line numbers the decision policy must see judgments for."""
    return [item.line_no for item in extracted.invoice.line_items]


def run_claim(docs: ClaimDocuments, config: Config) -> ClaimResult:
    """Run the full pipeline for one claim under one evaluation config."""
    raise NotImplementedError(
        "Wire stages 1-4. For Config.RAG / RAG_TOP2 / FULL_RULEBOOK, "
        "call run_coverage_agent after required checks; never let the agent "
        "set ClaimResult.label. Write outputs via claimcheck.results_io."
    )


def build_agent_state(
    *,
    claim_id: str,
    config: Config,
    extracted: ExtractedClaim,
    findings: list[Finding],
    unverified_fields: list[str],
) -> dict:
    """Claim-scoped state for ADK ToolContext (or a plain dict in tests)."""
    return {
        STATE_CLAIM_ID: claim_id,
        STATE_CONFIG: config.value if isinstance(config, Config) else config,
        STATE_EXTRACTED: extracted.model_dump(),
        STATE_FINDINGS: [f.model_dump() for f in findings],
        STATE_UNVERIFIED_FIELDS: list(unverified_fields),
    }


def run_coverage_agent(
    *,
    extracted: ExtractedClaim,
    state: dict,
    config: Config,
) -> list[CoverageJudgment]:
    """Stage 3 stretch: ADK agent proposes one judgment per invoice line.

    Runner must have already run required deterministic checks. This function
    must not set the claim label. Reading rules come from the rulebook header
    in the agent instruction; never load data/answer_key.
    """
    raise NotImplementedError(
        "ADK stub: load agent via claimcheck.adk.build_coverage_agent, "
        "seed ToolContext.state from build_agent_state, collect proposed "
        "judgments, then validate with claimcheck.checks.validate_coverage_judgments."
    )


def apply_decision_policy(
    *,
    claim_id: str,
    config: Config,
    findings: list[Finding],
    judgments: list[CoverageJudgment],
    unverified_fields: list[str],
    errors: list[str],
    expected_line_nos: list[int] | None = None,
) -> ClaimResult:
    """Stage 4: code sets the label; agent output is evidence only.

    Pass ``expected_line_nos`` (invoice line numbers from extraction). Without
    them, ``decide_label`` always returns NEEDS_REVIEW.

    Per docs/pipeline_output_files.md:
    - baseline rows use empty ``judgments``
    - EXCLUDED / CONDITION_NOT_MET judgments become findings for fault metrics
    """
    line_nos = list(expected_line_nos) if expected_line_nos is not None else []
    coverage = coverage_findings(judgments)
    all_findings = list(findings) + coverage
    label = decide_label(
        findings=all_findings,
        judgments=judgments,
        unverified_fields=unverified_fields,
        errors=errors,
        expected_line_nos=line_nos,
    )
    return ClaimResult(
        claim_id=claim_id,
        config=config,
        label=label,
        findings=all_findings,
        judgments=judgments,
        unverified_fields=unverified_fields,
        errors=errors,
    )
