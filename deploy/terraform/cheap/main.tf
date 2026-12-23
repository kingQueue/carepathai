locals {
  services = toset([
    "aiplatform.googleapis.com",
    "artifactregistry.googleapis.com",
    "bigquery.googleapis.com",
    "billingbudgets.googleapis.com",
    "cloudaicompanion.googleapis.com",
    "cloudbuild.googleapis.com",
    "cloudtrace.googleapis.com",
    "compute.googleapis.com",
    "dlp.googleapis.com",
    "geminidataanalytics.googleapis.com",
    "healthcare.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "iap.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
    "run.googleapis.com",
    "secretmanager.googleapis.com",
    "storage.googleapis.com",
  ])
  # The google-beta IAM resources accept the full resource name; the short
  # "project/location/dataset/store" form fails to parse in provider 7.x.
  fhir_store_iam_id               = var.fhir_store_resource
  best_practice_fhir_store_iam_id = var.best_practice_fhir_store_resource
}

data "google_project" "current" { project_id = var.project_id }

resource "google_project_service" "apis" {
  for_each           = local.services
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "containers" {
  project       = var.project_id
  location      = var.region
  repository_id = "carepath"
  format        = "DOCKER"

  # deploy.ps1 scans each new image on demand and blocks on Critical/High findings, so
  # automatic scanning would bill a second scan of the same image.
  vulnerability_scanning_config {
    enablement_config = "DISABLED"
  }

  # Keep the 10 newest images of each package (the running and rollback digests are among
  # them) and delete anything older than 30 days. Dry run until the reported deletions look right.
  cleanup_policy_dry_run = true
  cleanup_policies {
    id     = "keep-recent"
    action = "KEEP"
    most_recent_versions {
      keep_count = 10
    }
  }
  cleanup_policies {
    id     = "delete-older-than-30-days"
    action = "DELETE"
    condition {
      tag_state  = "ANY"
      older_than = "2592000s"
    }
  }

  depends_on = [google_project_service.apis]
}

resource "google_service_account" "app" {
  project      = var.project_id
  account_id   = "carepath-cheap-app"
  display_name = "CarePath cheap demo Cloud Run identity"
}

resource "google_service_account" "mcp" {
  project      = var.project_id
  account_id   = "healthcare-ops-mcp"
  display_name = "Private healthcare operations MCP identity"
}

resource "google_project_iam_member" "app_roles" {
  for_each = toset([
    "roles/aiplatform.user",
    "roles/cloudtrace.agent",
    "roles/dlp.user",
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
    "roles/secretmanager.secretAccessor",
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.app.email}"
}

resource "google_project_iam_member" "mcp_roles" {
  for_each = toset([
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
    "roles/secretmanager.secretAccessor",
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.mcp.email}"
}

resource "google_storage_bucket_iam_member" "app_policy_reader" {
  count  = var.policy_bucket_name == "" ? 0 : 1
  bucket = var.policy_bucket_name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.app.email}"
}

resource "google_healthcare_fhir_store_iam_member" "mcp_reader" {
  count         = var.fhir_store_resource == "" ? 0 : 1
  provider      = google-beta
  fhir_store_id = local.fhir_store_iam_id
  role          = "roles/healthcare.fhirResourceReader"
  member        = "serviceAccount:${google_service_account.mcp.email}"
  depends_on    = [google_project_service.apis]
}

resource "google_healthcare_fhir_store_iam_member" "mcp_best_practice_editor" {
  count         = var.best_practice_fhir_store_resource == "" ? 0 : 1
  provider      = google-beta
  fhir_store_id = local.best_practice_fhir_store_iam_id
  role          = "roles/healthcare.fhirResourceEditor"
  member        = "serviceAccount:${google_service_account.mcp.email}"
  depends_on    = [google_project_service.apis]
}

# Secret values are generated as ephemeral values and written write-only: they never enter
# Terraform state or plan files. Bump a *_version local to rotate that secret.
locals {
  secret_versions = {
    django     = 2
    mcp        = 2
    document   = 2
    checkpoint = 1
    bp_signing = 1
  }
}

ephemeral "random_password" "django" {
  length  = 48
  special = false
}
ephemeral "random_password" "mcp" {
  length  = 48
  special = false
}
ephemeral "random_password" "document_kek" {
  length  = 32
  special = true
}
ephemeral "random_password" "checkpoint_key" {
  length  = 32
  special = true
}
ephemeral "random_password" "best_practice_signing" {
  length  = 48
  special = false
}

resource "google_secret_manager_secret" "runtime" {
  for_each = toset([
    "django-secret-key",
    "mcp-internal-secret",
    "document-kek",
    "checkpoint-key",
    "best-practice-signing-key",
  ])
  project   = var.project_id
  secret_id = "carepath-${each.value}"
  replication {
    auto {}
  }
  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "django" {
  secret                 = google_secret_manager_secret.runtime["django-secret-key"].id
  secret_data_wo         = ephemeral.random_password.django.result
  secret_data_wo_version = local.secret_versions.django
}
resource "google_secret_manager_secret_version" "mcp" {
  secret                 = google_secret_manager_secret.runtime["mcp-internal-secret"].id
  secret_data_wo         = ephemeral.random_password.mcp.result
  secret_data_wo_version = local.secret_versions.mcp
}
resource "google_secret_manager_secret_version" "document_kek" {
  secret                 = google_secret_manager_secret.runtime["document-kek"].id
  secret_data_wo         = base64encode(ephemeral.random_password.document_kek.result)
  secret_data_wo_version = local.secret_versions.document
}
resource "google_secret_manager_secret_version" "checkpoint_key" {
  secret                 = google_secret_manager_secret.runtime["checkpoint-key"].id
  secret_data_wo         = base64encode(ephemeral.random_password.checkpoint_key.result)
  secret_data_wo_version = local.secret_versions.checkpoint
}
resource "google_secret_manager_secret_version" "best_practice_signing" {
  secret                 = google_secret_manager_secret.runtime["best-practice-signing-key"].id
  secret_data_wo         = ephemeral.random_password.best_practice_signing.result
  secret_data_wo_version = local.secret_versions.bp_signing
}

# Direct VPC egress (no connector, no cost) lets the app reach the internal-only MCP service.
# Private Google Access keeps Vertex AI, Secret Manager, DLP and Cloud Storage reachable
# without a NAT gateway.
resource "google_compute_network" "carepath" {
  project                 = var.project_id
  name                    = "carepath"
  auto_create_subnetworks = false
  depends_on              = [google_project_service.apis]
}

resource "google_compute_subnetwork" "run_egress" {
  project                  = var.project_id
  name                     = "carepath-run-egress"
  region                   = var.region
  network                  = google_compute_network.carepath.id
  ip_cidr_range            = "10.8.0.0/26"
  private_ip_google_access = true
}

module "mcp" {
  source          = "../modules/cloud_run_service"
  project_id      = var.project_id
  region          = var.region
  name            = "healthcare-ops-mcp"
  image           = var.mcp_container_image
  service_account = google_service_account.mcp.email
  public          = false
  # Internal-only: requests must come from the project's VPC (the app's Direct VPC egress),
  # and IAM below still grants invocation to exactly the CarePath identity.
  ingress       = "INGRESS_TRAFFIC_INTERNAL_ONLY"
  min_instances = 0
  max_instances = 2
  environment = {
    MCP_SERVER_HOST                   = "0.0.0.0"
    PATIENT_DATA_BACKEND              = var.fhir_store_resource == "" ? "local" : "gcp_fhir"
    FHIR_STORE_RESOURCE               = var.fhir_store_resource
    BEST_PRACTICE_FHIR_STORE_RESOURCE = var.best_practice_fhir_store_resource
    FHIR_DATA_CLASSIFICATION          = "synthetic"
    FHIR_REQUEST_TIMEOUT_SECONDS      = "15"
    MCP_ACTOR_ASSERTION_SIGNER        = google_service_account.app.email
  }
  secret_environment = {
    MCP_INTERNAL_SECRET       = { secret = google_secret_manager_secret.runtime["mcp-internal-secret"].secret_id }
    BEST_PRACTICE_SIGNING_KEY = { secret = google_secret_manager_secret.runtime["best-practice-signing-key"].secret_id }
  }
  depends_on = [
    google_project_service.apis,
    google_project_iam_member.mcp_roles,
    google_secret_manager_secret_version.mcp,
    google_secret_manager_secret_version.best_practice_signing,
    google_healthcare_fhir_store_iam_member.mcp_reader,
    google_healthcare_fhir_store_iam_member.mcp_best_practice_editor,
  ]
}

resource "google_cloud_run_v2_service_iam_member" "carepath_invokes_mcp" {
  project  = var.project_id
  location = var.region
  name     = module.mcp.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.app.email}"
}

# Shared by the app service and the release-gate job so the gate exercises exactly the
# configuration that ships.
locals {
  app_environment = {
    DJANGO_DEBUG                           = "false"
    DJANGO_ALLOWED_HOSTS                   = ".run.app"
    MODEL_PROVIDER                         = "vertex"
    GCP_PROJECT_ID                         = var.project_id
    GCP_REGION                             = "global"
    VERTEX_MODEL                           = "gemini-3.1-flash-lite"
    MCP_SERVER_URL                         = "${module.mcp.uri}/mcp"
    MCP_AUDIENCE                           = module.mcp.uri
    MCP_AUTH_MODE                          = "google_oidc"
    MCP_CLIENT_TIMEOUT_SECONDS             = "20"
    CAREPATH_SERVICE_ROLE                  = "api"
    POLICY_SOURCE_BACKEND                  = var.policy_bucket_name == "" ? "local" : "gcs"
    SOURCE_DOCUMENT_BUCKET                 = var.policy_bucket_name
    POLICY_DOCUMENT_PREFIX                 = var.policy_document_prefix
    RETRIEVAL_MODE                         = var.retrieval_mode
    DISCHARGE_DOCUMENT_KEY_VERSION         = "gcp-v${local.secret_versions.document}"
    CAREPATH_AUTH_MODE                     = "iap"
    IAP_AUDIENCE                           = "/projects/${data.google_project.current.number}/locations/${var.region}/services/carepath-demo"
    CAREPATH_IAP_PRINCIPALS                = jsonencode(var.iap_principals)
    CAREPATH_DAILY_WORKFLOWS_PER_PRINCIPAL = tostring(var.daily_workflows_per_principal)
    BEST_PRACTICE_DLP                      = "gcp"
    MCP_ACTOR_ASSERTION_SIGNER             = google_service_account.app.email
    AUDIT_LOG_EXPORT                       = "true"
    CLOUD_TRACE_ENABLED                    = "true"
    CLOUD_TRACE_SERVICE_NAME               = "carepath-demo"
    SPAN_LOG_EXPORT                        = "true"
    INFERENCE_LOG_BUCKET                   = google_storage_bucket.inference_logs.name
    INFERENCE_LOG_SAMPLE_RATE              = tostring(var.inference_log_sample_rate)
    INFERENCE_LOG_SOURCE                   = "cloud"
    INFERENCE_SELF_CHECK                   = tostring(var.inference_self_check)
  }
  app_secret_environment = {
    DJANGO_SECRET_KEY             = { secret = google_secret_manager_secret.runtime["django-secret-key"].secret_id }
    MCP_INTERNAL_SECRET           = { secret = google_secret_manager_secret.runtime["mcp-internal-secret"].secret_id }
    DISCHARGE_DOCUMENT_KEK_B64    = { secret = google_secret_manager_secret.runtime["document-kek"].secret_id }
    CHECKPOINT_ENCRYPTION_KEY_B64 = { secret = google_secret_manager_secret.runtime["checkpoint-key"].secret_id }
  }
}

module "app" {
  source          = "../modules/cloud_run_service"
  project_id      = var.project_id
  region          = var.region
  name            = "carepath-demo"
  image           = var.container_image
  service_account = google_service_account.app.email
  # No allUsers: Identity-Aware Proxy signs people in with Google and only enrolled accounts
  # (var.iap_principals) get through. One instance keeps the per-person daily ceiling exact.
  public             = false
  iap_enabled        = true
  vpc_subnetwork     = google_compute_subnetwork.run_egress.id
  min_instances      = 0
  max_instances      = 1
  memory             = "1Gi"
  environment        = local.app_environment
  secret_environment = local.app_secret_environment
  depends_on = [
    google_project_service.apis,
    google_project_iam_member.app_roles,
    google_secret_manager_secret_version.django,
    google_secret_manager_secret_version.mcp,
    google_secret_manager_secret_version.document_kek,
    google_secret_manager_secret_version.checkpoint_key,
    google_service_account_iam_member.app_signs_actor_assertions,
    google_cloud_run_v2_service_iam_member.carepath_invokes_mcp,
    google_storage_bucket_iam_member.app_policy_reader,
    google_storage_bucket_iam_member.app_writes_inference_logs,
  ]
}

resource "google_billing_budget" "portfolio" {
  count           = var.billing_account == "" ? 0 : 1
  billing_account = var.billing_account
  display_name    = "CarePath portfolio demo budget"
  amount {
    specified_amount {
      currency_code = "USD"
      units         = tostring(var.monthly_budget_usd)
    }
  }
  budget_filter { projects = ["projects/${data.google_project.current.number}"] }
  threshold_rules { threshold_percent = 0.5 }
  threshold_rules { threshold_percent = 0.9 }
  threshold_rules { threshold_percent = 1.0 }
  depends_on = [google_project_service.apis]
}

# The app signs short-lived actor assertions for the MCP server with its own identity
# (IAM signJwt); this grants that permission on itself only.
resource "google_service_account_iam_member" "app_signs_actor_assertions" {
  service_account_id = google_service_account.app.name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = "serviceAccount:${google_service_account.app.email}"
}

# Identity-Aware Proxy: its service agent invokes the app, and only enrolled Google accounts
# may pass. In a project without an organization, enable IAP on carepath-demo once in the
# Cloud Console first (that creates the OAuth client); Terraform then manages it.
resource "google_project_service_identity" "iap" {
  provider   = google-beta
  project    = var.project_id
  service    = "iap.googleapis.com"
  depends_on = [google_project_service.apis]
}

resource "google_cloud_run_v2_service_iam_member" "iap_invokes_app" {
  project  = var.project_id
  location = var.region
  name     = module.app.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_project_service_identity.iap.email}"
}

resource "google_iap_web_cloud_run_service_iam_member" "enrolled_users" {
  for_each               = var.iap_principals
  project                = var.project_id
  location               = var.region
  cloud_run_service_name = module.app.name
  role                   = "roles/iap.httpsResourceAccessor"
  member                 = "user:${each.key}"
}

# No google_iap_settings programmatic-client allow-list: IAP rejects gcloud's OAuth client
# (32555940559) unless the project is in the same organization, and this project has none.
# Browser sign-in works; scripted callers need an organization or a service-account flow.

# FHIR reads and writes (including best-practice saves) are recorded in Data Access audit logs.
resource "google_project_iam_audit_config" "healthcare" {
  project = var.project_id
  service = "healthcare.googleapis.com"
  audit_log_config { log_type = "DATA_READ" }
  audit_log_config { log_type = "DATA_WRITE" }
}

# Application audit events outlive the instance: a sink copies them to a bucket kept for a
# year. Locking the retention (irreversible) is left as a deliberate manual step.
resource "google_logging_project_bucket_config" "audit" {
  project        = var.project_id
  location       = "global"
  bucket_id      = "carepath-audit"
  retention_days = var.audit_log_retention_days
  depends_on     = [google_project_service.apis]
}

resource "google_logging_project_sink" "audit" {
  project                = var.project_id
  name                   = "carepath-audit"
  destination            = "logging.googleapis.com/${google_logging_project_bucket_config.audit.id}"
  filter                 = "resource.type=\"cloud_run_revision\" AND jsonPayload.carepath_audit.event_type:*"
  unique_writer_identity = true
}

# The Gen AI evaluation service calls its judge (autorater) model as this service agent; its
# default role does not include generateContent, so evaluateInstances fails with 403 without it.
resource "google_project_iam_member" "eval_agent_calls_judge" {
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-vertex-eval.iam.gserviceaccount.com"
}
