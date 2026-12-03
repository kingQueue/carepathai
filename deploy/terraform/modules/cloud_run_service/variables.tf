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
