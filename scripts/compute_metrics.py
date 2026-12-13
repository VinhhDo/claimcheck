"""Step 02 (Role 1): compute metrics for each config's results.

    python -m scripts.compute_metrics --split dev

Reads results/<split>/<config>.jsonl (written by scripts.run_configs) and
data/claims/<split>/answers.jsonl, and writes results/<split>/metrics.json.
"""

import argparse
import json
from pathlib import Path

from claimcheck.evaluation.metrics import compute_metrics
from claimcheck.io import load_answers
from claimcheck.schemas import ClaimResult, Config


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "test"], required=True)
    args = parser.parse_args()

    answers = load_answers(Path("data/claims") / args.split)
    results_dir = Path("results") / args.split
    report = {}
    for config in Config:
        path = results_dir / f"{config.value}.jsonl"
        if not path.exists():
            print(f"Skipping {config.value}: {path} not found")
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        results = [ClaimResult.model_validate_json(line) for line in lines if line.strip()]
        report[config.value] = compute_metrics(results, answers)

    out = results_dir / "metrics.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
