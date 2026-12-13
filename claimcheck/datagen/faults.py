"""Fault types and the planned mix of cases for each split."""

from claimcheck.schemas import CaseCategory, FaultType

# Test set: 80 claims, mix from the proposal.
TEST_MIX = {
    CaseCategory.CLEAN: 16,
    CaseCategory.FORMAT_VARIATION: 12,
    CaseCategory.SINGLE_FAULT: 32,
    CaseCategory.MULTI_FAULT: 10,
    CaseCategory.AMBIGUOUS: 10,
}

# Dev set: 40 claims. The proposal gives no mix for dev; half the test mix is assumed.
DEV_MIX = {category: count // 2 for category, count in TEST_MIX.items()}

# Faults the deterministic checks should find (no rulebook clause needed).
CHECK_FAULTS = [
    FaultType.MISSING_FIELD,
    FaultType.IDENTITY_MISMATCH,
    FaultType.LINE_TOTAL_ERROR,
    FaultType.INVOICE_FORM_MISMATCH,
    FaultType.DATE_OUTSIDE_COVERAGE,
    FaultType.LIMIT_EXCEEDED,
]

# Faults the coverage judge should find. These need Role 3's rulebook,
# so build the six faults above first.
JUDGE_FAULTS = [
    FaultType.EXCLUDED_SERVICE,
    FaultType.UNMET_CONDITION,
]

ALL_FAULTS = CHECK_FAULTS + JUDGE_FAULTS

# THE SWITCH. False: the rulebook and the service table do not exist yet, so
# - faulty claims get only the six CHECK_FAULTS, and
# - AMBIGUOUS claims are skipped (their claim IDs stay free).
# True: all eight fault types are used and every claim is made. Set it to
# True only when the code in rulebook_cases.py is written, then generate again.
RULEBOOK_READY = False

# Pairs of faults that are never put in the same claim.
# A service outside the coverage period can fall in another calendar year,
# where it no longer counts towards a yearly limit, so the two would undo
# each other.
INCOMPATIBLE = [
    {FaultType.DATE_OUTSIDE_COVERAGE, FaultType.LIMIT_EXCEEDED},
]


def compatible(first: FaultType, second: FaultType) -> bool:
    """True if the two faults can be in the same claim."""
    return {first, second} not in INCOMPATIBLE
