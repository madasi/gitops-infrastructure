module "gcp_edge" {
  source = "../../modules/gcp-edge"

  project_id     = "example-homelab-project"
  region         = "us-central1"
  zone           = "us-central1-a"
  instance_name  = "edge-gateway"
  ssh_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleOnlyPlaceholderKey000000000000000 example@edge"
  dns_zone       = "example.com"
  dns_records    = ["edge", "app"]
}
