locals {
  services = toset([
    "aiplatform.googleapis.com",
    "artifactregistry.googleapis.com",
    "billingbudgets.googleapis.com",
    "cloudbuild.googleapis.com",
    "cloudtrace.googleapis.com",
    "healthcare.googleapis.com",
    "iamcredentials.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
    "pubsub.googleapis.com",
    "run.googleapis.com",
    "secretmanager.googleapis.com",
    "sqladmin.googleapis.com",
    "storage.googleapis.com",
  ])
  service_names = toset(["frontend", "api", "ingestion", "mcp", "migration", "pubsub-push"])
  common_environment = {
    DJANGO_DEBUG         = "false"
    DJANGO_ALLOWED_HOSTS = ".run.app"
    MODEL_PROVIDER       = "vertex"
    GCP_PROJECT_ID       = var.project_id
    GCP_REGION           = "global"
    VERTEX_MODEL         = "gemini-3.1-flash-lite"
  }
  cloud_sql_instances = var.enable_database ? [google_sql_database_instance.postgres[0].connection_name] : []
  pubsub_agent_email  = "service-${data.google_project.current.number}@gcp-sa-pubsub.iam.gserviceaccount.com"
  policy_bucket_name  = var.policy_bucket_name != "" ? var.policy_bucket_name : google_storage_bucket.source_documents.name
  fhir_store_iam_id = replace(replace(replace(replace(
    var.fhir_store_resource,
    "projects/", ""
  ), "/locations/", "/"), "/datasets/", "/"), "/fhirStores/", "/")
  best_practice_fhir_store_iam_id = replace(replace(replace(replace(
    var.best_practice_fhir_store_resource,
    "projects/", ""
  ), "/locations/", "/"), "/datasets/", "/"), "/fhirStores/", "/")
  database_secret_environment = var.enable_database ? {
    DATABASE_URL = { secret = google_secret_manager_secret.runtime["database-url"].secret_id }
  } : {}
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

resource "google_service_account" "services" {
  for_each     = local.service_names
  project      = var.project_id
  account_id   = "carepath-${each.key}"
  display_name = "CarePath ${each.key} identity"
}

resource "google_project_iam_member" "common_telemetry" {
  for_each = {
    for pair in setproduct(local.service_names, toset([
      "roles/cloudtrace.agent", "roles/logging.logWriter", "roles/monitoring.metricWriter"
    ])) : "${pair[0]}:${pair[1]}" => { service = pair[0], role = pair[1] }
  }
  project = var.project_id
  role    = each.value.role
  member  = "serviceAccount:${google_service_account.services[each.value.service].email}"
}

resource "google_project_iam_member" "vertex_users" {
  for_each = toset(["api", "ingestion"])
  project  = var.project_id
  role     = "roles/aiplatform.user"
  member   = "serviceAccount:${google_service_account.services[each.key].email}"
}

resource "google_project_iam_member" "cloudsql_clients" {
  for_each = var.enable_database ? toset(["api", "ingestion", "mcp", "migration"]) : toset([])
  project  = var.project_id
  role     = "roles/cloudsql.client"
  member   = "serviceAccount:${google_service_account.services[each.key].email}"
}

resource "google_project_iam_member" "secret_accessors" {
  for_each = toset(["frontend", "api", "ingestion", "mcp", "migration"])
  project  = var.project_id
  role     = "roles/secretmanager.secretAccessor"
  member   = "serviceAccount:${google_service_account.services[each.key].email}"
}

resource "google_service_account_iam_member" "pubsub_token_creator" {
  service_account_id = google_service_account.services["pubsub-push"].name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = "serviceAccount:${local.pubsub_agent_email}"
  depends_on         = [google_project_service.apis]
}

resource "random_password" "django" {
  length  = 48
  special = false
}
resource "random_password" "mcp" {
  length  = 48
  special = false
}
resource "random_password" "clinician" {
  length  = 48
  special = false
}
resource "random_password" "coordinator" {
  length  = 48
  special = false
}
resource "random_password" "administrator" {
  length  = 48
  special = false
}
resource "random_id" "document_kek" {
  byte_length = 32
}
resource "random_password" "database" {
  length  = 32
  special = false
}

resource "google_secret_manager_secret" "runtime" {
  for_each = toset([
    "django-secret-key",
    "mcp-internal-secret",
    "clinician-token",
    "coordinator-token",
    "administrator-token",
    "database-url",
    "document-kek",
  ])
  project   = var.project_id
  secret_id = "carepath-${each.value}"
  replication {
    auto {}
  }
  depends_on = [google_project_service.apis]
}
resource "google_secret_manager_secret_version" "django" {
  secret      = google_secret_manager_secret.runtime["django-secret-key"].id
  secret_data = random_password.django.result
}
resource "google_secret_manager_secret_version" "mcp" {
  secret      = google_secret_manager_secret.runtime["mcp-internal-secret"].id
  secret_data = random_password.mcp.result
}
resource "google_secret_manager_secret_version" "clinician" {
  secret      = google_secret_manager_secret.runtime["clinician-token"].id
  secret_data = random_password.clinician.result
}
resource "google_secret_manager_secret_version" "coordinator" {
  secret      = google_secret_manager_secret.runtime["coordinator-token"].id
  secret_data = random_password.coordinator.result
}
resource "google_secret_manager_secret_version" "administrator" {
  secret      = google_secret_manager_secret.runtime["administrator-token"].id
  secret_data = random_password.administrator.result
}
resource "google_secret_manager_secret_version" "document_kek" {
  secret      = google_secret_manager_secret.runtime["document-kek"].id
  secret_data = random_id.document_kek.b64_std
}

resource "google_sql_database_instance" "postgres" {
  count               = var.enable_database ? 1 : 0
  project             = var.project_id
  name                = "carepath-postgres"
  region              = var.region
  database_version    = "POSTGRES_16"
  deletion_protection = false
  settings {
    tier              = var.database_tier
    availability_type = "ZONAL"
    disk_type         = "PD_HDD"
    disk_size         = 10
    disk_autoresize   = true
    activation_policy = "ALWAYS"
    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = false
    }
    ip_configuration {
      ipv4_enabled = true
      ssl_mode     = "TRUSTED_CLIENT_CERTIFICATE_REQUIRED"
    }
    insights_config { query_insights_enabled = false }
  }
  depends_on = [google_project_service.apis]
}
resource "google_sql_database" "carepath" {
  count    = var.enable_database ? 1 : 0
  project  = var.project_id
  name     = "carepath"
  instance = google_sql_database_instance.postgres[0].name
}
resource "google_sql_user" "carepath" {
  count    = var.enable_database ? 1 : 0
  project  = var.project_id
  name     = "carepath"
  instance = google_sql_database_instance.postgres[0].name
  password = random_password.database.result
}
resource "google_secret_manager_secret_version" "database" {
  count  = var.enable_database ? 1 : 0
  secret = google_secret_manager_secret.runtime["database-url"].id
  secret_data = (
    "postgresql://carepath:${random_password.database.result}@/carepath"
    + "?host=/cloudsql/${google_sql_database_instance.postgres[0].connection_name}"
  )
}

resource "google_storage_bucket" "source_documents" {
  project                     = var.project_id
  name                        = "${var.project_id}-carepath-source-documents"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true
  versioning { enabled = true }
  lifecycle_rule {
    condition { num_newer_versions = 5 }
    action { type = "Delete" }
  }
  depends_on = [google_project_service.apis]
}
resource "google_storage_bucket_iam_member" "ingestion_reader" {
  bucket = local.policy_bucket_name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.services["ingestion"].email}"
}
resource "google_storage_bucket_iam_member" "api_policy_reader" {
  bucket = local.policy_bucket_name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.services["api"].email}"
}

resource "google_healthcare_fhir_store_iam_member" "mcp_reader" {
  count         = var.fhir_store_resource == "" ? 0 : 1
  provider      = google-beta
  fhir_store_id = local.fhir_store_iam_id
  role          = "roles/healthcare.fhirResourceReader"
  member        = "serviceAccount:${google_service_account.services["mcp"].email}"
  depends_on    = [google_project_service.apis]
}

resource "google_healthcare_fhir_store_iam_member" "mcp_best_practice_editor" {
  count         = var.best_practice_fhir_store_resource == "" ? 0 : 1
  provider      = google-beta
  fhir_store_id = local.best_practice_fhir_store_iam_id
  role          = "roles/healthcare.fhirResourceEditor"
  member        = "serviceAccount:${google_service_account.services["mcp"].email}"
  depends_on    = [google_project_service.apis]
}

resource "google_pubsub_topic" "ingestion" {
  project    = var.project_id
  name       = "carepath-ingestion-jobs"
  depends_on = [google_project_service.apis]
}
resource "google_pubsub_topic" "dead_letter" {
  project    = var.project_id
  name       = "carepath-ingestion-dead-letter"
  depends_on = [google_project_service.apis]
}
resource "google_pubsub_topic_iam_member" "dead_letter_publisher" {
  project = var.project_id
  topic   = google_pubsub_topic.dead_letter.name
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:${local.pubsub_agent_email}"
}
data "google_storage_project_service_account" "gcs" { project = var.project_id }
resource "google_pubsub_topic_iam_member" "gcs_publisher" {
  project = var.project_id
  topic   = google_pubsub_topic.ingestion.name
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:${data.google_storage_project_service_account.gcs.email_address}"
}
resource "google_storage_notification" "document_upload" {
  bucket         = local.policy_bucket_name
  topic          = google_pubsub_topic.ingestion.id
  payload_format = "JSON_API_V1"
  event_types    = ["OBJECT_FINALIZE"]
  depends_on     = [google_pubsub_topic_iam_member.gcs_publisher]
}

module "frontend" {
  source          = "../modules/cloud_run_service"
  project_id      = var.project_id
  region          = var.region
  name            = "carepath-frontend"
  image           = var.container_image
  service_account = google_service_account.services["frontend"].email
  public          = true
  min_instances   = 0
  max_instances   = 3
  environment = merge(local.common_environment, {
    CAREPATH_SERVICE_ROLE          = "frontend"
    DISCHARGE_DOCUMENT_KEY_VERSION = "gcp-v1"
  })
  secret_environment = {
    DJANGO_SECRET_KEY          = { secret = google_secret_manager_secret.runtime["django-secret-key"].secret_id }
    DISCHARGE_DOCUMENT_KEK_B64 = { secret = google_secret_manager_secret.runtime["document-kek"].secret_id }
  }
  depends_on = [
    google_project_service.apis,
    google_project_iam_member.common_telemetry,
    google_secret_manager_secret_version.django,
    google_secret_manager_secret_version.document_kek,
  ]
}

module "api" {
  source          = "../modules/cloud_run_service"
  project_id      = var.project_id
  region          = var.region
  name            = "carepath-api"
  image           = var.container_image
  service_account = google_service_account.services["api"].email
  public          = true
  min_instances   = 0
  max_instances   = 5
  memory          = "1Gi"
  environment = merge(local.common_environment, {
    CAREPATH_SERVICE_ROLE          = "api"
    MCP_SERVER_URL                 = "${module.mcp.uri}/mcp"
    MCP_AUDIENCE                   = module.mcp.uri
    MCP_AUTH_MODE                  = "google_oidc"
    MCP_CLIENT_TIMEOUT_SECONDS     = "20"
    POLICY_SOURCE_BACKEND          = "gcs"
    SOURCE_DOCUMENT_BUCKET         = local.policy_bucket_name
    POLICY_DOCUMENT_PREFIX         = var.policy_document_prefix
    DISCHARGE_DOCUMENT_KEY_VERSION = "gcp-v1"
  })
  secret_environment = merge(local.database_secret_environment, {
    DJANGO_SECRET_KEY          = { secret = google_secret_manager_secret.runtime["django-secret-key"].secret_id }
    MCP_INTERNAL_SECRET        = { secret = google_secret_manager_secret.runtime["mcp-internal-secret"].secret_id }
    CLINICIAN_DEMO_TOKEN       = { secret = google_secret_manager_secret.runtime["clinician-token"].secret_id }
    COORDINATOR_DEMO_TOKEN     = { secret = google_secret_manager_secret.runtime["coordinator-token"].secret_id }
    ADMINISTRATOR_DEMO_TOKEN   = { secret = google_secret_manager_secret.runtime["administrator-token"].secret_id }
    DISCHARGE_DOCUMENT_KEK_B64 = { secret = google_secret_manager_secret.runtime["document-kek"].secret_id }
  })
  cloud_sql_instances = local.cloud_sql_instances
  depends_on = [
    google_project_service.apis,
    google_project_iam_member.common_telemetry,
    google_secret_manager_secret_version.django,
    google_secret_manager_secret_version.mcp,
    google_secret_manager_secret_version.clinician,
    google_secret_manager_secret_version.coordinator,
    google_secret_manager_secret_version.administrator,
    google_secret_manager_secret_version.document_kek,
    google_secret_manager_secret_version.database,
    google_cloud_run_v2_service_iam_member.api_invokes_mcp,
    google_storage_bucket_iam_member.api_policy_reader,
  ]
}

module "ingestion" {
  source          = "../modules/cloud_run_service"
  project_id      = var.project_id
  region          = var.region
  name            = "carepath-ingestion"
  image           = var.container_image
  service_account = google_service_account.services["ingestion"].email
  public          = false
  min_instances   = 0
  max_instances   = 2
  environment = merge(local.common_environment, {
    CAREPATH_SERVICE_ROLE          = "ingestion"
    SOURCE_DOCUMENT_BUCKET         = local.policy_bucket_name
    DISCHARGE_DOCUMENT_KEY_VERSION = "gcp-v1"
  })
  secret_environment = merge(local.database_secret_environment, {
    DJANGO_SECRET_KEY          = { secret = google_secret_manager_secret.runtime["django-secret-key"].secret_id }
    DISCHARGE_DOCUMENT_KEK_B64 = { secret = google_secret_manager_secret.runtime["document-kek"].secret_id }
  })
  cloud_sql_instances = local.cloud_sql_instances
  depends_on = [
    google_project_service.apis,
    google_project_iam_member.common_telemetry,
    google_secret_manager_secret_version.django,
    google_secret_manager_secret_version.document_kek,
    google_secret_manager_secret_version.database,
  ]
}

module "mcp" {
  source          = "../modules/cloud_run_service"
  project_id      = var.project_id
  region          = var.region
  name            = "carepath-mcp"
  image           = var.mcp_container_image
  service_account = google_service_account.services["mcp"].email
  public          = false
  ingress         = "INGRESS_TRAFFIC_ALL"
  min_instances   = 0
  max_instances   = 3
  environment = {
    MCP_SERVER_HOST                   = "0.0.0.0"
    PATIENT_DATA_BACKEND              = var.fhir_store_resource == "" ? "local" : "gcp_fhir"
    FHIR_STORE_RESOURCE               = var.fhir_store_resource
    BEST_PRACTICE_FHIR_STORE_RESOURCE = var.best_practice_fhir_store_resource
    FHIR_DATA_CLASSIFICATION          = "synthetic"
    FHIR_REQUEST_TIMEOUT_SECONDS      = "15"
  }
  secret_environment = {
    MCP_INTERNAL_SECRET = { secret = google_secret_manager_secret.runtime["mcp-internal-secret"].secret_id }
  }
  depends_on = [
    google_project_service.apis,
    google_project_iam_member.common_telemetry,
    google_secret_manager_secret_version.mcp,
    google_healthcare_fhir_store_iam_member.mcp_reader,
    google_healthcare_fhir_store_iam_member.mcp_best_practice_editor,
  ]
}

resource "google_cloud_run_v2_service_iam_member" "api_invokes_mcp" {
  project  = var.project_id
  location = var.region
  name     = module.mcp.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.services["api"].email}"
}

resource "google_cloud_run_v2_service_iam_member" "pubsub_worker_invoker" {
  project  = var.project_id
  location = var.region
  name     = module.ingestion.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.services["pubsub-push"].email}"
}
resource "google_pubsub_subscription" "ingestion_push" {
  project              = var.project_id
  name                 = "carepath-ingestion-push"
  topic                = google_pubsub_topic.ingestion.id
  ack_deadline_seconds = 60
  push_config {
    push_endpoint = "${module.ingestion.uri}/api/v1/ingestion/jobs"
    oidc_token { service_account_email = google_service_account.services["pubsub-push"].email }
  }
  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "600s"
  }
  dead_letter_policy {
    dead_letter_topic     = google_pubsub_topic.dead_letter.id
    max_delivery_attempts = 5
  }
  depends_on = [
    google_cloud_run_v2_service_iam_member.pubsub_worker_invoker,
    google_service_account_iam_member.pubsub_token_creator,
    google_pubsub_topic_iam_member.dead_letter_publisher,
  ]
}

resource "google_cloud_run_v2_job" "migration" {
  count               = var.enable_database ? 1 : 0
  project             = var.project_id
  location            = var.region
  name                = "carepath-migrate"
  deletion_protection = false
  template {
    template {
      service_account = google_service_account.services["migration"].email
      max_retries     = 1
      timeout         = "600s"
      containers {
        image   = var.container_image
        command = ["python"]
        args    = ["manage.py", "migrate", "--noinput"]
        env {
          name = "DATABASE_URL"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.runtime["database-url"].secret_id
              version = "latest"
            }
          }
        }
        volume_mounts {
          name       = "cloudsql"
          mount_path = "/cloudsql"
        }
      }
      volumes {
        name = "cloudsql"
        cloud_sql_instance { instances = local.cloud_sql_instances }
      }
    }
  }
  depends_on = [google_secret_manager_secret_version.database]
}

resource "google_monitoring_uptime_check_config" "frontend" {
  project      = var.project_id
  display_name = "CarePath frontend health"
  timeout      = "10s"
  period       = "300s"
  monitored_resource {
    type   = "uptime_url"
    labels = { project_id = var.project_id, host = trimprefix(module.frontend.uri, "https://") }
  }
  http_check {
    path         = "/api/v1/health"
    port         = 443
    use_ssl      = true
    validate_ssl = true
  }
  depends_on = [google_project_service.apis]
}
resource "google_monitoring_notification_channel" "email" {
  count        = var.budget_notification_email == "" ? 0 : 1
  project      = var.project_id
  display_name = "CarePath portfolio owner"
  type         = "email"
  labels       = { email_address = var.budget_notification_email }
}

resource "google_billing_budget" "reference" {
  count           = var.billing_account == "" ? 0 : 1
  billing_account = var.billing_account
  display_name    = "CarePath reference architecture budget"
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
  all_updates_rule {
    monitoring_notification_channels = (
      var.budget_notification_email == "" ? [] : [google_monitoring_notification_channel.email[0].id]
    )
    disable_default_iam_recipients = false
  }
  depends_on = [google_project_service.apis]
}
