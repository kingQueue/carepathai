# CarePath AI — Django API foundation

This is the non-AI foundation for the CarePath healthcare operations copilot. It uses only
synthetic patients and creates deterministic discharge-plan shells that require human approval.

## features and quirks

Designed to run locally (such as during a network outtage) or in the cloud on local RAG (this example will use GCP and gemini and the local version will run gemma4:31b

Uses human in the loop interrupts at each step in the workflow before the next instance of inference, so we can confirm that the proper query is present, additionally if the output is wrong we can rerun with custom feedback.

The project uses LangGraph's persistence layer each time we cause an interrupt between inferences to save the graph state.

Though not essential, if needed the interrupt step at the end of the final output would be a great place to clear uneccessary context from the context window which is especially important on a local environment running smaller models if we had some next step beyond simply making the discharge paperwork and we wanted to do some sort of agentic handoff.

## running locally

-- test the flow locally: http://127.0.0.1:8000/workflow with patient ID synthetic-001 (patient missing required details)

the agentic flow will show you what's missing or not present within the patient records

## MCP server in the future
As I was building I realized that extrapolating tools into an MCP server would be great for this application (and others) since RAG sources or internal documents will be the same, the usecases will however need unique tools that can be added to the MCP server over time.

So this repo contains a small MCP server for now, but expanding it's set of tools is always possible.

If the tools were expanded, his MCP server would likely need to be placed on a load balancer for reliability.

## A future of authenticated agent interaction for check in and check out
since an MCP can direct agentic flows to authenticate, then users can use a check-in or check-out tool call which calls the underlying hospital system, prefilling necessary information.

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

## Try the Django API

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

-- first put your relevant policies in data/policies (local example only, batch requests may be needed for larger datasets)

then:

```powershell
python -m packages.retrieval.ingest --source data/policies
```

This parses markdown documents in `data/policies/` into semantic sections, extracts policy citation keys (e.g. `[HVHS-DISCH-2025.1 §3.2]`), and builds an indexed Okapi BM25 index at `data/index/policy_index.json`.

## Grounded generation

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

Open the live policy and architecture dashboard at
`http://127.0.0.1:8000/cost-engineering`. Run the evaluation cost gate with:

```powershell
.\.venv\Scripts\python.exe manage.py stage13_cost_report
```

## Google Cloud deployment

The deployment is split into a scale-to-zero portfolio pass and a production-shaped reference
pass. Both are Terraform-managed and expose their architecture at:

```text
http://127.0.0.1:8000/deployment
GET /api/v1/deployment/summary
```

