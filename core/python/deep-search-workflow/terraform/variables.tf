variable "project_id" {
  description = "Google Cloud project ID with billing enabled."
  type        = string
}

variable "region" {
  description = "Cloud Run region."
  type        = string
  default     = "us-central1"
}

variable "vertex_location" {
  description = "Vertex AI location."
  type        = string
  default     = "global"
}

variable "name" {
  description = "Resource name prefix."
  type        = string
  default     = "deep-search-workflow"
}

variable "container_image" {
  description = "Built application image URI."
  type        = string
}

variable "grafana_container_image" {
  description = "Built Grafana image URI."
  type        = string
}

variable "model_name" {
  description = "Gemini model available to the project."
  type        = string
  default     = "gemini-2.5-flash"
}

variable "max_search_iterations" {
  description = "Maximum follow-up research passes."
  type        = number
  default     = 2
}

variable "max_instances" {
  description = "Maximum Cloud Run application instances."
  type        = number
  default     = 1
}

variable "source_retention_days" {
  description = "Retention for archived source snapshots."
  type        = number
  default     = 365
}

variable "firestore_location" {
  description = "Firestore database location; choose once, as it cannot be changed later."
  type        = string
  default     = "nam5"
}
