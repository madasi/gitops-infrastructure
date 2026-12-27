# ADR 0014: Kubernetes Distribution (`kubeadm`) and Ingress Evaluation

**Date:** 2026-12-21
**Status:** Accepted
**Supersedes:** [ADR 0010](0010-proxmox-standalone-nodes.md) (Kubernetes distribution references to K3s), [ADR 0001](0001-network-topology-ingress-and-external-exposure.md) (sole `ingress-nginx` controller clause)

## Context
Early architecture records referenced **K3s** for the cluster layer ([ADR 0010](0010-proxmox-standalone-nodes.md)) and mandated **`ingress-nginx`** as the sole Kubernetes ingress controller ([ADR 0001](0001-network-topology-ingress-and-external-exposure.md)). As the cluster design evolved to prioritize CKA-aligned operational depth and Rocky Linux 9 standardization ([ADR 0011](0011-guest-vm-os-standardization-rocky-linux-9.md), [ADR 0012](0012-workload-separation-dedicated-docker-vm.md)), two updates were needed to keep the ADR record aligned with current architectural direction:

1. **Cluster bootstrap and operations:** K3s bundles control-plane, networking, and runtime components behind an opinionated single binary, hiding much of the certificate, `etcd`, `containerd`, kubelet, and CNI lifecycle tested in CKA and encountered in standard upstream Kubernetes clusters.
2. **Ingress architecture:** Kubernetes **Gateway API** has matured as the standard successor to the legacy Ingress API, and `ingress-nginx` should no longer be treated as the unexamined sole option before cluster bootstrap.

## Decision
1. **Standardize on `kubeadm` with `containerd`:** The three-node Kubernetes cluster (`k8s-cp01`, `k8s-node01`, `k8s-node02` on dedicated Rocky Linux 9 VMs per ADR 0011 and ADR 0012) will be bootstrapped and managed with upstream **`kubeadm`** rather than K3s. Proxmox hosts remain standalone and unclustered per ADR 0010.
2. **Evaluate Gateway API alongside `ingress-nginx`:** Remove the requirement that `ingress-nginx` be the sole ingress controller. Before deploying public/internal HTTP routing, evaluate Kubernetes **Gateway API** alongside `ingress-nginx` for Authentik ForwardAuth/SSO integration, TLS automation (`cert-manager`), operational overhead, and CKA alignment, then record the final choice in a dedicated ADR. Public exposure continues to route through the GCP `e2-micro` Pangolin reverse tunnel with zero open residential ports (ADR 0001, ADR 0013).
3. **Keep CNI selection open pending a dedicated ADR:** Cluster networking (Calico vs. Cilium, with NetworkPolicy enforcement required) remains an open decision to be formalized in its own ADR before cluster bootstrap after evaluating complexity and RAM footprint on the target hardware.

## Consequences
* **Positive:** Aligns ADR history with ADR 0011, ADR 0012, `README.md`, and `ROADMAP.md`, eliminating the K3s vs. `kubeadm` contradiction.
* **Positive:** Hands-on `kubeadm` operation directly exercises PKI, `etcd`, CNI setup, upgrades, and failure recovery.
* **Positive:** Keeps the ingress layer open to modern Gateway API patterns instead of locking into legacy Ingress prematurely.
* **Negative:** `kubeadm` requires explicit OS prerequisite automation (`overlay`, `br_netfilter`, sysctl, `firewalld`, SELinux, `dnf versionlock`) and manual/automated CNI installation compared to K3s.

## Amendments
* **2026-12-27 - Guest VM OS updated to Rocky Linux 10:** Per the 2026-12-27 amendment to [ADR 0011](0011-guest-vm-os-standardization-rocky-linux-9.md), Kubernetes guest VMs (`k8s-cp01`, `k8s-node01`, `k8s-node02`) are now standardized on **Rocky Linux 10** (requiring `cpu.type = "host"` or `x86-64-v3` on Proxmox).
