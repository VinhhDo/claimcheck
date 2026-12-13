"""Step 01 (Role 1): generate synthetic claims with known right answers.

What the generator must do (from the proposal):
- Build each claim as three plain-text documents (claim form, invoice,
  plan schedule) in the style of data/sample_claim/.
- Follow the mix in faults.py, with a fixed quota per fault type, so each
  fault type appears in about 6-7 test claims.
- Inject faults from the eight FaultType values and record each one as an
  InjectedFault. Record actual counts per fault type for the report.
- Write a GroundTruth per claim from the generator's own metadata and case
  rules, never from the pipeline's logic: faults, expected label, true field
  values, and the acceptable rulebook clauses for each invoice line.
- Use a fixed seed so the same command always makes the same claims.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from claimcheck.schemas import CaseCategory, ClaimDocuments, GroundTruth


def generate_claim(
    claim_id: str,
    split: Literal["dev", "test"],
    category: CaseCategory,
    seed: int,
) -> tuple[ClaimDocuments, GroundTruth]:
    """Make one claim of the given category and its right answer."""
    raise NotImplementedError("Step 01: write the claim templates and fault injection.")


def generate_split(
    split: Literal["dev", "test"],
    mix: dict[CaseCategory, int],
    seed: int,
    out_dir: str | Path,
) -> list[GroundTruth]:
    """Make every claim of a split, save them, and return the answers."""
    raise NotImplementedError("Step 01: loop over the mix, call generate_claim, save with claimcheck.io.")
