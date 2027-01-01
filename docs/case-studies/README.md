# Engineering Case Studies

Focused write-ups covering the architectural trade-offs, security boundaries, failure modes, and verification behind this infrastructure repository.

| # | Case Study | Focus |
| :--- | :--- | :--- |
| 01 | [Client-Side Encrypted OpenTofu State and Two-File SOPS Secrets](01-client-side-encrypted-opentofu-state-and-sops.md) | Native OpenTofu AES-GCM + `age` key provider, zero-downtime key rotation, two-file SOPS ownership, and pragmatic remote-backend trade-offs |
| 02 | [Zero-Open-Port Homelab Ingress with Hardened Pangolin on a GCP `e2-micro` Edge Gateway](02-zero-open-port-pangolin-edge-ingress.md) | Outbound-only WireGuard ingress, hardened Rocky Linux 10 edge baseline, digest-pinned Pangolin/Gerbil/Traefik with PQ-preferred TLS 1.3, non-root zero-capability LAN connector, and 1 GiB RAM failure modes |
