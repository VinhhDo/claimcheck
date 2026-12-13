"""Read and write claims and answers on disk.

A claim is a folder with three text files:
    <claim_id>/claim_form.txt, invoice.txt, plan_schedule.txt
The right answers for a split live in one file next to the claim folders:
    data/claims/<split>/answers.jsonl (one GroundTruth per line)
The pipeline only ever loads the three text files, never the answers.
"""

from __future__ import annotations

from pathlib import Path

from claimcheck.schemas import ClaimDocuments, GroundTruth

DOC_FILES = {
    "claim_form": "claim_form.txt",
    "invoice": "invoice.txt",
    "plan_schedule": "plan_schedule.txt",
}
ANSWERS_FILE = "answers.jsonl"


def load_claim(folder: str | Path, claim_id: str | None = None) -> ClaimDocuments:
    folder = Path(folder)
    texts = {field: (folder / name).read_text(encoding="utf-8") for field, name in DOC_FILES.items()}
    return ClaimDocuments(claim_id=claim_id or folder.name, **texts)


def save_claim(docs: ClaimDocuments, split_dir: str | Path) -> Path:
    folder = Path(split_dir) / docs.claim_id
    folder.mkdir(parents=True, exist_ok=True)
    for field, name in DOC_FILES.items():
        (folder / name).write_text(getattr(docs, field), encoding="utf-8")
    return folder


def list_claims(split_dir: str | Path) -> list[ClaimDocuments]:
    split_dir = Path(split_dir)
    folders = sorted(p for p in split_dir.iterdir() if p.is_dir())
    return [load_claim(p) for p in folders]


def save_answers(answers: list[GroundTruth], split_dir: str | Path) -> Path:
    path = Path(split_dir) / ANSWERS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [a.model_dump_json() for a in answers]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def load_answers(split_dir: str | Path) -> dict[str, GroundTruth]:
    path = Path(split_dir) / ANSWERS_FILE
    answers = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            gt = GroundTruth.model_validate_json(line)
            answers[gt.claim_id] = gt
    return answers
