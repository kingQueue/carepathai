# CarePath AI — Django API foundation

This is the non-AI foundation for the CarePath healthcare operations copilot. It uses only
synthetic patients and creates deterministic discharge-plan shells that require human approval.

## Release architecture

CarePath runs locally with Ollama/Gemma and on Google Cloud with Vertex AI Gemini 3.1
Flash-Lite. LangGraph persists every human-review checkpoint so the patient ID, request, evidence,
operations plan, safety review, and final draft can each be approved or edited before continuing.

Patient, formulary, and scheduling reads are **not hosted in this Django application**. They live
in the separate `healthcare_ops_mcp` repository and deploy as a separate container. In Google
Cloud the MCP service has no public invoker: only CarePath's service account receives
`roles/run.invoker`. CarePath also sends a Google-signed service-to-service ID token and a
Secret Manager-backed internal credential.

The public release surface is intentionally small:

- `GET /` and `GET /workflow` — the human-review interface
- `GET /api/v1/health` — minimal liveness only
- `POST /api/v1/workflows` — start an authorized workflow
- `GET /api/v1/workflows/{workflow_id}` — load an owned workflow
- `POST /api/v1/workflows/{workflow_id}/resume` — approve or edit one checkpoint

Admin, raw patient records, FHIR ingestion, direct retrieval/generation, MCP discovery,
observability, cost, deployment, ingestion, and plan-management routes are not exposed by the
release URL configuration.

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

Start the standalone MCP repository first on port 8001, then open
`http://127.0.0.1:8000/workflow`. Paste the clinician bearer token from your ignored local `.env`;
the browser keeps it only in memory and never writes it to storage.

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

-- first put your relevant policies in data/policies (local example only, batch requests may be needed for larger datasets)

then:

```powershell
python -m packages.retrieval.ingest --source data/policies
```

This parses markdown documents in `data/policies/` into semantic sections, extracts policy citation keys (e.g. `[HVHS-DISCH-2025.1 §3.2]`), and builds an indexed Okapi BM25 index at `data/index/policy_index.json`.

## Grounded generation

Grounded generation runs only inside the authenticated, human-reviewed workflow. It is not
exposed as a standalone public form or generation endpoint. Start a workflow with
`POST /api/v1/workflows`, then approve or edit each checkpoint through
`POST /api/v1/workflows/{workflow_id}/resume`.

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

The workflow validates model JSON with Pydantic, rejects missing or unknown citations,
requires human review, returns a no-evidence result when retrieval is empty, and converts
invalid model output into a controlled workflow error instead of an unhandled 500.

## Narrowing tool calling

if you look in `carepath/tools/`. The allow-listed public functions are:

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

tests for the same:

```powershell
pytest tests/test_tools.py -q
```

## Resumable multi-role workflow

Open the browser workflow at:

```text
http://127.0.0.1:8000/workflow
```

The workflow uses the same local `gemma4:31b` model for five isolated logical roles (this should be changed based on context consumption and task complexity, check the context window % use in the UI when running with your data to find a happy middle, for this case even gemma4:31b is much larger than needed):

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

## MCP enterprise tool boundary

Patient, formulary, and scheduling reads now cross a real Model Context Protocol boundary:

```text
get_patient_summary
check_medication_allergies
list_required_followups
find_available_appointments
```

The LangGraph workflow discovers these tools through a reconnecting Streamable HTTP client.
Discovery exposes typed input/output schemas plus authentication, timeout, domain, and role
metadata. Actor roles, patient scope, request IDs, and trace IDs are trusted application metadata,
not model-editable arguments. Every response echoes the trace ID for verification.

Clone and run the standalone repository in a second terminal:

```powershell
cd F:\healthcare_ops_mcp
$env:MCP_INTERNAL_SECRET = "your-local-secret-at-least-16-characters"
python -m healthcare_ops_mcp.server
```

Set the same value in CarePath's ignored `.env` as `MCP_INTERNAL_SECRET`, leave
`MCP_SERVER_URL=http://127.0.0.1:8001/mcp`, and run Django. The standalone service owns its own
human-readable schema page at `/`; gray future-tool entries are presentation-only and cannot be
discovered or called.

Run the MCP client security and reconnect tests with:

```powershell
pytest tests/test_mcp.py -q
```

The workflow browser displays MCP server/protocol information, discovered schemas, authentication
requirements, per-call trace verification, latency, transport, connection attempts, and reconnects
beside the model/token feedback.

## Cost Saving

this implementation treats model selection as an application policy instead of sending every task to the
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

Before a model call, the application also reduces the information sent as needed per operation

Run the evaluation cost gate locally with:

```powershell
.\.venv\Scripts\python.exe manage.py stage13_cost_report
```

## Google Cloud deployment

The deployment is split into a scale-to-zero portfolio pass and a production-shaped reference
pass. Both are Terraform-managed; architecture details stay in repository documentation rather
than being exposed as public runtime endpoints.

