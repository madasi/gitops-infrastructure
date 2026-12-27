terraform {
  required_version = ">= 1.13.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.12.0"
    }
    gandi = {
      source  = "go-gandi/gandi"
      version = "~> 2.3.0"
    }
  }
}

provider "google" {
  project = "example-homelab-project"
  region  = "us-central1"
}

provider "gandi" {
  personal_access_token = "validation-only-placeholder"
}
