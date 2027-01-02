# Infrastructure Roadmap

This document outlines the strategic phases of the homelab infrastructure. The goal is to evolve from a manually bootstrapped environment into a fully automated, API-driven private cloud, heavily aligned with CKA principles and enterprise GitOps standards.

## Phase 1: Foundation and GitOps Bootstrap (Current)
Establish the core virtualization platform, secure the network perimeter, and implement declarative continuous delivery.

- [x] High-Availability Git routing and repository scaffolding (GitHub primary + GitLab mirror active; Forgejo planned).
- [x] Architectural documentation (ADRs 0000 through 0014) and automation privilege traceability matrix (`docs/architecture/access-and-privilege-matrix.md`).
- [x] Initial bare-metal Proxmox VE 9.x (Debian 13 `trixie`) hypervisor baseline, deb822 no-subscription APT repos, and Tailscale OOB mesh on `pve-dell01`.
- [x] SOPS + `age` two-file secret management (`secrets.sops.yaml` vs. `generated.sops.yaml`), client-side AES-GCM encrypted OpenTofu state, and least-privilege `--privsep 1` Proxmox API provisioning.
- [x] Migrate live Proxmox OpenTofu state (`modules/proxmox-homelab/` Pattern A) and LAN Ansible inventory/SOPS files into **Flint Quill**, a separate private environment companion repository, leaving sanitized `*.example` templates in this public repo.
- [x] Modular Ansible capability roles (`admin_access`, `proxmox_host`, `technitium_dns`, `dns_records`, `tailscale`, `proxmox_tofu_user`, `edge_host`, `docker_engine`, `pangolin_server`, `pangolin_client`) validated by Docker Molecule suites behind a single merge-blocking CI gate (`Required CI Checks Passed`).
- [ ] Provision remaining standalone Proxmox VE 9.x hypervisors (`pve-acer`, `pve-dell02`), harden via Ansible, enroll in Tailscale OOB mesh (verifying Tailscale SSH ACL rules for `tag:server` on each added node), and mint scoped OpenTofu tokens.
- [x] Migrate `dns-primary` LXC to OpenTofu-managed Debian 13 (`trixie`) template ownership (`proxmox_download_file`) and verify `inside.madasi.com` DNS automation (ADR 0013; live VMID `153` rebuilt on Debian 13 with steady-state `tofu plan` reporting no changes).
- [ ] Cut over residential DHCP clients from the AT&T BGW620 gateway to Technitium DNS/DHCP (ADR 0013).
- [x] Provision dedicated `pangolin-client` LXC (`192.168.1.46`, VMID `146` on `pve-dell01`; hardened `pangolin_client` role with checksum-pinned `fosrl/cli` `0.25.0`, outbound WireGuard tunnel active to the GCP Pangolin gateway; ADR 0013).
- [ ] Build standardized Rocky Linux 10 cloud-init VM templates (ADR 0011, `cpu.type = "host"` for `x86-64-v3`) and provision `k8s-cp01`, `k8s-node01`, `k8s-node02`, and isolated `docker-01` via OpenTofu (ADR 0012).
- [ ] Bootstrap 3-node `kubeadm` cluster (keeping `k8s-cp01` tainted), select a `NetworkPolicy`-capable CNI via ADR (Calico vs. Cilium), evaluate Gateway API vs. `ingress-nginx`, and bootstrap Argo CD with in-cluster `helm-secrets-age-key` SOPS decryption (ADR 0014).

## Phase 2: Observability, Core Services, and Incident Communication
Implement comprehensive telemetry, core household services, alerting, and out-of-band status communication.

- [ ] Deploy core platform and household services (Authentik SSO, self-hosted family wiki, and Uptime Kuma monitoring).
- [ ] Deploy `kube-prometheus-stack` for cluster and hardware metrics.
- [ ] Deploy external Uptime Kuma status page to the GCP ingress node and wire Alertmanager webhooks.
- [ ] Configure centralized Postfix SMTP relay for internal alerting.
- [ ] Implement Grafana Loki with Grafana Alloy or Vector for centralized, label-based log aggregation.

## Phase 3: Dynamic Automation and IPAM
Replace static configurations with API-driven inventory and centralized address management.

- [ ] **Deploy NetBox:** Spin up NetBox within the Kubernetes cluster to serve as the single source of truth for IPAM and DCIM.
- [ ] **Dynamic Ansible Inventory:** Deprecate the static `inventory.ini` file. Configure Ansible to query the NetBox API dynamically for host execution.
- [ ] **Automated DNS Records:** Integrate Technitium with NetBox or Kubernetes ExternalDNS to automate record creation during workload deployment.

## Phase 4: Storage and High Availability
Prepare the cluster for highly available (HA) stateful workloads and hardware failures.

- [ ] Migrate local-path persistent storage to a clustered storage solution (e.g., Longhorn or Ceph) for stateful pod failover.
- [ ] Implement automated VZDump backup verification and recurring restore testing.
