variable "project_id" { type = string }
variable "region" {
  type    = string
  default = "us-central1"
}
variable "container_image" {
  type    = string
  default = "us-docker.pkg.dev/cloudrun/container/hello"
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
