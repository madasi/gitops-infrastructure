# Network Architecture & IP Address Management (IPAM)

## DHCP Scopes & Gateway Topology
The homelab uses a split-pool DHCP configuration to prevent IP conflicts while preserving an emergency fallback for residential Wi-Fi clients on the `192.168.1.0/24` subnet.

| Service | Role | Range | Gateway |
| :--- | :--- | :--- | :--- |
| **Technitium (`dns-primary`)** | Primary DNS/DHCP (LXC) | `192.168.1.64` - `192.168.1.199` | `192.168.1.254` |
| **AT&T BGW620 (Fallback)** | Emergency DHCP | `192.168.1.200` - `192.168.1.253` | `192.168.1.254` |
| **Static Pool** | Core Infrastructure | `192.168.1.1` - `192.168.1.63` | `192.168.1.254` |

*Note: Technitium serves the internal `inside.madasi.com` zone and upstream ad-blocking blocklists; `madasi.com` remains external-only (see [ADR 0013](../adr/0013-internal-dns-namespace-and-ip-allocation.md)).*

## Static Infrastructure Reservations
Core infrastructure nodes are assigned static IP addresses in `192.168.1.0/26` (`.1`-`.63`) outside the dynamic DHCP pools:

| Hostname | Role | Host / Guest Type | IP Address | Status |
| :--- | :--- | :--- | :--- | :--- |
| `pve-dell01` | Proxmox Host (Control Plane Host) | Bare Metal (PVE 9.x) | `192.168.1.40` | Active |
| `pve-acer` | Proxmox Host (Heavy Compute Host) | Bare Metal (PVE 9.x) | `192.168.1.41` | Active (bootstrapped; storage setup pending) |
| `pve-dell02` | Proxmox Host (Secondary Worker Host) | Bare Metal (PVE 9.x) | `192.168.1.42` | Planned |
| `pangolin-client` | Reverse Tunnel Connector (Pangolin CLI) | LXC on `pve-dell01` (temporary until `pve-acer` storage is ready) | `192.168.1.46` | Active |
| `k8s-cp01` | Kubernetes Control Plane (Dedicated) | Rocky Linux 10 VM (`pve-dell01`) | `192.168.1.50` | Planned |
| `k8s-node01` | Kubernetes Worker 01 | Rocky Linux 10 VM (`pve-acer`) | `192.168.1.51` | Planned |
| `k8s-node02` | Kubernetes Worker 02 | Rocky Linux 10 VM (`pve-dell02`) | `192.168.1.52` | Planned |
| `dns-primary` | Primary DNS & DHCP (Technitium) | LXC on `pve-dell01` | `192.168.1.53` | Active |
| `docker-01` | Standalone Docker / Compose Host | Rocky Linux 10 VM (`pve-acer`) | `192.168.1.54` | Planned |

## Out-of-Band & Ingress Routing
* **Public Ingress (`*.madasi.com`):** External HTTPS traffic terminates on a dual-stack GCP Free Tier (`e2-micro`) edge gateway running Pangolin, Gerbil, and Traefik (post-quantum-preferred TLS 1.3), tunneling via outbound WireGuard to the dedicated `pangolin-client` LXC (`192.168.1.46`) with zero open residential ports. **Active:** routes directly to configured LAN service targets. **Planned:** route through the internal Kubernetes ingress layer once the `kubeadm` cluster is deployed ([ADR 0014](../adr/0014-kubernetes-distribution-kubeadm-and-ingress-evaluation.md)).
* **Administrative Mesh & Subnet Routing:** Tailscale runs directly on `pve-dell01` (advertising `192.168.1.0/24` with IPv4 and IPv6 forwarding enabled), `pve-acer`, and planned hypervisor nodes, bypassing Kubernetes networking for out-of-band SSH/web management.
* **Mobile DNS:** Technitium (`192.168.1.53`) is configured as the Tailscale global nameserver with **Override Local DNS** enabled, providing ad-blocking and `*.inside.madasi.com` resolution over cellular networks.
