# ADR 0013: Internal DNS Namespace (`inside.madasi.com`) and Static IP Allocation

**Date:** 2026-12-09
**Status:** Accepted
**Supersedes:** [ADR 0001](0001-network-topology-ingress-and-external-exposure.md) (Local DNS & Split-Horizon section), [ADR 0005](0005-out-of-band-oob-management-and-administrative-mesh.md) (Technitium IP & Internal Zone section)

## Context
ADR 0001 and ADR 0005 originally specified running Technitium DNS at `192.168.1.45` and resolving both `*.lab.internal` and split-horizon `*.madasi.com` records internally. In practice, maintaining split-horizon DNS for `madasi.com` introduces record duplication between Gandi LiveDNS and Technitium as well as DNS cache stale-state issues when mobile clients roam between home Wi-Fi and cellular Tailscale connections. Additionally, `dns-primary` was provisioned at `192.168.1.53` during automated OpenTofu/Ansible deployment.

## Decision
1. **Dedicated Internal Zone (`inside.madasi.com`):** All internal infrastructure, hypervisors, cluster endpoints, and admin UIs will resolve under the dedicated internal zone `inside.madasi.com` (e.g., `dns-primary.inside.madasi.com`, `pve-dell01.inside.madasi.com`, `k8s-cp01.inside.madasi.com`).
2. **External-Only Apex Domain (`madasi.com`):** Public/family-facing services (`wiki.madasi.com`, `auth.madasi.com`, `status.madasi.com`) will resolve exclusively via public DNS (Gandi LiveDNS -> GCP Pangolin reverse tunnel), eliminating split-horizon DNS overrides on Technitium.
3. **Authoritative Internal Resolver IP:** `dns-primary` (Technitium DNS/DHCP LXC on `pve-dell01`) is standardized at **`192.168.1.53`** and configured as the Tailscale global nameserver with **Override Local DNS** enabled.

## Consequences
* **Positive:** Eliminates split-brain DNS troubleshooting and duplicate zone management across public and internal resolvers.
* **Positive:** Aligns repository documentation and ADRs with the deployed `dns-primary` IP (`192.168.1.53`) and Ansible `dns_records` role configuration.
* **Negative:** Internal administrative URLs use `*.inside.madasi.com` rather than sharing the exact same hostname externally and internally.