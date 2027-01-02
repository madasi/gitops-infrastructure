terraform {
  required_version = ">= 1.13.0"

  required_providers {
    proxmox = {
      source  = "bpg/proxmox"
      version = "~> 0.127.0"
    }
  }
}

provider "proxmox" {
  endpoint  = "https://192.0.2.40:8006/"
  api_token = "opentofu@pve!provisioner=validation-only-placeholder"
  insecure  = true

  ssh {
    agent    = true
    username = "ansible"
  }
}
