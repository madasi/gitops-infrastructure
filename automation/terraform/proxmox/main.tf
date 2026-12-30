resource "proxmox_virtual_environment_container" "technitium_dns" {
  description   = "Technitium DNS Server - Managed by OpenTofu"
  node_name     = "pve-dell01"
  vm_id         = 153
  unprivileged  = true
  start_on_boot = true

  features {
    nesting = true
  }

  initialization {
    hostname = "dns-primary"

    ip_config {
      ipv4 {
        address = "192.168.1.53/24"
        gateway = "192.168.1.254"
      }
    }

    user_account {
      keys = [
        trimspace(file(pathexpand("~/.ssh/id_homelab.pub")))
      ]
    }
  }

  cpu {
    cores = 1
  }

  memory {
    dedicated = 512
  }

  disk {
    datastore_id = "local-lvm"
    size         = 8
  }

  network_interface {
    name   = "eth0"
    bridge = "vmbr0"
  }

  operating_system {
    template_file_id = proxmox_download_file.debian_13_lxc_template.id
    type             = "debian"
  }
}

resource "proxmox_virtual_environment_container" "pangolin_client" {
  description   = "Pangolin Site Connector (temporary on pve-dell01 until pve-acer is online) - Managed by OpenTofu"
  node_name     = "pve-dell01"
  vm_id         = 146
  unprivileged  = true
  start_on_boot = true

  features {
    # Required on Proxmox VE 9 + Debian 13 for systemd unit sandboxing (ProtectSystem/PrivateTmp)
    nesting = true
  }

  initialization {
    hostname = "pangolin-client"

    dns {
      domain  = "inside.madasi.com"
      servers = ["192.168.1.53", "1.1.1.1"]
    }

    ip_config {
      ipv4 {
        address = "192.168.1.46/24"
        gateway = "192.168.1.254"
      }

      ipv6 {
        address = "auto"
      }
    }

    user_account {
      keys = [
        trimspace(file(pathexpand("~/.ssh/id_homelab.pub")))
      ]
    }
  }

  cpu {
    cores = 1
  }

  memory {
    dedicated = 512
  }

  disk {
    datastore_id = "local-lvm"
    size         = 8
  }

  network_interface {
    name   = "eth0"
    bridge = "vmbr0"
  }

  operating_system {
    template_file_id = proxmox_download_file.debian_13_lxc_template.id
    type             = "debian"
  }
}
