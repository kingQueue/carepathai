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
  description = "Full resource name such as billingAccounts/000000-000000-000000."
}
variable "monthly_budget_usd" {
  type    = number
  default = 25
}
variable "budget_notification_email" {
  type    = string
  default = ""
}
variable "enable_database" {
  type        = bool
  default     = false
  description = "Cloud SQL is intentionally opt-in because it is always-on and billable."
}
variable "database_tier" {
  type    = string
  default = "db-f1-micro"
}
