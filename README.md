# ClaimCheck

An evidence-grounded insurance claim review assistant.
DADS5250 Generative AI in Practice, final project, Fall 2026.

ClaimCheck reads a synthetic health insurance claim (claim form, invoice and
plan schedule), flags possible issues with the evidence for each one, and sends
the claim to a human reviewer. It never approves or denies a claim. Its only
labels are `NEEDS_REVIEW` and `NO_ISSUES_DETECTED`, and the second does not
mean the claim is cleared.

> Status: work in progress. The repository skeleton is in place; most modules
> are still stubs.

## How it works

1. **Extraction (LLM).** Fields go into a Pydantic schema, each with a quote
   from its source document. Code checks every quote and re-derives dates,
   amounts and IDs from it.
2. **Deterministic checks (code).** Missing fields, identity, line-item totals,
   invoice vs. form amounts, dates outside coverage, limits.
3. **Coverage judgment with RAG (LLM).** For each invoice line, the judge gets
   rulebook clauses and returns a category (or `UNCLEAR`), a clause ID and
   quotes. Code checks that the quotes exist and the clause was in the context.
4. **Decision policy (code).** Any failed check, unverified value, `UNCLEAR`
   judgment or invalid output gives `NEEDS_REVIEW`.

The evaluation compares three setups on 80 frozen synthetic test claims: a
single-prompt baseline, the pipeline with the full rulebook, and the pipeline
with RAG.

Stretch design: a Google ADK multitool agent for coverage judgment is sketched
in [docs/adk-overview.md](docs/adk-overview.md), with stub modules under
`claimcheck/adk/`. The agent would call tools such as RAG policy lookup and
invoice-amount comparison; Python still validates evidence and sets the final
label. `google-adk` is not installed by default.

## Repository layout

```
claimcheck/
  schemas.py        shared data contract (all roles)
  io.py             read and write claims and answers
  pipeline.py       connects the four stages (ADK stage-3 hooks stubbed)
  adk/              stretch: Google ADK agent + tool stubs
  datagen/          step 01: claim generator and right answers      (Role 1)
  evaluation/       step 02: metrics (Role 1); attack pairs (Role 3); blind-audit file (Role 4)
  llm/              steps 03-04: client, cache, extraction, RAG, judge, baseline  (Role 2)
  checks/           step 05: parsers, quote checks, rule checks, decision policy  (Role 3)
app/
  streamlit_app.py  step 08: the demo app                           (Role 4)
docs/
  adk-overview.md   stretch: Google ADK multitool agent sketch
scripts/            command-line entry points
data/
  sample_claim/     one hand-written example claim
  rulebook/         synthetic rulebook text (gold_2026.txt)         (Role 3)
  chroma/           rebuilt Chroma index (gitignored)

  claims/dev/       40 dev claims + answers.jsonl                   (Role 1)
  claims/test/      80 test claims, kept out of git until the freeze (Role 1)
  attacks/          injection-attack variants                       (Role 3)
cache/              llm_cache.sqlite for replay mode (committed)
results/            run outputs and metrics
tests/              pytest
```

## Roles

| Role | Steps | Who |
|------|-------|-----|
| 1. Data and evaluation | 01 Build the claim data, 02 Measure the results | Sara Haghani |
| 2. LLM pipeline | 03 Build the LLM stages, 04 Add the other setups | to agree at kickoff |
| 3. Rules and checks | 05 Rules and checks, 06 Attack and audit | to agree at kickoff |
| 4. App and delivery | 07 Run and integrate, 08 App and video | to agree at kickoff |

## Setup

Python 3.10 or newer. From the repository root:

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Put the OpenAI key in `.env` only for live runs. Replay mode needs no key.

## Commands

Run everything from the repository root.

```
python -m pytest
python -m scripts.build_rulebook_index
python -m scripts.generate_claims --split dev
python -m scripts.run_configs --split dev
python -m scripts.compute_metrics --split dev
streamlit run app/streamlit_app.py
```

## Team rules

- `claimcheck/schemas.py` is the shared contract. Change it only after the
  other roles have looked at the change.
- The 80 test claims stay out of git and unopened until the model, prompts and
  settings are frozen. Nobody tunes anything on them.
- Never commit `.env`. The LLM cache is committed so replay mode works.
- Work on your own branch and merge often.

## Team

Sara Haghani, Jay Liu, Vlnh Do, Michael Wicaksono.

## Limits

All claims and rules are synthetic, so the results say nothing about accuracy
on real insurance claims.
