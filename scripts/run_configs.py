"""Run each evaluation config and write results/<split>/*.jsonl.

    python -m scripts.run_configs --split dev

Writes the files listed in docs/pipeline_output_files.md:
  baseline.jsonl, full_rulebook.jsonl, rag.jsonl, rag_top2.jsonl,
  extraction.jsonl, retrieval.jsonl, llm_calls.jsonl

rag and rag_top2 must share one ranked retrieval per invoice line (pool of
at least 5 clause ids); only the judge context size differs (5 vs 2).
"""

from __future__ import annotations

import argparse
from pathlib import Path

from claimcheck.schemas import Config


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=["dev", "test"], required=True)
    args = parser.parse_args()

    claims_dir = Path("data/claims") / args.split
    if not claims_dir.is_dir():
        raise SystemExit(f"missing claims split: {claims_dir}")

    raise NotImplementedError(
        "Wire claimcheck.pipeline.run_claim for each Config "
        f"({', '.join(c.value for c in Config)}), reuse one extraction and "
        "one retrieval.jsonl for rag + rag_top2, write via claimcheck.results_io."
    )


if __name__ == "__main__":
    main()
