variable "project_id" {
  description = "GCP project ID that hosts the edge gateway resources."
  type        = string

  validation {
    condition     = length(trimspace(var.project_id)) > 0
    error_message = "project_id must be a non-empty GCP project ID."
  }
}

variable "region" {
  description = "GCP region for the custom VPC subnetwork and static IPv4 address (us-central1, us-west1, or us-east1 for Always Free)."
  type        = string
  default     = "us-central1"

  validation {
    condition     = length(trimspace(var.region)) > 0
    error_message = "region must be non-empty."
  }
}

variable "zone" {
  description = "GCP compute zone for the edge gateway VM instance."
  type        = string
  default     = "us-central1-a"

  validation {
    condition     = startswith(var.zone, "${var.region}-")
    error_message = "zone must belong to the configured region."
  }
}

variable "instance_name" {
  description = "Name of the Compute Engine edge gateway VM instance."
  type        = string
  default     = "edge-gateway"

  validation {
    condition     = can(regex("^[a-z]([-a-z0-9]{0,61}[a-z0-9])?$", var.instance_name))
    error_message = "instance_name must be a valid RFC 1035 lowercase hostname."
  }
}

variable "network_name" {
  description = "Name of the dedicated custom-mode VPC network for the edge gateway."
  type        = string
  default     = "edge-vpc"

  validation {
    condition     = can(regex("^[a-z]([-a-z0-9]{0,61}[a-z0-9])?$", var.network_name))
    error_message = "network_name must be a valid RFC 1035 lowercase hostname."
  }
}

variable "subnet_name" {
  description = "Name of the regional subnetwork inside the custom VPC."
  type        = string
  default     = "edge-dualstack-subnet"

  validation {
    condition     = can(regex("^[a-z]([-a-z0-9]{0,61}[a-z0-9])?$", var.subnet_name))
    error_message = "subnet_name must be a valid RFC 1035 lowercase hostname."
  }
}

variable "subnet_ipv4_cidr" {
  description = "Private IPv4 CIDR range for the custom regional subnetwork."
  type        = string
  default     = "10.42.0.0/24"

  validation {
    condition     = can(cidrnetmask(var.subnet_ipv4_cidr))
    error_message = "subnet_ipv4_cidr must be a valid IPv4 CIDR block."
  }
}

variable "machine_type" {
  description = "Compute Engine machine type (e2-micro for GCP Always Free)."
  type        = string
  default     = "e2-micro"
}

variable "boot_disk_image" {
  description = "Compute Engine boot disk image family or self-link (Rocky Linux 10 by default)."
  type        = string
  default     = "rocky-linux-cloud/rocky-linux-10"
}

variable "boot_disk_type" {
  description = "Persistent disk type for the boot disk (pd-standard for GCP Always Free)."
  type        = string
  default     = "pd-standard"

  validation {
    condition     = contains(["pd-standard", "pd-balanced", "pd-ssd"], var.boot_disk_type)
    error_message = "boot_disk_type must be one of pd-standard, pd-balanced, or pd-ssd."
  }
}

variable "boot_disk_size_gb" {
  description = "Boot disk size in GiB (max 30 GiB for GCP Always Free pd-standard)."
  type        = number
  default     = 30

  validation {
    condition     = var.boot_disk_size_gb >= 10 && var.boot_disk_size_gb <= 30
    error_message = "boot_disk_size_gb must be between 10 and 30 GiB to stay within Always Free storage limits."
  }
}

variable "network_tier" {
  description = "GCP Network Service Tier for the external IPv4 address (STANDARD shares Network Service Tiers' 200 GiB/month free regional egress; Compute Engine's 1 GB/month Always Free egress applies to PREMIUM)."
  type        = string
  default     = "STANDARD"

  validation {
    condition     = contains(["STANDARD", "PREMIUM"], var.network_tier)
    error_message = "network_tier must be STANDARD or PREMIUM."
  }
}

variable "enable_ipv6" {
  description = "Enable dual-stack external IPv6 (IPV4_IPV6) on the subnet, VM, firewall rules, and Gandi AAAA records."
  type        = bool
  default     = true
}

variable "ipv6_network_tier" {
  description = "GCP Network Service Tier for the external IPv6 access config (must match the subnetwork's external IPv6 tier, which defaults to PREMIUM in GA google_compute_subnetwork)."
  type        = string
  default     = "PREMIUM"

  validation {
    condition     = contains(["STANDARD", "PREMIUM"], var.ipv6_network_tier)
    error_message = "ipv6_network_tier must be STANDARD or PREMIUM."
  }
}

variable "ssh_username" {
  description = "Linux administrative username injected via instance ssh-keys metadata."
  type        = string
  default     = "ansible"

  validation {
    condition     = can(regex("^[a-z_][a-z0-9_-]{0,31}$", var.ssh_username))
    error_message = "ssh_username must be a valid POSIX username."
  }
}

variable "ssh_public_key" {
  description = "Single-line SSH public key material injected for ssh_username via instance metadata (project-wide SSH keys are blocked)."
  type        = string

  validation {
    condition     = length(trimspace(var.ssh_public_key)) > 0 && !strcontains(trimspace(var.ssh_public_key), "\n")
    error_message = "ssh_public_key must be a non-empty single-line SSH public key."
  }
}

variable "enable_iap_ssh" {
  description = "Allow SSH (tcp:22) strictly from Google Cloud Identity-Aware Proxy range (35.235.240.0/20) for OOB break-glass access."
  type        = bool
  default     = true
}

variable "enable_bootstrap_ssh" {
  description = "Temporarily allow direct SSH (tcp:22) from bootstrap_ssh_source_cidrs during initial Ansible bootstrap; set false once Tailscale SSH is verified."
  type        = bool
  default     = false
}

variable "bootstrap_ssh_source_cidrs" {
  description = "Restricted operator IPv4 /24 to /32 CIDR(s) permitted when enable_bootstrap_ssh is true (IPv6 mixing and wildcards are rejected)."
  type        = list(string)
  default     = []

  validation {
    condition = alltrue([
      for cidr in var.bootstrap_ssh_source_cidrs :
      can(cidrnetmask(trimspace(cidr))) && try(tonumber(split("/", trimspace(cidr))[1]) >= 24, false)
    ])
    error_message = "bootstrap_ssh_source_cidrs must contain valid IPv4 /24 to /32 CIDRs only (wildcards and mixed IPv6 CIDRs are forbidden)."
  }
}

variable "enable_olm_port" {
  description = "Expose Pangolin Olm UDP port 21820 alongside WireGuard port 51820."
  type        = bool
  default     = false
}

variable "dns_zone" {
  description = "Public Gandi LiveDNS zone name (for example example.com)."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9.-]+\\.[a-z]{2,}$", var.dns_zone))
    error_message = "dns_zone must be a lowercase FQDN without a trailing dot."
  }
}

variable "dns_records" {
  description = "Set of subdomain labels in dns_zone bound to the edge gateway IPv4 (A) and, when enable_ipv6 is true, IPv6 (AAAA) addresses."
  type        = set(string)
  default     = ["edge", "app"]

  validation {
    condition     = length(var.dns_records) > 0 && alltrue([for r in var.dns_records : can(regex("^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$", r))])
    error_message = "dns_records must be a non-empty set of valid lowercase DNS labels."
  }
}

variable "dns_ttl" {
  description = "TTL in seconds for managed Gandi LiveDNS records."
  type        = number
  default     = 300

  validation {
    condition     = var.dns_ttl >= 300 && var.dns_ttl <= 86400
    error_message = "dns_ttl must be between 300 and 86400 seconds."
  }
}

variable "labels" {
  description = "GCP resource labels applied to the Compute Engine instance."
  type        = map(string)
  default = {
    managed_by = "opentofu"
    role       = "edge-gateway"
  }
}
