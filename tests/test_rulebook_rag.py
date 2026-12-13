"""Rulebook parse + Chroma RAG retrieval tests."""

from pathlib import Path

from claimcheck.adk.tools import get_policy_context
from claimcheck.llm.rag import RulebookRAG
from claimcheck.llm.rulebook import load_rulebook, parse_rulebook_text
from claimcheck.schemas import Config

RULEBOOK = Path(__file__).resolve().parents[1] / "data" / "rulebook" / "gold_2026.txt"


def test_parse_gold_rulebook():
    clauses = load_rulebook(RULEBOOK)
    assert len(clauses) >= 20
    assert clauses[0].clause_id.startswith("C-")
    assert "Office visits" in clauses[0].category
    by_id = {c.clause_id: c for c in clauses}
    assert "MRI" in by_id["C-003"].text or "MRI" in by_id["C-003"].title


def test_parse_rejects_empty_body():
    try:
        parse_rulebook_text("### C-999 | Test | covered\n\n")
        assert False, "expected ValueError"
    except ValueError as exc:
        assert "empty body" in str(exc)


def test_rag_retrieves_imaging_for_mri_query(tmp_path):
    rag = RulebookRAG.from_rulebook(RULEBOOK, persist_dir=tmp_path / "chroma")
    hits = rag.retrieve("MRI of right knee, without contrast", k=5)
    assert hits
    assert any("Imaging" in h.category or "MRI" in h.text for h in hits)
    assert hits[0].rank == 1
    assert hits[0].clause_id in rag.by_id


def test_full_rulebook_returns_all_clauses():
    rag = RulebookRAG.from_rulebook(RULEBOOK, in_memory=True)
    all_clauses = rag.all_clauses()
    assert len(all_clauses) == len(rag.clauses)


def test_get_policy_context_rag_mode():
    rag = RulebookRAG.from_rulebook(RULEBOOK, in_memory=True)
    state = {
        "config": Config.RAG.value,
        "rag": rag,
        "rag_k": 3,
        "extracted": {
            "claim_form": {"plan_id": {"value": "HP-GOLD-2026"}},
            "plan": {"plan_id": {"value": "HP-GOLD-2026"}},
            "invoice": {
                "line_items": [
                    {
                        "line_no": 2,
                        "description": {
                            "value": "MRI of right knee, without contrast",
                            "verified": True,
                        },
                    }
                ]
            },
        },
    }
    result = get_policy_context(2, state)
    assert result["status"] == "success"
    assert result["mode"] == "rag"
    assert result["service_description"].startswith("MRI")
    assert 1 <= len(result["clauses"]) <= 3
    assert state["supplied_clauses"][2] == [c["clause_id"] for c in result["clauses"]]
