# Ansible Automation Usage

## Packaging Standard (Native Repositories First)

All Ansible roles must install software from signed distribution or vendor OS package repositories (`apt` / `dnf`) whenever available (for example, Tailscale's official signed APT/DNF repos). Reject upstream shell installer scripts (`curl | bash` or downloaded `install.sh`) unless no viable native package repository exists (such as Technitium DNS), in which case explicit SHA-256 verification is mandatory before execution.

## Running Playbooks (Role & SOPS Config Discovery)

`ansible.cfg` in this repository defaults to the sanitized `inventory/inventory.ini.example` (RFC 5737 addresses) so standalone syntax checks and `ansible-lint` pass without private homelab access.

For live runs, invoke Ansible from **Flint Quill**, the separate private environment companion repository, so its `ansible/ansible.cfg` (pointing at the live `./inventory` directory with `pipelining = True`) is loaded automatically:

```bash
cd ~/repos/flint-quill/ansible
ansible-playbook ../../gitops-infrastructure/automation/ansible/playbooks/baseline-access.yaml --syntax-check
# Fresh LXC bootstrap (before the ansible user or sudo exist)
ansible-playbook ../../gitops-infrastructure/automation/ansible/playbooks/baseline-access.yaml --limit dns-primary -e ansible_user=root -e ansible_become=false
ansible-playbook ../../gitops-infrastructure/automation/ansible/playbooks/baseline-access.yaml --limit dns-primary --tags access
ansible-playbook ../../gitops-infrastructure/automation/ansible/playbooks/harden-proxmox.yaml --limit pve-acer
ansible-playbook ../../gitops-infrastructure/automation/ansible/playbooks/harden-proxmox.yaml --limit pve-dell01 --tags proxmox
ansible-playbook ../../gitops-infrastructure/automation/ansible/playbooks/configure-dns.yaml --tags install -e technitium_dns_installer_sha256=<sha256>
ansible-playbook ../../gitops-infrastructure/automation/ansible/playbooks/configure-dns.yaml
ansible-playbook ../../gitops-infrastructure/automation/ansible/playbooks/configure-dns.yaml -e technitium_api_http_fallback=true
ansible-playbook ../../gitops-infrastructure/automation/ansible/playbooks/deploy-tailscale.yaml
ansible-playbook ../../gitops-infrastructure/automation/ansible/playbooks/bootstrap-edge.yaml
ansible-playbook ../../gitops-infrastructure/automation/ansible/playbooks/deploy-pangolin-edge.yaml
ansible-playbook ../../gitops-infrastructure/automation/ansible/playbooks/deploy-pangolin-client.yaml
ansible-playbook ../../gitops-infrastructure/automation/ansible/playbooks/bootstrap-proxmox-tofu.yaml
ansible-playbook ../../gitops-infrastructure/automation/ansible/playbooks/bootstrap-proxmox-tofu.yaml -e proxmox_tofu_user_rotate_token=true
```

> **Note (`harden-proxmox.yaml` always-on repo preflight):** `playbooks/harden-proxmox.yaml` runs a `proxmox_host` repository preflight in `pre_tasks` tagged `always`. Even when you narrow a run with `--tags access` or `--tags ssh`, it validates Debian 13 (`trixie`) / Proxmox VE 9, removes Proxmox Enterprise and legacy `.list` APT repositories, and writes deb822 No-Subscription `.sources` files (`proxmox.sources` and `ceph.sources`, without running `apt upgrade`) so `admin_access` will not fail on `apt update` on fresh Proxmox hosts.

### Technitium DNS Notes (`playbooks/configure-dns.yaml`)

- **Fresh bootstrap order (`--tags install`):** On a brand-new DNS LXC, `technitium_api_token` does not exist until Technitium is installed and running. Run `--tags install` first so the install exits cleanly (`failed=0`), mint the least-privilege `ansible-svc` API token (Zones + Settings) in Technitium's UI, encrypt it into `secrets.sops.yaml` inside the active private inventory's `group_vars/` (for example, `group_vars/dns_servers/secrets.sops.yaml` in **Flint Quill**, the private environment companion repository), and then run the full `playbooks/configure-dns.yaml` playbook. *(An untagged run on a fresh host will still install and start `dns.service` first, then stop at the API token assertion.)*
- **Updating the Technitium installer SHA-256 checksum:** Existing hosts where `/etc/systemd/system/dns.service` already exists skip downloading `install.sh`. For a fresh install (or if an upstream release changes `install.sh` and triggers a checksum mismatch), inspect the script and compute its digest before running:
  ```bash
  curl -fsSL https://download.technitium.com/dns/install.sh -o /tmp/technitium-install.sh
  less /tmp/technitium-install.sh
  sha256sum /tmp/technitium-install.sh
  rm /tmp/technitium-install.sh
  ansible-playbook playbooks/configure-dns.yaml --tags install -e technitium_dns_installer_sha256=<sha256>
  ```
- **API transport (HTTPS by default, explicit HTTP fallback):** Both `technitium_dns` and `dns_records` default to **HTTPS on port `53443`** with `validate_certs: true`, sending tokens in POST form bodies and `Authorization: Bearer` headers (never URL query strings) with `no_log: true`. Because `technitium_dns_api_host` and `dns_records_api_host` default to the inventory `ansible_host` IP, your TLS certificate must include either that IP as an IP SAN or—more commonly with DNS-01 certificates—its DNS name, in which case set `technitium_dns_api_host` and `dns_records_api_host` (or the shared `technitium_api_host`) to the certificate's DNS name:
  ```bash
  ansible-playbook playbooks/configure-dns.yaml -e technitium_api_host=dns-primary.inside.madasi.com
  ```
  *Prerequisite:* Because API requests execute on the target DNS host itself, that host must already be able to resolve the configured certificate hostname (via its `/etc/resolv.conf` or `/etc/hosts`) before running over HTTPS.

  For pre-TLS hosts, fresh bootstrapping, or disaster recovery before certificates exist, explicitly opt into HTTP (`:5380`) with a single flag:
  ```bash
  ansible-playbook playbooks/configure-dns.yaml -e technitium_api_http_fallback=true
  ```
- **Upstream forwarders:** `technitium_dns` defaults to **Cloudflare (`1.1.1.1`)** and **Quad9 Unfiltered (`9.9.9.10`)** so Technitium remains the single control point for local DNS blocklists (override via `technitium_dns_forwarders` / `technitium_dns_forwarder_protocol`).

### Tailscale Notes (`playbooks/deploy-tailscale.yaml`)

- **Native signed packages & pinned APT keyring SHA-256:** `tailscale` installs from Tailscale's official signed APT (Debian 13 `trixie`) and DNF (Rocky Linux 10) repositories, never via `tailscale.com/install.sh`. On Debian, the APT archive signing key download is pinned by SHA-256 in `tailscale_apt_keyring_sha256_by_release` (failing closed on mismatch or unpinned releases, and allowing `ansible-playbook --check --diff` to report `changed=0` cleanly). If Tailscale rotates its signing key, inspect and verify the new key's GPG fingerprint against official Tailscale announcements before updating the pin (or overriding via `-e tailscale_apt_keyring_sha256=<sha256>`):
  ```bash
  curl -fsSL https://pkgs.tailscale.com/stable/debian/trixie.noarmor.gpg -o /tmp/tailscale-keyring.gpg
  gpg --show-keys --with-fingerprint /tmp/tailscale-keyring.gpg
  sha256sum /tmp/tailscale-keyring.gpg
  rm /tmp/tailscale-keyring.gpg
  ```
- **Day-2 convergence without an auth key:** Nodes already in `BackendState == "Running"` reconcile `--ssh`, `--accept-dns`, `--accept-routes`, and `--advertise-routes` via `tailscale set` without requiring `tailscale_authkey`. If advertised tags (`tailscale_advertise_tags`) drift to a different non-empty tag set on a connected node, `tailscale set` cannot change tags—the role reconciles via `tailscale up` when `tailscale_authkey` is supplied or fails closed if `tailscale_authkey` is empty. Clearing all tags (`tailscale_advertise_tags: []`) on an already-tagged node fails closed with instructions, as Tailscale requires interactive user re-authentication or Admin Console changes to remove tags from tagged devices.
- **Subnet routing:** The active private inventory's `host_vars/<subnet-router>.yml` (in **Flint Quill**, the private environment companion repository; see `inventory/host_vars/pve-node01.yml.example` for the schema) declares `tailscale_advertise_routes: ["192.168.1.0/24"]`, which automatically enables both IPv4 and IPv6 forwarding by rendering `/etc/sysctl.d/99-tailscale.conf` atomically. By default (`tailscale_preserve_ipv6_slaac: true`), the role also preserves IPv6 SLAAC per uplink interface using slash-first syntax (`-net/ipv6/conf/<iface>/accept_ra=2`, safe for VLAN interfaces with dots and persisted across reboots by `udev` / `systemd-sysctl` without changing global `net.ipv6.conf.default.accept_ra`), ordered strictly above `net.ipv6.conf.all.forwarding=1` both in the file and during live application so active RA default routes are not purged. When `tailscale_ipv6_slaac_interfaces` is empty (auto-detect), the role inspects `default_ipv6.interface` and `default_ipv4.interface` and leaves interfaces with live `accept_ra == 0` untouched (such as Rocky Linux 10 NetworkManager or `systemd-networkd` userspace RA managers); set `tailscale_ipv6_slaac_interfaces` explicitly to override. All other hosts keep forwarding disabled by default. When a subnet router is demoted, the role removes `/etc/sysctl.d/99-tailscale.conf` and leaves live kernel forwarding and `accept_ra=2` untouched until reboot by default so co-located services (such as Docker or Kubernetes) are not disrupted. Passing `-e tailscale_disable_ip_forwarding_on_remove=true` (on initial demotion or a follow-up rerun) checks remaining persistent sysctl files first, warns and skips any key still enabled by another config file, and resets unconflicted forwarding keys directly without a blanket `sysctl --system` reload (live `accept_ra=2` remains until reboot).
- **90-day auth key expiry warnings:** Optionally store `tailscale_authkey_expires: "YYYY-MM-DD"` encrypted alongside `tailscale_authkey` in the active inventory's `secrets.sops.yaml` (scoped to `group_vars/homelab/` in **Flint Quill**). The role emits a non-fatal warning when the key is within 14 days of expiry (or already expired) so bootstrap/DR key rot is caught during routine runs.

### Cloud Edge Baseline Notes (`playbooks/bootstrap-edge.yaml`)

- **Role composition:** Runs `admin_access`, `edge_host`, and `tailscale` against `[edge_hosts]` (kept strictly separate from `[homelab]` LAN defaults).
- **Sudoers precedence (`admin_access`):** Writes `/etc/sudoers.d/zz-admin-access-<user>` with explicit `PASSWD: ALL` (when `admin_access_sudo_passwordless` is `false`) and removes any legacy `/etc/sudoers.d/<user>` file so cloud-agent drop-ins (such as `google_sudoers` `%google-sudoers ALL=(ALL:ALL) NOPASSWD:ALL`) cannot silently grant passwordless root escalation under `sudoers(5)` last-match-wins evaluation.
- **Rocky Linux 10 edge baseline (`edge_host`):** Asserts EL 10+ and SELinux enforcing mode, configures compressed in-RAM swap via native `zram-generator` (512 MiB `zstd`, priority `100`, activated through `dev-zram0.swap` with `/proc/swaps` verification and no disruptive live restart on edits), configures a 2 GiB `/swapfile` as overflow (persisted with `swapfile_t` SELinux fcontext when SELinux is enabled and `sw,nofail,pri=10` in `/etc/fstab`, without running live `swapoff` on an already-active swapfile), persists `vm.swappiness=10` and `vm.page-cluster=0` in `/etc/sysctl.d/99-edge-host.conf`, stops, disables, and masks (`edge_host_mask_disabled_services: true`) configured idle units (`bluetooth.service`, `fwupd-refresh.timer`, `fwupd.service`, `udisks2.service`, `google-osconfig-agent.service`) only when present on the host (supporting `.service`, `.timer`, and `.socket` units), while failing closed if any protected core unit is listed (`sshd`, `NetworkManager`, `firewalld`, `tailscaled`, `docker`, `containerd`, `chronyd`, `auditd`, `google-guest-agent-manager`, `google-guest-agent`, `dbus-broker`/`dbus`, `systemd-journald`, `systemd-udevd`, `systemd-logind`), enables unattended security updates via `dnf-automatic.timer` (systemd drop-in override scheduling `*-*-* 03:00:00` with `60m` randomized delay for a 03:00-04:00 window, `random_sleep = 0`, `systemd_inhibit = yes`, `reboot = never`), and configures `firewalld` (enforces `public` as the default zone, allows `80/tcp`, `443/tcp`, `51820/udp`, optional `21820/udp` via `edge_host_enable_olm_port: true`, disables `cockpit` in `public`, retains `ssh` in `public` for GCP IAP break-glass, and places `tailscale0` in `trusted`).

### Edge Docker Engine & Pangolin Server Notes (`playbooks/deploy-pangolin-edge.yaml`)

- **Role split:** Composes `docker_engine` (official signed EL 10 Docker CE repo with SHA-256 pinned GPG key, `repo_gpgcheck: true`, EL 10 `kernel-modules-extra` / `xt_addrtype` availability verification with running-kernel mismatch detection, hardened `/etc/docker/daemon.json` with `selinux-enabled: true`, `ip6tables: true`, `icc: false`, `live-restore: true`, `no-new-privileges: true`, `userland-proxy: false`, `json-file` rotation `10m` x `3`, atomic `validate:` checks, handler flush before downstream roles, and exact `docker` group membership convergence defaulting to empty `docker_engine_users`) and `pangolin_server` (host `wireguard` kernel module preload, `cap_drop: [ALL]` without `SYS_MODULE`, `deploy.resources.limits.pids`, `@sha256:` pinned `fosrl/pangolin`, `fosrl/gerbil`, and `traefik` images, SHA-256-verified `github.com/fosrl/badger` `v1.7.0` `localPlugins` bound to `traefik` container labels for SELinux `:ro,Z` recreate, hardened Traefik defaults on both `:80` and `:443` (`aliasHeadersStrategy: reject`, post-quantum-preferred TLS 1.3 `X25519MLKEM768`/`SecP256r1MLKEM768`/`SecP384r1MLKEM1024` with `X25519`/`CurveP256` fallback for non-PQ TLS 1.3 mobile apps; zero TLS 1.2, loopback-only `ping`), `depends_on.gerbil.restart: true`, dual-stack bridge network with private ULA `/64`, split SELinux `:Z` mounts with Traefik config and plugins `:ro,Z`, disabled telemetry/integration API/user org creation, conservative memory limits, and `no_log: true` secret rendering at mode `0600`).
- **Rotating `server.secret`:** Changing `pangolin_server_secret` after first startup breaks decryption of Pangolin's SQLite database, and the role fails closed when `db.sqlite` exists with a mismatched `server.secret` or missing `config.yml`. Stop and remove `pangolin` (`docker compose rm -sf pangolin`), back up `/opt/pangolin/config/pangolin/db/`, rotate via one-shot `docker compose run --rm --no-deps --env-file` using a `0700` RAM-backed `tmpfs` directory, update SOPS interactively (never via `sops set` CLI argv), and re-run `playbooks/deploy-pangolin-edge.yaml -e pangolin_server_confirm_secret_rotated=true` so Docker re-applies `:Z` MCS labels cleanly when recreating `pangolin`.
- **Optional MaxMind GeoIP updater (Country-only default):** Set `pangolin_server_geoip_enabled: true` alongside SOPS-encrypted `pangolin_server_geoip_account_id` and `pangolin_server_geoip_license_key` to install a host-only `0600` `netrc` file under `/opt/pangolin/config/geoip-updater/`, a SHA-256-verified updater script (`/usr/local/libexec/pangolin-geoip-update.sh`), and a weekly `pangolin-geoip-update.timer` (`Sun 04:15 America/Chicago` + `15m` jitter). Avoids running an extra always-on `geoipupdate` container on a 1 GiB RAM edge VM, mounts only `./config/geoip:/geoip:ro,Z` read-only into `pangolin`, and recreates `pangolin` cleanly only when the database SHA-256 changes. Defaults to `GeoLite2-Country` only (~9 MB); append `GeoLite2-ASN` to `pangolin_server_geoip_editions` later if ASN-based Access Rules are needed. To rotate the MaxMind key or adjust the timer schedule on an already-enabled edition set, revoke/mint it in MaxMind's portal, edit SOPS interactively, and re-run `playbooks/deploy-pangolin-edge.yaml --tags geoip` (which automatically runs `pangolin-geoip-update.sh --no-reload` when `netrc` changes to verify auth immediately). Enabling/disabling GeoIP or changing `pangolin_server_geoip_editions` requires a full `playbooks/deploy-pangolin-edge.yaml` run.

### Pangolin Site Connector Notes (`playbooks/deploy-pangolin-client.yaml`)

- **Hardened non-root runtime:** Deploys the checksum-pinned `fosrl/cli` `0.25.0` static binary (`pangolin up site`) on Debian 13+ as dedicated non-root system user `pangolin-site` (`/usr/sbin/nologin`) with zero Linux capabilities (userspace WireGuard; no `CAP_NET_ADMIN`). Strict systemd sandboxing (`ProtectSystem=strict`, `PrivateTmp=true`, `ProtectProc=invisible`, `MemoryDenyWriteExecute=true`, `SystemCallFilter`, `MemoryMax=256M`, `TasksMax=128`) requires `nesting = true` on Proxmox VE 9 / Debian 13 LXCs.
- **Secret handling & rotation:** Supply `pangolin_client_endpoint` (`https://` only), `pangolin_client_site_id`, and `pangolin_client_site_secret` through inventory and SOPS in the private environment companion repository (**Flint Quill**). The role renders `/etc/pangolin-site/pangolin-site.env` (`0600`, `root:root`, `no_log: true`) so systemd injects credentials via `EnvironmentFile` without exposing them to CLI `argv` or letting the unprivileged user read the env file on disk; `fosrl/cli` also persists runtime config to `/var/lib/pangolin-site/.config/pangolin/site.json` (`0600` via `UMask=0077`) inside its `0700` `StateDirectory`, and `EnvironmentFile` overrides `site.json` on restart or rotation (`CLI flags > Environment variables > Config file`). To rotate credentials, regenerate the site secret in the Pangolin dashboard, edit the SOPS file interactively (never via CLI `argv`), and re-run `playbooks/deploy-pangolin-client.yaml`.
- **Upgrading `fosrl/cli`:** Review upstream release notes for breaking changes, download the target release binary to compute its SHA-256 checksum, remove the temporary download, and update `pangolin_client_version` and `pangolin_client_binary_sha256` together:

```bash
curl -fsSL https://github.com/fosrl/cli/releases/download/<version>/pangolin-cli_linux_amd64 -o /tmp/pangolin-cli_linux_amd64
sha256sum /tmp/pangolin-cli_linux_amd64
rm /tmp/pangolin-cli_linux_amd64
```

### Proxmox OpenTofu Provisioner Notes (`playbooks/bootstrap-proxmox-tofu.yaml`)

- **Proxmox VE 9+ / Debian 13 (`trixie`) minimum:** `proxmox_tofu_user` requires Debian 13 (`trixie`) or newer and uses Proxmox VE 9 privileges (such as `VM.GuestAgent.Audit` in place of removed `VM.Monitor`), failing fast on EOL Debian 12 / Proxmox VE 8 hosts.
- **Least privilege & `--privsep 1`:** Creates/converges the scoped `TerraformProvisioner` role (see [docs/architecture/access-and-privilege-matrix.md](../../docs/architecture/access-and-privilege-matrix.md) for every granted privilege and explicit exclusion), grants it on `/` to **both** `opentofu@pve` and `opentofu@pve!provisioner`, enforces `--privsep 1`, and actively revokes any legacy `Administrator` ACLs.
- **Idempotent default, explicit rotation & crash recovery:** Default runs keep existing tokens untouched (`changed=0`) and upgrade legacy `--privsep 0` tokens to `--privsep 1` in place. Pass `-e proxmox_tofu_user_rotate_token=true` to delete and re-mint the token; newly minted credentials are encrypted directly in memory into `{{ inventory_dir }}/group_vars/proxmox_hosts/generated.sops.yaml` inside the active private inventory (**Flint Quill**) via `community.sops.sops_encrypt` (`no_log: true`, never printed to stdout) **immediately after minting and before ACL updates**. A host-local persistence marker (`/var/lib/proxmox-tofu-user-persist-pending`) is written before token mutation and cleared only after SOPS encryption succeeds; if a run is interrupted mid-rotation before SOPS saves the token, the next normal rerun detects the marker and automatically re-mints and persists a clean replacement.

If invoking `ansible-playbook` from the repository root, explicitly pass `ANSIBLE_CONFIG`:

```bash
ANSIBLE_CONFIG=automation/ansible/ansible.cfg \
  ansible-playbook automation/ansible/playbooks/baseline-access.yaml --syntax-check
```

## Installing Pinned Collections

```bash
ansible-galaxy collection install --no-deps -r automation/ansible/requirements.yml
```

## Running Molecule Role Tests Locally

Requires Docker and the packages in `requirements-ci-molecule.txt` (in a virtual environment alongside `requirements-ci-ansible.txt`):

```bash
cd automation/ansible/roles/admin_access
molecule test

cd ../proxmox_host
molecule test

cd ../technitium_dns
molecule test

cd ../dns_records
molecule test

cd ../tailscale
molecule test

cd ../proxmox_tofu_user
molecule test

cd ../edge_host
molecule test

cd ../docker_engine
molecule test

cd ../pangolin_server
molecule test

cd ../pangolin_client
molecule test
```
