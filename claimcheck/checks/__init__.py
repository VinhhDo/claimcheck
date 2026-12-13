"""Deterministic checks, citation validation, and decision policy."""

from claimcheck.checks.citations import validate_coverage_judgments
from claimcheck.checks.decision import decide_label

__all__ = ["decide_label", "validate_coverage_judgments"]
