variable "project_id" { type = string }
variable "region" {
  type    = string
  default = "us-central1"
}
variable "container_image" {
  type    = string
  default = "us-docker.pkg.dev/cloudrun/container/hello"
  validation {
    # Deploy by immutable digest so the image that passed scanning is the one that runs.
    condition     = can(regex("@sha256:[0-9a-f]{64}$", var.container_image)) || var.container_image == "us-docker.pkg.dev/cloudrun/container/hello"
    error_message = "Pass the image by digest (...@sha256:<64 hex>), not by tag."
  }
}
variable "mcp_container_image" {
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
  description = "Standalone image built from the healthcare_ops_mcp repository."
  validation {
    # Deploy by immutable digest so the image that passed scanning is the one that runs.
    condition     = can(regex("@sha256:[0-9a-f]{64}$", var.mcp_container_image)) || var.mcp_container_image == "us-docker.pkg.dev/cloudrun/container/hello"
    error_message = "Pass the image by digest (...@sha256:<64 hex>), not by tag."
  }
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
variable "retrieval_mode" {
  # "hybrid" adds Vertex AI embeddings to BM25 policy search; "bm25" is lexical only.
  # Both run through the release gate before the app is promoted.
  type    = string
  default = "hybrid"
  validation {
    condition     = contains(["bm25", "hybrid"], var.retrieval_mode)
    error_message = "retrieval_mode must be \"bm25\" or \"hybrid\"."
  }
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
variable "iap_principals" {
  type = map(object({
    roles       = list(string)
    patient_ids = list(string)
  }))
  default     = {}
  description = "Google accounts allowed through IAP, keyed by email, with their CarePath roles and patient scope."
}
variable "daily_workflows_per_principal" {
  type        = number
  default     = 20
  description = "New model-backed workflows each person may start per UTC day."
}
variable "audit_log_retention_days" {
  type    = number
  default = 365
}

variable "inference_log_retention_days" {
  type        = number
  default     = 90
  description = "Days that model prompts and answers stay in Cloud Storage and Cloud Logging."
}

variable "inference_log_sample_rate" {
  type        = number
  default     = 1
  description = "Share of workflows (0 to 1) whose prompts and answers are uploaded. Reviewed answers always are."
  validation {
    condition     = var.inference_log_sample_rate >= 0 && var.inference_log_sample_rate <= 1
    error_message = "inference_log_sample_rate must be between 0 and 1."
  }
}

variable "inference_self_check" {
  type        = bool
  default     = true
  description = "Let the model check each answer and try once more. Adds one or two model calls per step."
}

variable "alert_email" {
  type        = string
  default     = ""
  description = "Optional email for SLO and cost alerts; empty keeps alerts console-only."
}

variable "slo_step_latency_ms" {
  type        = number
  default     = 45000
  description = "Latency SLO threshold for one workflow step (create or resume), in milliseconds."
}

variable "max_cost_per_workflow_usd" {
  type        = number
  default     = 0.05
  description = "Alert when estimated Gemini spend per completed workflow exceeds this."
}
