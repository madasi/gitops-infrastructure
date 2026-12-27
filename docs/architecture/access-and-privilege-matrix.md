# Automation Access & Privilege Traceability Matrix

## Purpose & Anti-Creep Policy

Automation credentials naturally accumulate permissions over time if privileges are added ad hoc to silence errors and never audited again. This document is the authoritative scope registry for every non-human and administrative identity used by Ansible and OpenTofu in this repository.

**Rules for changes:**
1. **No undocumented grants:** Do not add a privilege, API scope, or sudo rule in code without recording **which tool/resource requires it**, **when it was added**, and **under what condition it can be removed** in this matrix in the same PR.
2. **Record explicit denials:** High-blast-radius privileges that were deliberately excluded are listed alongside their revisit criteria so future troubleshooting does not accidentally re-introduce them.
3. **Two-file SOPS boundary:** Human-minted secrets live in `automation/ansible/inventory/group_vars/all/secrets.sops.yaml`; machine-minted secrets written by Ansible live exclusively in `automation/ansible/inventory/group_vars/all/generated.sops.yaml`. Humans do not hand-edit `generated.sops.yaml`.

---

## 1. Proxmox OpenTofu Provisioner (`opentofu@pve!provisioner`)

| Attribute | Value |
| :--- | :--- |
| **Principal** | User `opentofu@pve`, API token `opentofu@pve!provisioner` (`--privsep 1`) |
| **Custom Role** | `TerraformProvisioner` bound on `/` to **both** `-user opentofu@pve` and `-token opentofu@pve!provisioner` |
| **Code Authority** | `automation/ansible/roles/proxmox_tofu_user/defaults/main.yml` |
| **Secret Storage** | `generated.sops.yaml` (automation-managed via `community.sops.sops_encrypt`, `no_log: true`) |
| **Rotation** | Automated via `ansible-playbook playbooks/bootstrap-proxmox-tofu.yaml -e proxmox_tofu_user_rotate_token=true` |

### Granted Privileges

| Privilege | Consumer / Why Needed | Added | Removable If… |
| :--- | :--- | :--- | :--- |
| `Datastore.Allocate` | `bpg/proxmox` — create/delete VM disks, LXC rootfs, and cloud-init/snippet volumes | 2026-12-22 | OpenTofu no longer manages guest disks or snippets |
| `Datastore.AllocateSpace` | `bpg/proxmox` — allocate LVM/qcow2/raw space on `local-lvm` and `local` | 2026-12-22 | OpenTofu no longer allocates guest storage |
| `Datastore.AllocateTemplate` | `bpg/proxmox` — download/manage pinned LXC templates and VM cloud images (`proxmox_download_file`) | 2026-12-22 | Image/template downloads are permanently moved out of OpenTofu |
| `Datastore.Audit` | `bpg/proxmox` — inspect storage pools, free capacity, and existing templates during `tofu plan`/`refresh` | 2026-12-22 | Never while OpenTofu manages Proxmox storage |
| `Pool.Allocate` | `bpg/proxmox` — assign/remove guests in Proxmox resource pools | 2026-12-22 | Resource pools are explicitly ruled out permanently |
| `Pool.Audit` | `bpg/proxmox` — read resource pool membership during plan/refresh | 2026-12-22 | Resource pools are explicitly ruled out permanently |
| `SDN.Use` | `bpg/proxmox` — attach guest NICs to `vmbr0` and future Proxmox SDN bridges/zones | 2026-12-22 | Never while OpenTofu attaches guest NICs |
| `Sys.Audit` | `bpg/proxmox` — inspect Proxmox node status, version, and hardware inventory | 2026-12-22 | Never while OpenTofu targets Proxmox nodes |
| `Sys.Console` | `bpg/proxmox` — required for serial/console device configuration on cloud-init VMs | 2026-12-22 | Serial console devices are removed from VM specs and `bpg/proxmox` drops the requirement |
| `Sys.Modify` | `bpg/proxmox` — required for LXC container `features` (e.g., `nesting = true`) and certain guest host-level options | 2026-12-22 | `bpg/proxmox` no longer requires `Sys.Modify` for unprivileged LXC `nesting` / cloud-init attributes |
| `VM.Allocate` | `bpg/proxmox` — create and destroy VMs and LXC containers | 2026-12-22 | Never while OpenTofu manages guest lifecycle |
| `VM.Audit` | `bpg/proxmox` — read guest configuration and runtime state during `tofu plan`/`refresh` | 2026-12-22 | Never while OpenTofu manages guests |
| `VM.Clone` | `bpg/proxmox` — clone Rocky Linux 10 cloud-init VM templates into Kubernetes and Docker VMs | 2026-12-22 | VMs are no longer provisioned by cloning templates |
| `VM.Config.CDROM` | `bpg/proxmox` — attach/detach cloud-init drives and ISO media on VMs | 2026-12-22 | Cloud-init CD-ROM drives are no longer attached to VMs |
| `VM.Config.CPU` | `bpg/proxmox` — set vCPU cores, sockets, and CPU type on VMs and LXCs | 2026-12-22 | Never while OpenTofu manages guest compute |
| `VM.Config.Cloudinit` | `bpg/proxmox` — configure cloud-init user, SSH keys, IP, and DNS on Rocky Linux 10 VMs | 2026-12-22 | Cloud-init is no longer used for VM bootstrap |
| `VM.Config.Disk` | `bpg/proxmox` — add, resize, and manage VM disks and LXC rootfs mounts | 2026-12-22 | Never while OpenTofu manages guest disks |
| `VM.Config.HWType` | `bpg/proxmox` — configure machine type, QEMU guest agent, SCSI controller, and VGA/serial hardware | 2026-12-22 | Never while OpenTofu manages QEMU VMs |
| `VM.Config.Memory` | `bpg/proxmox` — configure dedicated and balloon memory on VMs and LXCs | 2026-12-22 | Never while OpenTofu manages guest memory |
| `VM.Config.Network` | `bpg/proxmox` — configure guest NICs, bridges, MACs, VLAN tags, and IP configs | 2026-12-22 | Never while OpenTofu manages guest networking |
| `VM.Config.Options` | `bpg/proxmox` — configure `start_on_boot`, boot order, protection flags, descriptions, and tags | 2026-12-22 | Never while OpenTofu manages guest options |
| `VM.GuestAgent.Audit` | `bpg/proxmox` — read-only QEMU guest agent queries for guest IP discovery (Proxmox VE 9 replacement for removed `VM.Monitor`) | 2026-12-22 | Guest IP discovery via QEMU guest agent is no longer used |
| `VM.Migrate` | `bpg/proxmox` — required for certain storage/guest move operations in `bpg/proxmox` | 2026-12-22 | Confirmed unused after multi-node VM provisioning is exercised |
| `VM.PowerMgmt` | `bpg/proxmox` — start, stop, shutdown, and reboot OpenTofu-managed VMs and LXCs | 2026-12-22 | Never while OpenTofu controls guest power state |

### Explicitly Excluded / Denied Privileges

| Privilege / Setting | Why Denied (Blast Radius) | Revisit Condition |
| :--- | :--- | :--- |
| `Administrator` role | Grants unrestricted hypervisor control, user creation, host reboot, and permission escalation; actively revoked by `proxmox_tofu_user` | Never for routine automation |
| `--privsep 0` | Disables API token privilege separation, silently granting the token all user privileges even if token ACLs are narrowed | Never; `--privsep 1` is mandatory |
| `Permissions.Modify` | Allows the token to grant itself `Administrator` or edit arbitrary ACLs (enforced fail-fast by role assertion) | Never |
| `User.Modify`, `Realm.Allocate`, `Realm.AllocateUser`, `Group.Allocate` | Allows creating backdoor Proxmox users/tokens or altering PAM/PVE authentication realms (all four are enforced fail-fast by role assertion) | Never (Ansible over SSH owns `pveum` identity management) |
| `Sys.PowerMgmt` | Allows OpenTofu to shut down or reboot physical Proxmox hypervisors (enforced fail-fast by role assertion) | Never |
| `Sys.AccessNetwork` | Allows mutating Proxmox host bridges, NICs, and host firewall configuration | Only if Proxmox host networking is ever moved from Ansible/manual setup into OpenTofu with an explicit ADR |
| `Sys.Syslog`, `Sys.Incoming`, `Mapping.Modify` | Unneeded host log access, cluster migration ingress, and PCI/USB passthrough mapping changes | Revisit `Mapping.Modify` only if automated GPU/USB passthrough mappings are introduced via OpenTofu |
| `VM.GuestAgent.Unrestricted`, `VM.GuestAgent.FileRead`, `VM.GuestAgent.FileWrite`, `VM.GuestAgent.FileSystemMgmt` | Allows executing arbitrary commands or reading/writing arbitrary files inside guest VMs via the QEMU guest agent (all four are enforced fail-fast by role assertion) | Never for routine OpenTofu provisioning (Ansible over SSH owns guest OS configuration) |

---

## 2. Technitium DNS Automation (`ansible-svc`)

| Attribute | Value |
| :--- | :--- |
| **Principal** | Dedicated non-admin Technitium service user `ansible-svc` + scoped API token |
| **Code Authority** | `automation/ansible/roles/technitium_dns/` and `automation/ansible/roles/dns_records/` |
| **Secret Storage** | `secrets.sops.yaml` (`technitium_api_token`) — human-minted once after `--tags install` because Technitium has no local token-minting CLI |
| **Transport** | HTTPS `:53443` with `validate_certs: true` by default; tokens sent in POST form bodies and `Authorization: Bearer` headers (`no_log: true`), never URL query strings |

### Granted & Excluded Scopes

| Scope | Status | Rationale |
| :--- | :--- | :--- |
| **Zones** (View / Modify) | **Granted** | Required by `dns_records` to ensure `inside.madasi.com` exists and converge managed `A` records |
| **Settings** (View / Modify) | **Granted** | Required by `technitium_dns` to converge upstream forwarders (`1.1.1.1`, `9.9.9.10`, `Udp`) |
| **Administration** (Users / Groups / Permissions / Sessions) | **Denied** | Prevents Ansible DNS runs from creating Technitium admin accounts or modifying permissions |
| **Apps / DHCP / Logs / Cache Flush** | **Denied** | Not managed by current Ansible roles; revisit only if DHCP or Technitium Apps become Ansible-managed |

---

## 3. Tailscale Out-of-Band Mesh (`tag:server` + `tailscale_authkey`)

| Attribute | Value |
| :--- | :--- |
| **Principal** | Reusable, tag-scoped auth key (`tag:server`) for initial node join; authenticated node identity thereafter |
| **Code Authority** | `automation/ansible/roles/tailscale/` and `automation/ansible/inventory/host_vars/pve-dell01.yml` |
| **Secret Storage** | `secrets.sops.yaml` (`tailscale_authkey` + optional encrypted `tailscale_authkey_expires: "YYYY-MM-DD"`) |
| **Lifecycle / Expiry** | Tailscale caps standard auth keys at **90 days**. Already-connected nodes converge day-2 flags via `tailscale set` without needing `tailscale_authkey`; `tailscale_authkey_expires` emits a warning within 14 days of expiry (or once expired) so DR bootstrap rot is caught early. Future upgrade path: Tailscale OAuth clients (`tskey-client-...`) for non-expiring ephemeral key minting once fleet size justifies it. |

### Granted & Excluded Capabilities

| Capability / Flag | Status | Rationale |
| :--- | :--- | :--- |
| `--advertise-tags=tag:server` | **Granted** | Binds infrastructure hosts to least-privilege Tailscale ACL rules in `policy.hujson` |
| `--ssh=true` | **Granted** | Enables Tailscale SSH for out-of-band administrative recovery |
| `--accept-dns=false` | **Granted** | Preserves host/internal DNS ownership (`inside.madasi.com`) without Tailscale overriding `/etc/resolv.conf` |
| `--advertise-routes=192.168.1.0/24` + IPv4/IPv6 forwarding | **Granted on `pve-dell01` only** | Dedicated primary subnet router declared in `inventory/host_vars/pve-dell01.yml`; disabled by default on all other hosts |
| `--accept-routes=true` | **Denied (default `false`)** | Avoids unexpected routing loops or asymmetric paths on LAN infrastructure hosts |
| `--advertise-exit-node` | **Currently disabled (`false`)** | Not enabled during initial baseline; revisit when intentionally configuring a home-VPN / mobile DNS-filtering exit node (with `exit-node-allow-lan-access` as needed) |

---

## 4. Ansible Administrative User (`ansible`)

| Attribute | Value |
| :--- | :--- |
| **Principal** | Local Linux user `ansible` with SSH public-key authentication and password-protected `sudo` (`ansible_become_pass` in `secrets.sops.yaml`) |
| **Code Authority** | `automation/ansible/roles/admin_access/` |
| **Hardening** | Passwordless `sudo` (`NOPASSWD`) is **denied** by default; `PermitRootLogin no` and `PasswordAuthentication no` are enforced via `/etc/ssh/sshd_config.d/99-admin-access-hardening.conf` only after verifying SSH key presence, `sudo` access, and `sshd -t`. |

---

## 5. GitHub Actions CI & GitLab Mirror (`GITHUB_TOKEN` & `GITLAB_MIRROR_TOKEN`)

| Attribute | Value |
| :--- | :--- |
| **Principals** | Ephemeral workflow `GITHUB_TOKEN` (GitHub Actions CI) and scoped GitLab access token `GITLAB_MIRROR_TOKEN` paired with `GITLAB_REPO_URL` (GitHub Actions repository secrets) |
| **Code Authority** | `.github/workflows/ansible-validation.yml` and `.github/workflows/mirror-gitlab.yml` ([ADR 0006](../adr/0006-multi-remote-git-synchronization.md)) |
| **Secret Storage** | GitHub Actions encrypted repository secrets (never committed to Git or SOPS files); checkout steps enforce `persist-credentials: false` |
| **Rotation** | Rotate `GITLAB_MIRROR_TOKEN` in GitLab and update the GitHub Actions repository secret before expiry or immediately upon suspected exposure |

### Granted & Excluded Scopes

| Scope / Setting | Status | Rationale |
| :--- | :--- | :--- |
| `GITHUB_TOKEN` (`contents: read`) | **Granted** | Minimum read-only checkout scope required by CI validation (`ansible-validation.yml`) and mirror checkout (`mirror-gitlab.yml`) |
| `GITLAB_MIRROR_TOKEN` (`write_repository` on target GitLab mirror repo) | **Granted** | Required by `mirror-gitlab.yml` to fast-forward `main` and reachable annotated tags one-way via `git push --follow-tags` |
| `GITHUB_TOKEN` write scopes (`contents: write`, `pull-requests: write`) | **Denied** | CI workflows never mutate the canonical GitHub repository or post automated PR comments (`GITLEAKS_ENABLE_COMMENTS: false`) |
| Force-push (`--force`) or bidirectional mirroring to/from GitLab | **Denied** | Preserves GitHub as the sole canonical source of truth and fails safely on non-fast-forward history |
