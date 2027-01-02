# Proxmox Standalone Node OpenTofu Module (`proxmox-homelab`)

Reusable OpenTofu module that manages checksum-pinned template/image downloads and unprivileged-by-default LXC containers on a single standalone Proxmox VE 9.x node (`bpg/proxmox`).

## Security & Operational Defaults

- **Immutable, checksum-pinned downloads:** `download_files` enforces `https://` URLs, 64 to 128 character hexadecimal checksums (`sha256` or `sha512`), and defaults `overwrite = false` / `overwrite_unmanaged = false` so steady-state plans skip upstream HEAD checks if older point releases are retired.
- **Unprivileged LXCs with systemd sandboxing support:** Containers default to `unprivileged = true`, `start_on_boot = true`, and `nesting = true` (required on Proxmox VE 9 / Debian 13 for systemd sandboxing directives such as `ProtectSystem` and `PrivateTmp`).
- **Explicit SSH key enforcement:** Container lifecycle preconditions fail closed when neither `ssh_public_keys` nor `default_ssh_public_keys` supplies at least one public key.
- **Optional DNS and IPv6 blocks:** `initialization.dns` and `ip_config.ipv6` are rendered dynamically only when configured, preventing spurious diffs on IPv4-only containers or DNS servers that manage their own resolver config.

## Usage

See [`automation/terraform/examples/proxmox-homelab/`](../../examples/proxmox-homelab/) for a sanitized validation root using RFC 5737 addresses, or invoke this module from a private environment root stack (such as **Flint Quill**, a separate private environment companion repository) with client-side post-quantum `age` state encryption and SOPS-managed Proxmox API tokens.
