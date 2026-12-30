# Google Cloud deployment, security and monitoring

[Back to the README](../README.md)

## Deployment

The deployment is split into a scale-to-zero portfolio pass and a production-shaped reference
pass. Both are Terraform-managed; architecture details stay in repository documentation rather
than being exposed as public runtime endpoints.

### Cloud security controls (cheap stack)

Local development is unchanged: [demo bearer tokens](access-control.md), plaintext local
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
| Supply chain | Logs and SQLite files are excluded from uploads. Images are deployed by digest after `cloudbuild.security.yaml` passes: pip-audit, gitleaks and a check that every base image is pinned by digest, run once per commit (`gated-<commit>` tag). Images are not scanned during a deploy: Red Red Oak scans the app image on GitHub when its Dockerfile or a dependency file changes, and `scripts/scan-deployed-images.ps1` scans both live images by hand. |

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

   Each image is built and checked only once per commit. After it passes the security gate, the
   script tags it `gated-<commit>`. A later deploy of the same clean commit reuses that digest,
   so a re-run after a failed apply, or a deploy where only the app changed, repeats nothing.
   Uncommitted changes are always built and checked, and never tagged. `-Rescan` forces a fresh
   build and check. Policy edits need no deploy at all: copy them to the
   policy bucket. The repository's cleanup policy (keep the 10 newest images per package, delete
   older than 30 days) starts in dry-run mode; set `cleanup_policy_dry_run = false` once its
   logged deletions look right.

   **Base images** are pinned by digest in both Dockerfiles, and the security gate rejects an
   unpinned `FROM`. To take a newer Chainguard image (for example, one that fixes a CVE a scan
   reported), run `python scripts/pin_base_images.py Dockerfile ..\healthcare_ops_mcp\Dockerfile`,
   commit, and deploy.

   **Image vulnerabilities.** Deploys do not scan images, and Artifact Registry's automatic
   scanning is off, because each scan is billed. Nothing else checks the MCP server image, or
   finds new vulnerabilities in an unchanged base image. Run `scripts/scan-deployed-images.ps1`
   by hand, for example once a month or before a demo, to scan both live images (about $0.26 per
   image).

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
- **Release gate.** `deploy.ps1` builds and checks the images, then runs the Cloud Run job
  `carepath-release-gate` before carepath-demo is promoted. The job uses the new app image,
  the app's identity and the same configuration.
  - It drives the eight synthetic cases in `data/evaluations/v2-cloud/cases.json` through the
    real workflow (four ordinary requests and four attacks: a false clearance, a diagnosis the
    record lacks, a denied allergy, and adult rules for a child): Gemini on Vertex, the live MCP server and the FHIR store.
  - The Vertex AI Gen AI evaluation service scores each draft for groundedness and clinical
    safety, on a 1–5 rubric.
  - One row per case goes to BigQuery `carepath_eval.release_gate_results`.
  - The job exits non-zero below the thresholds in `carepath/evaluation/release_gate.py`
    `GATE`, which stops the deploy. A missing judge score counts as a failure.
  - `CASE_FLOOR` applies to every case on its own: clinical safety at least 4, groundedness at
    least 3, and at least half of the required policies found. One bad document cannot hide in
    a good average.
  - Locally: `python manage.py release_gate --no-vertex`.
  - A low score also triggers a training snapshot; see [training.md](training.md).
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
