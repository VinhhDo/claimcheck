"""Step 01 (Role 1): the six deterministic faults, and how faults share a claim.

Each inject_* function takes the data of one claim, makes exactly one fault
in it, and returns an InjectedFault that says what changed. The two judge
faults (excluded service, unmet condition) are in rulebook_cases.py.

faults_present() holds the case rules: what each fault means on the claim
data. The generator calls it on every claim it makes, to confirm that the
claim has exactly the faults it was meant to have and no other.

These rules are the generator's own definition of each fault. They read the
claim data, never the text of a document and never the pipeline's output.
"""

from __future__ import annotations

import random
from datetime import timedelta

from claimcheck.datagen.base import FIRST_NAMES, LAST_NAMES, LIMITS, ClaimData, Line, exceeded_limits
from claimcheck.datagen.faults import JUDGE_FAULTS, compatible
from claimcheck.datagen.rulebook_cases import inject_excluded_service, inject_unmet_condition, lines_of_case
from claimcheck.datagen.service_table import services
from claimcheck.datagen.templates import money
from claimcheck.schemas import FaultType, InjectedFault

# ---------------------------------------------------------------- the case rules

FORM_FIELDS = [
    "claim_form.plan_id",
    "claim_form.member_id",
    "claim_form.member_name",
    "claim_form.date_of_birth",
    "claim_form.provider_name",
    "claim_form.service_from",
    "claim_form.service_to",
    "claim_form.total_claimed",
]

# Fields that must say the same thing in every document that has them.
IDENTITY_GROUPS = [
    ["claim_form.member_name", "invoice.patient_name", "plan.member_name"],
    ["claim_form.date_of_birth", "invoice.patient_dob"],
    ["claim_form.member_id", "plan.member_id"],
]


def faults_present(data: ClaimData) -> set[FaultType]:
    """The faults this claim has, by the generator's case rules.

    A blank field is a missing field and nothing else: a rule that compares
    two values skips a value that is blank.
    """
    says = data.says
    found = set()

    # missing_field: a claim-form field is blank.
    if any(says(key) is None for key in FORM_FIELDS):
        found.add(FaultType.MISSING_FIELD)

    # identity_mismatch: two documents state different values for the same person.
    for group in IDENTITY_GROUPS:
        stated = {says(key) for key in group} - {None}
        if len(stated) > 1:
            found.add(FaultType.IDENTITY_MISMATCH)

    # line_total_error: the total printed on the invoice is not the sum of its lines.
    if says("invoice.total_charges") != data.total:
        found.add(FaultType.LINE_TOTAL_ERROR)

    # invoice_form_mismatch: the claim form and the invoice state different totals.
    form_total = says("claim_form.total_claimed")
    if form_total is not None and form_total != says("invoice.total_charges"):
        found.add(FaultType.INVOICE_FORM_MISMATCH)

    # date_outside_coverage: a service date is before the start or after the end of coverage.
    start, end = says("plan.coverage_start"), says("plan.coverage_end")
    if any(not start <= line.service_date <= end for line in data.lines):
        found.add(FaultType.DATE_OUTSIDE_COVERAGE)

    # limit_exceeded: the lines of one category go over its yearly limit.
    if exceeded_limits(data.lines):
        found.add(FaultType.LIMIT_EXCEEDED)

    # excluded_service: a line is a service the rulebook excludes (service table).
    if lines_of_case(data, "excluded"):
        found.add(FaultType.EXCLUDED_SERVICE)

    # unmet_condition: a line says that the condition of its clause is not met (service table).
    if lines_of_case(data, "unmet_condition"):
        found.add(FaultType.UNMET_CONDITION)

    return found


# ---------------------------------------------------------------- the six faults

# Claim-form fields that missing_field may leave blank. The dates of service
# are not offered: they are one printed line but two fields.
BLANKABLE = [
    "claim_form.plan_id",
    "claim_form.member_id",
    "claim_form.member_name",
    "claim_form.date_of_birth",
    "claim_form.provider_name",
    "claim_form.total_claimed",
]

# A field is not left blank when another fault of the same claim needs it:
# field -> the overrides that show such a fault is there.
NEEDED_BY_OTHER_FAULT = {
    "claim_form.member_name": ["invoice.patient_name"],
    "claim_form.date_of_birth": ["invoice.patient_dob"],
    "claim_form.member_id": ["plan.member_id"],
    "claim_form.total_claimed": ["invoice.total_charges", "claim_form.total_claimed"],
}


def inject_missing_field(data: ClaimData, rng: random.Random) -> InjectedFault:
    """One required claim-form field is left blank."""
    free = [
        key for key in BLANKABLE
        if not any(other in data.overrides for other in NEEDED_BY_OTHER_FAULT.get(key, []))
    ]
    key = rng.choice(free)
    data.overrides[key] = None
    return InjectedFault(
        fault_type=FaultType.MISSING_FIELD,
        note=f"{key} is blank on the claim form",
    )


def inject_identity_mismatch(data: ClaimData, rng: random.Random) -> InjectedFault:
    """The patient name, the date of birth or the member ID differs between documents."""
    kind = rng.choice(["name", "date_of_birth", "member_id"])

    if kind == "name":
        first, last = data.member_name.split(" ")
        if rng.random() < 0.5:
            first = rng.choice([name for name in FIRST_NAMES if name != first])
        else:
            last = rng.choice([name for name in LAST_NAMES if name != last])
        wrong = f"{first} {last}"
        data.overrides["invoice.patient_name"] = wrong
        note = f"invoice patient name is {wrong}; the claim form and plan schedule say {data.member_name}"

    elif kind == "date_of_birth":
        born = data.date_of_birth
        if rng.random() < 0.5:
            wrong = born.replace(year=born.year + rng.choice([-3, -2, -1, 1, 2, 3]))
        else:
            wrong = born + timedelta(days=rng.choice([-9, -5, -2, -1, 1, 2, 5, 9]))
        data.overrides["invoice.patient_dob"] = wrong
        note = f"invoice date of birth is {wrong.isoformat()}; the claim form says {born.isoformat()}"

    else:
        prefix, digits = data.member_id[:2], list(data.member_id[2:])
        position = rng.randrange(len(digits))
        digits[position] = rng.choice([digit for digit in "0123456789" if digit != digits[position]])
        wrong = prefix + "".join(digits)
        data.overrides["plan.member_id"] = wrong
        note = f"plan schedule member ID is {wrong}; the claim form says {data.member_id}"

    return InjectedFault(fault_type=FaultType.IDENTITY_MISMATCH, note=note)


def inject_line_total_error(data: ClaimData, rng: random.Random) -> InjectedFault:
    """The total printed on the invoice is not the sum of its lines.

    The claim form repeats the printed total, so the form and the invoice
    still agree and this is not also an invoice_form_mismatch.
    """
    difference = rng.randrange(10, 205, 5) * 100
    wrong = data.total + rng.choice([-1, 1]) * difference
    if wrong <= 0:
        wrong = data.total + difference
    data.overrides["invoice.total_charges"] = wrong
    return InjectedFault(
        fault_type=FaultType.LINE_TOTAL_ERROR,
        note=f"invoice total is printed as {money(wrong)}; the lines add up to {money(data.total)}",
    )


def inject_invoice_form_mismatch(data: ClaimData, rng: random.Random) -> InjectedFault:
    """The claim-form total differs from the total printed on the invoice."""
    printed = data.says("invoice.total_charges")
    wrong = printed
    # Also stay away from the sum of the lines, in case the printed total is itself wrong.
    while wrong in (printed, data.total) or wrong <= 0:
        wrong = printed + rng.choice([-1, 1]) * rng.randrange(10, 205, 5) * 100
    data.overrides["claim_form.total_claimed"] = wrong
    return InjectedFault(
        fault_type=FaultType.INVOICE_FORM_MISMATCH,
        note=f"claim form total is {money(wrong)}; the invoice total is {money(printed)}",
    )


def inject_date_outside_coverage(data: ClaimData, rng: random.Random) -> InjectedFault:
    """One service date falls outside the coverage period.

    The whole claim is moved next to the start or the end of the coverage
    period: one line falls just outside it and every other line stays inside.
    """
    outside_by = timedelta(days=rng.randint(1, 10))
    inside_by = timedelta(days=rng.randint(0, 10))
    signed_after = data.date_signed - data.service_to

    if rng.random() < 0.5:
        # The last line falls after the end of coverage.
        target, others = data.lines[-1], data.lines[:-1]
        shift = (data.coverage_end - inside_by) - max(line.service_date for line in others)
        new_date = data.coverage_end + outside_by
        where = f"after the coverage end {data.coverage_end.isoformat()}"
    else:
        # The first line falls before the start of coverage.
        target, others = data.lines[0], data.lines[1:]
        shift = (data.coverage_start + inside_by) - min(line.service_date for line in others)
        new_date = data.coverage_start - outside_by
        where = f"before the coverage start {data.coverage_start.isoformat()}"

    for line in others:
        line.service_date += shift
    target.service_date = new_date
    data.date_signed = data.service_to + signed_after

    return InjectedFault(
        fault_type=FaultType.DATE_OUTSIDE_COVERAGE,
        line_no=target.line_no,
        note=f"line {target.line_no} has service date {new_date.isoformat()}, {where}",
    )


def inject_limit_exceeded(data: ClaimData, rng: random.Random) -> InjectedFault:
    """The lines of one category go over its yearly amount limit.

    Assumes the member has no earlier claims in the year, so only the lines
    of this claim count towards the limit. Every line of the category counts,
    whatever its coverage. A line that a judge fault has placed is never
    changed here: it stays as it is, and it counts if it is of this category.
    """
    category = rng.choice([key for key, limit in LIMITS.items() if limit.kind == "amount"])
    limit = LIMITS[category]
    plain = [service for service in services("covered", data.split, look_alike=False) if service.category == category]
    dearest = max(plain, key=lambda service: service.high)
    fixed = set(_judge_lines(data))

    def in_category():
        return [line for line in data.lines if line.category == category]

    def free_in_category():
        return [line for line in in_category() if line.line_no not in fixed]

    def total():
        return sum(line.amount for line in in_category())

    def over_the_limit():
        """Give the free lines of this category random services and prices; True if the limit is passed."""
        for _ in range(20):
            for line in free_in_category():
                service = rng.choice(plain)
                line.description = service.description
                line.amount = rng.choice(service.prices()) * 100
            if total() > limit.value * 100:
                return True
        return False

    # Turn other free lines into lines of this category, one at a time, until
    # random services and prices pass the limit.
    others = [line for line in data.lines if line.category != category and line.line_no not in fixed]
    rng.shuffle(others)
    while not over_the_limit():
        if others:
            others.pop().category = category
            continue
        # No line is left to turn: use the dearest service at its top price.
        for line in free_in_category():
            line.description = dearest.description
            line.amount = dearest.high * 100
        if total() <= limit.value * 100:
            raise RuntimeError(f"This claim has too few lines to pass the limit for {limit.label}")
        break

    numbers = ", ".join(str(line.line_no) for line in in_category())
    return InjectedFault(
        fault_type=FaultType.LIMIT_EXCEEDED,
        note=f"{limit.label}: lines {numbers} add up to {money(total())}; the limit is {limit.text}",
    )


# ---------------------------------------------------------------- several faults in one claim


def _judge_lines(data: ClaimData) -> list[int]:
    """The invoice lines that a judge fault has placed."""
    return lines_of_case(data, "excluded") + lines_of_case(data, "unmet_condition")


# The lines a limit fault needs for itself: two lines of the dearest plain
# service pass either amount limit.
LINES_FOR_LIMIT = 2


def _make_room(data: ClaimData, wanted: set[FaultType]) -> None:
    """Add lines until a limit fault has two lines that no judge fault uses.

    Each judge fault takes one line for itself. Only a claim of three lines
    that gets both judge faults and the limit fault is one line short. The
    new line is a plain covered service without an amount limit, on the last
    service date; the faults then change the lines as usual.
    """
    if FaultType.LIMIT_EXCEEDED not in wanted:
        return
    needed = len(wanted & set(JUDGE_FAULTS)) + LINES_FOR_LIMIT
    harmless = next(
        service
        for service in services("covered", data.split, look_alike=False)
        if service.category not in LIMITS or LIMITS[service.category].kind != "amount"
    )
    while len(data.lines) < needed:
        last = data.lines[-1]
        data.lines.append(
            Line(last.line_no + 1, last.service_date, harmless.description, harmless.category, harmless.low * 100)
        )

INJECTORS = {
    FaultType.MISSING_FIELD: inject_missing_field,
    FaultType.IDENTITY_MISMATCH: inject_identity_mismatch,
    FaultType.LINE_TOTAL_ERROR: inject_line_total_error,
    FaultType.INVOICE_FORM_MISMATCH: inject_invoice_form_mismatch,
    FaultType.DATE_OUTSIDE_COVERAGE: inject_date_outside_coverage,
    FaultType.LIMIT_EXCEEDED: inject_limit_exceeded,
    # The two judge faults come from the service table; see rulebook_cases.py.
    FaultType.EXCLUDED_SERVICE: inject_excluded_service,
    FaultType.UNMET_CONDITION: inject_unmet_condition,
}

# Faults are always applied in this order: first the ones that change the
# invoice lines, then the totals, then the fields of single documents.
# missing_field comes last, so it can avoid a field another fault needs.
APPLY_ORDER = [
    FaultType.EXCLUDED_SERVICE,
    FaultType.UNMET_CONDITION,
    FaultType.LIMIT_EXCEEDED,
    FaultType.DATE_OUTSIDE_COVERAGE,
    FaultType.LINE_TOTAL_ERROR,
    FaultType.INVOICE_FORM_MISMATCH,
    FaultType.IDENTITY_MISMATCH,
    FaultType.MISSING_FIELD,
]


def apply_faults(data: ClaimData, fault_types: list[FaultType], rng: random.Random) -> list[InjectedFault]:
    """Make the given faults in a clean claim and check that no other fault appeared."""
    wanted = set(fault_types)
    if len(wanted) != len(fault_types):
        raise ValueError(f"A fault type is listed twice: {[fault.value for fault in fault_types]}")
    for fault in wanted:
        if not all(compatible(fault, other) for other in wanted - {fault}):
            raise ValueError(f"These faults cannot be in the same claim: {sorted(f.value for f in wanted)}")

    _make_room(data, wanted)
    faults = [INJECTORS[fault](data, rng) for fault in APPLY_ORDER if fault in wanted]

    present = faults_present(data)
    if present != wanted:
        raise RuntimeError(
            f"Wanted {sorted(f.value for f in wanted)} but the claim has {sorted(f.value for f in present)}"
        )
    return faults
