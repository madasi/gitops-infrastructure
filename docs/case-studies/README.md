# Engineering Case Studies

Focused write-ups covering the architectural trade-offs, security boundaries, failure modes, and verification behind this infrastructure repository.

| # | Case Study | Focus |
| :--- | :--- | :--- |
| 01 | [Client-Side Encrypted OpenTofu State and Two-File SOPS Secrets](01-client-side-encrypted-opentofu-state-and-sops.md) | Native OpenTofu AES-GCM + `age` key provider, zero-downtime key rotation, two-file SOPS ownership, and pragmatic remote-backend trade-offs |
