# How the workflow works

[Back to the README](../README.md)

## Resumable multi-role workflow

Open the browser workflow at:

```text
http://127.0.0.1:8000/workflow
```

The workflow uses the same local `gemma4:31b` model for five isolated logical roles (this should be changed based on context consumption and task complexity, check the context window % use in the UI when running with your data to find a happy middle, for this case even gemma4:31b is larger than needed, but I may expand the context needs):

1. Coordinator
2. Evidence researcher
3. Care-operations planner
4. Safety reviewer
5. Final coordinator

When the approved safety review marks the plan unsafe and lists required changes, the
care-operations planner applies them once. The revised plan is reviewed again by you and by the
safety reviewer; whatever is still open then becomes a question for the clinician. Edit the safety
review to change or remove a correction before it is applied.

Each role has a separate system prompt and strict Pydantic output schema. LangGraph pauses for an
editable human checkpoint after the patient ID, request, coordinator plan, evidence research,
operations plan, safety review, and final draft. The browser shows the role, model, prompt tokens,
completion tokens, configured context window, and cumulative per-role usage at every pause.

Workflow API:

```text
POST /api/v1/workflows
GET  /api/v1/workflows/{workflow_id}
POST /api/v1/workflows/{workflow_id}/resume
POST /api/v1/workflows/{workflow_id}/automatic
GET  /api/v1/workflows/{workflow_id}/activity
```

**Automatic runs.** Tick **Run every step automatically** on the start page, or press **Finish
automatically without review** at any step. The server then passes each checkpoint by itself:

- Open questions stay unanswered. Nothing is made up to fill them.
- When two policies conflict, it uses the listed one with the shortest follow-up window. That choice
  is never stored as a precedent for another case.
- Creating a best practice always needs a person, so a run stops there.
- The document and PDF say that no person reviewed it, and list what the safety review did not
  approve. It is still a draft that a clinician must review.

One request works for about 150 seconds and then returns `waiting`; the page posts again until the
run is finished. Closing the page can leave a run waiting; open it again to continue.

**Workflow log.** Every run, automatic or not, has a log that says in plain sentences what each
stage did, how long it took, and who or what approved it. Read it on the page or download it as
text. The server log gets one line per stage without the details, which can name a condition or
medication. It is stored in `WorkflowActivity`.

Local LangGraph checkpoints are persisted in `workflow_checkpoints.sqlite`; the browser-facing
projection is stored in the Django `WorkflowRun` model. Run one real local coordinator step with:

```powershell
python scripts/run_stage8_demo.py
```

Run the Stage 8 tests without invoking Ollama:

```powershell
pytest tests/test_workflow.py -q
```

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
`gemini-3.1-flash-lite`. The workflow needs one of the providers `ollama`, `gemini` or
`vertex`; `MODEL_PROVIDER=offline` works only in the generation demo below.

Run the exact prefilled form example without starting the web server:

```powershell
python scripts/run_stage6_demo.py
```

The workflow validates model JSON with Pydantic, rejects missing or unknown citations,
requires human review, returns a no-evidence result when retrieval is empty, and converts
invalid model output into a controlled workflow error instead of an unhandled 500.

## Allow-listed tools

The code is in `carepath/tools/`. The allow-listed public functions are:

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

## Final discharge-document stage

The final human checkpoint no longer exposes a raw plan JSON editor. The clarification role emits
only material questions that remain unanswered after the approved evidence, patient tools, and
safety review have been considered. In the browser, a clinician can answer each question or mark
it as omitted. The server requires one exact disposition for every issued question and rejects
missing, duplicate, or unknown question IDs.

After explicit confirmation, a separate `discharge_document_writer` role creates the structured
document draft. Application code—not the model—joins the human answers and omitted items back to
their server-issued questions. The resulting JSON is encrypted with AES-256-GCM before database
persistence; only ciphertext, a nonce, an integrity digest, key version, and non-sensitive
metadata are stored in the `DischargeDocument` record. Authorized downloads decrypt in memory and
render a PDF with `Cache-Control: no-store`.

For local development, `DEBUG=true` derives a disposable encryption key from the local Django
secret. To exercise production-style configuration, generate a 32-byte key, base64 encode it, and
set `DISCHARGE_DOCUMENT_KEK_B64` plus a version label in
`DISCHARGE_DOCUMENT_KEY_VERSION`. Never commit the key. A production deployment must source the
versioned key from Secret Manager/KMS, use a BAA-covered managed database, enforce least-privilege
IAM, auditing, backup, retention, and incident-response controls. Encryption is HIPAA-aligned; no
single library or storage technology is independently “HIPAA approved.” Local SQLite is for
synthetic development data only.

The protected download endpoint is:

```text
GET /api/v1/workflows/{workflow_id}/document
Authorization: Bearer <authorized token>
```

Run the final-stage tests locally without Docker or cloud deployment:

```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\pytest.exe tests\test_discharge_documents.py tests\test_workflow.py -q
```

### Medication safety checks and patient-specific policies

Fixed rules in `carepath/workflows/medication_safety.py` check the active medications for common
high-risk combinations: more than one opioid, an opioid that calls for a naloxone review, an opioid
with alcohol use, an NSAID with a blood thinner or reduced kidney function, metformin with a low
eGFR, and duplicate therapy. Every finding is added to the care plan and the final document even if
the model leaves it out. The rules are not a full interaction check: no finding does not mean the
list is safe, and a pharmacist or clinician must verify each result.

`carepath/workflows/standard_actions.py` writes the actions that follow from the record and policy
without judgement: each missing visit with its time window, medication findings, opioid, insulin,
kidney and fall rules, allergies, the pharmacy call at 8 active medications, recorded circumstances
(partner abuse, homelessness, an overdose), and what the request asks for by name. Each has a
`rule_id`. The model adds only what else this patient needs; its action is dropped only when it
repeats a rule and names no condition or medication that the rule leaves out. The same module writes
the document sections that repeat approved facts: every recorded condition, allergies, every active
medication, stopped medications, follow-up and all approved actions. Social and private entries, such
as partner abuse, are listed only in the care-team section, which is removed before the patient gets
the papers. These rules copy numbers from the policy files, so
update them when a policy changes. When a window depends on
something the record cannot show, such as whether an opioid is new, the plan states both windows
and the condition. The safety reviewer lists what the plan already covers before it asks for
changes; anything still open keeps `safe_to_draft` false.

The patient's age, conditions and medications also select up to `COST_MAX_PATIENT_POLICY_CHUNKS`
(default 12) policy sections on top of the `COST_MAX_RETRIEVED_CHUNKS` found from the request. The
search queries are fixed text and never contain patient details.

### Evidence gate and policy decision feedback

Before safety review or document drafting, deterministic code verifies five evidence categories:
patient summary, medication list, allergy check, follow-up status, and policy evidence. Missing
categories become explicit answer-or-omit questions; Gemini cannot declare its own evidence
sufficient.

Retrieved follow-up policies are also checked for different destinations and non-overlapping time
windows. A potential conflict pauses LangGraph and displays every policy passage. The reviewer
must select one displayed policy or enter custom approved direction. The final encrypted document
and PDF preserve both policies and the human resolution.

When an administrator enters custom direction, Gemini drafts a de-identified reusable best
practice and LangGraph pauses again for explicit review and editing. After approval, the private
MCP service writes it as a tagged FHIR R4 `PlanDefinition` using an idempotency key. A later
matching conflict still displays both source policies, plus the prior best practice as an optional
selection; the administrator can select it or enter a new custom decision. The model never writes
FHIR directly, and deterministic validation rejects patient identifiers and contact information
before the write boundary.

FHIR has no folder primitive. In production, `BEST_PRACTICE_FHIR_STORE_RESOURCE` points at the
dedicated `best-practices` FHIR store, which is the physical security boundary. Terraform grants
the MCP identity read-only access to the patient store and `fhirResourceEditor` only on that
best-practice store. If the variable is omitted for local compatibility, the adapter uses the
configured patient store, but cloud writes remain denied by the read-only patient-store IAM role.

Human policy decisions are not used for model training. The only training data is the yes/no
feedback described above, in a run somebody starts by hand. Policy decisions are encrypted as
auditable case examples. Searchable condition values are stored only as keyed fingerprints, while the
patient context and response remain inside AES-256-GCM ciphertext. Only administrator-approved
examples can guide a future similar case; clinician resolutions apply to the current case only.
When an approved prior example is retrieved, the UI pre-fills—but never locks—the recommendation,
Gemini receives the confirmed result as context, and the final document states that a similar
prior case informed the draft. A reviewer can change it, creating the next feedback-loop example.

Relevant code:

```text
carepath/workflows/governance.py       deterministic gate, conflict detection, retrieval
carepath/workflows/graph.py            LangGraph conflict checkpoint and routing
carepath/models.py                     encrypted PolicyDecisionFeedback record
carepath/static/carepath/workflow.js   human-readable selection and custom-response UI
```

## Cost controls

This implementation treats model selection as an application policy instead of sending every task to the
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
