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
