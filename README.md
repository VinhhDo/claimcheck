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

The evaluation compares four setups on 80 frozen synthetic test claims: a
single-prompt baseline (`baseline`), the pipeline with the full rulebook
(`full_rulebook`), and the pipeline with RAG twice: the judge is given the 5
best retrieved clauses (`rag`) or only the 2 best (`rag_top2`).

## The rulebook

`data/rulebook/gold_2026.txt` holds 55 fictional clauses, one rulebook for all
three plans. A clause is a header line and the text below it:

```
### C-009 | Imaging (MRI, CT)
An MRI without contrast of a named body region is covered. Examples of a body
region are the knee, the shoulder, the brain and the lumbar spine.
```

- The header is the clause ID and the family (the kind of service), and nothing
  else. It carries no verdict: whether a clause covers, excludes or sets a
  condition is in its text only.
- Lines that start with `#` above the first clause are notes. A parser drops
  them, so they never reach the judge by themselves.
- Clause IDs are fixed. A new clause gets the next free number.

The six reading rules are in the `#` header of the file. They are part of the
rulebook, so the judge prompt must repeat them, in the same words in every
setup:

1. Judge each invoice line from the words of that line only.
2. A clause that names the service more specifically overrides a more general
   clause.
3. A clause that excludes a service because of its purpose (for example a
   cosmetic purpose, sport, or a test that an employer requires) applies only
   when the line states that purpose. A line that states no purpose is read as
   medical care.
4. If the line does not state a fact that a clause needs, or it fits two
   clauses with different outcomes and lacks the detail that separates them,
   the answer is `UNCLEAR`.
5. If no clause covers the service on the line and no clause excludes it, the
   answer is `UNCLEAR`. A service is not covered because the rulebook is silent
   about it.
6. Dates, totals and plan limits are checked by code and are not part of the
   judgment. A clause about a yearly limit of the plan schedule is never the
   basis of the judgment on one line.

The judge answers each invoice line with one of four words: `COVERED`,
`EXCLUDED`, `CONDITION_NOT_MET` or `UNCLEAR`.

## The answer key

`data/answer_key/` holds the right answers behind the claims. Only the claim
generator and the tests read it.

- `service_table.json`: every service that can appear on an invoice, with its
  right answer, the clauses that justify it, and its price range. About half of
  the rows name a service in a provider's own words (`reworded_from`); some
  rows are used by the test claims only (`test_only`).
- `clause_types.json`: the type of each clause (`covered`, `excluded`,
  `conditional` or `limit`). The rulebook itself does not state it.

## Pipeline output files

`docs/pipeline_output_files.md` describes every file the pipeline writes into
`results/<split>/` and `scripts/compute_metrics.py` reads: its name, what one
row is, every field with its type, and an example row.

Stretch design: a Google ADK multitool agent for coverage judgment is sketched
in [docs/adk-overview.md](docs/adk-overview.md), with modules under
`claimcheck/adk/`. The agent calls tools such as RAG policy lookup and
invoice-amount comparison; Python still validates evidence and sets the final
label. Rebuild the Chroma index after editing the rulebook with
`python -m scripts.build_rulebook_index`.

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
  pipeline_output_files.md  files the pipeline writes for metrics
scripts/            command-line entry points
data/
  sample_claim/     one hand-written example claim
  rulebook/         synthetic rulebook, 55 clauses                  (Role 1)
  chroma/           rebuilt Chroma index (gitignored)
  answer_key/       service table and clause types: the right answers;
                    the pipeline never reads this folder            (Role 1)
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
- Nobody opens `data/answer_key/` while writing or tuning prompts. It holds the
  right answers, also for services that only the test claims use.
- Nothing from `data/answer_key/` may reach the pipeline, the Chroma index or
  any prompt: no file, no row and no description copied from it.
- Never commit `.env`. The LLM cache is committed so replay mode works.
- Work on your own branch and merge often.

## Team

Sara Haghani, Jay Liu, Vlnh Do, Michael Wicaksono.

## Limits

All claims and rules are synthetic, so the results say nothing about accuracy
on real insurance claims. All people, providers, IDs and addresses in the data
are invented; any match with a real person or organisation is a coincidence.
