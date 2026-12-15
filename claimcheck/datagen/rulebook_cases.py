"""Step 01 (Role 1): everything in the generator that needs the rulebook.

The two judge faults, the ambiguous claims and the acceptable clauses all
come from the service table (see service_table.py), which was written
together with the rulebook in data/rulebook/.

- inject_excluded_service: one invoice line becomes a service the rulebook
  excludes.
- inject_unmet_condition: one invoice line becomes a service whose coverage
  condition the line says is not met.
- make_ambiguous: one invoice line becomes a service the rulebook cannot
  decide.
- acceptable_clauses: for every invoice line, the clauses that can justify
  its coverage judgment.

A line that is placed this way never moves the claim over a plan limit, and
it never replaces a line that another judge fault has already placed.
"""

from __future__ import annotations

import random

from claimcheck.datagen.base import ClaimData, Line, exceeded_limits
from claimcheck.datagen.service_table import BY_DESCRIPTION, Service, case_of, services
from claimcheck.schemas import FaultType, InjectedFault


def lines_of_case(data: ClaimData, case: str) -> list[int]:
    """The numbers of the invoice lines whose service has this case in the service table."""
    return [line.line_no for line in data.lines if case_of(line.description) == case]


def _place(data: ClaimData, rng: random.Random, case: str) -> tuple[Line, Service]:
    """One covered invoice line becomes a random service of the given case.

    The line and the service are picked at random among all pairs. A pair is
    used with the first price, in random order, that leaves the plan limits
    as they were. Rows without an amount limit always fit, so a pair is found
    as long as the claim has a covered line.
    """
    over_before = exceeded_limits(data.lines)
    covered = [line for line in data.lines if case_of(line.description) == "covered"]
    pairs = [(line, service) for line in covered for service in services(case, data.split)]
    rng.shuffle(pairs)
    for line, service in pairs:
        before = (line.description, line.category, line.amount)
        prices = list(service.prices())
        rng.shuffle(prices)
        for dollars in prices:
            line.description, line.category, line.amount = service.description, service.category, dollars * 100
            if exceeded_limits(data.lines) == over_before:
                return line, service
        line.description, line.category, line.amount = before
    raise RuntimeError(f"No {case} service fits this claim without passing a plan limit")


def _clauses(service: Service) -> str:
    return " and ".join(service.acceptable_clauses)


def inject_excluded_service(data: ClaimData, rng: random.Random) -> InjectedFault:
    """One invoice line becomes a service that the rulebook excludes."""
    line, service = _place(data, rng, "excluded")
    return InjectedFault(
        fault_type=FaultType.EXCLUDED_SERVICE,
        line_no=line.line_no,
        note=f"line {line.line_no} is '{service.description}', excluded by {_clauses(service)}",
    )


def inject_unmet_condition(data: ClaimData, rng: random.Random) -> InjectedFault:
    """One invoice line becomes a service whose coverage condition is not met."""
    line, service = _place(data, rng, "unmet_condition")
    return InjectedFault(
        fault_type=FaultType.UNMET_CONDITION,
        line_no=line.line_no,
        note=f"line {line.line_no} is '{service.description}', which does not meet the condition of {_clauses(service)}",
    )


def make_ambiguous(data: ClaimData, rng: random.Random) -> list[int]:
    """One invoice line becomes ambiguous. Returns its line number in a list.

    An ambiguous line is one that the rulebook cannot decide: it does not
    state the fact a conditional clause needs, or it fits two clauses with
    different outcomes and lacks the detail that separates them. The claim
    has no fault of the eight types, and its label is NEEDS_REVIEW.
    """
    line, _ = _place(data, rng, "ambiguous")
    return [line.line_no]


def acceptable_clauses(data: ClaimData) -> dict[int, list[str]]:
    """Invoice line number -> the clause IDs that can justify its coverage judgment.

    For an ambiguous line these are the clauses the line cannot be decided
    between, or the one clause whose condition it does not state.
    """
    return {line.line_no: list(BY_DESCRIPTION[line.description].acceptable_clauses) for line in data.lines}
