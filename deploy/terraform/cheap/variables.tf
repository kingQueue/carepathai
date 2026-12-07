variable "project_id" { type = string }
variable "region" {
  type    = string
  default = "us-central1"
}
variable "container_image" {
  type    = string
  default = "us-docker.pkg.dev/cloudrun/container/hello"
}
variable "mcp_container_image" {
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
  description = "Standalone image built from the healthcare_ops_mcp repository."
}
variable "billing_account" {
  type        = string
  default     = ""
  description = "Full billing account resource name, for example billingAccounts/000000-000000-000000."
}
variable "monthly_budget_usd" {
  type    = number
  default = 10
}
variable "policy_bucket_name" {
  type        = string
  default     = ""
  description = "Existing private GCS bucket containing policy Markdown."
}
variable "policy_document_prefix" {
  type    = string
  default = "policies/"
}
variable "fhir_store_resource" {
  type        = string
  default     = ""
  description = "Cloud Healthcare FHIR store resource name; blank keeps MCP synthetic fixtures."
}
variable "best_practice_fhir_store_resource" {
  type        = string
  default     = ""
  description = "Dedicated FHIR store for administrator-approved PlanDefinition resources."
}
