"""Pipeline result writers match docs/pipeline_output_files.md."""

import json
import re
from pathlib import Path

import pytest

from claimcheck.evaluation.metrics import CLAUSES_GIVEN
from claimcheck.results_io import (
    CONFIG_RESULT_FILES,
    EXTRACTION_FILE,
    LLM_CALLS_FILE,
    MIN_RETRIEVAL_CLAUSES,
    RETRIEVAL_FILE,
    RetrievalRow,
    failed_claim_result,
    llm_call_row,
    retrieval_row,
    write_claim_results,
    write_extractions,
    write_llm_calls,
    write_retrieval_rows,
)
from claimcheck.schemas import (
    ClaimFormFields,
    ClaimResult,
    Config,
    ExtractedClaim,
    ExtractedValue,
    InvoiceFields,
    Label,
    PlanFields,
)

PAGE = (Path(__file__).resolve().parents[1] / "docs" / "pipeline_output_files.md").read_text(
    encoding="utf-8"
)
DOC_EXAMPLES = [json.loads(block) for block in re.findall(r"```json\n(.*?)```", PAGE, flags=re.S)]
RESULT_ROW, EXTRACTION_ROW, RETRIEVAL_ROW, CALL_ROW = DOC_EXAMPLES


def test_config_result_filenames():
    assert CONFIG_RESULT_FILES[Config.BASELINE] == "baseline.jsonl"
    assert CONFIG_RESULT_FILES[Config.FULL_RULEBOOK] == "full_rulebook.jsonl"
    assert CONFIG_RESULT_FILES[Config.RAG] == "rag.jsonl"
    assert CONFIG_RESULT_FILES[Config.RAG_TOP2] == "rag_top2.jsonl"
    assert EXTRACTION_FILE == "extraction.jsonl"
    assert RETRIEVAL_FILE == "retrieval.jsonl"
    assert LLM_CALLS_FILE == "llm_calls.jsonl"
    assert CLAUSES_GIVEN[Config.RAG] == 5
    assert CLAUSES_GIVEN[Config.RAG_TOP2] == 2
    assert MIN_RETRIEVAL_CLAUSES == 5


def test_doc_examples_round_trip_through_writers(tmp_path):
    result = ClaimResult.model_validate(RESULT_ROW)
    write_claim_results([result], split="dev", config=Config.RAG, root=tmp_path)
    written = json.loads((tmp_path / "dev" / "rag.jsonl").read_text(encoding="utf-8").strip())
    assert ClaimResult.model_validate(written).claim_id == "dev_0004"
    assert written["config"] == "rag"
    assert written["judgments"][0]["category"] == "COVERED"

    extraction = ExtractedClaim.model_validate(EXTRACTION_ROW)
    write_extractions([extraction], split="dev", root=tmp_path)
    assert "dev_0004" in (tmp_path / "dev" / "extraction.jsonl").read_text(encoding="utf-8")

    write_retrieval_rows([RETRIEVAL_ROW], split="dev", root=tmp_path)
    ret = json.loads((tmp_path / "dev" / "retrieval.jsonl").read_text(encoding="utf-8").strip())
    assert ret == RETRIEVAL_ROW
    assert ret["clause_ids"][:2]  # rag_top2 slice
    assert len(ret["clause_ids"]) >= 5

    write_llm_calls([CALL_ROW], split="dev", root=tmp_path)
    call = json.loads((tmp_path / "dev" / "llm_calls.jsonl").read_text(encoding="utf-8").strip())
    assert call["config"] == "rag_top2"
    assert {"claim_id", "config", "input_tokens", "output_tokens", "latency_s"} <= set(call)


def test_retrieval_row_rejects_fewer_than_five():
    with pytest.raises(ValueError, match="at least 5"):
        retrieval_row("dev_0004", 2, ["C-001", "C-002"])


def test_claim_result_config_must_match_file(tmp_path):
    result = ClaimResult.model_validate(RESULT_ROW)  # config=rag
    with pytest.raises(ValueError, match="does not match"):
        write_claim_results([result], split="dev", config=Config.RAG_TOP2, root=tmp_path)


def test_failed_claim_result_shape():
    row = failed_claim_result("dev_0001", Config.FULL_RULEBOOK, "invalid output after retry")
    assert row.label == Label.NEEDS_REVIEW
    assert row.errors
    assert row.findings == []
    assert row.judgments == []


def test_llm_call_pipeline_config_allowed():
    row = llm_call_row(
        claim_id="dev_0004",
        config="pipeline",
        input_tokens=10,
        output_tokens=5,
        latency_s=0.2,
        stage="extraction",
    )
    assert row["config"] == "pipeline"


def test_write_extraction_minimal(tmp_path):
    empty = ExtractedValue(value=None, quote="", verified=False)
    extracted = ExtractedClaim(
        claim_id="dev_0001",
        claim_form=ClaimFormFields(
            plan_id=empty,
            member_id=empty,
            member_name=empty,
            date_of_birth=empty,
            provider_name=empty,
            service_from=empty,
            service_to=empty,
            total_claimed=empty,
        ),
        invoice=InvoiceFields(
            invoice_number=empty,
            patient_name=empty,
            patient_dob=empty,
            total_charges=empty,
        ),
        plan=PlanFields(
            plan_id=empty,
            member_id=empty,
            member_name=empty,
            coverage_start=empty,
            coverage_end=empty,
        ),
    )
    epath = write_extractions([extracted], split="dev", root=tmp_path)
    assert epath.name == "extraction.jsonl"
