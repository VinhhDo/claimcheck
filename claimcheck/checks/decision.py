"""Final decision policy for insurance claim review."""

from __future__ import annotations

from claimcheck.schemas import (
    CoverageJudgment,
    Evidence,
    FaultType,
    Finding,
    Label,
    SourceDoc
)

def coverage_findings(
    judgments: list[CoverageJudgment]
) -> list[Finding]:
    """Convert coverage judgments into structured findings."""

    findings = []

    fault_mapping = {
        "EXCLUDED": FaultType.EXCLUDED_SERVICE,
        "CONDITION_NOT_MET": FaultType.UNMET_CONDITION
    }

    for judgment in judgments:

        if judgment.category not in fault_mapping:
            continue

        fault_type = fault_mapping[judgment.category]

        evidence = []

        if judgment.citation_valid and judgment.line_quote.strip():
            evidence.append(
                Evidence(
                    source=SourceDoc.INVOICE,
                    quote=judgment.line_quote
                )
            )

        if judgment.category == "EXCLUDED":
            message = (
                f"Service on invoice line {judgment.line_no} "
                f"was identified as excluded."
            )

        else:
            message = (
                f"Service on invoice line {judgment.line_no} "
                f"has an unmet coverage condition."
            )

        findings.append(
            Finding(
                fault_type=fault_type,
                line_no=judgment.line_no,
                message=message,
                evidence=evidence
            )
        )

    return findings

def judgment_needs_review(
    judgment: CoverageJudgment
) -> bool:
    """Determine whether an individual judgment requires review."""

    if judgment.category != "COVERED":
        return True

    if not judgment.citation_valid:
        return True

    if not judgment.clause_id:
        return True

    if not judgment.line_quote.strip():
        return True

    if not judgment.clause_quote.strip():
        return True

    return False

def decide_label(
    *,
    findings: list[Finding],
    judgments: list[CoverageJudgment],
    unverified_fields: list[str],
    errors: list[str],
    expected_line_nos: list[int] | None = None
) -> Label:
    """Assign the final claim review label using Python rules."""

    # Check 1: Business rule violations
    if findings:
        return Label.NEEDS_REVIEW

    # Check 2: Unverified extracted information
    if unverified_fields:
        return Label.NEEDS_REVIEW

    # Check 3: Pipeline errors
    if errors:
        return Label.NEEDS_REVIEW

    # Check 4: Missing invoice lines or judgments
    if not expected_line_nos or not judgments:
        return Label.NEEDS_REVIEW

    # Check 5: Duplicate expected invoice lines
    if len(expected_line_nos) != len(set(expected_line_nos)):
        return Label.NEEDS_REVIEW

    # Check 6: Missing, duplicate or unexpected judgments
    actual_line_nos = [
        judgment.line_no for judgment in judgments
    ]

    if sorted(actual_line_nos) != sorted(expected_line_nos):
        return Label.NEEDS_REVIEW

    # Check 7: Coverage and citation validation
    for judgment in judgments:

        if judgment_needs_review(judgment):
            return Label.NEEDS_REVIEW

    # All checks passed
    return Label.NO_ISSUES_DETECTED