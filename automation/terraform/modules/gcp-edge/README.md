# GCP Edge Gateway OpenTofu Module (`gcp-edge`)

Reusable OpenTofu module that provisions an Always Free GCP Compute Engine edge gateway VM (Rocky Linux 10, dual-stack IPv4 + IPv6) inside a dedicated custom VPC alongside declarative Gandi LiveDNS `A` and `AAAA` records.

## Security & Cost Guardrails

- **Always Free defaults:** `e2-micro` in `us-central1`, 30 GiB `pd-standard` boot disk (validated `10..30` GiB), `STANDARD` network tier for IPv4 (200 GiB/month free regional egress), and `PREMIUM` tier default for external IPv6 (matching the GA `google_compute_subnetwork` default; 1 GB/month Always Free egress allowance).
- **Dedicated custom VPC:** Creates an isolated custom-mode VPC (`auto_create_subnetworks = false`) with a dual-stack (`IPV4_IPV6`, `EXTERNAL`) subnetwork without modifying GCP's `default` VPC.
- **Zero GCP IAM identity on the VM:** Deliberately omits `service_account` so the internet-facing edge VM holds no GCP API credentials.
- **Shielded VM & SSH hardening:** Enables Secure Boot, vTPM, and Integrity Monitoring; sets `block-project-ssh-keys = "true"`, `enable-oslogin = "FALSE"`, and `serial-port-enable = "FALSE"`.
- **Firewall posture:**
  - Public ingress (`0.0.0.0/0` and `::/0`) allows only `80/tcp`, `443/tcp`, and `51820/udp` (plus `21820/udp` only when `enable_olm_port = true`).
  - OOB break-glass SSH (`tcp:22`) is restricted to Google Cloud IAP (`35.235.240.0/20`) when `enable_iap_ssh = true`.
  - Direct operator bootstrap SSH (`enable_bootstrap_ssh`) defaults to `false`, accepts IPv4 `/24` to `/32` CIDRs only (rejecting IPv6 mixing and wildcards), and is intended to be disabled once Tailscale SSH (`tag:edge`) is verified.

## Lifecycle Notes

- **Boot disk image refreshes:** `google_compute_instance.edge` ignores upstream changes to `boot_disk[0].initialize_params[0].image` so routine day-2 runs never accidentally destroy and recreate the live gateway VM. Intentional OS family upgrades use `tofu apply -replace=module.gcp_edge.google_compute_instance.edge`.
- **Dual-stack IPv6 behavior:** `enable_ipv6` is a creation-time setting on the subnetwork (clearing `ipv6_access_type` in place fails while the VM remains attached). External IPv6 uses an unreserved ephemeral `ipv6_access_config`, so replacing the VM rotates `AAAA` records (mitigated by `dns_ttl = 300`). Gandi `AAAA` values are normalized via `cidrhost(..., 0)` to canonical RFC 5952 format.

## Usage

See [`automation/terraform/examples/gcp-edge/`](../../examples/gcp-edge/) for a sanitized validation root, or invoke this module from a private environment root stack (such as **Flint Quill**, the private environment companion repository) with client-side post-quantum `age` state encryption and SOPS-managed credentials.
