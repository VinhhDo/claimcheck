"""Step 01 (Role 1): the service table, the answer key behind every invoice line.

data/answer_key/service_table.json lists every service that can appear on an
invoice. It was written together with the rulebook (data/rulebook/). Only the
generator and the tests read it. The pipeline must never read it: it holds
the right answers.

data/answer_key/clause_types.json holds the type of every clause of the
rulebook: "covered", "excluded", "conditional" or "limit". The rulebook itself
carries no type, so the judge has to read the text of a clause. Only the
tests read the types, to check that the table and the rulebook fit together.

One row per invoice description:
- description         The exact text on the invoice, at most 45 characters.
- case                "covered", "excluded", "unmet_condition" or "ambiguous".
                      It fixes the judge's right answer for the line:
                      COVERED, EXCLUDED, CONDITION_NOT_MET or UNCLEAR.
- acceptable_clauses  The clause IDs that can justify that answer. For an
                      ambiguous row: the clause whose condition the line does
                      not state, or the two clauses the line cannot be
                      separated between.
- limit_category      "office", "imaging", "physio", "dme" or "none": the plan
                      limit the line counts towards, whatever its coverage.
- price_low, price_high  The price range in dollars, in steps of 5.
- look_alike          True for a covered row that looks like a problem, for
                      example a condition that is met.
- test_only           True for a row that only test claims may use, so the
                      dev claims never show it.
- reworded_from       Empty for a plain row. For a reworded row: the
                      description of its plain row. A reworded row names the
                      same service in a provider's own words and has the same
                      case, clauses, limit category and prices. Every row
                      except the ambiguous ones has one reworded row, so
                      about half of the invoice lines are reworded and the
                      plain lines are the control group.
- note                Why the case is what it is.

The keyword rule: a description contains a limit keyword if and only if its
limit_category is that limit (see limit_category_of). A check that matches
invoice lines to plan limits by keyword therefore agrees with this table.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

ANSWER_KEY = Path(__file__).resolve().parents[2] / "data" / "answer_key"
TABLE_PATH = ANSWER_KEY / "service_table.json"
CLAUSE_TYPES_PATH = ANSWER_KEY / "clause_types.json"

CLAUSE_TYPES = ("covered", "excluded", "conditional", "limit")

CASES = ("covered", "excluded", "unmet_condition", "ambiguous")
COLUMNS = (
    "description",
    "case",
    "acceptable_clauses",
    "limit_category",
    "price_low",
    "price_high",
    "look_alike",
    "test_only",
    "reworded_from",
    "note",
)

# The words that tie an invoice line to a plan limit. MRI and CT must be whole
# words in capitals; the others may appear in any case and inside a longer word
# ("braces", "crutches").
LIMIT_KEYWORDS = {
    "office": re.compile(r"office visit", re.IGNORECASE),
    "imaging": re.compile(r"\b(MRI|CT)\b"),
    "physio": re.compile(r"physiotherapy", re.IGNORECASE),
    "dme": re.compile(r"brace|crutch", re.IGNORECASE),
}


def limit_categories_of(description: str) -> list[str]:
    """Every plan limit whose keyword appears in a description."""
    return [category for category, keyword in LIMIT_KEYWORDS.items() if keyword.search(description)]


def limit_category_of(description: str) -> str:
    """The plan limit a description counts towards by its keywords, or "none"."""
    found = limit_categories_of(description)
    if len(found) > 1:
        raise ValueError(f"{description!r} has the keywords of more than one plan limit: {found}")
    return found[0] if found else "none"


@dataclass(frozen=True)
class Service:
    """One row of the service table."""

    description: str
    case: str  # one of CASES
    acceptable_clauses: tuple[str, ...]
    category: str  # the limit category: a key of LIMITS in base.py, or "none"
    low: int  # price range in dollars
    high: int
    look_alike: bool = False
    test_only: bool = False
    reworded_from: str = ""  # the description of the plain row, or "" for a plain row
    note: str = ""

    def prices(self) -> range:
        """Every price this service can have, in dollars."""
        return range(self.low, self.high + 1, 5)


def load_table(path: str | Path = TABLE_PATH) -> list[Service]:
    """Read the service table from disk."""
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    return [
        Service(
            description=row["description"],
            case=row["case"],
            acceptable_clauses=tuple(row["acceptable_clauses"]),
            category=row["limit_category"],
            low=row["price_low"],
            high=row["price_high"],
            look_alike=row["look_alike"],
            test_only=row["test_only"],
            reworded_from=row["reworded_from"],
            note=row["note"],
        )
        for row in rows
    ]


SERVICES = load_table()
BY_DESCRIPTION = {service.description: service for service in SERVICES}


def services(case: str, split: str, look_alike: bool | None = None) -> list[Service]:
    """The rows of one case that a split may use, in table order.

    Dev claims never use a test-only row. With look_alike, only the covered
    look-alikes (True) or only the plain rows (False).
    """
    return [
        service
        for service in SERVICES
        if service.case == case
        and (split == "test" or not service.test_only)
        and (look_alike is None or service.look_alike == look_alike)
    ]


def load_clause_types(path: str | Path = CLAUSE_TYPES_PATH) -> dict[str, str]:
    """Clause ID -> the type of the clause, from the answer key."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def case_of(description: str) -> str:
    """The case of an invoice description."""
    return BY_DESCRIPTION[description].case
