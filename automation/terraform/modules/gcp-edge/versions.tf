terraform {
  required_version = ">= 1.13.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 8.12.0, < 9.0.0"
    }
    gandi = {
      source  = "go-gandi/gandi"
      version = ">= 2.3.0, < 3.0.0"
    }
  }
}
