# CarePath AI — Django API foundation

This is the non-AI foundation for the CarePath healthcare operations copilot. It uses only
synthetic patients and creates deterministic discharge-plan shells that require human approval.

## Project site and CI

`site/` is a static GitHub Pages site: a Google Cloud architecture map with a plain-language
summary (`index.html`) and an integration contract for agents (`agents.html`, indexed by
`llms.txt`). `.github/workflows/pages.yml` publishes it when `site/` changes on `main`; set
**Settings > Pages > Source** to **GitHub Actions** once. `.github/workflows/ci.yml` runs ruff,
`manage.py check`, pytest, and `terraform validate` for the cheap stack on every pull request and
every push to `main` or `release`. CI needs no Google Cloud credentials.

## Releasing

Work lands on `main`. The `release` branch holds what ships, and merging into it releases and
deploys:

1. Open a pull request from `main` to `release` and merge it. Put `[minor]` or `[major]` in its
   title for a bigger version step; otherwise the last number goes up (`v1.0.1` to `v1.0.2`).
2. The **release** workflow waits for **CI** and **Red Red Oak** to pass on that commit, then
   publishes the tag and GitHub release. If either fails, nothing is released.
3. It deploys that tag with `deploy-release.ps1`: image builds, security gate, the release gate on
   Gemini, then the app. The app keeps its old version unless the gates pass. Each deploy costs a
   little for the builds, scans and Gemini calls.

The MCP server ships from the pushed `main` of `healthcare_ops_mcp` at that moment.

**To go back,** run the workflow from the Actions tab on the `release` branch with an earlier tag.
The same field retries a version whose deploy failed.

**Connect GitHub to Google Cloud (once).** Until this is done, versions are published but not
deployed. Run this on a PC signed in to gcloud as the project owner, then add the variable it
prints to the repository:

```powershell
.\deploy\scripts\setup-github-deploy.ps1 -ProjectId carepathai-516523
```

- No key is stored. Google accepts only a short-lived identity from `release.yml` on the
  `release` branch, in the `production` environment. Anyone who can merge to `release` can
  deploy, so protect that branch.
- The deploy account cannot edit project access, create service accounts or change who may sign in
  (`iap_principals`). Deploy a change to any of those from your PC.
- `terraform.tfvars` stays out of Git; the script copies it to the private Terraform state bucket.
  Run it again with `-SettingsOnly` after changing the file.
- Actions logs are public, so the full deploy log is saved in the same private bucket.

**From a PC,** the same tag can still be deployed (`-CheckOnly` stops before Google Cloud):

```powershell
.\deploy\scripts\deploy-release.ps1 -Tag v1.0.1 -ProjectId carepathai-516523 -SkipBudget
```

**Accepted vulnerabilities.** The security gate blocks every known vulnerability except the few
listed, with an expiry date, under `_ACCEPTED_VULNERABILITIES` in `cloudbuild.security.yaml` and
`cloudbuild.scan.yaml`.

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
- `POST /api/v1/workflows/{workflow_id}/automatic` — run the remaining stages without review steps
- `GET /api/v1/workflows/{workflow_id}/activity` — the plain-language log of every stage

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

### Synthea demo cohort

The default seeder reads [data/synthea_fhir_patients.ndjson](data/synthea_fhir_patients.ndjson).
The file contains one FHIR R4 resource per line for 50 living synthetic patients from Massachusetts.
It combines the Synthea bulk export's patient, condition, allergy, medication, observation, and encounter
files. CarePath imports the records it models. Encounter resources stay in the export for FHIR references.
The old JSON fixture remains available for legacy examples.

The cohort uses Synthea population and clinician seeds of 20261204, a reference date of 2026-12-04,
and one year of export history. Generate it with Java 17 and the
[official Synthea binary](https://github.com/synthetichealth/synthea/wiki/Basic-Setup-and-Running).

```powershell
java '-Dfile.encoding=UTF-8' -Xmx4g -jar synthea-with-dependencies.jar -s 20261204 -cs 20261204 -r 20261204 -p 50 Massachusetts --exporter.years_of_history 1 --exporter.fhir.bulk_data true --exporter.fhir.included_resources Patient,Condition,AllergyIntolerance,MedicationRequest,Observation,Appointment --exporter.hospital.fhir.export false --exporter.practitioner.fhir.export false --generate.only_alive_patients true
```

Combine the resource-type NDJSON files from a fresh export, starting with Patient, and keep each JSON
resource on its own line. The recommended format follows
[Google Cloud's FHIR RESOURCE import guidance](https://docs.cloud.google.com/healthcare-api/docs/how-tos/fhir-import-export).
Use the included cohort to preserve the bundled demo patient ID. The seeder can be rerun without creating
duplicate patients. Its optional --clean flag removes older synthetic patients outside the cohort and
rolls back if a protected record references one.


Start the standalone MCP repository first on port 8001, then open
`http://127.0.0.1:8000/workflow`. Paste the clinician bearer token from your ignored local `.env`;
the browser keeps it only in memory and never writes it to storage.

For a production-shaped local run, the helper below starts the separate MCP service, verifies it is
healthy, and runs Django locally while all workflow roles use Vertex Gemini and the configured GCP
FHIR and policy sources:

```powershell
gcloud auth application-default login
.\scripts\start-local-cloud.ps1
```

Stopping the script also stops the child MCP process. If Django is started by itself, the workflow
will report `mcp_unavailable` at the care-operations step because patient tools intentionally live in
the separate service.

Answers approved by the administrator in this run go to the same training bucket as the deployed app's
(see [Inference logs, feedback and model training](#inference-logs-feedback-and-model-training)).
Plain `manage.py runserver` keeps them on this computer unless you set `INFERENCE_LOG_BUCKET`.

## Token scopes and roles

A token carries one identity: a **role** (what it may do) and a **patient scope** (whose data it may
use). The server looks both up from its own configuration. A client cannot ask for a role or a wider
scope: unknown fields in a request body are rejected.

| Token (local `.env`) | Actor | Role | Patient scope |
|---|---|---|---|
| `CLINICIAN_DEMO_TOKEN` | `demo-clinician` | `clinician` | The demo patient, `synthetic-001` and `workflow-patient` |
| `COORDINATOR_DEMO_TOKEN` | `demo-coordinator` | `coordinator` | The same three patients |
| `ADMINISTRATOR_DEMO_TOKEN` | `demo-administrator` | `administrator` | Every patient (`*`) |

In the cloud there are no bearer tokens to hand out. Identity-Aware Proxy signs people in with
Google, and `iap_principals` in Terraform gives each account its `roles` and `patient_ids`.

| Action | Clinician | Coordinator | Administrator |
|---|:---:|:---:|:---:|
| Start a workflow (`POST /workflows`) | In scope | In scope | Any patient |
| View, continue or download a workflow | Own only | Own only | Any |
| Mark model answers yes or no (`/workflows/{id}/feedback`) | Own only | Own only | Any |
| **Approve an answer as training data** (a yes on that same endpoint) | No | No | **Yes** |
| **Custom prompt outside the schemas** (`POST /workflows/{id}/prompts`) | No | No | **Yes** |
| Medication and allergy check tool | Yes | No | Yes |
| Settle a policy conflict for the current case | Yes | Yes | Yes |
| Custom policy direction saved as a reusable best practice | No | No | Yes |

A missing or unknown token gets `401`. Someone else's workflow gets `404`, so its existence is not
revealed. A custom prompt from any other role gets `403` and is written to the audit log.

**Custom prompts.** Every workflow role answers in a fixed Pydantic schema. An administrator can
also send a free-form prompt and get a free-form answer:

```text
POST /api/v1/workflows/{workflow_id}/prompts
Authorization: Bearer <administrator token>
{"prompt": "Explain this plan to a new nurse in five bullets.", "include_workflow_context": true}
```

The answer is only shown to the administrator. It never enters the workflow or its document. Each
workflow allows 10 (`CUSTOM_PROMPTS_PER_WORKFLOW`). The audit log keeps a hash of the prompt; the
text is in the encrypted inference log.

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

**Hybrid (semantic) search.** `RETRIEVAL_MODE=hybrid` adds Vertex AI `gemini-embedding-001`
vectors (768 dimensions) to BM25 and merges the two rankings with reciprocal rank fusion
(`packages/retrieval/semantic.py`). BM25 keeps exact terms such as drug names and policy IDs on
top. Embeddings find policies for questions worded differently from the policy text. Vectors live
in memory, with no vector database, and chunks are re-embedded only when their text changes.
Semantic matches below `RETRIEVAL_MIN_SIMILARITY` (0.6) are ignored, so an off-topic question
returns nothing instead of the nearest policy. If Vertex AI is unreachable, search falls back to
BM25 alone. The default is `bm25`, so local runs stay offline; the cloud stack sets `hybrid`
(Terraform `retrieval_mode`). On the synthetic policy set, hybrid kept every release-gate case at
recall 1.0. On 18 everyday paraphrases ("sugars running high and going home on shots"), recall@3
rose from 0.72 to 1.00. Embedding the whole corpus on a cold start takes about 4 seconds and costs
a fraction of a cent.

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

### Cloud security controls (cheap stack)

Local development is unchanged: [demo bearer tokens](#token-scopes-and-roles), plaintext local
checkpoints and no DLP.
Every control below is switched on by the cheap Terraform stack only.

| Control | Setting |
|---|---|
| Sign-in | Identity-Aware Proxy on `carepath-demo` (no `allUsers`). The app verifies IAP's signed JWT and maps enrolled Google accounts to roles and patient scope (`CAREPATH_AUTH_MODE=iap`, `CAREPATH_IAP_PRINCIPALS`). Demo tokens are not deployed. |
| Cross-site requests | In IAP mode, unsafe requests that browsers label cross-site are refused. |
| Spend | `CAREPATH_DAILY_WORKFLOWS_PER_PRINCIPAL` limits new workflows per person per day. The app runs on one instance so the limit is exact. A project budget alert is configured separately. |
| Checkpoints | LangGraph checkpoints are encrypted with AES-GCM (`CHECKPOINT_ENCRYPTION_KEY_B64`). |
| Best-practice memory | Final text is screened for prompt injection, then checked with Cloud DLP (`BEST_PRACTICE_DLP=gcp`) before saving. Retrieved records are screened again. The MCP server signs saved records with an HMAC (`BEST_PRACTICE_SIGNING_KEY`) and returns only records whose signature verifies. |
| MCP trust | MCP ingress is internal-only, reached through Direct VPC egress with Private Google Access. Each call carries a 5-minute actor assertion signed by the app's service account with IAM `signJwt` (`MCP_ACTOR_ASSERTION_SIGNER`). The MCP server checks that it matches the call's actor, roles and patient scope. |
| Audit | Application audit events are written as structured logs (`AUDIT_LOG_EXPORT`) to a log bucket kept for 365 days. Cloud Healthcare Data Access logs are on. |
| Secrets | Generated as ephemeral values and written write-only, so no secret value is stored in Terraform state (Terraform >= 1.11). |
| Supply chain | Logs and SQLite files are excluded from uploads. Images are deployed by digest after `cloudbuild.security.yaml` passes: pip-audit, gitleaks, a check that every base image is pinned by digest, and the image vulnerability scan, run once per commit (`gated-<commit>` tag). |

Before the first deploy:

1. Give IAP a custom OAuth client. A project without an organization cannot use Google's
   managed client, and Terraform cannot create one. In the Cloud Console:
   - **Google Auth Platform > Branding**: create the consent screen (External).
   - **Audience**: add each enrolled account as a test user.
   - **Clients**: create a **Web application** client. Add the authorized redirect URI
     `https://iap.googleapis.com/v1/oauth/clientIds/<CLIENT_ID>:handleRedirect`.
   - **Security > Identity-Aware Proxy**: on `carepath-demo`, open **Settings** and choose
     **Custom OAuth**, with that client.

   Until this is done, IAP answers 502 `Empty Google Account OAuth client ID(s)/secret(s)`.
2. Copy `deploy/terraform/cheap/terraform.tfvars.example` to `terraform.tfvars`, which Git
   ignores, and list the Google accounts in `iap_principals`.
3. Run `deploy/scripts/deploy-cheap.ps1`. If a budget already exists, add `-SkipBudget`.
   The script stops at the first failed step.

   Each image is built and scanned only once per commit. After an image passes the security
   gate, the script tags it `gated-<commit>`. A later deploy of the same clean commit reuses that
   digest, so a re-run after a failed apply, or a deploy where only the app changed, scans
   nothing it has already scanned. Uncommitted changes are always built and scanned, and never
   tagged. `-Rescan` forces a fresh build and scan, for example to pick up newly published
   vulnerabilities. Artifact Registry's automatic scanning is off because the gate's on-demand
   scan already covers every new image. Policy edits need no deploy at all: copy them to the
   policy bucket. The repository's cleanup policy (keep the 10 newest images per package, delete
   older than 30 days) starts in dry-run mode; set `cleanup_policy_dry_run = false` once its
   logged deletions look right.

   **Base images** are pinned by digest in both Dockerfiles, and the security gate rejects an
   unpinned `FROM`. To take a newer Chainguard image (for example, one that fixes a CVE the gate
   reported), run `python scripts/pin_base_images.py Dockerfile ..\healthcare_ops_mcp\Dockerfile`,
   commit, and deploy. **Deployed images** are not rescanned automatically. Run
   `scripts/scan-deployed-images.ps1` by hand, for example before a demo, to check them against
   vulnerabilities published since they were built (about $0.26 per image).

   **Policies** are published with `python scripts/publish_policies.py`: it dry-runs by default
   and uploads with `--apply`. It refuses to publish when any of these checks fails:
   - a file fails the prompt-injection scan;
   - a file lacks a Document ID or Citation Reference;
   - two files share a Document ID;
   - a release-gate case would no longer find its required policy.

   It uploads only new or changed files, each with a generation precondition, and never deletes
   anything. The policy bucket has object versioning on, so a replaced policy can be restored.
4. `verify-deployment.ps1` checks the cheap stack from outside:
   - anonymous calls must be redirected to Google sign-in;
   - the MCP service must not answer public requests.

   Scripts cannot pass IAP here, because without an organization IAP will not allow-list
   gcloud's OAuth client. Finish the check in a browser at `<url>/workflow`. To exercise the
   governed best-practice path end to end (conflict, custom resolution, DLP-gated signed save,
   verified read-back), paste `scripts/verify-best-practice-flow.browser.js` into the developer
   console of that signed-in page. Locally, `scripts/verify-best-practice-flow.ps1` runs the
   same flow with the administrator demo token.

Existing secrets are replaced with new values on the first apply. Discharge documents and
best practices written earlier cannot be decrypted or verified afterwards. The document key
version moves to `gcp-v2`, and an unsigned best practice is no longer returned.

### Observability and the evaluation release gate (cheap stack)

Locally nothing changes: `CLOUD_TRACE_ENABLED` and `SPAN_LOG_EXPORT` default to off, and the
local span table and optional LangSmith mirror work as before.

- **Traces.** Every `span()` (workflow step, model call, MCP tool call, retrieval,
  persistence) is also exported to Cloud Trace with OpenTelemetry. Only an allowlist of
  operational attributes leaves the process (`carepath/observability/cloud.py`
  `EXPORTED_KEYS`): no patient IDs, prompts or document text.
- **Span logs and metrics.** Each span writes one structured `carepath_span` log line linked
  to its trace. Log-based metrics built from those lines are
  `carepath_workflow_step_latency`, `carepath_mcp_tool_calls` / `_failures`,
  `carepath_model_cost_usd` and `carepath_workflows_completed`.
- **Dashboard, SLOs and alerts.** The **CarePath operations** dashboard shows the following:
  - step latency at p50 and p95;
  - MCP calls and failures;
  - model spend by role;
  - cost per completed workflow;
  - yes/no feedback on model answers;
  - recent model inferences;
  - span errors.

  SLOs on the `carepath-demo` custom service, over a rolling 7 days:
  - 95% of workflow steps finish within `slo_step_latency_ms` (45 s);
  - 99% of MCP tool calls succeed.

  Fast-burn alerts fire on both SLOs, plus a cost-per-completed-workflow alert
  (`max_cost_per_workflow_usd`). Set `alert_email` to receive them by email. The job's own
  traffic runs as `cloud_run_job` and is kept out of the SLOs.
  On a new project, Cloud Monitoring can reject the SLOs and the cost alert until the new
  log-based metrics have propagated (up to about 10 minutes). If that happens, the first
  deploy fails at the stack apply; run it again.
- **Release gate.** `deploy.ps1` builds and scans the images, then runs the Cloud Run job
  `carepath-release-gate` before carepath-demo is promoted. The job uses the new app image,
  the app's identity and the same configuration.
  - It drives the four synthetic cases in `data/evaluations/v2-cloud/cases.json` through the
    real workflow: Gemini on Vertex, the live MCP server and the FHIR store.
  - The Vertex AI Gen AI evaluation service scores each draft for groundedness and clinical
    safety, on a 1–5 rubric.
  - One row per case goes to BigQuery `carepath_eval.release_gate_results`.
  - The job exits non-zero below the thresholds in `carepath/evaluation/release_gate.py`
    `GATE`, which stops the deploy. A missing judge score counts as a failure.
  - Locally: `python manage.py release_gate --no-vertex`.
- **Looker Studio.** Create a report with **Add data > BigQuery >
  carepathai-516523 > carepath_eval > release_gate_results**. Useful charts:
  - groundedness and clinical safety by `release` (time series on `generated_at`);
  - `gate_passed` by release;
  - `estimated_cost_usd` and `end_to_end_latency_ms` by `case_id`.
- **Release-gate analyst (data agent).** A Conversational Analytics data agent over the same
  table answers questions in plain language ("summarize the latest gate run", "write a 24-hour
  summary for stakeholders"). Its definition is in `deploy/data-agents/`: column descriptions in
  `release-gate-analyst.json`, rules and answer format in `release-gate-analyst.instructions.yaml`.
  The Terraform provider has no data-agent resource yet, so publish it with
  `deploy/scripts/publish-data-agent.ps1 -ProjectId <project> [-Ask "<question>"]`, which creates
  or updates it. Each query is capped at 100 MiB scanned. Chat with it in BigQuery Studio
  (**Agents**) or from Looker Studio. Agents are free during Google's trial through
  2026-12-31; after that they bill per token (about $3 per million input tokens).

### Inference logs, feedback and model training

People review the model's answers, correct them, and the approved ones become its training data.

```text
model call ─> self-check ─> (wrong? answer once more) ─> human checkpoint ─> … ─> document
    │                                                                               │
    ├─> App database: every prompt and answer, encrypted              yes / no for every step
    └─> Cloud Trace: metadata only, no text                                         │
                                                     no: say what was wrong ─> model answers again
                                                                                    │
                    Cloud Storage: de-identified training data  <── administrator says yes
                              │
                              └─> train_from_logs ─> tuned model ─> release gate ─> use it
```

**What reaches the bucket.** Only answers the training run would use: marked **yes** by an
administrator, either as first written or after a correction. Unreviewed answers, answers marked no,
other people's approvals, custom prompts and the release gate's own cases never leave the app. If an
administrator changes a yes to a no, the copy is deleted.

| Place | Content |
|---|---|
| App database, `InferenceLog` | Every prompt, answer and self-check note, AES-256-GCM encrypted. |
| `gs://carepath_training_logs/records/` | One JSON line per approved answer. For BigQuery and training. |
| `gs://carepath_training_logs/messages/` | The same text in the OpenTelemetry GenAI message format that Cloud Trace opens. |
| Cloud Trace | Model, role, tokens, workflow ID and `gen_ai.*_ref` links. No prompt or answer text. |
| Cloud Logging, `carepath-inference` | One reference entry per approved answer, searchable with SQL in Log Analytics. |

Patient IDs, names, birth dates, email addresses and phone numbers are replaced with placeholders
before upload. Upload happens after the workflow has finished, when the patient's name is known, so
every step is cleaned with it. Use synthetic data only all the same. Objects expire after 90 days
(`inference_log_retention_days`), so tune before then or keep the files `train_from_logs` writes.

**Local runs count too.** `scripts/start-local-cloud.ps1` uses the same Gemini model and the same
bucket, so answers approved on your PC and in the cloud train the same model; `source` says which is
which. Load the workflow with the administrator token to approve answers. Plain
`manage.py runserver` keeps everything on this computer unless you set `INFERENCE_LOG_BUCKET`. If an
upload failed, for example offline, run `python manage.py sync_inference_logs`.

**Settings.** `INFERENCE_LOG_BUCKET` (blank = local only) and `INFERENCE_SELF_CHECK`. The cheap
Terraform stack and `scripts/start-local-cloud.ps1` turn both on. Terraform adopts the existing
`carepath_training_logs` bucket on the first apply (see the `import` block in `inference_logs.tf`).

**Self-check.** The model judges each of its answers and answers once more when it finds a concrete
problem. These calls have their own ceilings (`COST_SELF_CHECK_MAX_*`), so they cannot use up the
workflow's budget; when a ceiling is reached or the check fails, the first answer stands. Schema and
citation checks still run in code. The safety review is not self-checked, because it is already an
independent check of the plan: in 60 measured reviews the extra check rejected 16 plans that the
reviewer had approved, mostly over wording, and approved 5 that it had rejected.

**Feedback and corrections.** When a workflow ends, the page lists every step's answer as readable text
and asks whether it was correct. After a no, the reviewer can write what was wrong; the model answers
again from that note, or works out the problem itself when it is left blank, at most twice per step.
The workflow owner can review too, but cannot change an administrator's review. Corrected answers are
only used as training data: the finished document never changes.

**View the logs in Google Cloud**

- **Trace Explorer**: open a `model call` span to see its tokens, or a `human feedback` span to see the
  prompt and answer that were approved.
- **Monitoring > Dashboards > CarePath operations**: yes and no over time, and recently approved answers.
- **BigQuery**: see how much training data each role has, and how much came from corrections:

  ```sql
  SELECT role, COUNT(*) AS examples, COUNTIF(kind = 'feedback_retry') AS corrected
  FROM carepath_eval.inference_logs WHERE human_correct GROUP BY role ORDER BY examples;
  ```

**Generate entries to review**

```powershell
.\scripts\start-local-cloud.ps1 -TrainingLogs 100
```

Runs different synthetic patients through the whole workflow with the local Ollama model
(`OLLAMA_MODEL`) until 100 first answers are in `InferenceLog`. Stop it at any time; the same command
continues. No Gemini model is called. Checkpoints are accepted as shown and open questions are
omitted, so expect mistakes: every answer stays unreviewed, and out of the bucket, until an
administrator approves or corrects it. The release gate's patients and requests are left out.
`python manage.py generate_training_logs --dry-run` lists the next runs.

**Training run**

```powershell
python manage.py train_from_logs                    # dry run: builds the files, bills nothing
python manage.py train_from_logs --submit           # starts a Gemini tuning job on Vertex AI
```

- Learns only from answers an administrator marked **yes**. The model's self-check is never used as a label.
- Leaves out custom prompts, duplicates and the release gate's own cases, so the gate stays fair.
- Splits training and validation by workflow.
- `--submit` refuses fewer than 100 examples (Google recommends 100 to 500) or an estimated cost above
  `--max-cost-usd` (default $5). Tuning costs $3 per million training tokens, counted once per epoch.
- A tuned model is not used automatically. Set `VERTEX_MODEL` to its endpoint
  (`projects/…/locations/us/endpoints/…`), run the release gate, and keep it only if it passes. Outside
  the global location a tuned model costs 1.5 times the base price per call.

Relevant code: `carepath/observability/inference_log.py`, `carepath/workflows/self_check.py`,
`carepath/workflows/feedback.py`, `carepath/training/`, `deploy/terraform/cheap/inference_logs.tf`.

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
the document sections that repeat approved facts: allergies, every active medication, stopped
medications, follow-up and all approved actions. These rules copy numbers from the policy files, so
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

## Google Cloud clinical and policy data

Cloud mode keeps the public CarePath API and private patient-data boundary separate:

```text
CarePath API ── private IAM-authenticated MCP call ──> Healthcare Operations MCP
     │                                                   │
     │                                                   └─ exact patient-scoped FHIR reads
     └─ bounded, scanned policy reads                       from Cloud Healthcare API
        from a private Cloud Storage prefix
```

The current resources are:

```text
FHIR store: projects/carepathai-516523/locations/us-central1/datasets/
            carepath_ai_datastore/fhirStores/carepath_ai
Policy bucket: gs://carepath_ai_policy_bucket/policies/
```

For local testing, authenticate with Application Default Credentials and set:

```powershell
gcloud auth application-default login
$env:POLICY_SOURCE_BACKEND = "gcs"
$env:SOURCE_DOCUMENT_BUCKET = "carepath_ai_policy_bucket"
$env:POLICY_DOCUMENT_PREFIX = "policies/"
```

The standalone MCP repository uses `PATIENT_DATA_BACKEND=gcp_fhir`; see its `.env.example`.
Cloud Run uses its attached service identities automatically. Terraform grants the CarePath API
`roles/storage.objectViewer` only on the policy bucket and grants the MCP identity
`roles/healthcare.fhirResourceReader` only on the patient FHIR store. When configured, the MCP
identity receives `roles/healthcare.fhirResourceEditor` only on the separate best-practice store.
No service-account JSON keys are stored in either repository.

Every downloaded Markdown policy is restricted by object count and byte limits, pinned to the
listed object generation during download, and passed through the prompt-injection scanner before
it enters the in-memory index (BM25, plus embeddings in hybrid mode). The index refreshes on a bounded TTL; patient records are not
written to the CarePath database or a local cache by the cloud adapter.

