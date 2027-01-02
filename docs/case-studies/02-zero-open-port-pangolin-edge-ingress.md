# Case Study: Zero-Open-Port Homelab Ingress with Hardened Pangolin on a GCP `e2-micro` Edge Gateway

## The Problem: Public Hostnames Without a Hole in the Router

I wanted a handful of household web services reachable on `*.madasi.com` from both home Wi-Fi and cellular, under four constraints:

- **Zero open ports on the residential router.** Forwarding `80` and `443` through the AT&T gateway exposes home services to internet-wide scanning and leaves inbound behavior at the ISP's mercy.
- **Zero residential WAN IP in public DNS.** Public `A` and `AAAA` records had to point at disposable cloud infrastructure rather than the house.
- **Free-tier cost and resource discipline.** The edge had to fit on GCP's Always Free `e2-micro` (2 shared vCPUs, 1 GiB RAM, 30 GiB `pd-standard` disk) running Rocky Linux 10, with no load balancers or paid tunnel tiers.
- **Direct TLS and auth ownership.** I wanted to control the certificates, TLS policy, and authentication middleware instead of putting a third-party proxy in the middle.

## Evaluating the Alternatives

I weighed four options on operational failure modes and who holds the TLS keys:

1. **Residential port forwarding (plus a LAN reverse proxy):** Simplest data path, but it breaks both perimeter rules immediately. The WAN IP lands in public DNS, unsolicited traffic hits the LAN, dynamic IPs need DDNS, and any ISP shift to CGNAT breaks it outright.
2. **Cloudflare Tunnel:** Outbound-only, free, and easy to operate, but Cloudflare terminates TLS on its own edge (decrypting headers, cookies, and bodies on infrastructure I don't control), expects authoritative DNS on Cloudflare, and restricts some traffic types under its terms.
3. **Tailscale Funnel:** Zero new software alongside my existing Tailscale admin mesh ([ADR 0005](../adr/0005-out-of-band-oob-management-and-administrative-mesh.md)), but it exposes `*.ts.net` names on limited ports through vendor relays and blurs the boundary between private admin access and public ingress.
4. **Self-hosted Pangolin (Pangolin + Gerbil + Traefik) on a minimal cloud VM:** Same outbound-only tunnel model as Cloudflare Tunnel, except I own the OS baseline, Let's Encrypt certificates, `badger` auth middleware, and Gerbil WireGuard endpoint. The trade-off is real operational ownership inside 1 GiB of RAM.

I chose option 4 ([ADR 0001](../adr/0001-network-topology-ingress-and-external-exposure.md)). TLS still terminates on Google's hypervisor, so GCP remains in the trust boundary, but no vendor application proxy sits in the request path and the edge rebuilds from code.

## Architecture & Mechanical Flow

```text
[ External client: browser or mobile app ]
   │  DNS: Gandi LiveDNS A / AAAA -> edge VM static IPv4 / instance-bound IPv6
   │  :80 (ACME HTTP-01 + HTTPS redirect) | :443 (TLS 1.3, PQ-preferred)
   ▼
[ GCP e2-micro edge VM: Rocky Linux 10, SELinux enforcing ]
   │  GCP VPC firewall: 80/443/tcp + 51820/udp public; 22/tcp IAP range only
   │  firewalld: public zone (same ports + ssh), tailscale0 in trusted zone
   │
   ├─ gerbil    WireGuard endpoint, owns published 51820/udp, 80/tcp, 443/tcp
   ├─ traefik   network_mode: "service:gerbil", TLS termination + badger auth
   └─ pangolin  dashboard/API, SQLite config, feeds Traefik via HTTP provider
   ▲
   │  outbound only from LAN: HTTPS control + WireGuard to 51820/udp
   │
[ Proxmox VE 9 host (Debian 13) ]
   └─ pangolin-client LXC (Debian 13, unprivileged = true, nesting = true)
        role: pangolin_client | fosrl/cli as non-root pangolin-site
        zero Linux capabilities, userspace WireGuard
           │  LAN connections to configured targets
           ▼
[ Internal LAN services ]
```

On a single request:

1. **DNS:** `automation/terraform/modules/gcp-edge/` manages Gandi LiveDNS `A` and `AAAA` records pointing at the VM's static IPv4 and instance-bound external IPv6 (which persists across reboots and stop/start, changing only on VM or access-config recreate).
2. **TLS & auth:** Gerbil publishes `:80` and `:443`, and Traefik shares Gerbil's network namespace (`network_mode: "service:gerbil"`). Traefik terminates TLS 1.3 (Let's Encrypt HTTP-01), polls Pangolin (`http://pangolin:3001/api/v1/traefik-config`) every 5 seconds, and runs each resource through `badger` auth.
3. **Tunnel & last mile:** Authorized traffic crosses the outbound-initiated WireGuard tunnel (`51820/udp`) to `pangolin-client`, which proxies to the configured LAN target.

### Separation of Duties

Cloud edge and LAN connector live in separate inventories and playbooks:

- **`[edge_hosts]`:** `bootstrap-edge.yaml` (`admin_access`, `edge_host`, `tailscale`) and `deploy-pangolin-edge.yaml` (`docker_engine`, `pangolin_server`), using its own `become` password, dedicated `id_edge` SSH key (`IdentitiesOnly=yes`), and a single-use `tag:edge` Tailscale key.
- **`[pangolin_clients]`:** `deploy-pangolin-client.yaml` (`pangolin_client`) against the OpenTofu-managed LXC, using separate LAN credentials and sharing only the site secret with the edge.
- **Private values:** Domains, `server.secret`, site secrets, and MaxMind credentials live in SOPS files inside **Flint Quill** (my private environment companion repository for live inventory and secrets). Public roles fail closed if any required input is empty.

In Tailscale ACLs, admins have inbound SSH to `tag:edge`, while `tag:edge` has zero outbound access to `192.168.1.0/24` or `tag:server`. The edge can be managed over the mesh, but it can't use the mesh to reach the house.

## Hardening & Non-Obvious Engineering Choices

The full permission and default inventory lives in the [Access & Privilege Matrix](../architecture/access-and-privilege-matrix.md). Below are the catches where standard defaults would have broken security or recovery.

### Cloud Edge OS Baseline (`edge_host` + `admin_access`)

- **Fail-closed OS and SELinux gate:** `edge_host` aborts below EL 10 or if `selinux.mode` isn't `enforcing`.
- **`ssh` stays in `firewalld`'s `public` zone:** GCP's VPC firewall restricts `22/tcp` to Google's IAP range (`35.235.240.0/20`). Because IAP break-glass SSH arrives on the primary NIC rather than `tailscale0` (`trusted`), dropping `ssh` from `public` would lock out recovery if Tailscale goes down.
- **Overriding `google_sudoers`:** The Google guest agent installs `NOPASSWD:ALL` in `/etc/sudoers.d/google_sudoers`. Under `sudoers(5)` last-match-wins rules, `admin_access` writes `/etc/sudoers.d/zz-admin-access-<user>` with explicit `PASSWD: ALL` so passwordless root stays blocked.
- **Two-tier `nofail` swap and manual reboots:** `edge_host` deploys a `512 MiB` `zstd` compressed RAM swap device via `zram-generator` (priority `100`) ahead of the 2 GiB `/swapfile` overflow tier (`swapfile_t`, `0600`, `sw,nofail,pri=10`), paired with `vm.swappiness=10` and `vm.page-cluster=0` (single-page reads, avoiding wasteful readahead against `zram` or `pd-standard`). Live updates skip `swapoff` on already-active swap devices so config changes never trigger an OOM hazard; `nofail` protects boot because the VM disables serial console, and `dnf-automatic` applies security patches nightly with `reboot = never` to avoid unattended 3 AM outages.
- **Persistent idle unit masking:** To reclaim memory and eliminate unnecessary background I/O on a 1 GiB VM, `edge_host` stops, disables (clearing `.wants/` symlinks first), and masks `bluetooth.service`, `fwupd-refresh.timer`, `fwupd.service`, `udisks2.service`, and `google-osconfig-agent.service` when present on the host (`edge_host_mask_disabled_services: true`), preventing D-Bus, udev, timer, or package-upgrade reactivation. The role supports non-template `.service`, `.timer`, and `.socket` units and fails closed if any protected core unit (`sshd`, `NetworkManager`, `firewalld`, `tailscaled`, `docker`, `containerd`, `chronyd`, `auditd`, `google-guest-agent*`, `dbus*`, `systemd-journald*`, `systemd-udevd*`, `systemd-logind`) is listed.
- **Zero cloud or DNS tokens on the VM:** `gcp-edge` omits `service_account`, and Traefik uses HTTP-01 rather than DNS-01, keeping GCP and Gandi credentials off the internet-facing host.

### Container Runtime & Pangolin Stack (`docker_engine` + `pangolin_server`)

Docker CE installs from the signed EL 10 repo (pinned GPG SHA-256), validates `/etc/docker/daemon.json` via `dockerd --validate` (`selinux-enabled: true`, `icc: false`, `no-new-privileges: true`, `live-restore: true`, `userland-proxy: false`), and keeps `docker_engine_users` empty so `docker` group membership can't bypass `PASSWD: ALL`.

Inside `/opt/pangolin`, the non-obvious calls are:

- **Deliberate RAM overcommit & digest pinning:** `pangolin`, `gerbil`, and `traefik` are pinned by `@sha256:` digests with memory caps of `768m` / `128m` / `192m`. Those caps total `1,088 MiB` on a `1,024 MiB` VM (before ~250-350 MiB of host OS and daemons), intentionally overcommitting against the 2 GiB swapfile so V8 gets burst headroom while steady-state container RSS sits around `218 MiB`.
- **`service:gerbil` namespace coupling:** Because Traefik joins Gerbil's network namespace, [docker-compose.yml.j2](../../automation/ansible/roles/pangolin_server/templates/docker-compose.yml.j2) sets `depends_on.gerbil.restart: true` so Compose-managed Gerbil restarts automatically recreate Traefik. Manual `docker restart gerbil` outside Compose still orphans Traefik's namespace until Traefik is recreated (`docker compose up -d --force-recreate traefik`).
- **Minimal capabilities & container UID 0 trade-off:** Every service starts with `cap_drop: [ALL]`: Gerbil adds only `NET_ADMIN` (host preloads `wireguard`, no `SYS_MODULE`), Traefik adds `NET_BIND_SERVICE`, and Pangolin gets none. All three currently run as upstream default UID 0 under enforcing SELinux `container_t` (`:Z` for state, `:ro,Z` for Traefik config and the SHA-256-verified `badger` `v1.7.0` plugin), because Docker doesn't pass `CAP_NET_ADMIN` as an ambient cap to a non-root `user:` on Gerbil. Moving Traefik (via `80:8080`/`443:8443` and zero caps) and Pangolin to non-root UIDs is queued next.
- **PQ-preferred TLS 1.3 with classical fallback:** Traefik enforces `VersionTLS13` and `core.strictTLSOptions: true` with ML-KEM hybrids (`X25519MLKEM768`, `SecP256r1MLKEM768`, `SecP384r1MLKEM1024`) ahead of `X25519` and `CurveP256`. Shipping PQ-only broke mobile apps on OkHttp/BoringSSL, so keeping classical TLS 1.3 as fallback fixed mobile clients while still rejecting TLS 1.2. Both public entrypoints (`web`, `websecure`) also enforce `readTimeout: "60s"` (Slowloris protection) and `aliasHeadersStrategy: reject`, with `ping` isolated on `127.0.0.1:8082`.
- **Host-side weekly GeoIP timer:** Rather than burning RAM on a `geoipupdate` container for one weekly 9 MB download, a host systemd timer runs `/usr/local/libexec/pangolin-geoip-update.sh` with a host-only `0600` `netrc` (never mounted into containers). It verifies SHA-256 before downloading, blocks tar option-injection (`tar --no-wildcards --`), installs atomically into `./config/geoip` (`:ro,Z` into Pangolin), recreates `pangolin`, and updates its SHA-256 marker only after recreate succeeds.
- **Fail-closed `server.secret` guard:** Pangolin encrypts secrets inside `db.sqlite` with `server.secret`. If `db.sqlite` exists, the role aborts whenever `config.yml` is missing or its secret differs from inventory unless `-e pangolin_server_confirm_secret_rotated=true` is passed explicitly.

### Non-Root LAN Site Connector (`pangolin_client`)

The connector runs inside an unprivileged Debian 13 LXC (`unprivileged = true`, `nesting = true`) using SHA-256-pinned `fosrl/cli` `0.25.0`:

- **Non-root, zero capabilities, strict systemd sandbox:** Userspace WireGuard lets `pangolin-site` (`/usr/sbin/nologin`) run with empty `CapabilityBoundingSet` and `AmbientCapabilities`, bounded by `MemoryMax=256M`, `TasksMax=128`, filesystem isolation, and syscall filters (see [pangolin-site.service.j2](../../automation/ansible/roles/pangolin_client/templates/pangolin-site.service.j2), which requires `nesting = true` on Proxmox VE 9).
- **Secrets off `argv` and read-protected on disk:** The `https://` endpoint, site ID, and site secret render to root-only `/etc/pangolin-site/pangolin-site.env` (`0600`, `no_log: true`) and inject via `EnvironmentFile`, overriding `fosrl/cli`'s `0600` runtime `site.json` on every restart for clean rotation.
- **Proxmox `/etc/resolv.conf` bring-up catch:** Proxmox initially copied the host's public `/etc/resolv.conf` into the LXC, breaking `*.inside.madasi.com` lookups. Declaring `servers = ["192.168.1.53", "1.1.1.1"]` in the [proxmox-homelab module](../../automation/terraform/modules/proxmox-homelab/main.tf) restored internal DNS while keeping `1.1.1.1` second so the outbound tunnel still connects if `dns-primary` is rebooting.

## Threat Model & Guardrails

- **Protected:** Direct residential WAN scanning (zero port forwards, no WAN IP in DNS), unreviewed supply-chain drift (pinned digests across images, `badger`, Docker GPG key, `fosrl/cli`, and GeoIP), Tailscale lateral movement (`tag:edge` has zero LAN grants), cloud credential theft (no VM SA or DNS token), and accidental operator breakage (fail-closed guards).
- **Not protected:**
  - **Edge VM or Pangolin admin compromise:** Root on the edge sees plaintext traffic and can point resources at any LAN address `pangolin-client` can reach. Today that LXC has no Proxmox egress firewall rules restricting target IPs, making its LAN reach the real blast radius.
  - **Upstream and app vulnerabilities:** GCP, Gandi, Let's Encrypt, and Tailscale remain external dependencies, and mobile API paths exempted from `badger` auth rely on the app's own security.
  - **Outbound LAN traffic & availability:** Outbound home traffic still uses the residential IP, and a single `e2-micro` has no failover until rebuilt from code.

## Failure Modes, Operational Constraints & Verification

### 1. Disk-Swap Thrash on 1 GiB of RAM

During an Ansible run alongside Traefik traffic, Pangolin 2FA and connector token-refresh calls started timing out (`499`). The box wasn't OOM-killed. It was swap-thrashing:

- Load hit `7.1`-`7.8` on 2 shared vCPUs with ~`90%` I/O wait and 5 processes in `D` state.
- ~`570 MiB` of swap was active, including `210 MiB` of Pangolin's Node.js main thread paged out to `/swapfile`.
- A 30 GiB `pd-standard` disk tops out near ~22 read IOPS, stalling page-ins while the Google guest agent exacerbated I/O by respawning plugins.
- Traefik's initial 5-second healthcheck timeout added process churn and tripped false-unhealthy alerts.

Relaxing Traefik's healthcheck (`30s` interval, `10s` timeout, `3` retries, `15s` start period) stabilized it immediately. The durable fix is now built and live-verified in `edge_host`: a `512 MiB` `zstd` `zram-generator` tier at priority `100` sits ahead of `/swapfile` at overflow priority `10`, `vm.page-cluster=0` disables swap readahead, and the 5 idle units above are masked persistently.

During live rollout, convergence immediately activated `/dev/zram0` at priority `100` without disturbing the existing disk swapfile, and a planned maintenance reboot (~3.3-3.5 minutes of ICMP gap on the burstable `e2-micro` before `tailscaled` reconnected and delivered buffered pings) drained all previously swapped disk pages and activated `/swapfile` at `pri=10`. Five minutes after reboot, `/dev/zram0` held `271.4 MiB` of swapped data compressed into `60 MiB` (`62.8 MiB` total allocator overhead, ~4.3:1 effective ratio) while `/swapfile` remained completely drained at `0 KiB` used.

Diagnostics run from the private inventory's Ansible directory (using SOPS `become`):

```bash
ansible edge_hosts -b -m ansible.builtin.command -a "zramctl"
```

```bash
ansible edge_hosts -b -m ansible.builtin.command -a "vmstat 1 5"
```

```bash
ansible edge_hosts -b -m ansible.builtin.command -a "docker stats --no-stream"
```

High `wa` with non-zero `si`/`so` confirms disk paging rather than CPU saturation.

### 2. WireGuard Tunnel Drops

When the tunnel drops, public requests stop at the edge with no direct LAN fallback. `pangolin-site.service` (`Restart=always`, `RestartSec=5s`) auto-recovers from Traefik recreates and has held `NRestarts=0` at `12`-`22 MiB` RAM for 24+ hours. Because `StartLimitBurst=10` in `StartLimitIntervalSec=60` stops hot crash loops, bad credentials or endpoints leave the unit `failed` until fixed and re-converged.

```bash
ansible pangolin_clients -b -m ansible.builtin.command -a "systemctl status pangolin-site --no-pager"
```

```bash
ansible pangolin_clients -b -m ansible.builtin.command -a "journalctl -u pangolin-site -n 50 --no-pager"
```

### 3. `server.secret` Mismatch & Rotation

If `pangolin_server_secret` drifts from an initialized `db.sqlite`, `deploy-pangolin-edge.yaml` aborts before rendering `config.yml`. Intentional rotation removes `pangolin` (`docker compose rm -sf pangolin`), backs up `config/pangolin/db/`, runs `pangctl rotate-server-secret` via a one-shot `docker compose run --rm --no-deps --env-file` backed by a `0700` RAM-only `tmpfs`, updates SOPS interactively, and re-runs with `-e pangolin_server_confirm_secret_rotated=true`.

### 4. GeoIP Update Verification

```bash
ansible edge_hosts -b -m ansible.builtin.command -a "systemctl list-timers pangolin-geoip-update.timer --no-pager"
```

```bash
ansible edge_hosts -b -m ansible.builtin.command -a "journalctl -u pangolin-geoip-update.service -n 20 --no-pager"
```

Running `deploy-pangolin-edge.yaml --tags geoip` after rotating a MaxMind key executes `--no-reload`, catching bad credentials during the Ansible run instead of Sunday morning.

### 5. Kernel Updates vs. Docker's `xt_addrtype`

On EL 10, `dockerd` iptables rules require `xt_addrtype` from `kernel-modules-extra`. Because `dnf-automatic` installs security kernels without rebooting, `docker_engine` checks `modprobe -n xt_addrtype` against the running kernel and fails with a clear prompt to reboot if they have drifted.

### 6. CI and Idempotency Boundaries

Every role runs a Docker Molecule suite behind the merge-blocking `Required CI Checks Passed` gate.

- **What Molecule proves:** Second-run idempotence (`changed=0`), secret-free `--check --diff` runs, `zram-generator.conf` rendering, check-mode drift reporting for unloaded `dev-zram0.swap`, unit masking with `.wants/` symlink removal, negative input guardrails (protected core units, string overrides, unsupported unit suffixes, `@` template units, invalid numeric/algorithm inputs, and swap-tier priority ordering), rendered Compose/Traefik validation (pinned digests, caps, PID caps, `:Z`/`:ro,Z` mounts, PQ-preferred TLS 1.3, `systemd-analyze verify`), fail-closed `server.secret` and GeoIP mock-HTTPS guards (corrupt checksums, tar option injection, multi-member archives), and non-root zero-capability `pangolin_client` execution with zero secrets in `/proc/<pid>/cmdline`.
- **What Molecule can't prove:** Test containers don't enforce SELinux, can't `swapon`, can't load kernel `zram.ko`, and skip Docker-in-Docker (`pangolin_server_manage_stack: false`). `edge_host` even moves its test swapfile to `/var/tmp/molecule-swapfile` because GitHub runners leak host `/swapfile` into container `/proc/swaps`. Real SELinux labeling, `zram` activation, WireGuard, ACME, and 1 GiB memory pressure are verified live only.

## Outcome & Verification

- **Live-verified in operation (Built / Active):**
  - Dual-stack GCP `e2-micro` edge VM (Shielded VM, no service account) provisioned via `gcp-edge` and converged via `bootstrap-edge.yaml`, with Tailscale SSH (`tag:edge`) and IAP break-glass SSH both verified.
  - Production Let's Encrypt cert serving `HTTP/2 200` over IPv4 and IPv6 with 1-year HSTS. Live TLS checks confirm ML-KEM hybrid negotiation, classical TLS 1.3 mobile fallback, and SSL alert 70 (`protocol_version`) rejection on TLS 1.2.
  - Steady-state container RSS around `165 MiB` (`pangolin`), `47 MiB` (`traefik`), and `6 MiB` (`gerbil`), with weekly GeoIP active in Pangolin.
  - Two-tier swap and persistent unit masking live-verified post-reboot under SELinux `Enforcing` (post-convergence `--check --diff` rerun `changed=0`): `/dev/zram0` (`512 MiB` `zstd`, priority `100`) active with `271.4 MiB` compressed into `62.8 MiB` total RAM, `/swapfile` active at overflow priority `10` with `0 KiB` used, `vm.swappiness=10` and `vm.page-cluster=0` persisted, all 5 trimmed units (`bluetooth.service`, `fwupd-refresh.timer`, `fwupd.service`, `udisks2.service`, `google-osconfig-agent.service`) remaining `inactive` and `masked` with zero swap/masking unit failures, and `traefik` (`healthy`), `pangolin` (`healthy`), and `gerbil` (`Up`) recovered cleanly.
  - Unprivileged `pangolin-client` LXC (`192.168.1.46`) converged cleanly (`changed=0`), serving the first household app to mobile clients over Wi-Fi and cellular with Badger auth on the web UI.
- **Cost & dual-stack egress caveat (Unverified full cycle):**
  - An earlier Always Free `e2-micro` invoice (`SKU C054-7F72-A02E`, External IP Charge on a Standard/non-Spot VM) billed `$0.00`, but this dual-stack VM hasn't closed a full monthly billing cycle yet.
  - In [variables.tf](../../automation/terraform/modules/gcp-edge/variables.tf), external IPv4 uses `STANDARD` Network Service Tier (`200 GiB/month` free regional egress), while external IPv6 uses `PREMIUM` (the GA `google_compute_subnetwork` default), where Always Free covers only **1 GiB/month** of North America egress. Because Gandi publishes `AAAA` records, modern clients prefer IPv6 via Happy Eyeballs and draw against that 1 GiB `PREMIUM` cap rather than the 200 GiB `STANDARD` IPv4 pool.
- **Planned / not yet built:**
  - Proxmox egress firewall rules restricting `pangolin-client` to approved LAN targets.
  - Non-root UID hardening for `traefik` (`80:8080`/`443:8443` with zero caps) and `pangolin` in `pangolin_server`.
  - Pending-reboot check playbook, migrating `pangolin-client` to `pve-acer` once storage is ready, and routing through Kubernetes ingress ([ADR 0014](../adr/0014-kubernetes-distribution-kubeadm-and-ingress-evaluation.md)).

TLS floor spot check (`-groups X25519MLKEM768` requires OpenSSL 3.5+):

```bash
openssl s_client -connect app.example.com:443 -servername app.example.com -tls1_2 </dev/null
```

```bash
openssl s_client -connect app.example.com:443 -servername app.example.com -tls1_3 -groups X25519MLKEM768 </dev/null
```

The first must fail handshake negotiation. The second should report `TLSv1.3` with the ML-KEM hybrid group.

## When This Design Stops Working

- **Traffic or memory outgrows the free tier:** Sustained IPv6 `PREMIUM` egress past 1 GiB/month (unless adjusted) or workloads outgrowing 1 GiB RAM push costs toward a paid VM, narrowing the advantage over a managed tunnel.
- **High availability becomes required:** A single VM in one zone is a single point of failure and would need a second edge plus health-checked DNS.
- **Patching falls behind:** Digest pinning prevents silent drift, which also means updates only happen when reviewed and bumped.

## Related Implementation & References

- [ADR 0001: Network Topology, Ingress, and External Exposure](../adr/0001-network-topology-ingress-and-external-exposure.md)
- [ADR 0005: Out-of-Band Management and Administrative Mesh](../adr/0005-out-of-band-oob-management-and-administrative-mesh.md)
- [ADR 0013: Internal DNS Namespace and IP Allocation](../adr/0013-internal-dns-namespace-and-ip-allocation.md)
- [Network Architecture](../architecture/network.md) and [Access & Privilege Matrix](../architecture/access-and-privilege-matrix.md)
- [GCP Edge Gateway OpenTofu Module (`gcp-edge`)](../../automation/terraform/modules/gcp-edge/README.md)
- Ansible roles: [`edge_host`](../../automation/ansible/roles/edge_host/), [`admin_access`](../../automation/ansible/roles/admin_access/), [`docker_engine`](../../automation/ansible/roles/docker_engine/), [`pangolin_server`](../../automation/ansible/roles/pangolin_server/), and [`pangolin_client`](../../automation/ansible/roles/pangolin_client/)
- [Ansible README: Cloud Edge, Pangolin Server, and Site Connector Notes](../../automation/ansible/README.md)
