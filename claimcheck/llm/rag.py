"""RAG over the synthetic rulebook: retrieve top-k clauses for a service line."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from chromadb.api.models.Collection import Collection

from claimcheck.llm.chroma_store import (
    DEFAULT_COLLECTION,
    DEFAULT_PERSIST_DIR,
    build_collection,
    make_client,
    open_collection,
)
from claimcheck.evaluation.metrics import RECALL_AT
from claimcheck.llm.rulebook import Clause, clauses_by_id, load_rulebook

# Always retrieve at least this many for retrieval.jsonl and rag/rag_top2 slicing.
# Docs: at least 5; recall is measured at 1, 2, 3 and 5.
RETRIEVAL_POOL_K = max(RECALL_AT)


@dataclass(frozen=True)
class RetrievedClause:
    clause_id: str
    title: str
    text: str
    category: str
    rank: int
    distance: float | None = None

    def as_tool_dict(self) -> dict:
        return {
            "clause_id": self.clause_id,
            "title": self.title,
            "text": self.text,
            "category": self.category,
            "rank": self.rank,
        }


class RulebookRAG:
    """Retrieve clauses by embedding similarity, or return the full rulebook."""

    def __init__(
        self,
        clauses: Sequence[Clause],
        collection: Collection,
    ) -> None:
        self.clauses = list(clauses)
        self.by_id = clauses_by_id(self.clauses)
        self.collection = collection

    @classmethod
    def from_rulebook(
        cls,
        rulebook_path: str | Path | None = None,
        *,
        persist_dir: str | Path | None = None,
        collection_name: str = DEFAULT_COLLECTION,
        in_memory: bool = False,
    ) -> RulebookRAG:
        """Build (or rebuild) an index from the text rulebook."""
        clauses = load_rulebook(rulebook_path)
        if in_memory:
            client = make_client(None)
            collection = build_collection(
                clauses,
                client=client,
                persist_dir=None,
                collection_name=collection_name,
                reset=True,
            )
        else:
            collection = build_collection(
                clauses,
                persist_dir=persist_dir or DEFAULT_PERSIST_DIR,
                collection_name=collection_name,
                reset=True,
            )
        return cls(clauses, collection)

    @classmethod
    def open(
        cls,
        rulebook_path: str | Path | None = None,
        *,
        persist_dir: str | Path | None = DEFAULT_PERSIST_DIR,
        collection_name: str = DEFAULT_COLLECTION,
    ) -> RulebookRAG:
        """Open an existing persistent collection; clauses still load from text."""
        clauses = load_rulebook(rulebook_path)
        collection = open_collection(
            persist_dir=persist_dir,
            collection_name=collection_name,
        )
        return cls(clauses, collection)

    def retrieve(self, query: str, *, k: int = RETRIEVAL_POOL_K) -> list[RetrievedClause]:
        """Return top-k clauses for a service description / query string."""
        if not query.strip():
            return []
        k = max(1, min(k, len(self.clauses) or 1))
        result = self.collection.query(query_texts=[query], n_results=k)
        ids = (result.get("ids") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        retrieved: list[RetrievedClause] = []
        for rank, clause_id in enumerate(ids, start=1):
            clause = self.by_id.get(clause_id)
            if clause is None:
                continue
            distance = distances[rank - 1] if rank - 1 < len(distances) else None
            retrieved.append(
                RetrievedClause(
                    clause_id=clause.clause_id,
                    title=clause.title,
                    text=clause.text,
                    category=clause.category,
                    rank=rank,
                    distance=distance,
                )
            )
        return retrieved

    def ranked_for_judge(
        self,
        query: str,
        *,
        judge_k: int,
        pool_k: int = RETRIEVAL_POOL_K,
    ) -> tuple[list[RetrievedClause], list[RetrievedClause]]:
        """Retrieve once (pool_k), then slice the same ranking for the judge.

        Returns (pool, judge_slice) where pool has at least min(pool_k, n)
        clauses in rank order and judge_slice is pool[:judge_k].
        """
        pool = self.retrieve(query, k=max(pool_k, judge_k))
        return pool, pool[:judge_k]

    def all_clauses(self) -> list[RetrievedClause]:
        """Full-rulebook mode: every clause, stable id order."""
        ordered = sorted(self.clauses, key=lambda c: c.clause_id)
        return [
            RetrievedClause(
                clause_id=c.clause_id,
                title=c.title,
                text=c.text,
                category=c.category,
                rank=i,
            )
            for i, c in enumerate(ordered, start=1)
        ]


_DEFAULT: RulebookRAG | None = None


def default_rag(*, rebuild: bool = False) -> RulebookRAG:
    """Process-wide RAG helper. Rebuilds an in-memory index by default on first use."""
    global _DEFAULT
    if _DEFAULT is None or rebuild:
        _DEFAULT = RulebookRAG.from_rulebook(in_memory=True)
    return _DEFAULT


def judge_k_for_config(config_value: str) -> int | None:
    """Return how many retrieved clauses the judge sees, or None for full book.

    Matches CLAUSES_GIVEN in claimcheck.evaluation.metrics / pipeline_output_files.md:
    rag -> 5, rag_top2 -> 2, same ranked list.
    """
    from claimcheck.evaluation.metrics import CLAUSES_GIVEN
    from claimcheck.schemas import Config

    try:
        config = Config(config_value)
    except ValueError:
        return None
    if config in CLAUSES_GIVEN:
        return CLAUSES_GIVEN[config]
    if config == Config.FULL_RULEBOOK:
        return None
    return None
