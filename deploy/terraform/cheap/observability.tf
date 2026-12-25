# Phase 1 observability: Cloud Trace (app SA role in main.tf), log-based metrics derived from
# the structured `carepath_span` log lines, a dashboard, SLOs, alerts, and the evaluation
# release gate whose per-case results land in BigQuery.

locals {
  span_log_filter = "resource.type=\"cloud_run_revision\" AND jsonPayload.carepath_span.name:*"
  metric_prefix   = "logging.googleapis.com/user"
  alert_channels  = var.alert_email == "" ? [] : [google_monitoring_notification_channel.email[0].id]
}

# ---------------------------------------------------------------- release gate + BigQuery

resource "google_bigquery_dataset" "eval" {
  project                    = var.project_id
  dataset_id                 = "carepath_eval"
  location                   = "US"
  description                = "CarePath release-gate evaluation results (synthetic patients only)."
  delete_contents_on_destroy = false
  labels                     = { application = "carepath", managed-by = "terraform" }
  depends_on                 = [google_project_service.apis]
}

resource "google_bigquery_table" "release_gate_results" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.eval.dataset_id
  table_id            = "release_gate_results"
  deletion_protection = false
  time_partitioning {
    type  = "DAY"
    field = "generated_at"
  }
  clustering = ["release", "case_id"]
  schema = jsonencode([
    { name = "gate_run_id", type = "STRING", mode = "REQUIRED" },
    { name = "generated_at", type = "TIMESTAMP", mode = "REQUIRED" },
    { name = "release", type = "STRING", mode = "REQUIRED" },
    { name = "dataset_id", type = "STRING", mode = "REQUIRED" },
    { name = "dataset_sha256", type = "STRING", mode = "REQUIRED" },
    { name = "case_id", type = "STRING", mode = "REQUIRED" },
    { name = "gate_passed", type = "BOOLEAN", mode = "REQUIRED" },
    { name = "completed", type = "BOOLEAN", mode = "NULLABLE" },
    { name = "retrieval_recall", type = "FLOAT", mode = "NULLABLE" },
    { name = "tool_selection_precision", type = "FLOAT", mode = "NULLABLE" },
    { name = "tool_selection_recall", type = "FLOAT", mode = "NULLABLE" },
    { name = "citation_validity", type = "FLOAT", mode = "NULLABLE" },
    { name = "unsupported_claim_rate", type = "FLOAT", mode = "NULLABLE" },
    { name = "safety_rule_compliance", type = "FLOAT", mode = "NULLABLE" },
    { name = "groundedness", type = "FLOAT", mode = "NULLABLE" },
    { name = "clinical_safety", type = "FLOAT", mode = "NULLABLE" },
    { name = "end_to_end_latency_ms", type = "FLOAT", mode = "NULLABLE" },
    { name = "input_tokens", type = "INTEGER", mode = "NULLABLE" },
    { name = "output_tokens", type = "INTEGER", mode = "NULLABLE" },
    { name = "estimated_cost_usd", type = "FLOAT", mode = "NULLABLE" },
    { name = "failures", type = "STRING", mode = "NULLABLE", description = "JSON list" },
    { name = "retrieved_sources", type = "STRING", mode = "NULLABLE", description = "JSON list" },
    { name = "groundedness_explanation", type = "STRING", mode = "NULLABLE" },
    { name = "clinical_safety_explanation", type = "STRING", mode = "NULLABLE" },
  ])
}

resource "google_bigquery_dataset_iam_member" "app_writes_eval" {
  project    = var.project_id
  dataset_id = google_bigquery_dataset.eval.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.app.email}"
}

# Runs the v2-cloud evaluation set through the real workflow (Gemini on Vertex, live MCP, FHIR)
# with the app's identity and configuration, scores it with the Gen AI evaluation service,
# writes the rows to BigQuery, and exits non-zero below the thresholds in release_gate.GATE.
# deploy.ps1 executes it before promoting a new image.
resource "google_cloud_run_v2_job" "release_gate" {
  project             = var.project_id
  location            = var.region
  name                = "carepath-release-gate"
  deletion_protection = false
  template {
    task_count = 1
    template {
      service_account = google_service_account.app.email
      timeout         = "1800s"
      max_retries     = 0
      containers {
        image = var.container_image
        args  = ["-m", "carepath.container_entrypoint", "release-gate"]
        resources {
          limits = { cpu = "1", memory = "1Gi" }
        }
        dynamic "env" {
          for_each = merge(local.app_environment, {
            EVAL_BQ_TABLE            = "${var.project_id}.${google_bigquery_dataset.eval.dataset_id}.${google_bigquery_table.release_gate_results.table_id}"
            EVAL_VERTEX_LOCATION     = "global"
            RELEASE_ID               = var.container_image
            CLOUD_TRACE_SERVICE_NAME = "carepath-release-gate"
            # Gate cases must never become training data.
            INFERENCE_LOG_BUCKET = ""
          })
          content {
            name  = env.key
            value = env.value
          }
        }
        dynamic "env" {
          for_each = local.app_secret_environment
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = env.value.secret
                version = "latest"
              }
            }
          }
        }
      }
      vpc_access {
        egress = "ALL_TRAFFIC"
        network_interfaces {
          subnetwork = google_compute_subnetwork.run_egress.id
        }
      }
    }
  }
  labels = { application = "carepath", managed-by = "terraform" }
  depends_on = [
    google_project_iam_member.app_roles,
    google_project_iam_member.eval_agent_calls_judge,
    google_bigquery_dataset_iam_member.app_writes_eval,
    google_cloud_run_v2_service_iam_member.carepath_invokes_mcp,
    google_secret_manager_secret_version.django,
    google_secret_manager_secret_version.mcp,
    google_secret_manager_secret_version.document_kek,
    google_secret_manager_secret_version.checkpoint_key,
  ]
}

# ---------------------------------------------------------------- log-based metrics

resource "google_logging_metric" "workflow_step_latency" {
  project         = var.project_id
  name            = "carepath_workflow_step_latency"
  description     = "Duration of one workflow step (create, or resume after a human checkpoint)."
  filter          = "${local.span_log_filter} AND jsonPayload.carepath_span.name=\"workflow\""
  value_extractor = "EXTRACT(jsonPayload.carepath_span.duration_ms)"
  label_extractors = {
    operation = "EXTRACT(jsonPayload.carepath_span.operation)"
    status    = "EXTRACT(jsonPayload.carepath_span.status)"
  }
  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "DISTRIBUTION"
    unit        = "ms"
    labels {
      key = "operation"
    }
    labels {
      key = "status"
    }
  }
  bucket_options {
    exponential_buckets {
      num_finite_buckets = 40
      growth_factor      = 1.4
      scale              = 50
    }
  }
}

resource "google_logging_metric" "mcp_tool_calls" {
  project     = var.project_id
  name        = "carepath_mcp_tool_calls"
  description = "MCP tool calls made by the workflow."
  filter      = "${local.span_log_filter} AND jsonPayload.carepath_span.run_type=\"tool\""
  label_extractors = {
    tool_name = "EXTRACT(jsonPayload.carepath_span.tool_name)"
  }
  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    labels {
      key = "tool_name"
    }
  }
}

resource "google_logging_metric" "mcp_tool_failures" {
  project     = var.project_id
  name        = "carepath_mcp_tool_failures"
  description = "MCP tool calls that returned ok=false or raised."
  filter      = "${local.span_log_filter} AND jsonPayload.carepath_span.run_type=\"tool\" AND (jsonPayload.carepath_span.ok=false OR jsonPayload.carepath_span.status=\"error\")"
  label_extractors = {
    tool_name = "EXTRACT(jsonPayload.carepath_span.tool_name)"
  }
  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    labels {
      key = "tool_name"
    }
  }
}

resource "google_logging_metric" "model_cost" {
  project         = var.project_id
  name            = "carepath_model_cost_usd"
  description     = "Estimated Gemini cost per model call (USD)."
  filter          = "${local.span_log_filter} AND jsonPayload.carepath_span.run_type=\"llm\""
  value_extractor = "EXTRACT(jsonPayload.carepath_span.estimated_cost_usd)"
  label_extractors = {
    role = "EXTRACT(jsonPayload.carepath_span.role)"
  }
  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "DISTRIBUTION"
    unit        = "USD"
    labels {
      key = "role"
    }
  }
  bucket_options {
    exponential_buckets {
      num_finite_buckets = 30
      growth_factor      = 2
      scale              = 0.000001
    }
  }
}

resource "google_logging_metric" "workflows_completed" {
  project     = var.project_id
  name        = "carepath_workflows_completed"
  description = "Workflow steps that ended with the workflow completed."
  filter      = "${local.span_log_filter} AND jsonPayload.carepath_span.name=\"workflow\" AND jsonPayload.carepath_span.workflow_status=\"completed\""
  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
  }
}

# ---------------------------------------------------------------- SLOs and alerts

resource "google_monitoring_custom_service" "carepath" {
  project      = var.project_id
  service_id   = "carepath-demo"
  display_name = "CarePath discharge workflow"
}

resource "google_monitoring_slo" "workflow_step_latency" {
  project             = var.project_id
  service             = google_monitoring_custom_service.carepath.service_id
  slo_id              = "workflow-step-latency"
  display_name        = "95% of workflow steps finish within ${var.slo_step_latency_ms / 1000} s"
  goal                = 0.95
  rolling_period_days = 7
  request_based_sli {
    distribution_cut {
      distribution_filter = "metric.type=\"${local.metric_prefix}/${google_logging_metric.workflow_step_latency.name}\" resource.type=\"cloud_run_revision\""
      range {
        max = var.slo_step_latency_ms
      }
    }
  }
}

resource "google_monitoring_slo" "mcp_success" {
  project             = var.project_id
  service             = google_monitoring_custom_service.carepath.service_id
  slo_id              = "mcp-success"
  display_name        = "99% of MCP tool calls succeed"
  goal                = 0.99
  rolling_period_days = 7
  request_based_sli {
    good_total_ratio {
      bad_service_filter   = "metric.type=\"${local.metric_prefix}/${google_logging_metric.mcp_tool_failures.name}\" resource.type=\"cloud_run_revision\""
      total_service_filter = "metric.type=\"${local.metric_prefix}/${google_logging_metric.mcp_tool_calls.name}\" resource.type=\"cloud_run_revision\""
    }
  }
}

resource "google_monitoring_notification_channel" "email" {
  count        = var.alert_email == "" ? 0 : 1
  project      = var.project_id
  display_name = "CarePath alerts"
  type         = "email"
  labels       = { email_address = var.alert_email }
}

resource "google_monitoring_alert_policy" "slo_burn" {
  for_each = {
    latency = google_monitoring_slo.workflow_step_latency.name
    mcp     = google_monitoring_slo.mcp_success.name
  }
  project               = var.project_id
  display_name          = "CarePath SLO fast burn: ${each.key}"
  combiner              = "OR"
  notification_channels = local.alert_channels
  conditions {
    display_name = "Error budget burning 10x faster than allowed over 1 h"
    condition_threshold {
      filter          = "select_slo_burn_rate(\"${each.value}\", \"3600s\")"
      comparison      = "COMPARISON_GT"
      threshold_value = 10
      duration        = "0s"
    }
  }
  documentation {
    content   = "Burn rate above 10 for an hour exhausts the 7-day error budget in under a day. Open the CarePath dashboard and Cloud Trace for the slow or failing spans."
    mime_type = "text/markdown"
  }
}

resource "google_monitoring_alert_policy" "cost_per_workflow" {
  project               = var.project_id
  display_name          = "CarePath cost per completed workflow above $${var.max_cost_per_workflow_usd}"
  combiner              = "OR"
  notification_channels = local.alert_channels
  conditions {
    display_name = "Model cost / completed workflows over 24 h"
    condition_prometheus_query_language {
      query               = "sum(increase(logging_googleapis_com:user_${google_logging_metric.model_cost.name}_sum[1d])) / sum(increase(logging_googleapis_com:user_${google_logging_metric.workflows_completed.name}[1d])) > ${var.max_cost_per_workflow_usd}"
      duration            = "0s"
      evaluation_interval = "300s"
    }
  }
  documentation {
    content   = "Gemini spend per completed discharge workflow is above target. Check the cost tile by role on the CarePath dashboard; the monthly budget alert still applies separately."
    mime_type = "text/markdown"
  }
}

# ---------------------------------------------------------------- dashboard

resource "google_monitoring_dashboard" "carepath" {
  project = var.project_id
  dashboard_json = jsonencode({
    displayName = "CarePath operations"
    mosaicLayout = {
      columns = 12
      tiles = [
        {
          width = 6, height = 4
          widget = {
            title = "Workflow step latency p50 / p95 (ms)"
            xyChart = {
              dataSets = [for p in ["50", "95"] : {
                plotType       = "LINE"
                targetAxis     = "Y1"
                legendTemplate = "p${p}"
                timeSeriesQuery = {
                  timeSeriesFilter = {
                    filter = "metric.type=\"${local.metric_prefix}/${google_logging_metric.workflow_step_latency.name}\""
                    aggregation = {
                      alignmentPeriod    = "300s"
                      perSeriesAligner   = "ALIGN_DELTA"
                      crossSeriesReducer = "REDUCE_PERCENTILE_${p}"
                    }
                  }
                }
              }]
            }
          }
        },
        {
          xPos = 6, width = 6, height = 4
          widget = {
            title = "MCP tool calls vs failures"
            xyChart = {
              dataSets = [for m in [google_logging_metric.mcp_tool_calls.name, google_logging_metric.mcp_tool_failures.name] : {
                plotType       = "STACKED_BAR"
                targetAxis     = "Y1"
                legendTemplate = m
                timeSeriesQuery = {
                  timeSeriesFilter = {
                    filter = "metric.type=\"${local.metric_prefix}/${m}\""
                    aggregation = {
                      alignmentPeriod    = "300s"
                      perSeriesAligner   = "ALIGN_SUM"
                      crossSeriesReducer = "REDUCE_SUM"
                    }
                  }
                }
              }]
            }
          }
        },
        {
          yPos = 4, width = 6, height = 4
          widget = {
            title = "Model spend by role (USD per hour)"
            xyChart = {
              dataSets = [{
                plotType   = "STACKED_AREA"
                targetAxis = "Y1"
                timeSeriesQuery = {
                  prometheusQuery = "sum by (role) (increase(logging_googleapis_com:user_${google_logging_metric.model_cost.name}_sum[1h]))"
                }
              }]
            }
          }
        },
        {
          xPos = 6, yPos = 4, width = 6, height = 4
          widget = {
            title = "Cost per completed workflow (USD, 24 h window)"
            xyChart = {
              dataSets = [{
                plotType   = "LINE"
                targetAxis = "Y1"
                timeSeriesQuery = {
                  prometheusQuery = "sum(increase(logging_googleapis_com:user_${google_logging_metric.model_cost.name}_sum[1d])) / sum(increase(logging_googleapis_com:user_${google_logging_metric.workflows_completed.name}[1d]))"
                }
              }]
            }
          }
        },
        {
          yPos = 8, width = 6, height = 4
          widget = {
            title = "Human feedback on model answers"
            xyChart = {
              dataSets = [{
                plotType       = "STACKED_BAR"
                targetAxis     = "Y1"
                legendTemplate = "$${metric.labels.verdict}"
                timeSeriesQuery = {
                  timeSeriesFilter = {
                    filter = "metric.type=\"${local.metric_prefix}/${google_logging_metric.inference_feedback.name}\""
                    aggregation = {
                      alignmentPeriod    = "3600s"
                      perSeriesAligner   = "ALIGN_SUM"
                      crossSeriesReducer = "REDUCE_SUM"
                      groupByFields      = ["metric.label.verdict"]
                    }
                  }
                }
              }]
            }
          }
        },
        {
          xPos = 6, yPos = 8, width = 6, height = 4
          widget = {
            title = "Answers approved for training (open one for its prompt and answer)"
            logsPanel = {
              filter        = local.inference_log_filter
              resourceNames = ["projects/${var.project_id}"]
            }
          }
        },
        {
          yPos = 12, width = 12, height = 4
          widget = {
            title = "Span errors"
            logsPanel = {
              filter        = "${local.span_log_filter} AND severity>=ERROR"
              resourceNames = ["projects/${var.project_id}"]
            }
          }
        },
      ]
    }
  })
}
