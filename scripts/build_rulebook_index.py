"""Build the Chroma index from the synthetic rulebook text.

    python -m scripts.build_rulebook_index
    python -m scripts.build_rulebook_index --rulebook data/rulebook/gold_2026.txt

Writes data/chroma/ (gitignored). Re-run after editing the rulebook.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from claimcheck.llm.chroma_store import DEFAULT_PERSIST_DIR, rebuild_from_rulebook
from claimcheck.llm.rulebook import DEFAULT_RULEBOOK, load_rulebook


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--rulebook",
        type=Path,
        default=DEFAULT_RULEBOOK,
        help="Path to the rulebook text file",
    )
    parser.add_argument(
        "--persist-dir",
        type=Path,
        default=DEFAULT_PERSIST_DIR,
        help="Chroma persistence directory",
    )
    args = parser.parse_args()

    clauses = load_rulebook(args.rulebook)
    collection = rebuild_from_rulebook(args.rulebook, persist_dir=args.persist_dir)
    print(
        f"Indexed {len(clauses)} clauses into collection "
        f"'{collection.name}' at {args.persist_dir}"
    )


if __name__ == "__main__":
    main()
