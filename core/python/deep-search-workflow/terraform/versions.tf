terraform {
  required_version = ">= 1.5.0"
  required_providers {
    google = { source = "hashicorp/google", version = ">= 6.0, < 8.0" }
    random = { source = "hashicorp/random", version = ">= 3.6, < 4.0" }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

data "google_project" "current" {
  project_id = var.project_id
}

locals {
  apis = toset([
    "aiplatform.googleapis.com", "artifactregistry.googleapis.com",
    "cloudbuild.googleapis.com", "compute.googleapis.com",
    "cloudresourcemanager.googleapis.com", "firestore.googleapis.com", "logging.googleapis.com",
    "monitoring.googleapis.com", "run.googleapis.com",
    "secretmanager.googleapis.com", "storage.googleapis.com",
    "cloudtrace.googleapis.com", "telemetry.googleapis.com"
  ])
}

resource "google_project_service" "apis" {
  for_each           = local.apis
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "images" {
  project       = var.project_id
  location      = var.region
  repository_id = var.name
  description   = "Deep Search Workflow application and Grafana images"
  format        = "DOCKER"
  depends_on    = [google_project_service.apis]
}

resource "google_artifact_registry_repository_iam_member" "build_writer" {
  project    = var.project_id
  location   = google_artifact_registry_repository.images.location
  repository = google_artifact_registry_repository.images.repository_id
  role       = "roles/artifactregistry.writer"
  member     = "serviceAccount:${data.google_project.current.number}-compute@developer.gserviceaccount.com"
}

resource "google_storage_bucket_iam_member" "cloud_build_source_reader" {
  bucket = "${var.project_id}_cloudbuild"
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${data.google_project.current.number}-compute@developer.gserviceaccount.com"
}

resource "google_project_iam_member" "cloud_build_logs_writer" {
  project = var.project_id
  role    = "roles/logging.logWriter"
  member  = "serviceAccount:${data.google_project.current.number}-compute@developer.gserviceaccount.com"
}

resource "google_service_account" "runtime" {
  account_id   = "${var.name}-runtime"
  display_name = "Deep Search Workflow runtime"
  depends_on   = [google_project_service.apis]
}

resource "google_project_iam_member" "runtime_roles" {
  for_each = toset([
    "roles/aiplatform.user", "roles/datastore.user",
    "roles/cloudtrace.agent", "roles/telemetry.tracesWriter",
    "roles/logging.logWriter"
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.runtime.email}"
}

resource "google_storage_bucket_iam_member" "runtime_source_writer" {
  bucket = google_storage_bucket.sources.name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${google_service_account.runtime.email}"
}

resource "google_storage_bucket" "sources" {
  name                        = "${var.project_id}-${var.name}-sources"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false
  versioning { enabled = true }
  lifecycle_rule {
    condition { age = var.source_retention_days }
    action { type = "Delete" }
  }
  depends_on = [google_project_service.apis]
}

resource "google_firestore_database" "reports" {
  project         = var.project_id
  name            = "(default)"
  location_id     = var.firestore_location
  type            = "FIRESTORE_NATIVE"
  deletion_policy = "ABANDON"
  depends_on      = [google_project_service.apis]
}

resource "google_cloud_run_v2_service" "app" {
  name                = var.name
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false
  template {
    labels = { "session-store" = "firestore-v1" }
    service_account = google_service_account.runtime.email
    timeout         = "3600s"
    scaling { max_instance_count = var.max_instances }
    containers {
      image = var.container_image
      ports { container_port = 8080 }
      resources { limits = { cpu = "2", memory = "2Gi" } }
      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }
      env {
        name  = "GOOGLE_CLOUD_LOCATION"
        value = var.vertex_location
      }
      env {
        name  = "GOOGLE_GENAI_USE_VERTEXAI"
        value = "True"
      }
      env {
        name  = "MODEL_NAME"
        value = var.model_name
      }
      env {
        name  = "MAX_SEARCH_ITERATIONS"
        value = tostring(var.max_search_iterations)
      }
      env {
        name  = "SOURCE_BUCKET"
        value = google_storage_bucket.sources.name
      }
      env {
        name  = "REPORT_COLLECTION"
        value = "research_reports"
      }
      env {
        name  = "OTEL_SERVICE_NAME"
        value = var.name
      }
      env {
        name  = "ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS"
        value = "false"
      }
    }
  }
  depends_on = [google_project_iam_member.runtime_roles]
}

resource "google_service_account" "grafana" {
  account_id   = "${var.name}-grafana"
  display_name = "Deep Search Workflow Grafana reader"
  depends_on   = [google_project_service.apis]
}

resource "google_project_iam_member" "grafana_reader_roles" {
  for_each = toset([
    "roles/cloudtrace.user",
    "roles/logging.viewer",
    "roles/logging.viewAccessor",
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.grafana.email}"
}

resource "random_password" "grafana_admin" {
  length  = 32
  special = false
}

resource "google_secret_manager_secret" "grafana_admin_password" {
  project   = var.project_id
  secret_id = "${var.name}-grafana-admin-password"
  replication {
    auto {}
  }
  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "grafana_admin_password" {
  secret      = google_secret_manager_secret.grafana_admin_password.id
  secret_data = random_password.grafana_admin.result
}

resource "google_secret_manager_secret_iam_member" "grafana_password_reader" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.grafana_admin_password.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.grafana.email}"
}

resource "google_cloud_run_v2_service" "grafana" {
  name                = "${var.name}-grafana"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false
  template {
    service_account = google_service_account.grafana.email
    timeout         = "300s"
    scaling { max_instance_count = 1 }
    containers {
      image = var.grafana_container_image
      ports { container_port = 8080 }
      resources { limits = { cpu = "2", memory = "2Gi" } }
      startup_probe {
        failure_threshold = 24
        period_seconds    = 10
        timeout_seconds   = 5
        tcp_socket { port = 8080 }
      }
      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }
      env {
        name  = "GF_SERVER_HTTP_PORT"
        value = "8080"
      }
      env {
        name  = "GF_SERVER_ROOT_URL"
        value = "%(protocol)s://%(domain)s/"
      }
      env {
        name  = "GF_SECURITY_ADMIN_USER"
        value = "admin"
      }
      env {
        name = "GF_SECURITY_ADMIN_PASSWORD"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.grafana_admin_password.secret_id
            version = "latest"
          }
        }
      }
      env {
        name  = "GF_AUTH_ANONYMOUS_ENABLED"
        value = "false"
      }
      env {
        name  = "GF_USERS_ALLOW_SIGN_UP"
        value = "false"
      }
      env {
        name  = "GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH"
        value = "/var/lib/grafana/dashboards/deep-search-workflow.json"
      }
    }
  }
  depends_on = [
    google_project_iam_member.grafana_reader_roles,
    google_secret_manager_secret_iam_member.grafana_password_reader,
    google_secret_manager_secret_version.grafana_admin_password,
  ]
}

resource "google_cloud_run_v2_service_iam_member" "grafana_public" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.grafana.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_cloud_run_v2_service_iam_member" "public" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.app.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_compute_region_network_endpoint_group" "app" {
  name                  = "${var.name}-neg"
  region                = var.region
  network_endpoint_type = "SERVERLESS"
  cloud_run { service = google_cloud_run_v2_service.app.name }
}

resource "google_compute_backend_service" "app" {
  name                  = "${var.name}-backend"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  protocol              = "HTTP"
  backend { group = google_compute_region_network_endpoint_group.app.id }
}

resource "google_compute_url_map" "app" {
  name            = "${var.name}-url-map"
  default_service = google_compute_backend_service.app.id
}

resource "google_compute_target_http_proxy" "app" {
  name    = "${var.name}-http-proxy"
  url_map = google_compute_url_map.app.id
}

resource "google_compute_global_address" "app" { name = "${var.name}-ip" }

resource "google_compute_global_forwarding_rule" "app" {
  name                  = "${var.name}-http"
  target                = google_compute_target_http_proxy.app.id
  ip_address            = google_compute_global_address.app.address
  port_range            = "80"
  load_balancing_scheme = "EXTERNAL_MANAGED"
}

output "app_url" { value = google_cloud_run_v2_service.app.uri }
output "load_balancer_ip" { value = google_compute_global_address.app.address }
output "load_balancer_url" { value = "http://${google_compute_global_address.app.address}" }
output "source_bucket" { value = google_storage_bucket.sources.name }
output "report_database" { value = google_firestore_database.reports.name }
output "grafana_url" { value = google_cloud_run_v2_service.grafana.uri }
output "grafana_admin_user" { value = "admin" }
output "grafana_admin_password" {
  value     = random_password.grafana_admin.result
  sensitive = true
}
