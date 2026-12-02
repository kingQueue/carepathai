# Stage 14 — Google Cloud deployment

Stage 14 provides two reproducible Terraform passes and PowerShell orchestration. The scripts can
start with a new project ID, create or select the project by CLI, link billing, bootstrap versioned
GCS remote state, validate Terraform, deploy, build the container, update the immutable revision,
and verify health without manual Google Cloud Console configuration.

No infrastructure was applied while building this stage because this workstation has no `gcloud`,
Terraform, Docker, Google Cloud project, or billing authorization. Repository acceptance tests
validate the required resource graph and safety defaults; the deployment scripts run the real
`terraform fmt`, `terraform validate`, applies, Cloud Build, migration, and health checks.

## Prerequisites

- Terraform 1.7 or newer
- Google Cloud CLI
- A billing account and permission to create projects or administer the selected fresh project
- Application Default Credentials established with `gcloud auth application-default login`
- A globally unique project ID

Authentication is the only interactive CLI step. There are no Console-only configuration steps.

## Pass 1: inexpensive demonstration

```powershell
.\deploy\scripts\deploy-cheap.ps1 `
  -ProjectId carepath-demo-unique-id `
  -BillingAccount 000000-000000-000000
```

This creates one public Cloud Run service, Artifact Registry, a dedicated service account, Vertex
AI access, Secret Manager values, Cloud Logging/Monitoring APIs, a versioned Terraform-state
bucket, and budget thresholds. Cloud Run uses `min_instance_count = 0` and caps scaling at two.

The cheap pass deliberately uses container-local SQLite. It is suitable for a synthetic portfolio
walkthrough but is ephemeral across revisions and scale-to-zero events. Do not treat it as durable
storage and do not put real patient data in it.

## Pass 2: complete reference architecture

Deploy the scale-to-zero services without the always-on database:

```powershell
.\deploy\scripts\deploy-full.ps1 `
  -ProjectId carepath-reference-unique-id `
  -BillingAccount 000000-000000-000000 `
  -BudgetEmail you@example.com
```

Deploy the complete database path only while demonstrating it:

```powershell
.\deploy\scripts\deploy-full.ps1 `
  -ProjectId carepath-reference-unique-id `
  -BillingAccount 000000-000000-000000 `
  -BudgetEmail you@example.com `
  -EnableDatabase
```

The reference stack contains:

- independent Cloud Run frontend, API, ingestion worker, and MCP server identities;
- Vertex AI Flash-Lite using Application Default Credentials and IAM, with no API key;
- optional Cloud SQL PostgreSQL 16 and an automated Django migration that enables pgvector;
- a private, versioned Cloud Storage source-document bucket;
- an object-finalize notification to Pub/Sub, an OIDC-authenticated push subscription, retry
  policy, and dead-letter topic;
- generated Secret Manager values referenced directly by Cloud Run;
- Cloud Logging, Trace, Monitoring, and a frontend uptime check;
- least-purpose service accounts for every runtime;
- a versioned GCS Terraform backend;
- billing thresholds at 50%, 90%, and 100%.

All four Cloud Run services have zero minimum instances. Cloud SQL is behind
`enable_database = false` by default because even its smallest development tier is an always-on,
billable resource. The `-EnableDatabase` switch is therefore an explicit cost decision.

## Clean deployment mechanics

The common script performs these steps:

1. Verify `gcloud`, Terraform, and Application Default Credentials.
2. Create the project if the supplied ID does not exist and link billing by CLI.
3. Apply `deploy/terraform/bootstrap` using temporary local state, create the remote-state bucket,
   then migrate the bootstrap state itself into that versioned bucket.
4. Initialize the selected stack with its GCS backend.
5. Run `terraform fmt -check` and `terraform validate`.
6. Target only API enablement and Artifact Registry to break the fresh-project image/repository
   dependency cycle without starting a placeholder service.
7. Build the CarePath image with Cloud Build and apply the complete stack with its immutable URI.
8. If enabled, run the Cloud Run migration job and create the pgvector extension.
9. Call `/api/v1/health` and verify the Terraform scale-to-zero output.

## Tear down

```powershell
.\deploy\scripts\destroy-stack.ps1 `
  -Pass cheap `
  -ProjectId carepath-demo-unique-id `
  -BillingAccount 000000-000000-000000
```

Use `-Pass full -EnableDatabase` when the database was enabled. The remote-state bucket has
`force_destroy = false`, so it remains as a recovery boundary until its versions are deliberately
removed. Deleting the entire disposable project is the simplest final cleanup after retaining any
state or evidence you need.

## Interfaces

- Deployment architecture: `GET /deployment`
- Machine-readable inventory: `GET /api/v1/deployment/summary`
- Cheap stack: `deploy/terraform/cheap`
- Reference stack: `deploy/terraform/full`
- Remote-state bootstrap: `deploy/terraform/bootstrap`
