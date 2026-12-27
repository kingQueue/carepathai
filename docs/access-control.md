# Roles and access

[Back to the README](../README.md)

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
