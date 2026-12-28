# Stage 13 — cost engineering

Stage 13 turns model selection into application policy. The policy is designed to spend no more
than the task requires while keeping safety decisions outside the model. Validation, arithmetic,
permissions, citation checks, and budget calculations stay deterministic. Identical validated
prompts return a cached result without a model call. Development embeddings are local. Normal
extraction, routing, drafting, and review target Flash-Lite. A stronger model is ineligible unless
trusted application code supplies an explicit hard-case flag. Offline evaluation uses a batch
Flash-Lite cost plan and fails closed before execution when its estimate exceeds the ceiling.

## View the architecture

- Human-readable dashboard: `http://127.0.0.1:8000/cost-engineering`
- JSON policy and metrics: `GET /api/v1/costs/summary`
- Complete application tree: `architecture.json`

The runtime path is:

```text
HTTP / LangGraph workflow
  -> deterministic authorization and validation
  -> routing policy
  -> stable-prompt cache
  -> hard call/token/dollar budget
  -> configured backend
  -> Pydantic and citation validation
```

The local `.env` keeps `MODEL_PROVIDER=ollama`, so development continues to use the existing
Gemma instance. Spans still record the intended production policy route. Configure a Gemini key
and provider when exercising the remote Flash-Lite path; never commit the key.

## Optimizations

- Patient prompts use the existing bounded synthetic summary tool rather than raw FHIR records.
- Workflow retrieval is capped by `COST_MAX_RETRIEVED_CHUNKS` and deduplicated by citation plus
  content hash.
- Local development embeddings and validated stable prompt results use bounded in-memory caches.
- Tool transport telemetry, raw fields, and oversized lists are removed before prompting.
- Ollama thinking remains disabled (`think: false`) and Stage 13 records this in traces.
- Evaluation cases are grouped by `COST_EVALUATION_BATCH_SIZE` and priced with the configured
  batch discount before execution.
- Every workflow is bounded by model-call, token, and estimated-dollar ceilings.
- Every single prompt is bounded too (`MAX_PROMPT_TOKENS`, with tighter limits for some roles).

## Evaluation cost gate

Run the standalone estimate:

```powershell
.\.venv\Scripts\python.exe manage.py stage13_cost_report
```

The CI acceptance test reads the versioned Stage 11 dataset and fails when the estimate is above
`COST_EVALUATION_SUITE_CEILING_USD`. A second test sets the ceiling to zero and proves the runner
refuses to start.

All prices are estimates supplied by configuration, not billing guarantees. Update the `.env`
rates when provider pricing changes; the guardrail logic does not require a code change.
