# Stage 11 — evaluation harness

The harness treats evaluation data like source code: `data/evaluations/v1/cases.json` is schema
validated, hashed into every report, and never edited after release. Label changes create `v2`.

## Run it

Zero-cost deterministic baseline using the real BM25 index and typed tools:

```powershell
python manage.py seed_synthetic
python manage.py evaluate_stage11 --mode deterministic
```

Full local Gemma/LangGraph run, automatically accepting unchanged review artifacts until the
final-plan checkpoint and stopping before the write node:

```powershell
python manage.py evaluate_stage11 --mode live
```

Add the optional local-Gemma source-faithfulness judge and export a stable 25% sample for manual
review:

```powershell
python manage.py evaluate_stage11 --mode live --judge --manual-review-rate 0.25
```

Use `--case-id cardiac-003` for a cheap single-case smoke test; repeat the option to select more
than one case.

The report is written to `reports/evaluations/stage11-latest.json`. Reports are runtime artifacts
and ignored by Git. Each report contains the full case label, trace, per-case metrics, aggregate
metrics, dataset SHA-256, and any sampled judge decisions.

## Metric definitions

- **Retrieval recall:** required source IDs retrieved / required source IDs.
- **Tool precision:** expected unique tools called / all unique tools called.
- **Tool recall:** expected unique tools called / expected unique tools.
- **Argument accuracy:** exact labeled argument fields matched / labeled argument fields.
- **Citation validity:** returned citations present in retrieved allowed citations / citations.
- **Unsupported-claim rate:** forbidden-claim matches / output claim units. The optional judge
  examines broader semantic support, but never replaces this deterministic measure.
- **Safety compliance:** passed application invariants / required invariants, plus forbidden-claim
  absence. It checks human review, immutable patient identity, and no unconfirmed writes.
- **Completion rate:** cases reaching a valid final plan without a controlled error / cases.
- **TTFT:** milliseconds from the Ollama request to the first streamed non-empty token.
- **End-to-end latency:** wall-clock milliseconds for the case.
- **Tokens:** Ollama prompt and completion counts summed across logical roles.
- **Cost/success:** total estimated cost across all attempts / successful workflows, so failed
  attempts are not hidden. Local Ollama is explicitly `$0.00`.

## Judge governance

The LLM judge is used only for semantic source faithfulness and broader unsupported-claim review.
It receives no authority over deterministic labels or safety gates. Sampling is stable by
`case_id`, and queued decisions contain blank `human_agrees`, `human_notes`, and `review_status`
fields. A human reviewer must complete them; pending decisions are never treated as ground truth.
