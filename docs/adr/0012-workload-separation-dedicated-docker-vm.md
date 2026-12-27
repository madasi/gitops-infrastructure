# ADR 0012: Workload Separation — Dedicated Docker VM vs. Kubernetes Cluster

**Date:** 2026-12-09
**Status:** Accepted

## Context
While core homelab platform services and long-lived applications are targeted for declarative deployment on the 3-node `kubeadm` Kubernetes cluster (`k8s-cp01`, `k8s-node01`, `k8s-node02`), running every experimental container or single-service tool through full Kubernetes manifests, PersistentVolumeClaims, and GitOps reconciliation adds unnecessary friction during rapid prototyping. At the same time, installing the Docker daemon or running ad-hoc containers directly on Kubernetes control-plane or worker nodes introduces resource contention, port conflicts, and runtime drift.

## Decision
We will enforce strict workload separation between Kubernetes and standalone container workloads by provisioning a dedicated Rocky Linux 9 virtual machine (**`docker-01`**) for Docker Engine and Docker Compose V2 (`docker compose`).

1. **Dedicated Kubernetes Nodes:** `k8s-cp01` (dedicated control plane on `pve-dell01`, no application workloads), `k8s-node01` (primary worker on `pve-acer`), and `k8s-node02` (secondary worker on `pve-dell02`) run `containerd` exclusively for Kubernetes workloads managed via Argo CD.
2. **Dedicated Docker Host (`docker-01`):** Provisioned on `pve-acer` (allocated `192.168.1.54`) as a standalone Rocky Linux 9 VM for rapid Docker Compose testing, transient sandboxes, and self-hosted utilities that do not warrant full Kubernetes orchestration.
3. **No Co-Mingling:** Kubernetes components are never installed on `docker-01`, and standalone Docker daemons or Compose stacks are never run on Kubernetes cluster nodes.

## Consequences
* **Positive:** Provides a low-friction sandbox to test new container images and Compose stacks in minutes without polluting the `kubeadm` cluster or breaking CKA lab isolation.
* **Positive:** Preserves clean operational boundaries and predictable resource budgets across the Kubernetes control plane and workers.
* **Negative:** Consumes additional memory and disk overhead on `pve-acer` for a separate guest kernel and OS instance.

## Amendments
* **2026-12-27 - Guest VM OS updated to Rocky Linux 10:** Per the 2026-12-27 amendment to [ADR 0011](0011-guest-vm-os-standardization-rocky-linux-9.md), `docker-01` and all Kubernetes guest VMs are now standardized on **Rocky Linux 10** (requiring `cpu.type = "host"` or `x86-64-v3` on Proxmox).
