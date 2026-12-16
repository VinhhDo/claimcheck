"""Parse the synthetic coverage rulebook from plain text.

Source of truth: data/rulebook/gold_2026.txt

Clause header format:
    ### <clause_id> | <family>
followed by one or more body lines until the next header or EOF.

Headers carry no verdict. Reading rules live in the ``#`` comment block above
the first clause and are extracted separately for the judge prompt.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

DEFAULT_RULEBOOK = (
    Path(__file__).resolve().parents[2] / "data" / "rulebook" / "gold_2026.txt"
)

HEADER_RE = re.compile(
    r"^###\s+(?P<clause_id>C-\d+)\s*\|\s*(?P<category>.+?)\s*$"
)

READING_RULE_RE = re.compile(r"^#\s*(\d+)\.\s+(.*)$")


@dataclass(frozen=True)
class Clause:
    clause_id: str
    category: str  # family / section name from the header
    title: str
    text: str
    plan_id: str = "HP-GOLD-2026"

    def embed_text(self) -> str:
        """Canonical text used for embedding and citation."""
        return f"{self.title}. {self.text}"


def parse_rulebook_text(raw: str, *, plan_id: str = "HP-GOLD-2026") -> list[Clause]:
    """Parse rulebook markdown-ish text into Clause records."""
    clauses: list[Clause] = []
    current: dict[str, str] | None = None
    body: list[str] = []

    def flush() -> None:
        nonlocal current, body
        if current is None:
            return
        text = " ".join(line.strip() for line in body if line.strip())
        if not text:
            raise ValueError(f"clause {current['clause_id']} has an empty body")
        category = current["category"].strip()
        clauses.append(
            Clause(
                clause_id=current["clause_id"],
                category=category,
                title=category,
                text=text,
                plan_id=plan_id,
            )
        )
        current = None
        body = []

    for line in raw.splitlines():
        match = HEADER_RE.match(line.strip())
        if match:
            flush()
            current = match.groupdict()
            continue
        if current is not None and not line.startswith("#"):
            body.append(line)

    flush()
    if not clauses:
        raise ValueError("rulebook text contained no clauses")
    return clauses


def parse_reading_rules(raw: str) -> list[str]:
    """Extract the six numbered reading rules from the ``#`` header block.

    Continues a rule onto following ``#`` comment lines that are not a new
    numbered item until the first clause header.
    """
    rules: dict[int, list[str]] = {}
    current: int | None = None

    for line in raw.splitlines():
        if HEADER_RE.match(line.strip()):
            break
        if not line.startswith("#"):
            continue
        numbered = READING_RULE_RE.match(line)
        if numbered:
            current = int(numbered.group(1))
            rules[current] = [numbered.group(2).strip()]
            continue
        if current is None:
            continue
        # Continuation of the previous numbered rule (drop leading "# ").
        cont = line.lstrip("#").strip()
        if cont:
            rules[current].append(cont)

    if not rules:
        raise ValueError("rulebook header contained no numbered reading rules")
    return [
        f"{n}. {' '.join(parts)}"
        for n, parts in sorted(rules.items())
    ]


def load_rulebook(path: str | Path | None = None) -> list[Clause]:
    """Load and parse the rulebook file from disk."""
    path = Path(path) if path else DEFAULT_RULEBOOK
    return parse_rulebook_text(path.read_text(encoding="utf-8"))


def load_reading_rules(path: str | Path | None = None) -> list[str]:
    """Load the six reading rules from the rulebook header (not answer_key)."""
    path = Path(path) if path else DEFAULT_RULEBOOK
    return parse_reading_rules(path.read_text(encoding="utf-8"))


def reading_rules_prompt_block(path: str | Path | None = None) -> str:
    """Plain-text block of reading rules for the judge / agent instruction."""
    rules = load_reading_rules(path)
    return "Reading rules (part of the rulebook):\n" + "\n".join(rules)


def clauses_by_id(clauses: list[Clause]) -> dict[str, Clause]:
    return {c.clause_id: c for c in clauses}
