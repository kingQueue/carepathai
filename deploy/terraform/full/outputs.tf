output "frontend_url" { value = module.frontend.uri }
output "api_url" { value = module.api.uri }
output "ingestion_url" {
  value     = module.ingestion.uri
  sensitive = true
}
output "mcp_url" {
  value     = module.mcp.uri
  sensitive = true
}
output "source_document_bucket" { value = google_storage_bucket.source_documents.name }
output "ingestion_topic" { value = google_pubsub_topic.ingestion.name }
output "cloud_sql_enabled" { value = var.enable_database }
output "cloud_sql_connection_name" {
  value = var.enable_database ? google_sql_database_instance.postgres[0].connection_name : null
}
output "all_cloud_run_minimum_instances" { value = 0 }
