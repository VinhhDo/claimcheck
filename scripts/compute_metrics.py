"""Step 02 (Role 1): compute the metrics of every config and write the report tables.

    python -m scripts.compute_metrics --split dev
    python -m scripts.compute_metrics --split dev --input-price 1.00 --output-price 2.00

Reads, from data/claims/<split>/:
    answers.jsonl   the right answers
    meta.jsonl      format variations and reworded lines (optional)
    <claim_id>/     the three texts of each claim, to check the evidence quotes

Reads, from results/<split>/ (docs/pipeline_output_files.md has every field):
    baseline.jsonl, full_rulebook.jsonl, rag.jsonl, rag_top2.jsonl
                       one ClaimResult per line; one file per config
    extraction.jsonl   one ExtractedClaim per line (optional)
    retrieval.jsonl    the retrieved clauses per line in rank order, at least 5;
                       used for both rag configs (optional)
    llm_calls.jsonl    one row per LLM call, for cost and latency (optional)

Writes, into results/<split>/:
    metrics.json       every number
    metrics.md         the main tables, the configs side by side
    report_tables.md   the three result tables of the written report, ready to copy

A file that is missing makes its metrics "not available"; nothing is guessed.
The prices are dollars per million tokens; without them only tokens are reported.
"""

import argparse
import json
from pathlib import Path
from typing import Optional

from claimcheck.evaluation.metrics import (
    compute_extraction,
    compute_metrics,
    evaluated_claims,
    not_available,
    render_markdown,
    render_report_tables,
)
from claimcheck.io import load_answers, load_claim
from claimcheck.schemas import ClaimResult, Config, ExtractedClaim


def read_jsonl(path: Path) -> Optional[list[dict]]:
    """The rows of a .jsonl file, or None if the file does not exist."""
    if not path.exists():
        return None
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def build_report(
    split: str,
    claims_dir: Path,
    results_dir: Path,
    prices: Optional[tuple[float, float]] = None,
) -> dict:
    """Read the answers and every result file that exists, and compute all metrics."""
    answers = load_answers(claims_dir)
    meta_rows = read_jsonl(claims_dir / "meta.jsonl")
    meta = None if meta_rows is None else {row["claim_id"]: row for row in meta_rows}
    documents = {claim_id: load_claim(claims_dir / claim_id) for claim_id in evaluated_claims(answers)}
    retrieval = read_jsonl(results_dir / "retrieval.jsonl")
    calls = read_jsonl(results_dir / "llm_calls.jsonl")

    configs = {}
    for config in Config:
        rows = read_jsonl(results_dir / f"{config.value}.jsonl")
        if rows is None:
            configs[config.value] = not_available(f"{config.value}.jsonl not found")
            continue
        results = [ClaimResult.model_validate(row) for row in rows]
        configs[config.value] = compute_metrics(results, answers, config, meta, documents, retrieval, calls, prices)

    extraction_rows = read_jsonl(results_dir / "extraction.jsonl")
    if extraction_rows is None:
        extraction = not_available("extraction.jsonl not found")
    else:
        extractions = [ExtractedClaim.model_validate(row) for row in extraction_rows]
        extraction = compute_extraction(extractions, answers, documents)

    return {"split": split, "configs": configs, "extraction": extraction}


def write_report(report: dict, results_dir: Path) -> tuple[Path, Path, Path]:
    """Write metrics.json, metrics.md and report_tables.md. Returns the three paths."""
    json_path = results_dir / "metrics.json"
    markdown_path = results_dir / "metrics.md"
    tables_path = results_dir / "report_tables.md"
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    markdown_path.write_text(render_markdown(report), encoding="utf-8")
    tables_path.write_text(render_report_tables(report), encoding="utf-8")
    return json_path, markdown_path, tables_path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "test"], required=True)
    parser.add_argument("--input-price", type=float, help="dollars per million input tokens")
    parser.add_argument("--output-price", type=float, help="dollars per million output tokens")
    args = parser.parse_args()

    prices = None
    if args.input_price is not None and args.output_price is not None:
        prices = (args.input_price, args.output_price)

    results_dir = Path("results") / args.split
    report = build_report(args.split, Path("data/claims") / args.split, results_dir, prices)
    if all("available" in config for config in report["configs"].values()):
        raise SystemExit(f"No result files found in {results_dir}. Run scripts.run_configs first.")

    for path in write_report(report, results_dir):
        print(f"Wrote {path}")


if __name__ == "__main__":
    main()
