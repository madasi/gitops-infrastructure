resource "proxmox_download_file" "files" {
  for_each = var.download_files

  content_type        = each.value.content_type
  datastore_id        = each.value.datastore_id
  node_name           = var.node_name
  url                 = each.value.url
  checksum            = each.value.checksum
  checksum_algorithm  = each.value.checksum_algorithm
  file_name           = each.value.file_name
  overwrite           = each.value.overwrite
  overwrite_unmanaged = each.value.overwrite_unmanaged
}

resource "proxmox_virtual_environment_container" "containers" {
  for_each = var.containers

  description   = each.value.description
  node_name     = var.node_name
  vm_id         = each.value.vm_id
  unprivileged  = each.value.unprivileged
  start_on_boot = each.value.start_on_boot

  features {
    # Required on Proxmox VE 9 + Debian 13 for systemd unit sandboxing (ProtectSystem/PrivateTmp)
    nesting = each.value.nesting
  }

  initialization {
    hostname = each.value.hostname

    dynamic "dns" {
      for_each = (
        each.value.dns_domain != null
        || (each.value.dns_servers != null && length(each.value.dns_servers) > 0)
      ) ? [1] : []

      content {
        domain  = each.value.dns_domain
        servers = each.value.dns_servers
      }
    }

    ip_config {
      ipv4 {
        address = each.value.ipv4_address
        gateway = each.value.ipv4_address == "dhcp" ? null : (each.value.ipv4_gateway != null ? each.value.ipv4_gateway : var.default_ipv4_gateway)
      }

      dynamic "ipv6" {
        for_each = each.value.ipv6_address != null ? [1] : []

        content {
          address = each.value.ipv6_address
          gateway = each.value.ipv6_gateway
        }
      }
    }

    user_account {
      keys = each.value.ssh_public_keys != null ? each.value.ssh_public_keys : var.default_ssh_public_keys
    }
  }

  cpu {
    cores = each.value.cores
  }

  memory {
    dedicated = each.value.memory_mb
  }

  disk {
    datastore_id = each.value.datastore_id
    size         = each.value.disk_size_gb
  }

  network_interface {
    name   = each.value.network_name
    bridge = each.value.network_bridge
  }

  operating_system {
    template_file_id = (
      each.value.template_file_id != null
      ? each.value.template_file_id
      : proxmox_download_file.files[each.value.template_key].id
    )
    type = each.value.os_type
  }

  lifecycle {
    precondition {
      condition     = each.value.template_key == null || contains(keys(var.download_files), each.value.template_key)
      error_message = "Container template_key '${each.value.template_key != null ? each.value.template_key : "<unset>"}' must exist in var.download_files."
    }

    precondition {
      condition     = length(each.value.ssh_public_keys != null ? each.value.ssh_public_keys : var.default_ssh_public_keys) > 0
      error_message = "Each container must receive at least one SSH public key via ssh_public_keys or default_ssh_public_keys."
    }
  }
}
