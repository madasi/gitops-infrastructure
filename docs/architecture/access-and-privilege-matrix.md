# Automation Access & Privilege Traceability Matrix

## Purpose & Anti-Creep Policy

Automation credentials naturally accumulate permissions over time if privileges are added ad hoc to silence errors and never audited again. This document is the authoritative scope registry for every non-human and administrative identity used by Ansible and OpenTofu in this repository.

**Rules for changes:**
1. **No undocumented grants:** Do not add a privilege, API scope, or sudo rule in code without recording **which tool/resource requires it**, **when it was added**, and **under what condition it can be removed** in this matrix in the same PR.
2. **Record explicit denials:** High-blast-radius privileges that were deliberately excluded are listed alongside their revisit criteria so future troubleshooting does not accidentally re-introduce them.
3. **Two-file SOPS boundary (stored in Flint Quill):** Live encrypted files reside in **Flint Quill**, a separate private environment companion repository. Human-minted secrets live in group-scoped `secrets.sops.yaml` files (`homelab/`, `dns_servers/`, `edge_hosts/`, `pangolin_clients/`); machine-minted Proxmox API tokens written by Ansible live exclusively in `ansible/inventory/group_vars/proxmox_hosts/generated.sops.yaml` so `edge_hosts` and `lxc_hosts` never inherit Proxmox credentials. Humans do not hand-edit `generated.sops.yaml`.

---

## 1. Proxmox OpenTofu Provisioner (`opentofu@pve!provisioner`)

| Attribute | Value |
| :--- | :--- |
| **Principal** | User `opentofu@pve`, API token `opentofu@pve!provisioner` (`--privsep 1`) |
| **Custom Role** | `TerraformProvisioner` bound on `/` to **both** `-user opentofu@pve` and `-token opentofu@pve!provisioner` |
| **Code Authority** | `automation/ansible/roles/proxmox_tofu_user/defaults/main.yml` |
| **Secret Storage** | `ansible/inventory/group_vars/proxmox_hosts/generated.sops.yaml` in **Flint Quill** (automation-managed via `community.sops.sops_encrypt`, `no_log: true`) |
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
| **Secret Storage** | `ansible/inventory/group_vars/dns_servers/secrets.sops.yaml` in **Flint Quill** (`technitium_api_token`, human-minted once after `--tags install` because Technitium has no local token-minting CLI) |
| **Transport** | HTTPS `:53443` with `validate_certs: true` by default; tokens sent in POST form bodies and `Authorization: Bearer` headers (`no_log: true`), never URL query strings |

### Granted & Excluded Scopes

| Scope | Status | Rationale |
| :--- | :--- | :--- |
| **Zones** (View / Modify) | **Granted** | Required by `dns_records` to ensure `inside.madasi.com` exists and converge managed `A` records |
| **Settings** (View / Modify) | **Granted** | Required by `technitium_dns` to converge upstream forwarders (`1.1.1.1`, `9.9.9.10`, `Udp`) |
| **Administration** (Users / Groups / Permissions / Sessions) | **Denied** | Prevents Ansible DNS runs from creating Technitium admin accounts or modifying permissions |
| **Apps / DHCP / Logs / Cache Flush** | **Denied** | Not managed by current Ansible roles; revisit only if DHCP or Technitium Apps become Ansible-managed |

---

## 3. Tailscale Out-of-Band Mesh (`tag:server`, `tag:edge`, and `tailscale_authkey`)

| Attribute | Value |
| :--- | :--- |
| **Principal** | Reusable, tag-scoped auth key (`tag:server`) for internal node join; single-use, non-reusable, tag-scoped auth key (`tag:edge`) for public edge gateway join; authenticated node identity thereafter |
| **Code Authority** | `automation/ansible/roles/tailscale/` and private `host_vars/` in **Flint Quill** (schema: `inventory/host_vars/pve-node01.yml.example`) |
| **Secret Storage** | `ansible/inventory/group_vars/homelab/secrets.sops.yaml` in **Flint Quill** (`tailscale_authkey` + optional encrypted `tailscale_authkey_expires: "YYYY-MM-DD"`) |
| **Lifecycle / Expiry** | Tailscale caps standard auth keys at **90 days**. Already-connected nodes converge day-2 flags via `tailscale set` without needing `tailscale_authkey`; `tailscale_authkey_expires` emits a warning within 14 days of expiry (or once expired) so DR bootstrap rot is caught early. Future upgrade path: Tailscale OAuth clients (`tskey-client-...`) for non-expiring ephemeral key minting once fleet size justifies it. |

### Granted & Excluded Capabilities

| Capability / Flag | Status | Rationale |
| :--- | :--- | :--- |
| `--advertise-tags=tag:server` | **Granted (internal hosts)** | Binds internal infrastructure hosts to least-privilege Tailscale ACL rules in `policy.hujson` |
| `--advertise-tags=tag:edge` | **Granted (edge gateway only)** | Single-use non-reusable join key. Live `policy.hujson` grants `autogroup:admin` inbound `tcp:22` and Tailscale SSH for `ansible` only, with zero outbound grants to `192.168.1.0/24` or `tag:server` and no `autoApprovers` routes |
| `--ssh=true` | **Granted** | Enables Tailscale SSH for out-of-band administrative recovery |
| `--accept-dns=false` | **Granted** | Preserves host/internal DNS ownership (`inside.madasi.com`) without Tailscale overriding `/etc/resolv.conf` |
| `--advertise-routes=192.168.1.0/24` + IPv4/IPv6 forwarding | **Granted on `pve-dell01` only** | Dedicated primary subnet router declared in private `host_vars/pve-dell01.yml` (**Flint Quill**); disabled by default on all other hosts |
| `--accept-routes=true` | **Denied (default `false`)** | Avoids unexpected routing loops or asymmetric paths on LAN infrastructure hosts |
| `--advertise-exit-node` | **Currently disabled (`false`)** | Not enabled during initial baseline; revisit when intentionally configuring a home-VPN / mobile DNS-filtering exit node (with `exit-node-allow-lan-access` as needed) |

---

## 4. Ansible Administrative User (`ansible`)

| Attribute | Value |
| :--- | :--- |
| **Principal** | Local Linux user `ansible` with SSH public-key authentication and password-protected `sudo` (`ansible_become_pass` in group-scoped `secrets.sops.yaml` inside **Flint Quill**: `homelab/` vs. `edge_hosts/`) |
| **Code Authority** | `automation/ansible/roles/admin_access/` |
| **Hardening** | Passwordless `sudo` (`NOPASSWD`) is **denied** by default; `/etc/sudoers.d/zz-admin-access-<user>` enforces explicit `PASSWD: ALL` (defeating cloud-agent `NOPASSWD` drop-ins such as `google_sudoers` under `sudoers(5)` last-match-wins evaluation), and `PermitRootLogin no` / `PasswordAuthentication no` are enforced via `/etc/ssh/sshd_config.d/10-admin-access-hardening.conf` only after verifying SSH key presence, `sudo` access, and `sshd -t`. Cloud edge hosts use a dedicated `id_edge` SSH keypair isolated from LAN `id_homelab` with `IdentitiesOnly=yes`. |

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

---

## 6. GCP OpenTofu Service Account (`tofu-homelab`)

| Attribute | Value |
| :--- | :--- |
| **Principal** | Dedicated GCP service account `tofu-homelab` (project-scoped JSON key) |
| **Code Authority** | `automation/terraform/modules/gcp-edge/` (invoked from private environment root stacks) |
| **Secret Storage** | Encrypted with post-quantum `age` in a dedicated SOPS secret file inside **Flint Quill** (the private environment companion repository), isolated from Ansible `group_vars/all/` |
| **Rotation** | Rotate on suspected exposure or annual review via `gcloud iam service-accounts keys create` and `delete` |

### Granted & Excluded Scopes

| Role / Capability | Status | Rationale |
| :--- | :--- | :--- |
| `roles/compute.instanceAdmin.v1` | **Granted** | Required by `google_compute_instance` and boot disk lifecycle management |
| `roles/compute.networkAdmin` | **Granted** | Required by `google_compute_network`, `google_compute_subnetwork`, and `google_compute_address` |
| `roles/compute.securityAdmin` | **Granted** | Required by `google_compute_firewall` rules (`80/443/tcp`, `51820/udp`, IAP SSH, optional bootstrap SSH) |
| `roles/owner`, `roles/editor`, Billing, IAM Admin | **Denied** | Prevents OpenTofu from modifying billing, project-level IAM policies, or unrelated GCP services |
| Default Compute Engine SA attached to edge VM | **Denied** | `google_compute_instance.edge` deliberately omits `service_account` so the internet-facing VM holds zero GCP API credentials |

---

## 7. Gandi LiveDNS Personal Access Token

| Attribute | Value |
| :--- | :--- |
| **Principal** | Domain-scoped Gandi Personal Access Token (PAT) |
| **Code Authority** | `automation/terraform/modules/gcp-edge/` (`gandi_livedns_record` resources) |
| **Secret Storage** | Encrypted with post-quantum `age` in a dedicated SOPS secret file inside **Flint Quill** (the private environment companion repository); never placed on the edge VM (Traefik uses HTTP-01 challenges) |
| **Rotation** | Annual max-expiry token rotation via Gandi User Settings -> Personal Access Tokens |

### Granted & Excluded Scopes

| Permission | Status | Rationale |
| :--- | :--- | :--- |
| **Manage domain name technical configurations** (single target public domain) | **Granted** | Required by `go-gandi/gandi` to manage `A` and `AAAA` LiveDNS records for the edge gateway and proxied public apps |
| Billing, renewals, domain transfers, other domains | **Denied** | Limits blast radius strictly to DNS records of the single managed public domain |
| Domain ownership verification record checkbox | **Denied** | Unneeded subset; LiveDNS technical configuration already covers `A`/`AAAA` CRUD |

---

## 8. Edge Docker Engine & Pangolin Server (`docker_engine` / `pangolin_server`)

| Attribute | Value |
| :--- | :--- |
| **Principals & Runtime** | Host `docker.service` (installed from the official signed EL 10 Docker CE repository with pinned GPG key SHA-256), root-managed Compose v2 stack under `/opt/pangolin/` (`pangolin`, `gerbil`, `traefik`), and optional host-only `pangolin-geoip-update.timer` / `pangolin-geoip-update.service` (`PrivateTmp=true`, `NoNewPrivileges=true`) |
| **Code Authority** | `automation/ansible/roles/docker_engine/`, `automation/ansible/roles/pangolin_server/`, and `automation/ansible/playbooks/deploy-pangolin-edge.yaml` |
| **Secret Storage** | `pangolin_server_secret`, `pangolin_acme_email`, and optional MaxMind GeoLite2 credentials (`pangolin_server_geoip_account_id`, `pangolin_server_geoip_license_key`) encrypted in the private environment companion repository's `edge_hosts` SOPS file (`no_log: true`; rendered `config.yml`, `traefik_config.yml`, and host-only `/opt/pangolin/config/geoip-updater/netrc` at mode `0600`, with `netrc` never mounted into any container) |
| **Rotation** | Rotating `pangolin_server_secret` after first startup requires stopping and removing `pangolin` (`docker compose rm -sf pangolin`), backing up `config/pangolin/db/`, running `pangctl rotate-server-secret` via a one-shot `docker compose run --rm --no-deps --env-file` backed by a `0700` RAM-only `tmpfs` directory, updating SOPS interactively (never via `sops set` CLI argv), and re-running the playbook with `-e pangolin_server_confirm_secret_rotated=true` so SELinux `:Z` MCS labels are freshly applied on recreate. To rotate MaxMind GeoLite2 credentials on an already-enabled edition set, revoke/mint the key in MaxMind's portal, update SOPS interactively, and re-run `playbooks/deploy-pangolin-edge.yaml --tags geoip` (which re-renders `netrc` and runs `pangolin-geoip-update.sh --no-reload` to verify auth immediately). |

### Granted Capabilities & Explicit Denials

| Capability / Setting | Status | Rationale |
| :--- | :--- | :--- |
| `selinux-enabled: true` in `/etc/docker/daemon.json` | **Granted** | Enforces `container_t` confinement and per-container MCS `:Z` isolation on SELinux-enforcing EL 10 hosts rather than leaving containers in `spc_t` |
| `cap_drop: [ALL]` on all three services with minimal `cap_add` (`NET_ADMIN` on `gerbil`, `NET_BIND_SERVICE` on `traefik`, none on `pangolin`) | **Granted** | Grants only WireGuard interface management to `gerbil` and privileged port binding (`:80`/`:443`) to `traefik` inside `gerbil`'s network namespace |
| `CAP_SYS_MODULE` on `gerbil` | **Denied** | Host preloads the `wireguard` kernel module via `/etc/modules-load.d/wireguard.conf` and `modprobe`, eliminating container-driven kernel module loading |
| Split SELinux `:Z` volume mounts (`config/pangolin`, `config/gerbil`, `config/letsencrypt`, `config/traefik:ro,Z`, `config/traefik-plugins:ro,Z`) | **Granted** | Isolates per-container data under enforcing SELinux without MCS label collisions; Traefik config and verified Badger plugin source are mounted read-only |
| `deploy.resources.limits.pids` (`256` `pangolin`, `256` `traefik`, `128` `gerbil`), `@sha256:` pinned multi-arch image digests, and SHA-256-verified Badger `v1.7.0` `localPlugins` | **Granted** | Bounds fork/goroutine exhaustion and eliminates mutable image tags and unverified runtime plugin downloads |
| `ip6tables: true` + private IPv6 ULA `/64` Compose bridge | **Granted** | Preserves real IPv6 client source addresses and supports dual-stack WireGuard (`51820/udp`) |
| `docker_engine_users: []` (`docker` group membership, converged exactly via `gpasswd -M`) | **Denied** | Membership in the `docker` group is root-equivalent and would bypass explicit `PASSWD: ALL` sudoers controls; unauthorized members are revoked |
| Traefik `serversTransport.insecureSkipVerify`, `allowEncodedSlash`, `allowEncodedQuestionMark` | **Denied (`false`)** | Fails closed on upstream TLS verification and preserves Traefik v3 encoded-path defenses (all overridable via role variables if an app requires an exception) |
| Traefik `readTimeout: "60s"`, `aliasHeadersStrategy: "reject"`, `core.strictTLSOptions: true`, post-quantum-preferred TLS 1.3 (`VersionTLS13`, `X25519MLKEM768`/`SecP256r1MLKEM768`/`SecP384r1MLKEM1024` with `X25519`/`CurveP256` fallback for non-PQ TLS 1.3 mobile apps; zero TLS 1.2), permanent HTTPS redirect, HSTS (`stsSeconds: 31536000`, `stsIncludeSubdomains: false`), and loopback-only `ping` (`127.0.0.1:8082`) | **Granted** | Mitigates Slowloris OOM on the 192 MiB `traefik` cap, blocks aliased header spoofing and TLS 1.2 downgrade handshakes (failing closed on conflicting TLS options while allowing classical TLS 1.3 fallback for mobile apps lacking ML-KEM yet), enforces HTTPS on the dashboard domain, and removes `/ping` from public `:80` |
| Pangolin `flags.disable_user_create_org` | **Granted (`true`)** | Prevents invited non-admin users from creating separate Pangolin organizations |
| Pangolin `flags.enable_integration_api` | **Denied (`false`)** | Reduces exposed API surface and key-management overhead until declarative Blueprints are justified |
| Traefik `api.insecure` and `api.dashboard` | **Denied (`false`)** | Prevents exposing the unauthenticated Traefik control API or dashboard |
| Pangolin and Traefik anonymous telemetry (`anonymous_usage`, `sendAnonymousUsage`, `checkNewVersion`) | **Denied (`false`)** | Keeps edge gateway runtime free of outbound usage telemetry |
| Gandi LiveDNS PAT on the edge host | **Denied** | Traefik uses HTTP-01 challenges on `:80`, so DNS write credentials never reside on the internet-facing VM |
| Optional MaxMind GeoLite2 updater credentials (`config/geoip-updater/netrc`, `0600`, `root:root`, `no_log: true`) + weekly `pangolin-geoip-update.timer` | **Granted (opt-in, host-only)** | Fetches official SHA-256-verified `GeoLite2-Country` (~9 MB; optional future `GeoLite2-ASN` opt-in) via `curl --netrc-file` with zero CLI `argv` exposure and zero extra always-on container; credentials are never mounted into any container and only `./config/geoip:/geoip:ro,Z` is mounted read-only into `pangolin` |
| Unverified third-party GeoIP mirrors and `GeoLite2-City` (~70 MB) | **Denied** | Avoids unverified supply chains, license-term drift, and unnecessary memory/I/O overhead on the 1 GiB RAM `e2-micro` edge VM |

> **Operational note (`service:gerbil` network-namespace coupling):** Because `traefik` uses `network_mode: "service:gerbil"`, `depends_on.gerbil.restart: true` cascades Compose-initiated `gerbil` restarts/updates to `traefik`. However, out-of-band `docker restart gerbil` or manual container replacement outside Compose still detaches `traefik` from the live network namespace until `traefik` is also recreated (`docker compose -f /opt/pangolin/docker-compose.yml up -d --force-recreate traefik`).

---

## 9. Pangolin Site Connector (`pangolin_client`)

| Attribute | Value |
| :--- | :--- |
| **Principals & Runtime** | Dedicated non-root system user `pangolin-site` (`/usr/sbin/nologin`, `StateDirectory=pangolin-site` mode `0700`) running checksum-pinned `fosrl/cli` `0.25.0` (`pangolin up site`) under `pangolin-site.service` on Debian 13 LXC `pangolin-client` (`192.168.1.46`) |
| **Code Authority** | `automation/ansible/roles/pangolin_client/` and `automation/ansible/playbooks/deploy-pangolin-client.yaml` |
| **Secret Storage** | `pangolin_client_site_id` and `pangolin_client_site_secret` encrypted in the private environment companion repository (**Flint Quill**) SOPS inventory (`no_log: true`), rendered to root-only `/etc/pangolin-site/pangolin-site.env` (`0600`, `root:root`) and injected via systemd `EnvironmentFile`. On startup, `fosrl/cli` also persists runtime site config to `/var/lib/pangolin-site/.config/pangolin/site.json` inside `StateDirectory=pangolin-site` (`0700`, `UMask=0077`, producing `0600` owned by `pangolin-site`). |
| **Rotation** | Rotate or regenerate site credentials in the Pangolin dashboard, update the encrypted `pangolin_clients` SOPS file interactively (never via CLI argv), and re-run `ansible-playbook playbooks/deploy-pangolin-client.yaml` to re-render the `0600` `EnvironmentFile` and restart `pangolin-site.service` |

### Granted Capabilities & Explicit Denials

| Capability / Setting | Status | Rationale |
| :--- | :--- | :--- |
| Checksum-pinned static `fosrl/cli` `0.25.0` binary (`/usr/local/bin/pangolin`, `0755`, `root:root`) | **Granted** | Verifies downloaded binary integrity via exact 64-hex SHA-256 digest before installation and avoids shell installer scripts or nested Docker inside an LXC |
| Outbound `https://` WebSocket + userspace WireGuard tunnel to the edge gateway | **Granted** | Establishes outbound-only connectivity from the LAN site connector to the public Pangolin gateway with zero residential port forwarding |
| Root-only `0600` `EnvironmentFile` (`/etc/pangolin-site/pangolin-site.env`) + `0700` `StateDirectory` | **Granted** | Systemd loads credentials as PID 1 and passes them only via process environment; the non-root `pangolin-site` process cannot read the env file on disk and zero secrets appear in CLI `argv`. `fosrl/cli` persists runtime `site.json` (`0600`, `UMask=0077`) under `/var/lib/pangolin-site/.config/pangolin/`, and `EnvironmentFile` env vars override `site.json` on restart or rotation (`CLI flags > Environment variables > Config file`). |
| Strict systemd sandboxing (`NoNewPrivileges=true`, `ProtectSystem=strict`, `ProtectHome=true`, `PrivateTmp=true`, `PrivateDevices=true`, `ProtectProc=invisible`, `MemoryDenyWriteExecute=true`, `SystemCallFilter=@system-service ~@privileged @resources`, `RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX AF_NETLINK`, `MemoryMax=256M`, `TasksMax=128`) | **Granted** | Bounds filesystem, process, syscall, memory, and task blast radius (requires LXC `nesting = true` on Proxmox VE 9 / Debian 13) |
| `CAP_NET_ADMIN` / `CapabilityBoundingSet` / `AmbientCapabilities` | **Denied (empty)** | Userspace WireGuard eliminates kernel network interface privileges; the service runs with zero Linux capabilities (`CapEff=0000000000000000`) |
| Plaintext `http://` Pangolin endpoint URL | **Denied** | Role assertion fails closed unless `pangolin_client_endpoint` starts with `https://`, protecting site authentication over untrusted networks |
| CLI flag secret passing (`--id` / `--secret` in `ExecStart`) | **Denied** | Prevents exposing `SITE_ID` and `SITE_SECRET` in `/proc/<pid>/cmdline`, `ps`, or `systemctl status` output |
| Inbound residential router port forwarding (`80`, `443`, `51820`) | **Denied** | Site connector initiates outbound connections only; residential WAN remains closed to unsolicited inbound traffic |
