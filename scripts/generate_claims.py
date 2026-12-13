"""Step 01 (Role 1): generate the dev or test claims.

    python -m scripts.generate_claims --split dev
    python -m scripts.generate_claims --split test

Writes data/claims/<split>/<claim_id>/*.txt and data/claims/<split>/answers.jsonl.
The test claims stay out of git until the freeze (see .gitignore).
"""

import argparse
from pathlib import Path

from claimcheck.datagen.faults import DEV_MIX, TEST_MIX
from claimcheck.datagen.generator import generate_split

SEEDS = {"dev": 1001, "test": 2002}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "test"], required=True)
    args = parser.parse_args()

    mix = DEV_MIX if args.split == "dev" else TEST_MIX
    out_dir = Path("data/claims") / args.split
    answers = generate_split(args.split, mix, SEEDS[args.split], out_dir)
    print(f"Wrote {len(answers)} {args.split} claims to {out_dir}")


if __name__ == "__main__":
    main()
