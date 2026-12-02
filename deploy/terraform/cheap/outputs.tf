output "service_url" { value = module.app.uri }
output "artifact_repository" { value = google_artifact_registry_repository.containers.name }
output "minimum_instances" { value = 0 }
output "database_mode" { value = "ephemeral SQLite; use the full stack for durable data" }
