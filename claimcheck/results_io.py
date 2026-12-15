"""Write pipeline result files described in docs/pipeline_output_files.md.

All files live under results/<split>/ as JSON Lines (one object per line).
Shapes match claimcheck/schemas.py and what scripts/compute_metrics.py reads.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable, Optional, Union

from pydantic import BaseModel, field_validator

from claimcheck.evaluation.metrics import CLAUSES_GIVEN, RECALL_AT
from claimcheck.schemas import ClaimResult, Config, ExtractedClaim, Label

CONFIG_RESULT_FILES = {
    Config.BASELINE: "baseline.jsonl",
    Config.FULL_RULEBOOK: "full_rulebook.jsonl",
    Config.RAG: "rag.jsonl",
    Config.RAG_TOP2: "rag_top2.jsonl",
}

EXTRACTION_FILE = "extraction.jsonl"
RETRIEVAL_FILE = "retrieval.jsonl"
LLM_CALLS_FILE = "llm_calls.jsonl"

# retrieval.jsonl must list enough ids for recall@5 and for the rag judge (5).
MIN_RETRIEVAL_CLAUSES = max(RECALL_AT)


class RetrievalRow(BaseModel):
    """One invoice line in retrieval.jsonl (serves both rag and rag_top2)."""

    claim_id: str
    line_no: int
    clause_ids: list[str]

    @field_validator("clause_ids")
    @classmethod
    def at_least_five_in_rank_order(cls, value: list[str]) -> list[str]:
        if len(value) < MIN_RETRIEVAL_CLAUSES:
            raise ValueError(
                f"clause_ids must have at least {MIN_RETRIEVAL_CLAUSES} ids "
                f"in rank order (got {len(value)}); recall@5 is otherwise N/A"
            )
        return list(value)


class LlmCallRow(BaseModel):
    """One row of llm_calls.jsonl."""

    claim_id: str
    config: str  # Config value or "pipeline" for shared extraction
    input_tokens: int
    output_tokens: int
    latency_s: float
    stage: Optional[str] = None
    model: Optional[str] = None
    cached: Optional[bool] = None

    @field_validator("config")
    @classmethod
    def known_config(cls, value: str) -> str:
        allowed = {c.value for c in Config} | {"pipeline"}
        if value not in allowed:
            raise ValueError(f"config must be one of {sorted(allowed)}, got {value!r}")
        return value


def results_dir(split: str, root: str | Path = "results") -> Path:
    path = Path(root) / split
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_jsonl(path: Path, rows: Iterable[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(row, ensure_ascii=False) for row in rows]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return path


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def failed_claim_result(
    claim_id: str,
    config: Config,
    error: str,
) -> ClaimResult:
    """Doc rule: on failure still write a row with NEEDS_REVIEW and errors."""
    return ClaimResult(
        claim_id=claim_id,
        config=config,
        label=Label.NEEDS_REVIEW,
        findings=[],
        judgments=[],
        unverified_fields=[],
        errors=[error],
    )


def write_claim_results(
    results: list[ClaimResult],
    *,
    split: str,
    config: Config,
    root: str | Path = "results",
) -> Path:
    """Write one ClaimResult per claim for a single config file."""
    for result in results:
        if result.config != config:
            raise ValueError(
                f"ClaimResult.config {result.config.value!r} does not match "
                f"file config {config.value!r}"
            )
    path = results_dir(split, root) / CONFIG_RESULT_FILES[config]
    return _write_jsonl(path, [r.model_dump(mode="json") for r in results])


def write_extractions(
    extractions: list[ExtractedClaim],
    *,
    split: str,
    root: str | Path = "results",
) -> Path:
    path = results_dir(split, root) / EXTRACTION_FILE
    return _write_jsonl(path, [e.model_dump(mode="json") for e in extractions])


def write_retrieval_rows(
    rows: list[Union[RetrievalRow, dict]],
    *,
    split: str,
    root: str | Path = "results",
) -> Path:
    """One row per invoice line: claim_id, line_no, clause_ids (rank order, >=5)."""
    validated = [
        row if isinstance(row, RetrievalRow) else RetrievalRow.model_validate(row)
        for row in rows
    ]
    path = results_dir(split, root) / RETRIEVAL_FILE
    return _write_jsonl(path, [r.model_dump(mode="json") for r in validated])


def write_llm_calls(
    rows: list[Union[LlmCallRow, dict]],
    *,
    split: str,
    root: str | Path = "results",
) -> Path:
    validated = [
        row if isinstance(row, LlmCallRow) else LlmCallRow.model_validate(row)
        for row in rows
    ]
    path = results_dir(split, root) / LLM_CALLS_FILE
    # Drop unset optional fields so rows stay close to the doc examples.
    return _write_jsonl(
        path,
        [r.model_dump(mode="json", exclude_none=True) for r in validated],
    )


def retrieval_row(claim_id: str, line_no: int, clause_ids: list[str]) -> dict:
    """Build a validated retrieval.jsonl row (rank order, best first, >=5 ids)."""
    return RetrievalRow(
        claim_id=claim_id,
        line_no=line_no,
        clause_ids=clause_ids,
    ).model_dump(mode="json")


def llm_call_row(
    *,
    claim_id: str,
    config: str,
    input_tokens: int,
    output_tokens: int,
    latency_s: float,
    stage: str | None = None,
    model: str | None = None,
    cached: bool | None = None,
) -> dict:
    return LlmCallRow(
        claim_id=claim_id,
        config=config,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        latency_s=latency_s,
        stage=stage,
        model=model,
        cached=cached,
    ).model_dump(mode="json", exclude_none=True)


def clauses_given_for(config: Config) -> int | None:
    """How many retrieved clauses the judge sees; None means full rulebook."""
    return CLAUSES_GIVEN.get(config)
