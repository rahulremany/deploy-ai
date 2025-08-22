# GCP GPU-enabled infrastructure for Deploy.ai LLM inference
terraform {
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
  }
}

variable "gcp_project_id" {
  description = "GCP Project ID"
  type        = string
}

variable "gcp_region" {
  description = "GCP region for deployment"
  type        = string
  default     = "us-central1"
}

variable "gcp_zone" {
  description = "GCP zone for deployment"
  type        = string
  default     = "us-central1-a"
}

provider "google" {
  project = var.gcp_project_id
  region  = var.gcp_region
  zone    = var.gcp_zone
}

# Enable required APIs
resource "google_project_service" "compute_api" {
  project = var.gcp_project_id
  service = "compute.googleapis.com"
}

resource "google_project_service" "container_api" {
  project = var.gcp_project_id
  service = "container.googleapis.com"
}

# VPC Network
resource "google_compute_network" "vpc_network" {
  name                    = "deploy-ai-network"
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "subnet" {
  name          = "deploy-ai-subnet"
  ip_cidr_range = "10.2.0.0/16"
  region        = var.gcp_region
  network       = google_compute_network.vpc_network.id
}

# Firewall rules
resource "google_compute_firewall" "allow_http" {
  name    = "deploy-ai-allow-http"
  network = google_compute_network.vpc_network.name

  allow {
    protocol = "tcp"
    ports    = ["8000", "8001", "80", "443"]
  }

  source_ranges = ["0.0.0.0/0"]
  target_tags   = ["deploy-ai-instance"]
}

resource "google_compute_firewall" "allow_ssh" {
  name    = "deploy-ai-allow-ssh"
  network = google_compute_network.vpc_network.name

  allow {
    protocol = "tcp"
    ports    = ["22"]
  }

  source_ranges = ["0.0.0.0/0"]
  target_tags   = ["deploy-ai-instance"]
}

# Instance template for GPU instances
resource "google_compute_instance_template" "gpu_template" {
  name_prefix  = "deploy-ai-gpu-template-"
  machine_type = "n1-standard-4"

  # GPU configuration - NVIDIA Tesla T4
  guest_accelerator {
    type  = "nvidia-tesla-t4"
    count = 1
  }

  # Allow stopping for maintenance
  scheduling {
    on_host_maintenance = "TERMINATE"
  }

  disk {
    source_image = "projects/cos-cloud/global/images/family/cos-stable"
    auto_delete  = true
    boot         = true
    disk_size_gb = 50
  }

  network_interface {
    network    = google_compute_network.vpc_network.id
    subnetwork = google_compute_subnetwork.subnet.id

    access_config {
      # Ephemeral public IP
    }
  }

  metadata = {
    ssh-keys = "deploy-ai:${file("~/.ssh/id_rsa.pub")}"
    startup-script = templatefile("${path.module}/startup_script.sh", {
      docker_compose_content = file("${path.module}/../../docker/docker-compose.yaml")
    })
  }

  service_account {
    email = google_service_account.gpu_service_account.email
    scopes = [
      "https://www.googleapis.com/auth/cloud-platform"
    ]
  }

  tags = ["deploy-ai-instance"]

  lifecycle {
    create_before_destroy = true
  }
}

# Service account for GPU instances
resource "google_service_account" "gpu_service_account" {
  account_id   = "deploy-ai-gpu-sa"
  display_name = "Deploy.ai GPU Service Account"
}

# Instance group manager for auto-scaling
resource "google_compute_region_instance_group_manager" "gpu_group_manager" {
  name   = "deploy-ai-gpu-group"
  region = var.gcp_region

  base_instance_name = "deploy-ai-gpu"
  target_size        = 2

  version {
    instance_template = google_compute_instance_template.gpu_template.id
  }

  named_port {
    name = "http"
    port = 8000
  }

  auto_healing_policies {
    health_check      = google_compute_health_check.autohealing.id
    initial_delay_sec = 300
  }
}

# Health check for auto-healing
resource "google_compute_health_check" "autohealing" {
  name                = "deploy-ai-autohealing-health-check"
  check_interval_sec  = 30
  timeout_sec         = 10
  healthy_threshold   = 2
  unhealthy_threshold = 3

  http_health_check {
    request_path = "/health"
    port         = "8000"
  }
}

# Auto-scaler
resource "google_compute_region_autoscaler" "gpu_autoscaler" {
  name   = "deploy-ai-gpu-autoscaler"
  region = var.gcp_region
  target = google_compute_region_instance_group_manager.gpu_group_manager.id

  autoscaling_policy {
    max_replicas    = 5
    min_replicas    = 1
    cooldown_period = 300

    cpu_utilization {
      target = 0.7
    }

    # Scale based on request rate
    load_balancing_utilization {
      target = 0.8
    }
  }
}

# Load balancer components
resource "google_compute_global_address" "default" {
  name = "deploy-ai-global-address"
}

resource "google_compute_health_check" "default" {
  name                = "deploy-ai-health-check"
  check_interval_sec  = 30
  timeout_sec         = 10
  healthy_threshold   = 2
  unhealthy_threshold = 3

  http_health_check {
    request_path = "/health"
    port         = "8000"
  }
}

resource "google_compute_backend_service" "default" {
  name        = "deploy-ai-backend-service"
  protocol    = "HTTP"
  port_name   = "http"
  timeout_sec = 30

  backend {
    group = google_compute_region_instance_group_manager.gpu_group_manager.instance_group
  }

  health_checks = [google_compute_health_check.default.id]
}

resource "google_compute_url_map" "default" {
  name            = "deploy-ai-url-map"
  default_service = google_compute_backend_service.default.id
}

resource "google_compute_target_http_proxy" "default" {
  name    = "deploy-ai-target-proxy"
  url_map = google_compute_url_map.default.id
}

resource "google_compute_global_forwarding_rule" "default" {
  name       = "deploy-ai-forwarding-rule"
  target     = google_compute_target_http_proxy.default.id
  port_range = "80"
  ip_address = google_compute_global_address.default.address
}

# GKE cluster for Kubernetes deployments
resource "google_container_cluster" "primary" {
  name     = "deploy-ai-gke-cluster"
  location = var.gcp_zone

  # We can't create a cluster with no node pool defined, but we want to only use
  # separately managed node pools. So we create the smallest possible default
  # node pool and immediately delete it.
  remove_default_node_pool = true
  initial_node_count       = 1

  network    = google_compute_network.vpc_network.name
  subnetwork = google_compute_subnetwork.subnet.name
}

resource "google_container_node_pool" "gpu_nodes" {
  name       = "deploy-ai-gpu-node-pool"
  location   = var.gcp_zone
  cluster    = google_container_cluster.primary.name
  node_count = 1

  node_config {
    preemptible  = false
    machine_type = "n1-standard-4"

    # GPU configuration
    guest_accelerator {
      type  = "nvidia-tesla-t4"
      count = 1
    }

    service_account = google_service_account.gpu_service_account.email
    oauth_scopes = [
      "https://www.googleapis.com/auth/cloud-platform"
    ]

    tags = ["deploy-ai-gpu-node"]
  }
}

# Outputs
output "load_balancer_ip" {
  value = google_compute_global_address.default.address
}

output "gke_cluster_name" {
  value = google_container_cluster.primary.name
}

output "gke_cluster_location" {
  value = google_container_cluster.primary.location
}
