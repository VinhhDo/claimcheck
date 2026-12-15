"""Step 01 (Role 1): generate the dev or test claims.

    python -m scripts.generate_claims --split dev
    python -m scripts.generate_claims --split test

Writes into data/claims/<split>/: one folder per claim with its three text
files, answers.jsonl (the right answers), meta.jsonl (how each claim was
made) and fault_counts.json (counts for the report).

The test claims stay out of git until the freeze (see .gitignore). They can
only be generated once the rulebook is ready, because they must come from
the final generator.
"""

import argparse
from pathlib import Path

from claimcheck.datagen import faults
from claimcheck.datagen.generator import generate_split

SEEDS = {"dev": 1001, "test": 2002}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "test"], required=True)
    args = parser.parse_args()

    if args.split == "test" and not faults.RULEBOOK_READY:
        raise SystemExit(
            "The test claims are not generated yet. They must come from the final generator, "
            "so set RULEBOOK_READY = True in claimcheck/datagen/faults.py first."
        )

    mix = faults.DEV_MIX if args.split == "dev" else faults.TEST_MIX
    out_dir = Path("data/claims") / args.split
    answers = generate_split(args.split, mix, SEEDS[args.split], out_dir)
    print(f"Wrote {len(answers)} {args.split} claims to {out_dir}")


if __name__ == "__main__":
    main()
