# ADR 0011: Guest VM OS Standardization (Rocky Linux 9)

**Date:** 2026-12-09
**Status:** Accepted (Amended 2026-12-27: Rocky Linux 10)

## Context
Initial planning documents and bootstrap templates evaluated Debian 12 cloud images for virtual machines to match the underlying Proxmox VE 8.x (Debian Bookworm) hypervisor host OS. However, this repository serves as both a CKA study environment and a professional DevOps/Platform Engineering portfolio showcasing enterprise Linux administration. Enterprise infrastructure and production Kubernetes environments heavily favor the RHEL ecosystem, including SELinux enforcement, `firewalld`, and `dnf` package management.

## Decision
We will standardize all Proxmox VE **guest virtual machines** (`k8s-cp01`, `k8s-node01`, `k8s-node02`, and `docker-01`) on **Rocky Linux 9** using official generic cloud-init images (`Rocky-9-GenericCloud-Base`), provisioned declaratively via OpenTofu (`bpg/proxmox`).

1. **Hypervisor & LXC Boundary:** Bare-metal Proxmox VE 8.x hosts (`pve-dell01`, `pve-acer`, `pve-dell02`) remain on Debian Bookworm (`apt`), and lightweight infrastructure LXC containers (`dns-primary`, `pangolin-client`) continue using Debian templates where appropriate.
2. **Enterprise Security Baseline:** Guest VMs will run with SELinux in `enforcing` mode and explicit `firewalld` rules rather than disabling host-level security controls.
3. **Package Pinning:** Kubernetes binaries (`kubeadm`, `kubelet`, `kubectl`) on Rocky Linux 9 nodes will be pinned via `dnf versionlock`.

## Consequences
* **Positive:** Builds direct operational fluency in RHEL-compatible systems, SELinux troubleshooting, and `firewalld` zone/port rules alongside Kubernetes administration.
* **Positive:** Aligns repository automation (Ansible roles, OpenTofu cloud-init templates) with enterprise Linux standards expected in senior infrastructure and platform engineering roles.
* **Negative:** Introduces a deliberate OS split between Proxmox hypervisor/LXC management (`apt`/Debian) and guest VM configuration (`dnf`/Rocky Linux 9), requiring OS-scoped Ansible roles.

## Amendments
* **2026-12-22 — Hypervisor OS updated to Proxmox VE 9.x (Debian 13 `trixie`):** Proxmox VE 8 reached end-of-life in August 2026, and live hypervisor hosts run **Proxmox VE 9.x on Debian 13 (`trixie`)** (with Debian 13 targeted for new Debian LXC templates). The core decision of this ADR—standardizing all Proxmox guest virtual machines on **Rocky Linux 9**—remains unchanged.
* **2026-12-27 - Guest VM OS updated to Rocky Linux 10:** Zero Rocky Linux 9 VMs were ever provisioned. Rocky Linux 9 leaves Active Support on May 31, 2027 (EOL May 31, 2032), whereas **Rocky Linux 10** provides Active Support through May 31, 2030 (EOL May 31, 2035). All guest virtual machines (`k8s-cp01`, `k8s-node01`, `k8s-node02`, `docker-01`) are now standardized on **Rocky Linux 10** (`Rocky-10-GenericCloud-Base` on Proxmox; `rocky-linux-cloud/rocky-linux-10` on GCP where applicable), retaining SELinux `enforcing`, `firewalld`, and `dnf versionlock`. Because Rocky Linux 10 requires the `x86-64-v3` CPU microarchitecture, Proxmox VM definitions must configure `cpu.type = "host"` (or `x86-64-v3`) instead of the default `x86-64-v2-AES`; `pve-dell01` was verified live to support `x86-64-v3`, and remaining hypervisors (`pve-dell02`, `pve-acer`) will be confirmed during bring-up. Official signed EL10 repositories for Docker Engine, Tailscale, and Kubernetes (`pkgs.k8s.io`) were verified reachable (`HTTP 200`), and the `admin_access` and `tailscale` Ansible roles passed Molecule verification (`converge`, `idempotence`, `--check --diff`) on `geerlingguy/docker-rockylinux10-ansible`.
