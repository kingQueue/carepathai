variable "project_id" { type = string }
variable "region" { type = string }
variable "name" { type = string }
variable "image" { type = string }
variable "service_account" { type = string }
variable "environment" {
  type    = map(string)
  default = {}
}
variable "secret_environment" {
  type    = map(object({ secret = string, version = optional(string, "latest") }))
  default = {}
}
variable "public" {
  type    = bool
  default = false
}
variable "ingress" {
  type        = string
  default     = ""
  description = "Optional explicit Cloud Run v2 ingress enum. Empty derives from public."
}
variable "min_instances" {
  type    = number
  default = 0
}
variable "max_instances" {
  type    = number
  default = 3
}
variable "cpu" {
  type    = string
  default = "1"
}
variable "memory" {
  type    = string
  default = "512Mi"
}
variable "command" {
  type    = list(string)
  default = []
}
variable "args" {
  type    = list(string)
  default = []
}
variable "cloud_sql_instances" {
  type    = list(string)
  default = []
}
variable "iap_enabled" {
  type        = bool
  default     = false
  description = "Put Identity-Aware Proxy directly in front of the service (no load balancer)."
}
variable "vpc_subnetwork" {
  type        = string
  default     = ""
  description = "Subnetwork for Direct VPC egress; required to reach internal-only services."
}
variable "vpc_egress" {
  type    = string
  default = "ALL_TRAFFIC"
}
