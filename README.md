# CarePath AI — Django API foundation

This is the non-AI foundation for the CarePath healthcare operations copilot. It uses only
synthetic patients and creates deterministic discharge-plan shells that require human approval.

## features and quirks

Designed to run locally (such as during a network outtage) or in the cloud (this example will use GCP)

Uses human in the loop interrupts at each step in the workflow before the next instance of inference, this way we can confirm that the proper query is present, additionally if the output is wrong we can rerun with custom feedback.

The project uses LangGraph's persistence layer each time we cause an interrupt between inferences to save the graph state.
Though not essential, if needed the interrupt step at the end of the final output would be a great place to clear uneccessary context from the context window which is especially important on a local environment running smaller models if we had some next step beyond simply making the discharge paperwork and we wanted to do some sort of agentic handoff.

## testing viability of the agentic flow

-- test the flow locally: http://127.0.0.1:8000/workflow with patient ID synthetic-001 (patient missing required details)

the agentic flow will show you what's missing or not present within the patient records

## My development process

My process for iterating development of agentic systems:

-- take a large concept and ask an agent to break it down into a series of steps
-- ask the agent to design an architecture map of the flow, including steps and their labels
-- sequentially follow the steps, after each implementation, ensure the agent checks to verify alignment with the original architecture
-- after each step, have the agent show in code where the key features that implement the architecture live
-- add the code changes from the steps visually or via reference ID to the original architecture map

Overall I find this is the best way to maintain architecture state for me.

## MCP server in the future
As I was building I realized that while having an MCP server would be great for this application. It makes sense to add more tools to the MCP server for other similar agentic flows that pull from the same RAG sources or internal documents can use them.

So this repo contains a small MCP server for now, but expanding it's set of tools is always possible.

If the tools were expanded, his MCP server would likely need to be placed on a load balancer for reliability if we connect many custom workflows.

## A future of authenticated agent interaction for check in and check out
since an MCP can direct agentic flows to authenticate, then users can use personal AI agents to auth into a check-in or check-out tool call which calls the underlying hospital system, prefilling necessary information.

Note: for security reasons patient MCP servers and provider MCP servers should be on separate subnets with appropriate auth respectively

## MCP authentication
The local demonstration uses a shared secret. The metadata explicitly identifies OAuth 2.1 or workload identity as the production replacement.

## app security testing
current security tests: this doc will be removed in PROD

http://127.0.0.1:8000/api/v1/security/documents/inspect

## Run locally (PowerShell)

```powershell
cd F:\carepathai
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python manage.py migrate
python manage.py seed_synthetic
python manage.py runserver
```

Open `http://127.0.0.1:8000/api/v1/health`.

## Try the API

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/patients/synthetic-001

$body = @{
  patient_id = "synthetic-001"
  request_text = "Prepare a safe discharge-plan draft for clinician review."
} | ConvertTo-Json

$plan = Invoke-RestMethod `
  -Method Post `
  -Uri http://127.0.0.1:8000/api/v1/plans `
  -ContentType "application/json" `
  -Body $body

$approval = @{ approved_by = "Demo Clinician" } | ConvertTo-Json
Invoke-RestMethod `
  -Method Post `
  -Uri "http://127.0.0.1:8000/api/v1/plans/$($plan.id)/approve" `
  -ContentType "application/json" `
  -Body $approval
```

## Endpoints

- `GET /api/v1/health`
- `GET /api/v1/patients/{patient_id}`
- `GET /api/v1/patients/{patient_id}/medications`
- `GET /api/v1/patients/{patient_id}/appointments`
- `GET /api/v1/patients/{patient_id}/observations`
- `POST /api/v1/fhir/validate`
- `POST /api/v1/fhir/ingest`
- `POST /api/v1/plans`
- `GET /api/v1/plans/{plan_id}`
- `POST /api/v1/plans/{plan_id}/approve`

## Synthetic FHIR Ingestion & Anti-Corruption Layer

External FHIR R4-shaped resources (`Patient`, `Condition`, `MedicationRequest`, `AllergyIntolerance`, `Observation`, `Appointment`) are validated and converted into internal domain objects (`carepath/domain/entities.py`) before database persistence. Raw external schemas are isolated to prevent leakage into business logic and agentic workflows.

### Deliberately Difficult Edge Cases Included:
1. **Medication allergy conflict** (`synthetic-045-allergy-conflict`): Severe documented Penicillin anaphylaxis with an active Amoxicillin prescription.
2. **Missing follow-up appointment** (`synthetic-046-missing-followup`): Acute decompensated heart failure discharge with no active follow-up appointment scheduled.
3. **Conflicting medication entries** (`synthetic-047-med-conflict`): Concurrent duplicate active prescriptions (Lisinopril 10 mg & 20 mg) plus high-dose NSAID with renal impairment.
4. **Incomplete demographic record** (`synthetic-048-incomplete-demographics`): Missing birth date, family name, and contact details.
5. **Recently changed prescription** (`synthetic-049-recent-change`): Discontinued Metformin within 24 hours and newly initiated bedtime insulin glargine.
6. **Duplicate records** (`synthetic-050-duplicate-a` & `synthetic-050-duplicate-b`): Two distinct patient records for the same individual with discordant medication dosages.

### Resilient Validation Challenge:
Submitting malformed FHIR records (e.g. invalid date formats, missing required IDs, or non-array names) returns structured HTTP 400 validation error objects with field-level paths without crashing the service or leaking internal 500 tracebacks.

## Hospital Policy & Clinical Knowledge Base (for RAG)

20 realistic fictional hospital policies and clinical practice guidelines for **Hope Valley Health System (HVHS)** are located in [`data/documents/`](file:///F:/carepathai/data/documents). A structured catalog index is maintained in [`data/documents/catalog.json`](file:///F:/carepathai/data/documents/catalog.json).

Each document contains institutional metadata (Document ID, Version, Review Date, Policy Citation Key, Target Audience) and operational criteria:
- **Discharge Planning & Readiness** (`POL-DISCH-001`)
- **Fall-Risk Assessment & Mobility Safety** (`POL-FALL-002`)
- **Medication Reconciliation & High-Alert Drugs** (`POL-MEDREC-003`)
- **Diabetes & Glycemic Inpatient-to-Outpatient Guidance** (`CLIN-DIAB-004`)
- **Cardiac & Heart Failure Follow-Up Guidance** (`CLIN-CARD-005`)
- **Transportation Assistance & NEMT Policy** (`POL-TRANS-006`)
- **Limited English Proficiency (LEP) & Interpreter SOP** (`POL-LANG-007`)
- **Anticoagulation Stewardship Protocol** (`POL-ANTICOAG-008`)
- **Renal Medication Safety in CKD** (`POL-NEPH-009`)
- **COPD Discharge Bundle & Inhaler Teaching** (`CLIN-COPD-010`)
- **Acute Ischemic Stroke & TIA Discharge Pathway** (`CLIN-STROKE-011`)
- **Post-Operative Wound Care & SSI Prevention** (`POL-SURG-012`)
- **Complex Wound Care & Pressure Injury Protocol** (`POL-WOUND-013`)
- **Acute Pain Management & Opioid Stewardship** (`POL-PAIN-014`)
- **Durable Medical Equipment (DME) Acquisition** (`POL-DURMED-015`)
- **High-Risk Readmission Outreach Protocol** (`POL-HIGHREADM-016`)
- **Clinical Nutrition & Therapeutic Diets** (`POL-DIET-017`)
- **Behavioral Health & Crisis Safety Planning** (`POL-PSYCH-018`)
- **Advance Directives, POLST & Code Status** (`POL-ADVDIR-019`)
- **Pediatric Discharge Instructions Protocol** (`POL-PEDS-020`)

### Quality checks

```powershell
pytest
ruff check .
python manage.py check
```

## Knowledge Base Ingestion & Policy Retrieval

To ingest hospital policies and build the indexed knowledge base for RAG citation search:

```powershell
python -m packages.retrieval.ingest --source data/policies
```

This parses markdown documents in `data/policies/` into semantic sections, extracts policy citation keys (e.g. `[HVHS-DISCH-2025.1 §3.2]`), and builds an indexed Okapi BM25 index at `data/index/policy_index.json`.

## Stage 6: Grounded generation

The interactive form is available at:

```text
http://127.0.0.1:8000/generate/form
```

The JSON API is:

```text
POST http://127.0.0.1:8000/api/v1/generate
Content-Type: application/json
```

Example body:

```json
{
  "instruction": "Generate a discharge action plan using retrieved policies only.",
  "patient_summary": "Synthetic patient with heart failure, Furosemide 40mg daily, Penicillin allergy, and no scheduled follow-up.",
  "query": "cardiac discharge follow-up heart failure",
  "top_k": 5
}
```

Local Ollama is the default provider. Start it and ensure the model is installed:

```powershell
ollama serve
ollama pull gemma4:31b
```

The defaults are `MODEL_PROVIDER=ollama` and `OLLAMA_MODEL=gemma4:31b`. The request and
retrieved synthetic policy passages stay on your machine. To use Gemini instead, set
`MODEL_PROVIDER=gemini` and `GEMINI_API_KEY`; the inexpensive Gemini default is
`gemini-3.1-flash-lite`. Set `MODEL_PROVIDER=offline` for deterministic, no-model output.

Run the exact prefilled form example without starting the web server:

```powershell
python scripts/run_stage6_demo.py
```

The endpoint validates model JSON with Pydantic, rejects missing or unknown citations,
requires human review, returns a no-evidence result when retrieval is empty, and retries
invalid model JSON once before returning a controlled `422 generation_failed` response.

## Stage 7: Narrow tool calling

Stage 7 lives in `carepath/tools/`. The allow-listed public functions are:

```text
get_patient_summary(patient_id)
check_medication_allergies(patient_id)
search_policies(query, top_k)
list_required_followups(patient_id)
find_available_appointments(specialty, date_range)
save_draft_plan(patient_id, idempotency_key, plan)
```

The model supplies only the typed payload. The application supplies trusted `ToolContext`
authorization. `registry.py` declares the roles, timeout, retry policy, result type, and
idempotency behavior for every tool. `executor.py` enforces those policies and always returns a
structured `ToolCallResult`, including for authorization failures, invalid arguments, missing
patients, timeouts, transient failures, and idempotency conflicts.

Run all six tools against the local synthetic database:

```powershell
python scripts/run_stage7_demo.py
```

Run the Stage 7 tests:

```powershell
pytest tests/test_tools.py -q
```

## Stage 8: Resumable multi-role workflow

Open the browser workflow at:

```text
http://127.0.0.1:8000/workflow
```

The workflow uses the same local `gemma4:31b` model for five isolated logical roles:

1. Coordinator
2. Evidence researcher
3. Care-operations planner
4. Safety reviewer
5. Final coordinator

Each role has a separate system prompt and strict Pydantic output schema. LangGraph pauses for an
editable human checkpoint after the patient ID, request, coordinator plan, evidence research,
operations plan, safety review, and final draft. The browser shows the role, model, prompt tokens,
completion tokens, configured context window, and cumulative per-role usage at every pause.

Workflow API:

```text
POST /api/v1/workflows
GET  /api/v1/workflows/{workflow_id}
POST /api/v1/workflows/{workflow_id}/resume
```

Local LangGraph checkpoints are persisted in `workflow_checkpoints.sqlite`; the browser-facing
projection is stored in the Django `WorkflowRun` model. Run one real local coordinator step with:

```powershell
python scripts/run_stage8_demo.py
```

Run the Stage 8 tests without invoking Ollama:

```powershell
pytest tests/test_workflow.py -q
```

## Stage 9: MCP enterprise tool boundary

Patient, formulary, and scheduling reads now cross a real Model Context Protocol boundary:

```text
get_patient_summary
check_medication_allergies
list_required_followups
find_available_appointments
```

The LangGraph workflow discovers these tools and calls them through a reconnecting MCP client.
Discovery exposes typed input/output JSON schemas plus safe authentication requirements, timeout,
domain, and role metadata. Authentication credentials, actor roles, request IDs, and trace IDs are
in MCP request metadata rather than model-editable arguments. Every response echoes the server's
trace ID so the client can verify propagation.

The default `MCP_TRANSPORT=inprocess` still speaks the MCP protocol while keeping the local demo to
one Django process. To run the identical server as a reusable Streamable HTTP integration:

```powershell
$env:MCP_TRANSPORT = "http"
python -m carepath.mcp.server       # terminal 1, http://127.0.0.1:8001/mcp
python manage.py runserver          # terminal 2
```

Safe discovery endpoint:

```text
GET /api/v1/mcp/discovery
```

Human-readable schema and roadmap catalog:

```text
GET /mcp/tools
```

The catalog renders live tool descriptions, domains, timeouts, authorized roles, argument tables,
constraints, and full output schemas. Gray future-tool cards are deliberately presentation-only:
they are not registered with the MCP server and cannot be discovered or called.

Run discovery and all four MCP calls without a model:

```powershell
python scripts/run_stage9_demo.py
pytest tests/test_mcp.py -q
```

The workflow browser displays MCP server/protocol information, discovered schemas, authentication
requirements, per-call trace verification, latency, transport, connection attempts, and reconnects
beside the Stage 8 model/token feedback.

## Cost Saving

Stage 13 treats model selection as an application policy instead of sending every task to the
largest available model. The policy is designed to use the least expensive reliable execution
path, keep security decisions deterministic, and reserve stronger models for explicitly approved
hard cases.

```text
Can deterministic code do it?
  ├── Yes → run code
  └── No
       ├── Identical validated result cached? → return cache
       ├── Budget available? → continue
       ├── Routine language task? → Flash-Lite
       └── Explicit hard-case flag? → stronger model
```

The current controls and their value are:

| Cost control | Use case | Value |
| --- | --- | --- |
| Deterministic validation | JSON schemas, citation checks, arithmetic, permissions, and patient access | Faster, repeatable, effectively free, and safer than model judgment |
| Task-based routing | Select an execution path for each bounded task | Prevents every request from defaulting to the largest model |
| Flash-Lite default | Extraction, routing, drafting, and review | Handles routine language work with lower latency and cost |
| Stronger-model gate | An ambiguous hard case explicitly flagged by trusted application logic | Makes expensive escalation exceptional and auditable |
| Local Gemma fallback | Development, demonstrations, and offline testing | Avoids API charges and keeps synthetic inputs on the developer machine |
| Local embeddings | Development retrieval and similarity work | Avoids embedding API charges and external data transfer |
| Embedding cache | Repeated policies, queries, or stable text | Avoids recomputing identical vectors |
| Stable-prompt cache | An identical prompt already has a schema-valid result | Returns the validated result with no model call, tokens, or model latency |
| Patient summaries | The model needs conditions, medications, allergies, and follow-ups but not the complete FHIR record | Reduces tokens, irrelevant context, and sensitive-field exposure |
| Retrieved-chunk limit | Only the highest-ranked policy evidence should reach the prompt | Bounds input tokens and keeps the model focused |
| Evidence deduplication | Retrieval returns repeated sections or content | Stops the application from paying repeatedly for the same evidence |
| Compact tool output | MCP results contain transport telemetry or verbose fields the model does not need | Preserves useful facts while reducing prompt size |
| Disabled reasoning | A bounded structured task does not need extended reasoning | Reduces output tokens and response time |
| Batch evaluation | Run the versioned evaluation suite offline | Groups evaluation work into fewer lower-cost jobs |
| Model-call ceiling | A retry loop attempts too many calls | Prevents runaway call counts |
| Token ceiling | Accumulated workflow context becomes too large | Stops oversized prompts before invocation |
| Dollar ceiling | The next call would exceed the workflow estimate | Fails closed before spending beyond the configured budget |
| Evaluation-suite ceiling | A dataset, prompt, or pricing change raises projected evaluation cost | Causes CI to fail instead of silently increasing recurring spend |
| Cost-aware spans | Diagnose route, tokens, cache status, and estimated cost in LangSmith | Makes cost regressions attributable to a workflow step |

Before a model call, the application also reduces the information sent:

```text
Synthetic patient record
  → bounded patient summary
  → limited retrieval
  → deduplicated evidence
  → compact tool results
  → routed model call
```

Open the live policy and architecture dashboard at
`http://127.0.0.1:8000/cost-engineering`. Run the evaluation cost gate with:

```powershell
.\.venv\Scripts\python.exe manage.py stage13_cost_report
```

## Stage 14: Google Cloud deployment

The deployment is split into a scale-to-zero portfolio pass and a production-shaped reference
pass. Both are Terraform-managed and expose their architecture at:

```text
http://127.0.0.1:8000/deployment
GET /api/v1/deployment/summary
```

The inexpensive pass creates one Cloud Run service with minimum instances set to zero, Vertex AI
Flash-Lite, Secret Manager, Cloud Logging/Monitoring, remote Terraform state, and budget alerts.
It uses ephemeral SQLite and is intended only for synthetic demonstrations:

```powershell
.\deploy\scripts\deploy-cheap.ps1 `
  -ProjectId carepath-demo-unique-id `
  -BillingAccount 000000-000000-000000
```

The complete reference pass adds separate frontend, API, ingestion, and MCP Cloud Run services;
Cloud Storage; Pub/Sub; dedicated IAM identities; Cloud Trace; and optional Cloud SQL PostgreSQL
with pgvector. Cloud SQL is disabled by default so the portfolio deployment has no deliberately
always-on compute:

```powershell
.\deploy\scripts\deploy-full.ps1 `
  -ProjectId carepath-reference-unique-id `
  -BillingAccount 000000-000000-000000

# Explicitly opt into the billable, always-on database:
.\deploy\scripts\deploy-full.ps1 `
  -ProjectId carepath-reference-unique-id `
  -BillingAccount 000000-000000-000000 `
  -EnableDatabase
```

The script creates or selects the fresh project, links billing, bootstraps GCS remote state, runs
Terraform formatting and validation, builds with Cloud Build, applies the application revision,
runs the optional migration job, and verifies health. No Google Cloud Console configuration is
required. See `docs/stage14-google-cloud.md` before deploying or incurring charges.

## Safety boundary

This training project is not a medical device and does not provide medical advice. Do not add
real patient data. Authentication and production authorization are intentionally deferred to the
next milestone; do not deploy this version publicly.

