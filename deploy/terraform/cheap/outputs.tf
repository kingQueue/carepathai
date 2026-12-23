output "service_url" { value = module.app.uri }
output "mcp_service_url" {
  value       = module.mcp.uri
  description = "IAM-protected MCP origin; it is not publicly invokable."
}
output "artifact_repository" { value = google_artifact_registry_repository.containers.name }
output "minimum_instances" { value = 0 }
output "database_mode" { value = "ephemeral SQLite; use the full stack for durable data" }
output "inference_log_bucket" {
  value       = google_storage_bucket.inference_logs.url
  description = "De-identified prompts and answers; local runs write here too."
}
output "release_gate_job" { value = google_cloud_run_v2_job.release_gate.name }
output "release_gate_table" {
  value = "${var.project_id}.${google_bigquery_dataset.eval.dataset_id}.${google_bigquery_table.release_gate_results.table_id}"
}
