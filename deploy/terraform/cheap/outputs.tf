output "service_url" { value = module.app.uri }
output "mcp_service_url" {
  value       = module.mcp.uri
  description = "IAM-protected MCP origin; it is not publicly invokable."
}
output "artifact_repository" { value = google_artifact_registry_repository.containers.name }
output "minimum_instances" { value = 0 }
output "database_mode" { value = "ephemeral SQLite; use the full stack for durable data" }
