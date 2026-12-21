# Infrastructure Roadmap

This document outlines the strategic phases of the homelab infrastructure. The goal is to evolve from a manually bootstrapped environment into a fully automated, API-driven private cloud, heavily aligned with CKA principles and enterprise GitOps standards.

## Phase 1: Foundation and GitOps Bootstrap (Current)
Establish the core virtualization platform, secure the network perimeter, and implement declarative continuous delivery.

- [x] High-Availability Git routing and repository scaffolding (GitHub primary + GitLab mirror active; Forgejo planned).
- [x] Architectural documentation (ADRs 0000 through 0014).
- [x] Initial bare-metal Proxmox hypervisor provisioning and Tailscale OOB mesh on `pve-dell01`.
- [x] SOPS + `age` secret encryption for Ansible and encrypted OpenTofu state.
- [ ] Provision remaining Proxmox hypervisors (`pve-acer`, `pve-dell02`) and enroll in Tailscale OOB mesh.
- [ ] Dedicated internal DNS (`inside.madasi.com`) automation and Technitium / AT&T BGW620 fallback DHCP cutover (ADR 0013).
- [ ] Standardized Rocky Linux 9 cloud-init templates (ADR 0011), dedicated `docker-01` VM (ADR 0012), OpenTofu VM orchestration, and `kubeadm` cluster bootstrap (ADR 0014).
- [ ] Argo CD GitOps pipeline with in-cluster SOPS/`age` decryption and ingress/Gateway API implementation (ADR 0014).

## Phase 2: Observability and Incident Communication
Implement comprehensive telemetry, alerting, and out-of-band user communication.

- [ ] Deploy `kube-prometheus-stack` for cluster and hardware metrics.
- [ ] Deploy external Uptime Kuma status page to the GCP ingress node.
- [ ] Configure centralized Postfix SMTP relay for internal alerting.
- [ ] Implement Grafana Loki and Promtail/Vector for centralized, label-based log aggregation.

## Phase 3: Dynamic Automation and IPAM
Replace static configurations with API-driven inventory and centralized address management.

- [ ] **Deploy NetBox:** Spin up NetBox within the Kubernetes cluster to serve as the single source of truth for IPAM and DCIM.
- [ ] **Dynamic Ansible Inventory:** Deprecate the static `inventory.ini` file. Configure Ansible to query the NetBox API dynamically for host execution.
- [ ] **Automated DNS Records:** Integrate Technitium with NetBox or Kubernetes ExternalDNS to automate record creation during workload deployment.

## Phase 4: Storage and High Availability
Prepare the cluster for highly available (HA) stateful workloads and hardware failures.

- [ ] Migrate local-path persistent storage to a clustered storage solution (e.g., Longhorn or Ceph) for stateful pod failover.
- [ ] Implement automated VZDump backup verification testing.
