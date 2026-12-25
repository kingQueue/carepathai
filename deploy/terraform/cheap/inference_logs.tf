# Model inference logs. Spans in Cloud Trace carry metadata only; the full (de-identified) prompts
# and answers live in this Cloud Storage bucket, and one small log entry per inference links the
# two. Local runs (scripts/start-local-cloud.ps1) write to the same places.

locals {
  inference_log_filter = "logName=\"projects/${var.project_id}/logs/gen_ai.client.inference.operation.details\""
}

# The bucket was created by hand; the first apply adopts it. In a project where it does not exist,
# remove this block and Terraform creates it.
import {
  to = google_storage_bucket.inference_logs
  id = "carepathai-516523/carepath_training_logs"
}

resource "google_storage_bucket" "inference_logs" {
  project  = var.project_id
  name     = "carepath_training_logs"
  location = "US-CENTRAL1" # must match the existing bucket: changing it would replace the bucket

  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false

  lifecycle_rule {
    condition { age = var.inference_log_retention_days }
    action { type = "Delete" }
  }
  labels     = { application = "carepath", managed-by = "terraform" }
  depends_on = [google_project_service.apis]
}

# objectUser, not objectCreator: a record is deleted when an administrator takes approval back.
resource "google_storage_bucket_iam_member" "app_writes_inference_logs" {
  bucket = google_storage_bucket.inference_logs.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${google_service_account.app.email}"
}

# The Cloud Logging side: its own log bucket, with SQL in Log Analytics.
resource "google_logging_project_bucket_config" "inference" {
  project          = var.project_id
  location         = "global"
  bucket_id        = "carepath-inference"
  retention_days   = var.inference_log_retention_days
  enable_analytics = true
  depends_on       = [google_project_service.apis]
}

resource "google_logging_project_sink" "inference" {
  project                = var.project_id
  name                   = "carepath-inference"
  destination            = "logging.googleapis.com/${google_logging_project_bucket_config.inference.id}"
  filter                 = local.inference_log_filter
  unique_writer_identity = true
}

resource "google_logging_metric" "inference_feedback" {
  project     = var.project_id
  name        = "carepath_inference_feedback"
  description = "Yes/no answers people gave on model steps."
  filter      = "${local.span_log_filter} AND jsonPayload.carepath_span.name=\"human feedback\""
  label_extractors = {
    role    = "EXTRACT(jsonPayload.carepath_span.role)"
    verdict = "EXTRACT(jsonPayload.carepath_span.verdict)"
  }
  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    labels {
      key = "role"
    }
    labels {
      key = "verdict"
    }
  }
}

# Query the records in place: SELECT role, human_correct, output FROM carepath_eval.inference_logs
resource "google_bigquery_table" "inference_logs" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.eval.dataset_id
  table_id            = "inference_logs"
  deletion_protection = false
  external_data_configuration {
    autodetect            = false
    source_format         = "NEWLINE_DELIMITED_JSON"
    source_uris           = ["${google_storage_bucket.inference_logs.url}/records/*"]
    ignore_unknown_values = true
    schema = jsonencode([
      { name = "inference_id", type = "STRING" },
      { name = "workflow_id", type = "STRING" },
      { name = "parent_inference_id", type = "STRING" },
      { name = "created_at", type = "TIMESTAMP" },
      { name = "source", type = "STRING", description = "cloud or local" },
      { name = "release", type = "STRING" },
      { name = "sequence", type = "INTEGER" },
      { name = "role", type = "STRING" },
      { name = "kind", type = "STRING" },
      { name = "model", type = "STRING" },
      { name = "system_prompt_sha256", type = "STRING" },
      { name = "system_prompt", type = "STRING" },
      { name = "user_prompt", type = "STRING" },
      { name = "output", type = "STRING" },
      { name = "input_tokens", type = "INTEGER" },
      { name = "output_tokens", type = "INTEGER" },
      { name = "estimated_cost_usd", type = "FLOAT" },
      { name = "cache_hit", type = "BOOLEAN" },
      { name = "self_check_correct", type = "BOOLEAN" },
      { name = "self_check_issues", type = "STRING", mode = "REPEATED" },
      { name = "human_correct", type = "BOOLEAN" },
      { name = "approved_by_admin", type = "BOOLEAN" },
      { name = "reviewed_at", type = "TIMESTAMP" },
    ])
  }
}
