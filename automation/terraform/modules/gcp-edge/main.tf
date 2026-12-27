locals {
  edge_network_tag = "${var.instance_name}-edge"
  wireguard_ports  = var.enable_olm_port ? ["51820", "21820"] : ["51820"]
}

resource "google_compute_network" "edge" {
  project                 = var.project_id
  name                    = var.network_name
  auto_create_subnetworks = false
  routing_mode            = "REGIONAL"
}

resource "google_compute_subnetwork" "edge" {
  project                  = var.project_id
  name                     = var.subnet_name
  region                   = var.region
  network                  = google_compute_network.edge.id
  ip_cidr_range            = var.subnet_ipv4_cidr
  stack_type               = var.enable_ipv6 ? "IPV4_IPV6" : "IPV4_ONLY"
  ipv6_access_type         = var.enable_ipv6 ? "EXTERNAL" : null # gitleaks:allow
  private_ip_google_access = true
}

resource "google_compute_address" "edge_ipv4" {
  project      = var.project_id
  name         = "${var.instance_name}-ipv4"
  region       = var.region
  address_type = "EXTERNAL"
  network_tier = var.network_tier
}

# Intentional public ingress for TLS reverse proxy (80/443/tcp) and Pangolin WireGuard tunnel (51820/udp).
resource "google_compute_firewall" "edge_ingress_ipv4" {
  project     = var.project_id
  name        = "${var.instance_name}-allow-edge-ipv4"
  network     = google_compute_network.edge.id
  direction   = "INGRESS"
  priority    = 1000
  target_tags = [local.edge_network_tag]

  source_ranges = ["0.0.0.0/0"]

  allow {
    protocol = "tcp"
    ports    = ["80", "443"]
  }

  allow {
    protocol = "udp"
    ports    = local.wireguard_ports
  }
}

# Intentional public IPv6 ingress for TLS reverse proxy (80/443/tcp) and Pangolin WireGuard tunnel (51820/udp).
resource "google_compute_firewall" "edge_ingress_ipv6" {
  count = var.enable_ipv6 ? 1 : 0

  project     = var.project_id
  name        = "${var.instance_name}-allow-edge-ipv6"
  network     = google_compute_network.edge.id
  direction   = "INGRESS"
  priority    = 1001
  target_tags = [local.edge_network_tag]

  source_ranges = ["::/0"]

  allow {
    protocol = "tcp"
    ports    = ["80", "443"]
  }

  allow {
    protocol = "udp"
    ports    = local.wireguard_ports
  }
}

# Break-glass OOB SSH restricted strictly to Google Cloud Identity-Aware Proxy range.
resource "google_compute_firewall" "edge_iap_ssh" {
  count = var.enable_iap_ssh ? 1 : 0

  project     = var.project_id
  name        = "${var.instance_name}-allow-iap-ssh"
  network     = google_compute_network.edge.id
  direction   = "INGRESS"
  priority    = 1010
  target_tags = [local.edge_network_tag]

  source_ranges = ["35.235.240.0/20"]

  allow {
    protocol = "tcp"
    ports    = ["22"]
  }
}

# Temporary operator-only bootstrap SSH rule; disable once Tailscale SSH is verified.
resource "google_compute_firewall" "edge_bootstrap_ssh" {
  count = var.enable_bootstrap_ssh ? 1 : 0

  project     = var.project_id
  name        = "${var.instance_name}-allow-bootstrap-ssh"
  network     = google_compute_network.edge.id
  direction   = "INGRESS"
  priority    = 1020
  target_tags = [local.edge_network_tag]

  source_ranges = [for cidr in var.bootstrap_ssh_source_cidrs : trimspace(cidr)]

  allow {
    protocol = "tcp"
    ports    = ["22"]
  }

  lifecycle {
    precondition {
      condition     = length(var.bootstrap_ssh_source_cidrs) > 0
      error_message = "bootstrap_ssh_source_cidrs must contain at least one CIDR when enable_bootstrap_ssh is true."
    }
  }
}

resource "google_compute_instance" "edge" {
  project                   = var.project_id
  name                      = var.instance_name
  machine_type              = var.machine_type
  zone                      = var.zone
  tags                      = [local.edge_network_tag]
  labels                    = var.labels
  allow_stopping_for_update = true

  boot_disk {
    initialize_params {
      image = var.boot_disk_image
      type  = var.boot_disk_type
      size  = var.boot_disk_size_gb
    }
  }

  network_interface {
    subnetwork = google_compute_subnetwork.edge.id
    stack_type = var.enable_ipv6 ? "IPV4_IPV6" : "IPV4_ONLY"

    # Intentional public IPv4 on the internet-facing edge reverse-proxy gateway.
    # trivy:ignore:AVD-GCP-0031
    access_config {
      nat_ip       = google_compute_address.edge_ipv4.address
      network_tier = var.network_tier
    }

    dynamic "ipv6_access_config" {
      for_each = var.enable_ipv6 ? [1] : []
      content {
        network_tier = var.ipv6_network_tier
      }
    }
  }

  metadata = {
    ssh-keys               = "${var.ssh_username}:${trimspace(var.ssh_public_key)}"
    block-project-ssh-keys = "true"
    enable-oslogin         = "FALSE"
    serial-port-enable     = "FALSE"
  }

  shielded_instance_config {
    enable_secure_boot          = true
    enable_vtpm                 = true
    enable_integrity_monitoring = true
  }

  # Intentionally omit service_account so the public-facing edge VM has zero GCP IAM credentials.
  # Ignore upstream image family refreshes so day-2 runs never force-recreate the gateway VM unexpectedly.
  lifecycle {
    ignore_changes = [
      boot_disk[0].initialize_params[0].image,
    ]
  }
}

resource "gandi_livedns_record" "edge_a" {
  for_each = var.dns_records

  zone   = var.dns_zone
  name   = each.value
  type   = "A"
  ttl    = var.dns_ttl
  values = [google_compute_address.edge_ipv4.address]
}

resource "gandi_livedns_record" "edge_aaaa" {
  for_each = var.enable_ipv6 ? var.dns_records : toset([])

  zone   = var.dns_zone
  name   = each.value
  type   = "AAAA"
  ttl    = var.dns_ttl
  values = [cidrhost("${google_compute_instance.edge.network_interface[0].ipv6_access_config[0].external_ipv6}/128", 0)]
}
