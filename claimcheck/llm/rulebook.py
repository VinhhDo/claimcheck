"""Parse the synthetic coverage rulebook from plain text.

Source of truth: data/rulebook/gold_2026.txt

Clause header format:
    ### <clause_id> | <category> | <outcome>
followed by one or more body lines until the next header or EOF.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

DEFAULT_RULEBOOK = (
    Path(__file__).resolve().parents[2] / "data" / "rulebook" / "gold_2026.txt"
)

HEADER_RE = re.compile(
    r"^###\s+(?P<clause_id>C-\d+)\s*\|\s*(?P<category>[^|]+)\s*\|\s*(?P<outcome>\w+)\s*$"
)


@dataclass(frozen=True)
class Clause:
    clause_id: str
    category: str
    outcome: str  # covered | excluded | conditional | limit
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
        title = f"{current['category']} ({current['outcome']})"
        clauses.append(
            Clause(
                clause_id=current["clause_id"],
                category=current["category"].strip(),
                outcome=current["outcome"].strip().lower(),
                title=title,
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


def load_rulebook(path: str | Path | None = None) -> list[Clause]:
    """Load and parse the rulebook file from disk."""
    path = Path(path) if path else DEFAULT_RULEBOOK
    return parse_rulebook_text(path.read_text(encoding="utf-8"))


def clauses_by_id(clauses: list[Clause]) -> dict[str, Clause]:
    return {c.clause_id: c for c in clauses}
