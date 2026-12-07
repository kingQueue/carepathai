resource "google_cloud_run_v2_service" "service" {
  project             = var.project_id
  location            = var.region
  name                = var.name
  deletion_protection = false
  iap_enabled         = var.iap_enabled
  ingress = var.ingress != "" ? var.ingress : (
    var.public || var.iap_enabled ? "INGRESS_TRAFFIC_ALL" : "INGRESS_TRAFFIC_INTERNAL_ONLY"
  )

  template {
    service_account = var.service_account
    timeout         = "360s"
    scaling {
      min_instance_count = var.min_instances
      max_instance_count = var.max_instances
    }
    containers {
      image   = var.image
      command = length(var.command) > 0 ? var.command : null
      args    = length(var.args) > 0 ? var.args : null
      resources {
        limits            = { cpu = var.cpu, memory = var.memory }
        cpu_idle          = true
        startup_cpu_boost = false
      }
      ports { container_port = 8080 }
      startup_probe {
        initial_delay_seconds = 2
        timeout_seconds       = 2
        period_seconds        = 5
        failure_threshold     = 24
        tcp_socket { port = 8080 }
      }
      dynamic "env" {
        for_each = var.environment
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = var.secret_environment
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = env.value.secret
              version = env.value.version
            }
          }
        }
      }
      dynamic "volume_mounts" {
        for_each = length(var.cloud_sql_instances) > 0 ? [1] : []
        content {
          name       = "cloudsql"
          mount_path = "/cloudsql"
        }
      }
    }
    dynamic "vpc_access" {
      for_each = var.vpc_subnetwork == "" ? [] : [1]
      content {
        egress = var.vpc_egress
        network_interfaces {
          subnetwork = var.vpc_subnetwork
        }
      }
    }
    dynamic "volumes" {
      for_each = length(var.cloud_sql_instances) > 0 ? [1] : []
      content {
        name = "cloudsql"
        cloud_sql_instance { instances = var.cloud_sql_instances }
      }
    }
  }
  labels = { application = "carepath", managed-by = "terraform" }
}

resource "google_cloud_run_v2_service_iam_member" "public" {
  count    = var.public && !var.iap_enabled ? 1 : 0
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.service.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}
