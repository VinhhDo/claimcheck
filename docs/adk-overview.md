# ClaimCheck Google ADK overview (stub)

Stretch design note for wiring coverage judgment and decision policy through
one [Google ADK](https://google.github.io/adk-docs/) agent with Python function
tools. Stub modules live under `claimcheck/adk/` and
`claimcheck/checks/`; they define the surface and raise
`NotImplementedError` (or `ImportError` for `google-adk`) until the stretch
path is wired. `google-adk` is still not a project dependency. The earlier
synthetic rulebook / RAG plan is unchanged.

## Goal

Keep the four-stage pipeline from the proposal, but let a single ADK agent
drive evidence gathering for coverage judgment by calling tools. Python still:

- runs required deterministic checks on every claim
- validates every citation and quote
- sets the final label (`NEEDS_REVIEW` or `NO_ISSUES_DETECTED`)

The agent never approves or rejects a claim. It proposes per-line coverage
judgments with evidence; code decides the label.

## Where it sits

```
ClaimDocuments
    -> ExtractedClaim          (stage 1: LLM extraction + quote verify)
    -> list[Finding]           (stage 2: deterministic checks, always run)
    -> ADK agent + tools       (stage 3: coverage judgment)
         get_policy_context
         compare_invoice_amounts
    -> list[CoverageJudgment]  (validated by code)
    -> ClaimResult             (stage 4: decision policy in code)
```

Contracts stay in [`claimcheck/schemas.py`](../claimcheck/schemas.py).
Eventual wiring belongs in [`claimcheck/pipeline.py`](../claimcheck/pipeline.py).

## One agent, several tools

Use one Google ADK `Agent` with Python functions registered as function tools
([ADK function tools](https://google.github.io/adk-docs/tools-custom/function-tools/)).
ADK wraps plain callables; return a descriptive `dict` (include a `status`
key). Claim-scoped inputs (verified extraction, plan id, config, prior check
results) live in session state via `ToolContext`, not in LLM-invented
arguments for dollar amounts or member ids.

Stub entry points (no `google-adk` import at module load):

- [`claimcheck/adk/tools.py`](../claimcheck/adk/tools.py) — `get_policy_context`, `compare_invoice_amounts`
- [`claimcheck/adk/agent.py`](../claimcheck/adk/agent.py) — `build_coverage_agent(model)`
- [`claimcheck/adk/state.py`](../claimcheck/adk/state.py) — claim-scoped `ToolContext.state` keys
- [`claimcheck/pipeline.py`](../claimcheck/pipeline.py) — `build_agent_state`, `run_coverage_agent`
- [`claimcheck/checks/decision.py`](../claimcheck/checks/decision.py) — code-only label
- [`claimcheck/checks/citations.py`](../claimcheck/checks/citations.py) — citation validation

```python
# Stretch: requires google-adk (not in requirements.txt).
from claimcheck.adk import build_coverage_agent, get_policy_context, compare_invoice_amounts

claimcheck_agent = build_coverage_agent(model="...")  # raises ImportError if ADK missing
```

### Tool 1: `get_policy_context(line_no)`

Looks up the **verified** service description and plan id for that invoice
line from claim state (not from free-form model text), then returns policy
context for the coverage judge.

| Config | What the tool returns |
|--------|------------------------|
| `rag` | Top-k ranked clauses from Chroma (clause id, title, original text, rank) |
| `full_rulebook` | Same interface, but every applicable clause for the plan |

Returns a dict shaped roughly like:

```json
{
  "status": "success",
  "line_no": 2,
  "service_description": "MRI of right knee, without contrast",
  "plan_id": "HP-GOLD-2026",
  "mode": "rag",
  "clauses": [
    {"clause_id": "C-014", "title": "...", "text": "...", "rank": 1}
  ]
}
```

The agent may only cite a `clause_id` that appears in this response. Code later
sets `CoverageJudgment.citation_valid` by checking that the cited id was in
the supplied set and that `line_quote` / `clause_quote` are verbatim substrings
of the invoice line and clause text.

### Tool 2: `compare_invoice_amounts()`

Runs (or re-exposes) the deterministic amount comparison using **verified**
extracted values only. The model must not pass dollar amounts as tool
arguments.

Returns something like:

```json
{
  "status": "success",
  "line_item_sum": 1215.0,
  "invoice_total": 1215.0,
  "claim_form_total": 1215.0,
  "line_total_ok": true,
  "invoice_form_match": true,
  "evidence": [
    {"source": "invoice", "quote": "Total charges: $1,215.00"},
    {"source": "claim_form", "quote": "Total amount claimed: $1,215.00"}
  ]
}
```

Mismatches already appear as `Finding`s from stage 2. The tool lets the agent
see the same numbers with quotes when explaining a case; it does not replace
the required check.

## Handoff: agent proposes, code decides

1. **Python runner (always).** After extraction, run every required
   deterministic check (missing fields, identity, line totals, invoice vs.
   form amounts, dates, limits). Store findings and verified fields in
   `ToolContext` state for the tools above.
2. **ADK agent.** For each invoice line, call `get_policy_context` (and
   optionally `compare_invoice_amounts`). Emit one proposed
   `CoverageJudgment`-shaped result: `category` or `UNCLEAR`, `clause_id`,
   `line_quote`, `clause_quote`.
3. **Python validation.** Confirm the cited clause was in the exact context
   returned for that line, and that both quotes match their sources. Invalid
   citations are not treated as supported evidence.
4. **Decision policy (code only).** Set `ClaimResult.label`. Any failed
   required check, unverified field, missing judgment, `UNCLEAR`, or invalid
   evidence yields `NEEDS_REVIEW`. The agent cannot set or override the label.
   `NO_ISSUES_DETECTED` still does not mean the claim is cleared.

```mermaid
flowchart LR
  extract[ExtractAndVerify]
  checks[RequiredChecks]
  agent[AdkAgent]
  ragTool[get_policy_context]
  amtTool[compare_invoice_amounts]
  validate[ValidateJudgments]
  label[DecisionPolicy]

  extract --> checks
  checks --> agent
  agent --> ragTool
  agent --> amtTool
  ragTool --> agent
  amtTool --> agent
  agent --> validate
  checks --> label
  validate --> label
```

## Sample walkthrough (`data/sample_claim`)

[`data/sample_claim/invoice.txt`](../data/sample_claim/invoice.txt) has five
lines that sum to **$1,215.00**, matching both the invoice total and the claim
form total in [`claim_form.txt`](../data/sample_claim/claim_form.txt).

1. Stage 2 / `compare_invoice_amounts()`: line sum, invoice total, and form
   total all agree at $1,215 → no amount finding.
2. For line 2 (`MRI of right knee, without contrast`), the agent calls
   `get_policy_context(2)`, gets imaging clauses (RAG top-k or full rulebook),
   and proposes a judgment with a clause id and two verbatim quotes.
3. Code verifies the citation. If valid and no other issues, the judgment can
   stand; the label still comes only from the decision policy.

**Counterfactual:** if the claim form said `$1,200.00` instead of `$1,215.00`,
stage 2 would already emit `INVOICE_FORM_MISMATCH`. Even if the MRI judgment
had a perfect citation, decision policy would still set `NEEDS_REVIEW`. A
valid coverage citation never clears a failed amount check.

## Rulebook RAG

Synthetic clauses live in [`data/rulebook/gold_2026.txt`](../data/rulebook/gold_2026.txt)
(55 clauses; headers are `### C-001 | <family>` with no outcome field).
Parse with [`claimcheck/llm/rulebook.py`](../claimcheck/llm/rulebook.py), index with
[`claimcheck/llm/chroma_store.py`](../claimcheck/llm/chroma_store.py), retrieve with
[`claimcheck/llm/rag.py`](../claimcheck/llm/rag.py). The six reading rules in the
file's `#` header go into the judge / ADK instruction via
`reading_rules_prompt_block` — never load `data/answer_key/`.

Rebuild the on-disk index after editing the rulebook:

```
python -m scripts.build_rulebook_index
```

`get_policy_context` retrieves a ranked pool of at least 5 clauses once, then
slices: `rag` → top 5, `rag_top2` → top 2, `full_rulebook` → all clauses.
`compare_invoice_amounts` is still a stub. Result file shapes:
[`docs/pipeline_output_files.md`](pipeline_output_files.md).

## Still out of scope / unfinished

- Fully running the ADK agent loop end-to-end in `pipeline.py`
- Implementing `compare_invoice_amounts`
- Letting the agent set `ClaimResult.label`
