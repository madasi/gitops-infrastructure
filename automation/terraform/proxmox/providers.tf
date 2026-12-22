terraform {
  required_providers {
    proxmox = {
      source  = "bpg/proxmox"
      version = "~> 0.126.0"
    }
    sops = {
      source  = "carlpett/sops"
      version = "~> 1.4.1"
    }
  }

  encryption {
    key_provider "external" "age" {
      command = ["python3", "../../../scripts/tofu-age-key-provider.py"]
    }

    method "aes_gcm" "default" {
      keys = key_provider.external.age
    }

    state {
      method   = method.aes_gcm.default
      enforced = true
    }
  }
}

# Initialize the SOPS provider
provider "sops" {}

# Read the encrypted variables file from the Ansible inventory directory
data "sops_file" "secrets" {
  source_file = "../../ansible/inventory/group_vars/all/secrets.sops.yaml"
}

# Configure the Proxmox provider using the decrypted SOPS data
provider "proxmox" {
  endpoint  = "https://192.168.1.40:8006/"
  api_token = "${data.sops_file.secrets.data["pve_dell01_api_token_id"]}=${data.sops_file.secrets.data["pve_dell01_api_token_secret"]}"
  insecure  = true # Required because the Proxmox default cert is self-signed

  ssh {
    agent    = true
    username = "ansible"
  }
}
