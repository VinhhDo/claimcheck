"""Step 01 (Role 1): generate synthetic claims with known right answers.

What the generator does (from the proposal):
- Builds each claim as three plain-text documents (claim form, invoice,
  plan schedule) in the style of data/sample_claim/.
- Follows the mix in faults.py and spreads the eight fault types evenly, so
  each type appears in about the same number of claims.
- Writes a GroundTruth per claim from the generator's own data and case
  rules, never from the pipeline's logic.
- Uses fixed seeds, so the same command always makes the same claims.

Keys of GroundTruth.field_values
--------------------------------
- One key per field of schemas.py, named "<document>.<field>":
  "claim_form.member_name", "invoice.total_charges", "plan.coverage_end", ...
  (the full list is DOC_FIELDS in base.py).
- Invoice lines: "invoice.line_items.<line number>.service_date",
  ".description" and ".amount". Line numbers start at 1.
- Plan limits: "plan.limits.<n>.category" and "plan.limits.<n>.limit", where
  n counts the limit rows of the plan schedule from 1, top to bottom. The
  "Annual maximum benefit" row is not a limit row, because schemas.py has no
  field for it.

Values are normalised: dates as YYYY-MM-DD, amounts as "1215.00", names, IDs
and free text exactly as written. A blank field is None. A value always
records what its own document says, so a wrong value made by a fault is
recorded as written.
"""

from __future__ import annotations

import json
import random
import re
import shutil
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal, Optional

from claimcheck.datagen import faults as fault_plan
from claimcheck.datagen.base import DOC_FIELDS, LIMITS, ClaimData, make_clean_claim
from claimcheck.datagen.faults import ALL_FAULTS, CHECK_FAULTS, JUDGE_FAULTS, compatible
from claimcheck.datagen.inject import apply_faults, faults_present
from claimcheck.datagen.rulebook_cases import acceptable_clauses, lines_of_case, make_ambiguous
from claimcheck.datagen.service_table import BY_DESCRIPTION
from claimcheck.datagen.templates import VARIATIONS, render_claim_form, render_invoice, render_plan_schedule
from claimcheck.io import save_answers, save_claim
from claimcheck.schemas import CaseCategory, ClaimDocuments, FaultType, GroundTruth, Label

# Files written next to the claim folders. The pipeline must never read them.
META_FILE = "meta.jsonl"  # how each claim was made, for failure analysis
COUNTS_FILE = "fault_counts.json"  # how many claims have each fault type, for the report

# How many faults a claim of each category has.
FAULTS_PER_CLAIM = {
    CaseCategory.CLEAN: [0],
    CaseCategory.FORMAT_VARIATION: [0],
    CaseCategory.SINGLE_FAULT: [1],
    CaseCategory.MULTI_FAULT: [2, 3],
    CaseCategory.AMBIGUOUS: [0],
}


# ---------------------------------------------------------------- the right answers


def normalise(value) -> Optional[str]:
    """A date, an amount in cents or a text, as it is stored in the right answers."""
    if value is None:
        return None
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, int):
        return f"{value // 100}.{value % 100:02d}"
    return value


def field_values(data: ClaimData) -> dict[str, Optional[str]]:
    """The normalised value of every field, as each document states it."""
    values = {key: normalise(data.says(key)) for key in DOC_FIELDS}
    for line in data.lines:
        prefix = f"invoice.line_items.{line.line_no}"
        values[f"{prefix}.service_date"] = normalise(line.service_date)
        values[f"{prefix}.description"] = line.description
        values[f"{prefix}.amount"] = normalise(line.amount)
    for number, limit in enumerate(LIMITS.values(), start=1):
        values[f"plan.limits.{number}.category"] = limit.label
        values[f"plan.limits.{number}.limit"] = limit.text
    return values


# ---------------------------------------------------------------- one claim


def render(data: ClaimData, style: str = "default") -> tuple[str, str, str]:
    """The three documents of a claim: claim form, invoice, plan schedule."""
    return render_claim_form(data, style), render_invoice(data, style), render_plan_schedule(data, style)


def visible_variations(data: ClaimData) -> list[str]:
    """The format variations that change the text of this claim."""
    default = render(data)
    return [name for name in VARIATIONS if render(data, name) != default]


def pick_style(data: ClaimData, rng: random.Random, wanted: Optional[list[str]] = None) -> str:
    """The style of a claim with format variations: the variations joined with "+".

    wanted are the variations the plan asks for. Without it, one or two are
    picked at random. Every variation must change the text of this claim. A
    variation can leave a claim unchanged, for example "amount_no_comma" when
    every amount is under $1,000; such a variation is replaced by another one.
    """
    visible = visible_variations(data)
    if wanted is None:
        wanted = rng.sample(visible, rng.choice([1, 2]))
    unknown = set(wanted) - set(VARIATIONS)
    if unknown:
        raise ValueError(f"Unknown format variation: {sorted(unknown)}")

    chosen = [name for name in wanted if name in visible]
    spare = [name for name in visible if name not in wanted]
    while len(chosen) < len(wanted):
        chosen.append(spare.pop(rng.randrange(len(spare))))
    return "+".join(sorted(chosen))


def pick_least_used(counts: dict, size: int, rng: random.Random, can_share=lambda first, second: True) -> list:
    """Pick `size` keys of counts, least used first. Ties are broken at random.

    counts says how many claims already have each key. can_share says
    whether two keys may be picked together.
    """
    least_used_first = sorted(counts, key=lambda key: (counts[key], rng.random()))
    picked = []
    for key in least_used_first:
        if len(picked) < size and all(can_share(key, other) for other in picked):
            picked.append(key)
    return picked


def pick_faults(counts: dict[FaultType, int], size: int, rng: random.Random) -> list[FaultType]:
    """Pick `size` fault types that can share a claim, least used first."""
    return pick_least_used(counts, size, rng, compatible)


@dataclass
class BuiltClaim:
    """One generated claim with everything known about it."""

    docs: ClaimDocuments
    truth: GroundTruth
    data: ClaimData
    style: str  # "default", or the format variations joined with "+"
    ambiguous_lines: list[int]  # invoice lines the rulebook cannot decide


def build_claim(
    claim_id: str,
    split: Literal["dev", "test"],
    category: CaseCategory,
    seed: int,
    fault_types: Optional[list[FaultType]] = None,
    variations: Optional[list[str]] = None,
) -> BuiltClaim:
    """Make one claim of the given category.

    fault_types says which faults a faulty claim gets. variations says which
    format variations the claim is written with. Without them, the faults of
    a faulty claim and the variations of a format-variation claim are picked
    at random, and a faulty claim is written in the default format.

    The clean data is drawn first from the seed and the faults second. The
    variations come last, so a faulty claim has the same faults and the same
    right answers with or without a variation.
    """
    rng = random.Random(seed)
    data = make_clean_claim(rng, split)
    style = "default"
    faults = []
    ambiguous_lines = []

    sizes = FAULTS_PER_CLAIM[category]
    if fault_types is None:
        fault_types = []
        if sizes != [0]:
            fault_types = pick_faults({fault: 0 for fault in usable_faults()}, rng.choice(sizes), rng)
    if len(fault_types) not in sizes:
        raise ValueError(f"A {category.value} claim cannot have {len(fault_types)} faults")
    if variations and category in (CaseCategory.CLEAN, CaseCategory.AMBIGUOUS):
        raise ValueError(f"A {category.value} claim cannot have format variations")
    if variations and fault_types and len(variations) != 1:
        raise ValueError("A faulty claim can have one format variation at most")

    if category == CaseCategory.AMBIGUOUS:
        ambiguous_lines = make_ambiguous(data, rng)
    if fault_types:
        faults = apply_faults(data, list(fault_types), rng)
    elif faults_present(data):
        raise RuntimeError(f"A {category.value} claim has faults: {faults_present(data)}")
    if lines_of_case(data, "ambiguous") != ambiguous_lines:
        raise RuntimeError(f"A {category.value} claim has ambiguous lines: {lines_of_case(data, 'ambiguous')}")
    if variations or category == CaseCategory.FORMAT_VARIATION:
        style = pick_style(data, rng, variations or None)

    claim_form, invoice, plan_schedule = render(data, style)
    docs = ClaimDocuments(claim_id=claim_id, claim_form=claim_form, invoice=invoice, plan_schedule=plan_schedule)
    needs_review = bool(faults) or category == CaseCategory.AMBIGUOUS
    truth = GroundTruth(
        claim_id=claim_id,
        split=split,
        category=category,
        faults=faults,
        expected_label=Label.NEEDS_REVIEW if needs_review else Label.NO_ISSUES_DETECTED,
        field_values=field_values(data),
        acceptable_clauses=acceptable_clauses(data),
        ambiguous_lines=ambiguous_lines,
    )
    return BuiltClaim(docs, truth, data, style, ambiguous_lines)


def generate_claim(
    claim_id: str,
    split: Literal["dev", "test"],
    category: CaseCategory,
    seed: int,
    fault_types: Optional[list[FaultType]] = None,
    variations: Optional[list[str]] = None,
) -> tuple[ClaimDocuments, GroundTruth]:
    """Make one claim of the given category and its right answer."""
    built = build_claim(claim_id, split, category, seed, fault_types, variations)
    return built.docs, built.truth


# ---------------------------------------------------------------- a whole split


@dataclass(frozen=True)
class Slot:
    """The plan for one claim of a split."""

    index: int  # 1, 2, 3, ... gives the claim ID, e.g. dev_0007
    category: CaseCategory
    fault_types: tuple[FaultType, ...] = ()
    variations: tuple[str, ...] = ()

    @property
    def needs_rulebook(self) -> bool:
        """True if this claim cannot be made before the rulebook exists."""
        return self.category == CaseCategory.AMBIGUOUS or any(fault in JUDGE_FAULTS for fault in self.fault_types)


def usable_faults() -> list[FaultType]:
    """All eight fault types, or only the six deterministic ones while the rulebook is missing."""
    return ALL_FAULTS if fault_plan.RULEBOOK_READY else CHECK_FAULTS


def plan_split(
    mix: dict[CaseCategory, int],
    seed: int,
    fault_types: Optional[list[FaultType]] = None,
    split: Literal["dev", "test"] = "dev",
) -> list[Slot]:
    """Decide the category and the fault types of every claim of a split.

    - The order is shuffled with the seed, so a claim ID does not reveal the
      category of its claim. The shuffle comes first, so the category of a
      claim ID does not depend on which fault types are in use.
    - The quota: each faulty claim gets the fault types used least so far, so
      all types end up in about the same number of claims.
    - Every third multi-fault claim has three faults; the others have two.
    - Format variations are spread the same way, counted over all claims of
      the split and only among the variations that change the claim's text.
      Every second format-variation claim has two variations; the others
      have one.
    - Every second single-fault claim and every second multi-fault claim
      has one format variation; the others are in the default format.
      Clean and ambiguous claims are always in the default format.

    fault_types are the types to spread over the claims. Without it, they are
    the usable ones (see usable_faults). split says which rows of the service
    table the planned claims may use.
    """
    rng = random.Random(seed)
    categories = [category for category, count in mix.items() for _ in range(count)]
    rng.shuffle(categories)

    fault_counts = {fault: 0 for fault in (fault_types or usable_faults())}
    variation_counts = {name: 0 for name in VARIATIONS}
    seen = Counter()  # how many claims of each category so far
    slots = []
    for index, category in enumerate(categories, start=1):
        seen[category] += 1
        every_second = seen[category] % 2 == 0
        faults, how_many_variations = [], 0
        if category == CaseCategory.SINGLE_FAULT:
            faults = pick_faults(fault_counts, 1, rng)
            how_many_variations = 1 if every_second else 0
        elif category == CaseCategory.MULTI_FAULT:
            faults = pick_faults(fault_counts, 3 if seen[category] % 3 == 0 else 2, rng)
            how_many_variations = 1 if every_second else 0
        elif category == CaseCategory.FORMAT_VARIATION:
            how_many_variations = 2 if every_second else 1

        variations = []
        if how_many_variations:
            # Only offer the variations that change this claim's text.
            data = _planned_data(category, claim_seed(seed, index), faults, split)
            offered = {name: variation_counts[name] for name in visible_variations(data)}
            variations = pick_least_used(offered, how_many_variations, rng)

        for fault in faults:
            fault_counts[fault] += 1
        for name in variations:
            variation_counts[name] += 1
        slots.append(Slot(index, category, tuple(faults), tuple(variations)))
    return slots


def _planned_data(category: CaseCategory, seed: int, faults: list[FaultType], split: str) -> ClaimData:
    """The data a planned claim will have, to see which variations change its text.

    While the rulebook switch is off, a claim with a judge fault is not
    built; its clean data is used instead.
    """
    needs_rulebook = any(fault in JUDGE_FAULTS for fault in faults) and not fault_plan.RULEBOOK_READY
    if not faults or needs_rulebook:
        return make_clean_claim(random.Random(seed), split)
    return build_claim("plan", split, category, seed, faults).data


def claim_seed(split_seed: int, index: int) -> int:
    """The seed of one claim: the split seed followed by the claim's number."""
    return split_seed * 10_000 + index


def count_claims(slots: list[Slot]) -> dict:
    """Claims per category, claims per fault type and fault instances, for the report."""
    per_fault = Counter(fault for slot in slots for fault in slot.fault_types)
    per_category = Counter(slot.category for slot in slots)
    return {
        "claims": len(slots),
        "claims_per_category": {category.value: per_category[category] for category in CaseCategory},
        "claims_per_fault_type": {fault.value: per_fault[fault] for fault in ALL_FAULTS},
        "fault_instances": sum(per_fault.values()),
    }


def count_service_rows(built_claims: list[BuiltClaim]) -> dict:
    """How the rows of the service table are used, for the report.

    For each group of rows: the invoice lines that use one, how many of
    those lines are reworded (a provider's own words), the distinct rows
    used, and how many of those are test-only rows.
    """
    def group_of(description: str) -> str:
        service = BY_DESCRIPTION[description]
        if service.case == "covered":
            return "covered_look_alike" if service.look_alike else "covered_plain"
        return service.case

    lines = Counter()
    reworded = Counter()
    rows: dict[str, set[str]] = {}
    with_look_alike = 0
    for built in built_claims:
        groups = [group_of(line.description) for line in built.data.lines]
        with_look_alike += "covered_look_alike" in groups
        for line, group in zip(built.data.lines, groups):
            lines[group] += 1
            reworded[group] += bool(BY_DESCRIPTION[line.description].reworded_from)
            rows.setdefault(group, set()).add(line.description)
    report = {
        group: {
            "lines": lines[group],
            "reworded_lines": reworded[group],
            "distinct_rows": len(rows.get(group, ())),
            "test_only_rows": sum(BY_DESCRIPTION[description].test_only for description in rows.get(group, ())),
        }
        for group in ["covered_plain", "covered_look_alike", "excluded", "unmet_condition", "ambiguous"]
    }
    report["claims_with_a_look_alike"] = with_look_alike
    return report


def generate_split(
    split: Literal["dev", "test"],
    mix: dict[CaseCategory, int],
    seed: int,
    out_dir: str | Path,
) -> list[GroundTruth]:
    """Make every claim of a split, save them, and return the answers.

    Writes into out_dir:
    - <claim_id>/claim_form.txt, invoice.txt, plan_schedule.txt
    - answers.jsonl      the right answers (one GroundTruth per line)
    - meta.jsonl         how each claim was made, for failure analysis
    - fault_counts.json  claims per category and per fault type, and how the
                         rows of the service table are used, for the report
    The pipeline may read only the three text files of a claim.

    While RULEBOOK_READY is False, only the six deterministic fault types
    are used, and the ambiguous claims are skipped and listed in
    fault_counts.json. A skipped claim keeps its claim ID.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _remove_old_claims(split, out_dir)

    planned = plan_split(mix, seed, split=split)
    made, skipped = [], []
    answers, meta = [], []
    built_claims = []
    for slot in planned:
        if slot.needs_rulebook and not fault_plan.RULEBOOK_READY:
            skipped.append(slot)
            continue
        claim_id = f"{split}_{slot.index:04d}"
        built = build_claim(
            claim_id, split, slot.category, claim_seed(seed, slot.index), list(slot.fault_types), list(slot.variations)
        )
        save_claim(built.docs, out_dir)
        made.append(slot)
        built_claims.append(built)
        answers.append(built.truth)
        meta.append({
            "claim_id": claim_id,
            "category": slot.category.value,
            "seed": claim_seed(seed, slot.index),
            "variations": [] if built.style == "default" else built.style.split("+"),
            "fault_types": [fault.fault_type.value for fault in built.truth.faults],
            "fault_notes": [fault.note for fault in built.truth.faults],
            "ambiguous_lines": built.ambiguous_lines,
            # the lines that name their service in a provider's own words (see service_table.py)
            "reworded_lines": [
                line.line_no for line in built.data.lines if BY_DESCRIPTION[line.description].reworded_from
            ],
        })

    save_answers(answers, out_dir)
    meta_lines = [json.dumps(row) for row in meta]
    (out_dir / META_FILE).write_text("\n".join(meta_lines) + "\n", encoding="utf-8")

    per_variation = Counter(name for row in meta for name in row["variations"])
    faulty = [row for row in meta if row["fault_types"]]
    with_variation = sum(1 for row in faulty if row["variations"])
    counts = {
        "split": split,
        "rulebook_ready": fault_plan.RULEBOOK_READY,
        "generated": count_claims(made),
        "planned": count_claims(planned),
        "claims_per_variation": {name: per_variation[name] for name in VARIATIONS},
        "faulty_claims": {"with_variation": with_variation, "without_variation": len(faulty) - with_variation},
        "service_rows": count_service_rows(built_claims),
        "skipped_claims": [
            {
                "claim_id": f"{split}_{slot.index:04d}",
                "category": slot.category.value,
                "fault_types": [fault.value for fault in slot.fault_types],
            }
            for slot in skipped
        ],
    }
    (out_dir / COUNTS_FILE).write_text(json.dumps(counts, indent=2) + "\n", encoding="utf-8")

    if skipped:
        per_category = Counter(slot.category.value for slot in skipped)
        detail = ", ".join(f"{count} {name}" for name, count in per_category.items())
        print(
            f"Note: skipped {len(skipped)} of {len(planned)} {split} claims that need the rulebook ({detail}). "
            f"Only the six deterministic fault types are used until RULEBOOK_READY is True."
        )
    return answers


def _remove_old_claims(split: str, out_dir: Path) -> None:
    """Delete the claim folders of an earlier run, so out_dir holds exactly this run.

    Only folders named like dev_0001 are deleted. Nothing else is touched.
    """
    for folder in out_dir.iterdir():
        if folder.is_dir() and re.fullmatch(rf"{split}_\d{{4}}", folder.name):
            shutil.rmtree(folder)
