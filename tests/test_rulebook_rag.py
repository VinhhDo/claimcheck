"""Rulebook parse + Chroma RAG retrieval tests."""

from pathlib import Path

from claimcheck.adk.tools import get_policy_context
from claimcheck.llm.rag import RulebookRAG, judge_k_for_config
from claimcheck.llm.rulebook import (
    load_reading_rules,
    load_rulebook,
    parse_rulebook_text,
    reading_rules_prompt_block,
)
from claimcheck.schemas import Config

RULEBOOK = Path(__file__).resolve().parents[1] / "data" / "rulebook" / "gold_2026.txt"


def test_parse_gold_rulebook():
    clauses = load_rulebook(RULEBOOK)
    assert len(clauses) == 55
    assert clauses[0].clause_id.startswith("C-")
    assert "Office visits" in clauses[0].category
    assert not hasattr(clauses[0], "outcome")
    by_id = {c.clause_id: c for c in clauses}
    assert "MRI" in by_id["C-009"].text


def test_parse_reading_rules():
    rules = load_reading_rules(RULEBOOK)
    assert len(rules) == 6
    assert rules[0].startswith("1.")
    assert "UNCLEAR" in rules[3]
    block = reading_rules_prompt_block(RULEBOOK)
    assert "Reading rules" in block
    assert "6." in block


def test_parse_rejects_empty_body():
    try:
        parse_rulebook_text("### C-999 | Test\n\n")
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
    assert "outcome" not in hits[0].as_tool_dict()


def test_ranked_for_judge_shares_pool():
    rag = RulebookRAG.from_rulebook(RULEBOOK, in_memory=True)
    pool, top2 = rag.ranked_for_judge("MRI of right knee, without contrast", judge_k=2)
    assert len(pool) >= 5
    assert top2 == pool[:2]
    assert [c.clause_id for c in top2] == [c.clause_id for c in pool[:2]]


def test_judge_k_for_config():
    assert judge_k_for_config(Config.RAG.value) == 5
    assert judge_k_for_config(Config.RAG_TOP2.value) == 2
    assert judge_k_for_config(Config.FULL_RULEBOOK.value) is None


def test_full_rulebook_returns_all_clauses():
    rag = RulebookRAG.from_rulebook(RULEBOOK, in_memory=True)
    all_clauses = rag.all_clauses()
    assert len(all_clauses) == len(rag.clauses) == 55


def test_get_policy_context_rag_and_top2_share_ranking():
    rag = RulebookRAG.from_rulebook(RULEBOOK, in_memory=True)
    extracted = {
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
    }
    state_rag = {"config": Config.RAG.value, "rag": rag, "extracted": extracted}
    state_top2 = {"config": Config.RAG_TOP2.value, "rag": rag, "extracted": extracted}

    rag_result = get_policy_context(2, state_rag)
    top2_result = get_policy_context(2, state_top2)

    assert rag_result["status"] == "success"
    assert top2_result["status"] == "success"
    assert rag_result["mode"] == "rag"
    assert top2_result["mode"] == "rag_top2"
    assert len(rag_result["clauses"]) == 5
    assert len(top2_result["clauses"]) == 2
    assert [c["clause_id"] for c in top2_result["clauses"]] == [
        c["clause_id"] for c in rag_result["clauses"][:2]
    ]
    # Full ranked pool (for retrieval.jsonl) is stored for RAG configs only.
    assert len(state_rag["retrieval_clause_ids"][2]) >= 5
    assert state_top2["retrieval_clause_ids"][2][:2] == [
        c["clause_id"] for c in top2_result["clauses"]
    ]
    # Same ranking: top2 pool prefix matches rag pool prefix.
    assert state_top2["retrieval_clause_ids"][2][:5] == state_rag["retrieval_clause_ids"][2][:5]

    full_state = {
        "config": Config.FULL_RULEBOOK.value,
        "rag": rag,
        "extracted": extracted,
    }
    full = get_policy_context(2, full_state)
    assert full["status"] == "success"
    assert len(full["clauses"]) == 55
    assert "retrieval_clause_ids" not in full_state
