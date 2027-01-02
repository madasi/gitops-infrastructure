variable "node_name" {
  description = "Standalone Proxmox VE node name that hosts the downloads and LXC containers."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$", var.node_name))
    error_message = "node_name must be a valid lowercase DNS label."
  }
}

variable "default_ssh_public_keys" {
  description = "Default SSH public keys injected into containers that do not override ssh_public_keys."
  type        = list(string)
  default     = []

  validation {
    condition = alltrue([
      for k in var.default_ssh_public_keys :
      length(trimspace(k)) > 0 && !strcontains(trimspace(k), "\n")
    ])
    error_message = "Each entry in default_ssh_public_keys must be a non-empty single-line SSH public key."
  }
}

variable "default_ipv4_gateway" {
  description = "Default IPv4 gateway assigned to containers that do not override ipv4_gateway."
  type        = string
  default     = null

  validation {
    condition = (
      var.default_ipv4_gateway == null
      ? true
      : can(cidrhost("${var.default_ipv4_gateway}/32", 0))
    )
    error_message = "default_ipv4_gateway must be null or a valid IPv4 address."
  }
}

variable "download_files" {
  description = "Map of immutable, checksum-pinned OS templates or images managed on the Proxmox node."
  type = map(object({
    content_type        = optional(string, "vztmpl")
    datastore_id        = optional(string, "local")
    url                 = string
    checksum            = string
    checksum_algorithm  = optional(string, "sha512")
    file_name           = optional(string)
    overwrite           = optional(bool, false)
    overwrite_unmanaged = optional(bool, false)
  }))
  default = {}

  validation {
    condition = alltrue([
      for f in values(var.download_files) :
      contains(["vztmpl", "iso", "import"], f.content_type)
    ])
    error_message = "download_files content_type must be one of vztmpl, iso, or import."
  }

  validation {
    condition = alltrue([
      for f in values(var.download_files) :
      startswith(f.url, "https://")
    ])
    error_message = "download_files url must use https://."
  }

  validation {
    condition = alltrue([
      for f in values(var.download_files) :
      (f.checksum_algorithm == "sha256" && can(regex("^[0-9a-fA-F]{64}$", f.checksum)))
      || (f.checksum_algorithm == "sha512" && can(regex("^[0-9a-fA-F]{128}$", f.checksum)))
    ])
    error_message = "download_files checksum must be 64 hex characters for sha256 or 128 hex characters for sha512."
  }

  validation {
    condition = alltrue([
      for f in values(var.download_files) :
      contains(["sha256", "sha512"], f.checksum_algorithm)
    ])
    error_message = "download_files checksum_algorithm must be sha256 or sha512."
  }
}

variable "containers" {
  description = "Map of unprivileged-by-default LXC containers provisioned on the Proxmox node."
  type = map(object({
    vm_id            = number
    hostname         = string
    description      = optional(string, "Managed by OpenTofu")
    unprivileged     = optional(bool, true)
    start_on_boot    = optional(bool, true)
    nesting          = optional(bool, true)
    cores            = optional(number, 1)
    memory_mb        = optional(number, 512)
    datastore_id     = optional(string, "local-lvm")
    disk_size_gb     = optional(number, 8)
    network_name     = optional(string, "eth0")
    network_bridge   = optional(string, "vmbr0")
    ipv4_address     = string
    ipv4_gateway     = optional(string)
    ipv6_address     = optional(string)
    ipv6_gateway     = optional(string)
    dns_domain       = optional(string)
    dns_servers      = optional(list(string))
    ssh_public_keys  = optional(list(string))
    template_key     = optional(string)
    template_file_id = optional(string)
    os_type          = optional(string, "debian")
  }))
  default = {}

  validation {
    condition = alltrue([
      for c in values(var.containers) :
      c.vm_id >= 100 && c.vm_id <= 999999999 && floor(c.vm_id) == c.vm_id
    ])
    error_message = "Each container vm_id must be an integer between 100 and 999999999."
  }

  validation {
    condition = alltrue([
      for c in values(var.containers) :
      c.cores >= 1 && c.memory_mb >= 64 && c.disk_size_gb >= 1
    ])
    error_message = "Each container must specify cores >= 1, memory_mb >= 64, and disk_size_gb >= 1."
  }

  validation {
    condition = alltrue([
      for c in values(var.containers) :
      c.ipv4_address == "dhcp" || can(cidrnetmask(c.ipv4_address))
    ])
    error_message = "Each container ipv4_address must be 'dhcp' or a valid IPv4 CIDR block."
  }

  validation {
    condition = alltrue([
      for c in values(var.containers) :
      !(c.ipv4_address == "dhcp" && c.ipv4_gateway != null)
    ])
    error_message = "A container with ipv4_address = 'dhcp' must not set ipv4_gateway."
  }

  validation {
    condition = alltrue([
      for c in values(var.containers) :
      c.ssh_public_keys == null
      ? true
      : (length(c.ssh_public_keys) > 0 && alltrue([
        for k in c.ssh_public_keys :
        length(trimspace(k)) > 0 && !strcontains(trimspace(k), "\n")
      ]))
    ])
    error_message = "When set, each container ssh_public_keys list must contain at least one non-empty single-line SSH public key."
  }

  validation {
    condition = alltrue([
      for c in values(var.containers) :
      (c.template_key != null) != (c.template_file_id != null)
    ])
    error_message = "Each container must set exactly one of template_key or template_file_id."
  }
}
