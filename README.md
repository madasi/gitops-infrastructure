# Homelab Infrastructure & GitOps Pipeline

[![Infrastructure Validation](https://github.com/madasi/gitops-infrastructure/actions/workflows/ansible-validation.yml/badge.svg?branch=main)](https://github.com/madasi/gitops-infrastructure/actions/workflows/ansible-validation.yml?query=branch%3Amain)

Declarative Infrastructure as Code (IaC), configuration management, and GitOps documentation for a bare-metal homelab environment aligned with Certified Kubernetes Administrator (CKA) objectives and enterprise DevOps practices.

## Architecture Overview

Consumer laptop hardware is repurposed into independent, unclustered Proxmox VE 9.x hypervisors to avoid Corosync quorum locks during maintenance ([ADR 0010](docs/adr/0010-proxmox-standalone-nodes.md)), hosting dedicated Rocky Linux 10 virtual machines ([ADR 0011](docs/adr/0011-guest-vm-os-standardization-rocky-linux-9.md)) and lightweight infrastructure LXCs.

| Layer | Technology | Current Status |
| :--- | :--- | :--- |
| **Hypervisor** | Proxmox VE 9.x (Standalone Hosts, Debian 13 Trixie) | **Active** (`pve-dell01`, `pve-acer` bootstrapped; `pve-dell02` queued) |
| **Guest VMs** | Rocky Linux 10 (SELinux enforcing, `firewalld`, cloud-init, `cpu.type = "host"` for `x86-64-v3`) | **Planned** (OpenTofu templates) |
| **Provisioning (IaC)** | OpenTofu (`bpg/proxmox`, reusable `gcp-edge` module) | **Active** (`dns-primary` & `pangolin-client` LXCs, GCP edge gateway) |
| **Configuration Management** | Ansible (Roles, SOPS auto-decryption) | **Active** (Proxmox/SSH hardening, Tailscale routing, Technitium DNS, Pangolin edge & site connector) |
| **DNS & DHCP** | Technitium DNS/DHCP (`inside.madasi.com`, `192.168.1.53`) | **Active** (DNS live; DHCP cutover pending) |
| **Out-of-Band Mesh** | Tailscale (`pve-dell01` subnet router for `192.168.1.0/24`; `tag:edge` isolated gateway) | **Active** |
| **Container Workloads** | 3-Node `kubeadm` Cluster (`k8s-cp01` + 2 workers) & Isolated Docker VM (`docker-01`) | **Planned** ([ADR 0012](docs/adr/0012-workload-separation-dedicated-docker-vm.md)) |
| **GitOps & Secrets** | Argo CD + Mozilla SOPS with `age` encryption | **Active** (SOPS/age in Ansible & Tofu); **Planned** (In-cluster Argo CD) |
| **External Ingress & TLS** | GCP `e2-micro` Pangolin Tunnel (Traefik HTTP-01 TLS 1.3), `cert-manager` (Gandi DNS-01), Gateway API / Ingress | **Active** (Pangolin edge gateway & `pangolin-client` LXC routing to LAN services); **Planned** (Kubernetes ingress & `cert-manager`, [ADR 0014](docs/adr/0014-kubernetes-distribution-kubeadm-and-ingress-evaluation.md)) |

## Repository Structure

* `automation/terraform/` - Reusable OpenTofu modules (`modules/proxmox-homelab/`, `modules/gcp-edge/`) and sanitized validation examples (`examples/proxmox-homelab/`, `examples/gcp-edge/`). Live thin root stacks and encrypted `terraform.tfstate` files live in **Flint Quill**, a separate private environment companion repository.
* `automation/ansible/` - Playbooks, roles, and sanitized `inventory/*.example` schemas for host hardening, networking, edge ingress, and cluster bootstrap (see [automation/ansible/README.md](automation/ansible/README.md) for invocation against a private inventory and Molecule testing).
* `docs/adr/` - Architecture Decision Records (`0000`-`0014`) documenting architectural choices, trade-offs, and superseding updates.
* `docs/architecture/` - Hardware inventory, IPAM/network topology, secrets management, privilege traceability matrix, and disaster recovery runbooks.
* `ROADMAP.md` & `docs/case-studies/` - Strategic infrastructure roadmap ([ROADMAP.md](ROADMAP.md)) and engineering case studies ([01: Encrypted OpenTofu State & SOPS](docs/case-studies/01-client-side-encrypted-opentofu-state-and-sops.md), [02: Zero-Open-Port Pangolin Edge Ingress](docs/case-studies/02-zero-open-port-pangolin-edge-ingress.md)).
* `.github/workflows/` - Read-only CI validation pipelines.

## Continuous Integration

GitHub Actions validates every pull request and push to `main` using read-only checks (CI never deploys infrastructure or decrypts SOPS secrets):
* Secret scanning (Gitleaks), forbidden key/backup-state filename denylist, fail-closed SOPS ciphertext and encrypted OpenTofu state verification (`--allow-empty`), and script unit tests
* YAML linting (`yamllint`), Ansible syntax checks, and strict `ansible-lint`
* OpenTofu formatting (`tofu fmt -check`), validation (`tofu validate`), `tflint`, and `trivy config` security scanning

## Deployment & Evolution Pipeline

1. **Hypervisor Baseline (Active):** Proxmox VE 9.x installed on standalone nodes (`pve-dell01`, `pve-acer` bootstrapped; `pve-dell02` queued) with lid-close suspend disabled, Tailscale OOB mesh configured, and least-privilege OpenTofu API credentials provisioned.
2. **Core Network Services & Edge Ingress (Active):** OpenTofu and Ansible deploy `dns-primary` (`192.168.1.53`) running Technitium DNS for `inside.madasi.com` (DHCP cutover from the AT&T gateway queued), alongside the dual-stack GCP `e2-micro` Pangolin edge gateway and outbound-only `pangolin-client` LXC (`192.168.1.46`) for zero-open-port external access.
3. **Compute & Container Platforms (Next):** OpenTofu provisions Rocky Linux 10 VMs for the dedicated `kubeadm` control plane (`k8s-cp01`), two worker nodes (`k8s-node01`, `k8s-node02`), and an isolated standalone Docker Compose host (`docker-01`).
4. **GitOps Continuous Delivery (Planned):** Argo CD bootstraps onto the `kubeadm` cluster with SOPS/`age` decryption to reconcile platform operators, observability (`kube-prometheus-stack`), and family services (Authentik, Outline).
