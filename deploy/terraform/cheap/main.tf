locals {
  services = toset([
    "aiplatform.googleapis.com",
    "artifactregistry.googleapis.com",
    "billingbudgets.googleapis.com",
    "cloudbuild.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
    "run.googleapis.com",
    "secretmanager.googleapis.com",
  ])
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
  depends_on    = [google_project_service.apis]
}

resource "google_service_account" "app" {
  project      = var.project_id
  account_id   = "carepath-cheap-app"
  display_name = "CarePath cheap demo Cloud Run identity"
}

resource "google_project_iam_member" "app_roles" {
  for_each = toset([
    "roles/aiplatform.user",
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
    "roles/secretmanager.secretAccessor",
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.app.email}"
}

resource "random_password" "django" {
  length  = 48
  special = false
}
resource "random_password" "mcp" {
  length  = 48
  special = false
}

resource "google_secret_manager_secret" "runtime" {
  for_each  = toset(["django-secret-key", "mcp-shared-secret"])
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
  secret      = google_secret_manager_secret.runtime["mcp-shared-secret"].id
  secret_data = random_password.mcp.result
}

module "app" {
  source          = "../modules/cloud_run_service"
  project_id      = var.project_id
  region          = var.region
  name            = "carepath-demo"
  image           = var.container_image
  service_account = google_service_account.app.email
  public          = true
  min_instances   = 0
  max_instances   = 2
  memory          = "1Gi"
  environment = {
    DJANGO_DEBUG          = "false"
    DJANGO_ALLOWED_HOSTS  = "*"
    MODEL_PROVIDER        = "vertex"
    GCP_PROJECT_ID        = var.project_id
    GCP_REGION            = var.region
    VERTEX_MODEL          = "gemini-3.1-flash-lite"
    MCP_TRANSPORT         = "inprocess"
    CAREPATH_SERVICE_ROLE = "combined-demo"
  }
  secret_environment = {
    DJANGO_SECRET_KEY = { secret = google_secret_manager_secret.runtime["django-secret-key"].secret_id }
    MCP_SHARED_SECRET = { secret = google_secret_manager_secret.runtime["mcp-shared-secret"].secret_id }
  }
  depends_on = [
    google_project_service.apis,
    google_project_iam_member.app_roles,
    google_secret_manager_secret_version.django,
    google_secret_manager_secret_version.mcp,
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
