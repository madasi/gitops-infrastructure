module "proxmox_node" {
  source = "../../modules/proxmox-homelab"

  node_name            = "pve-node01"
  default_ipv4_gateway = "192.0.2.1"
  default_ssh_public_keys = [
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleOnlyPlaceholderKey000000000000000 example@proxmox"
  ]

  download_files = {
    debian_13_lxc_template = {
      content_type       = "vztmpl"
      datastore_id       = "local"
      url                = "https://download.proxmox.com/images/system/debian-13-standard_13.6-1_amd64.tar.zst"
      checksum           = "4c0c27ca6ceab5ef0b84db57825a00f26157ef1854bafe97297813e1cbe8ecb8cc9c453cab6b3b0efe1ba193a50c47ece1e41d950e411b8730b835b71e9e754b"
      checksum_algorithm = "sha512"
    }
  }

  containers = {
    dns_primary = {
      vm_id        = 153
      hostname     = "dns-primary"
      description  = "Example Primary DNS Server - Managed by OpenTofu"
      ipv4_address = "192.0.2.53/24"
      template_key = "debian_13_lxc_template"
    }

    site_connector = {
      vm_id        = 146
      hostname     = "site-connector"
      description  = "Example Site Connector - Managed by OpenTofu"
      ipv4_address = "192.0.2.46/24"
      ipv6_address = "auto"
      dns_domain   = "inside.example.com"
      dns_servers  = ["192.0.2.53", "1.1.1.1"]
      template_key = "debian_13_lxc_template"
    }

    custom_template_dhcp = {
      vm_id            = 147
      hostname         = "app-sandbox"
      description      = "Example DHCP Container Using Pre-existing Template - Managed by OpenTofu"
      ipv4_address     = "dhcp"
      template_file_id = "local:vztmpl/example-custom_13.6-1_amd64.tar.zst"
    }
  }
}
