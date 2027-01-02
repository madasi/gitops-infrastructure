# Proxmox Standalone Node OpenTofu Module (`proxmox-homelab`)

Reusable OpenTofu module that manages checksum-pinned template/image downloads and unprivileged-by-default LXC containers on a single standalone Proxmox VE 9.x node (`bpg/proxmox`).

## Security & Operational Defaults

- **Immutable, checksum-pinned downloads:** `download_files` enforces `https://` URLs, exact hexadecimal checksum lengths (64 hex characters for `sha256`, 128 hex characters for `sha512`), and defaults `overwrite = false` / `overwrite_unmanaged = false` so steady-state plans skip upstream HEAD checks if older point releases are retired.
- **Unprivileged LXCs with systemd sandboxing support:** Containers default to `unprivileged = true`, `start_on_boot = true`, and `nesting = true` (required on Proxmox VE 9 / Debian 13 for systemd sandboxing directives such as `ProtectSystem` and `PrivateTmp`).
- **Explicit SSH key and DHCP gateway enforcement:** Input validations and lifecycle preconditions fail closed when no valid single-line SSH public key is supplied or when `ipv4_address = "dhcp"` sets an explicit `ipv4_gateway`. When `ipv4_address = "dhcp"`, the module omits `default_ipv4_gateway` (`gateway = null`) so Proxmox does not reject the configuration.
- **Optional DNS and IPv6 blocks:** `initialization.dns` and `ip_config.ipv6` are rendered dynamically only when configured, preventing spurious diffs on IPv4-only containers or DNS servers that manage their own resolver config.

## Usage

See [`automation/terraform/examples/proxmox-homelab/`](../../examples/proxmox-homelab/) for a sanitized validation root using RFC 5737 addresses, or invoke this module from a private environment root stack (such as **Flint Quill**, a separate private environment companion repository) with client-side post-quantum `age` state encryption and SOPS-managed Proxmox API tokens.
