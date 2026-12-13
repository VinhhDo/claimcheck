"""Step 01 (Role 1), blocked: everything that needs the rulebook plugs in here.

Nothing in this file works yet. It needs two things from Role 3:
- the rulebook (data/rulebook/), and
- the service table: every service that can appear on an invoice, with its
  coverage case and the clauses that can justify the judgment of that line.
  The table must be stored outside data/rulebook/, because retrieval indexes
  that folder and the judge must never see the right answers.

When both exist:
1. Load the service table here and let base.py take its services from it.
2. Write the three functions below that raise RulebookNotReady.
3. Write acceptable_clauses().
4. Set RULEBOOK_READY = True in faults.py and generate the claims again.
"""

from __future__ import annotations

import random

from claimcheck.datagen.base import ClaimData
from claimcheck.schemas import InjectedFault


class RulebookNotReady(RuntimeError):
    """This part of the generator needs the rulebook and the service table."""


def inject_excluded_service(data: ClaimData, rng: random.Random) -> InjectedFault:
    """One invoice line becomes a service that the rulebook excludes."""
    raise RulebookNotReady("excluded_service needs the service table.")


def inject_unmet_condition(data: ClaimData, rng: random.Random) -> InjectedFault:
    """One invoice line becomes a service whose coverage condition is not met."""
    raise RulebookNotReady("unmet_condition needs the service table.")


def make_ambiguous(data: ClaimData, rng: random.Random) -> list[int]:
    """One or more invoice lines become ambiguous. Returns their line numbers.

    An ambiguous line is one that the rulebook cannot decide: its description
    fits two clauses with different outcomes, or lacks a detail a clause needs.
    The claim has no fault of the eight types, and its label is NEEDS_REVIEW.
    """
    raise RulebookNotReady("Ambiguous claims need the service table.")


def acceptable_clauses(data: ClaimData) -> dict[int, list[str]]:
    """Invoice line number -> the clause IDs that can justify its coverage judgment.

    Empty until the service table exists.
    """
    return {}
