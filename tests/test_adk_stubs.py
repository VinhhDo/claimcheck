"""Smoke tests for the ADK stub surface (no google-adk required)."""

import pytest

from claimcheck.adk import (
    AGENT_INSTRUCTION,
    build_coverage_agent,
    compare_invoice_amounts,
    get_policy_context,
)
from claimcheck.adk.state import (
    STATE_CLAIM_ID,
    STATE_CONFIG,
    as_state_mapping,
    require_state,
)
from claimcheck.checks.decision import judgment_needs_review
from claimcheck.pipeline import build_agent_state
from claimcheck.schemas import (
    Config,
    CoverageJudgment,
    ExtractedClaim,
    ExtractedValue,
    ClaimFormFields,
    InvoiceFields,
    PlanFields,
    UNCLEAR,
)


def _empty_extracted(claim_id: str = "dev_0001") -> ExtractedClaim:
    empty = ExtractedValue(value=None, quote="", verified=False)
    return ExtractedClaim(
        claim_id=claim_id,
        claim_form=ClaimFormFields(
            plan_id=empty,
            member_id=empty,
            member_name=empty,
            date_of_birth=empty,
            provider_name=empty,
            service_from=empty,
            service_to=empty,
            total_claimed=empty,
        ),
        invoice=InvoiceFields(
            invoice_number=empty,
            patient_name=empty,
            patient_dob=empty,
            total_charges=empty,
            line_items=[],
        ),
        plan=PlanFields(
            plan_id=empty,
            member_id=empty,
            member_name=empty,
            coverage_start=empty,
            coverage_end=empty,
            limits=[],
        ),
    )


def test_tools_are_stubs():
    with pytest.raises(NotImplementedError):
        get_policy_context(2, {STATE_CLAIM_ID: "dev_0001"})
    with pytest.raises(NotImplementedError):
        compare_invoice_amounts({STATE_CLAIM_ID: "dev_0001"})


def test_build_coverage_agent_requires_adk():
    with pytest.raises(ImportError, match="google-adk"):
        build_coverage_agent("unused-model")


def test_agent_instruction_forbids_setting_label():
    assert "Do not set the claim label" in AGENT_INSTRUCTION


def test_build_agent_state_keys():
    state = build_agent_state(
        claim_id="dev_0001",
        config=Config.RAG,
        extracted=_empty_extracted(),
        findings=[],
        unverified_fields=["invoice.patient_dob"],
    )
    assert state[STATE_CLAIM_ID] == "dev_0001"
    assert state[STATE_CONFIG] == "rag"
    assert require_state(state, STATE_CLAIM_ID) == "dev_0001"
    assert as_state_mapping(state) is state


def test_unclear_judgment_needs_review():
    j = CoverageJudgment(
        line_no=2,
        category=UNCLEAR,
        clause_id=None,
        line_quote="MRI",
        clause_quote="",
        citation_valid=False,
    )
    assert judgment_needs_review(j) is True
