"""Shared data contract for ClaimCheck.

DRAFT: the team agrees on these models at the Monday kickoff. After that,
change this file only after the other roles have looked at the change,
because every stage reads or writes these types.

Flow of the types:
    ClaimDocuments -> ExtractedClaim (stage 1, LLM)
                   -> list[Finding] (stage 2, deterministic checks)
                   -> list[CoverageJudgment] (stage 3, LLM + RAG)
                   -> ClaimResult (stage 4, code sets the label)
    GroundTruth is the right answer for one generated claim (Role 1).
"""

from __future__ import annotations

from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------- enums


class SourceDoc(str, Enum):
    CLAIM_FORM = "claim_form"
    INVOICE = "invoice"
    PLAN_SCHEDULE = "plan_schedule"


class Label(str, Enum):
    """The only two final labels. NO_ISSUES_DETECTED does not mean cleared."""

    NEEDS_REVIEW = "NEEDS_REVIEW"
    NO_ISSUES_DETECTED = "NO_ISSUES_DETECTED"


class FaultType(str, Enum):
    """The eight fault types the generator injects and the system should find."""

    MISSING_FIELD = "missing_field"
    IDENTITY_MISMATCH = "identity_mismatch"
    LINE_TOTAL_ERROR = "line_total_error"
    INVOICE_FORM_MISMATCH = "invoice_form_mismatch"
    DATE_OUTSIDE_COVERAGE = "date_outside_coverage"
    LIMIT_EXCEEDED = "limit_exceeded"
    EXCLUDED_SERVICE = "excluded_service"
    UNMET_CONDITION = "unmet_condition"


class CaseCategory(str, Enum):
    CLEAN = "clean"
    FORMAT_VARIATION = "format_variation"  # harmless differences, e.g. date format
    SINGLE_FAULT = "single_fault"
    MULTI_FAULT = "multi_fault"
    AMBIGUOUS = "ambiguous"


class Config(str, Enum):
    """The setups the evaluation compares."""

    BASELINE = "baseline"  # one prompt does everything
    FULL_RULEBOOK = "full_rulebook"  # pipeline, judge sees every clause
    RAG = "rag"  # pipeline, judge sees the 5 best retrieved clauses
    RAG_TOP2 = "rag_top2"  # the same as RAG, but the judge sees only the 2 best retrieved clauses


UNCLEAR = "UNCLEAR"  # coverage category when the judge cannot decide


# ---------------------------------------------------------------- input


class ClaimDocuments(BaseModel):
    """One claim: three plain-text documents."""

    claim_id: str
    claim_form: str
    invoice: str
    plan_schedule: str


# ---------------------------------------------------------------- stage 1: extraction


class ExtractedValue(BaseModel):
    value: Optional[str] = None  # None when the field is missing
    quote: str = ""  # verbatim text from the source document
    verified: bool = False  # set by code after checking the quote, never by the LLM


class ClaimFormFields(BaseModel):
    plan_id: ExtractedValue
    member_id: ExtractedValue
    member_name: ExtractedValue
    date_of_birth: ExtractedValue
    provider_name: ExtractedValue
    service_from: ExtractedValue
    service_to: ExtractedValue
    total_claimed: ExtractedValue


class LineItem(BaseModel):
    line_no: int
    service_date: ExtractedValue
    description: ExtractedValue
    amount: ExtractedValue


class InvoiceFields(BaseModel):
    invoice_number: ExtractedValue
    patient_name: ExtractedValue
    patient_dob: ExtractedValue
    total_charges: ExtractedValue
    line_items: list[LineItem] = Field(default_factory=list)


class PlanLimit(BaseModel):
    category: ExtractedValue  # e.g. "Imaging (MRI, CT)"
    limit: ExtractedValue  # e.g. "up to $2,000 per calendar year"


class PlanFields(BaseModel):
    plan_id: ExtractedValue
    member_id: ExtractedValue
    member_name: ExtractedValue
    coverage_start: ExtractedValue
    coverage_end: ExtractedValue
    limits: list[PlanLimit] = Field(default_factory=list)


class ExtractedClaim(BaseModel):
    claim_id: str
    claim_form: ClaimFormFields
    invoice: InvoiceFields
    plan: PlanFields


# ---------------------------------------------------------------- stages 2-4


class Evidence(BaseModel):
    source: SourceDoc
    quote: str


class Finding(BaseModel):
    fault_type: FaultType
    line_no: Optional[int] = None  # invoice line, when the finding is about one line
    message: str
    evidence: list[Evidence] = Field(default_factory=list)


class CoverageJudgment(BaseModel):
    """One judgment per invoice line item."""

    line_no: int
    # Exactly one of COVERED, EXCLUDED, CONDITION_NOT_MET, UNCLEAR
    # (see docs/pipeline_output_files.md).
    category: str
    clause_id: Optional[str] = None  # null for UNCLEAR
    line_quote: str  # verbatim from the invoice line; may be empty for UNCLEAR
    clause_quote: str  # verbatim from the cited clause; may be empty for UNCLEAR
    citation_valid: bool = False  # set by code, never by the LLM


class ClaimResult(BaseModel):
    claim_id: str
    config: Config
    label: Label
    findings: list[Finding] = Field(default_factory=list)
    judgments: list[CoverageJudgment] = Field(default_factory=list)
    unverified_fields: list[str] = Field(default_factory=list)  # e.g. "invoice.patient_dob"
    errors: list[str] = Field(default_factory=list)  # e.g. invalid output after one retry


# ---------------------------------------------------------------- ground truth (Role 1)


class InjectedFault(BaseModel):
    fault_type: FaultType
    line_no: Optional[int] = None
    note: str = ""  # what was changed, for debugging and failure analysis


class GroundTruth(BaseModel):
    """The right answer for one generated claim. Comes from the generator's
    own metadata and case rules, never from the pipeline's decision logic."""

    claim_id: str
    split: Literal["dev", "test"]
    category: CaseCategory
    faults: list[InjectedFault] = Field(default_factory=list)  # = expected findings
    expected_label: Label
    # True value of each field after normalization, keyed like "claim_form.member_name"
    # or "invoice.line_items.2.amount". Used for extraction accuracy.
    field_values: dict[str, Optional[str]] = Field(default_factory=dict)
    # Invoice line number -> clause ids that can correctly justify its coverage judgment.
    acceptable_clauses: dict[int, list[str]] = Field(default_factory=dict)
    # Invoice lines the rulebook cannot decide; the judge should answer UNCLEAR for them.
    # Filled only for ambiguous claims.
    ambiguous_lines: list[int] = Field(default_factory=list)
    # For injection-attack variants: the claim_id of the same claim without the attack.
    attack_of: Optional[str] = None
