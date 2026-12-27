# Architecture

[Back to the README](../README.md)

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
