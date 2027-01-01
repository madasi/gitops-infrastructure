# Case Study: Zero-Open-Port Homelab Ingress with Hardened Pangolin on a GCP `e2-micro` Edge Gateway

## The Problem: Public Hostnames Without a Hole in the Router

I wanted a handful of household web services reachable from phones and laptops on real `*.madasi.com` hostnames, both on home Wi-Fi and on cellular. The hard constraints were simple to state and annoying to satisfy together:

- **Zero open ports on the residential router.** The house sits behind an AT&T residential gateway. Forwarding `80` and `443` to the LAN puts every exposed service on the receiving end of internet-wide scanning, and residential ISPs can change or block inbound behavior without warning.
- **Zero residential WAN IP in public DNS.** If an `A` record points at the house, the house becomes the target. I wanted public DNS to point somewhere I could rebuild or abandon without touching the home network.
- **Tight cost and resource discipline.** The public edge had to run on GCP's Always Free `e2-micro` (2 shared vCPUs, 1 GiB of RAM, 30 GiB `pd-standard` boot disk) running Rocky Linux 10. No load balancers, no paid tunnel tiers, no extra monthly bill for a hobby ingress path.
- **TLS and auth under my control.** I wanted to own the certificates, the TLS policy, and the authentication layer in front of each app instead of handing that to a third party.

That combination rules out the "just open the ports" path and narrows the field quickly.

## Evaluating the Alternatives

I compared four realistic options, weighing them on what actually breaks and who holds the keys:

1. **Residential port forwarding (plus a reverse proxy on the LAN):**
   - Simplest data path and zero cloud dependency.
   - Fails both hard constraints immediately: the WAN IP lands in public DNS, and the router now forwards unsolicited internet traffic straight into the LAN. Dynamic IP changes also mean running a DDNS updater, and any future CGNAT change from the ISP breaks it outright.
2. **Cloudflare Tunnel:**
   - Outbound-only connector, free tier, and a polished dashboard. Operationally, it's the easiest option on this list.
   - The trade-off is trust and lock-in. Cloudflare terminates TLS on its own edge, so every request (headers, cookies, bodies) is decrypted on infrastructure I don't control. It also expects the zone's authoritative DNS to move to Cloudflare, and Cloudflare's service terms restrict some kinds of traffic (large media, for example). I didn't want a vendor sitting in the middle of household auth flows by default.
3. **Tailscale Funnel:**
   - I already run Tailscale as the out-of-band administrative mesh ([ADR 0005](../adr/0005-out-of-band-oob-management-and-administrative-mesh.md)), so this would add zero new software.
   - Funnel exposes services under the tailnet's `*.ts.net` name rather than my own domain, only on a short list of allowed ports, and through relays whose bandwidth and availability I don't control. It also blurs the line I want to keep between the private admin mesh and public ingress. Fine for sharing a one-off demo, wrong for permanent family-facing hostnames.
4. **Self-hosted Pangolin (Pangolin + Gerbil + Traefik) on a minimal cloud VM:**
   - Same outbound-only tunnel model as Cloudflare Tunnel, but the edge is a VM I build, patch, and can destroy. Traefik terminates TLS with my own Let's Encrypt certificates, Pangolin's `badger` middleware puts identity-aware auth in front of each resource, and Gerbil handles the WireGuard side.
   - The cost is ownership: I'm now responsible for the OS baseline, the container stack, upgrades, and fitting all of it into 1 GiB of RAM. That's real toil, and it's the part this case study spends most of its time on.

I picked option 4, which is what [ADR 0001](../adr/0001-network-topology-ingress-and-external-exposure.md) records. To be clear about the trust trade-off: TLS still terminates on a VM running in Google's cloud, so I'm trusting GCP's hypervisor layer. The difference is that no one else's application-layer proxy sits in the request path, and the whole edge can be rebuilt from code.

## Architecture & Mechanical Flow

```text
[ External client: browser or mobile app ]
   │  DNS: Gandi LiveDNS A / AAAA -> edge VM public IPv4 / IPv6
   │  :80  (ACME HTTP-01 + permanent HTTPS redirect)
   │  :443 (TLS 1.3, post-quantum-preferred key exchange)
   ▼
[ GCP e2-micro edge VM: Rocky Linux 10, SELinux enforcing ]
   │  GCP VPC firewall: 80/tcp, 443/tcp, 51820/udp public; 22/tcp from IAP range only
   │  firewalld: public zone (same ports + ssh), tailscale0 in trusted zone
   │  roles: admin_access + edge_host + tailscale, then docker_engine + pangolin_server
   │
   ├─ gerbil    WireGuard endpoint, owns the published 51820/udp, 80/tcp, 443/tcp
   ├─ traefik   shares gerbil's network namespace; TLS termination + badger auth
   └─ pangolin  dashboard/API, SQLite resource config, feeds Traefik via HTTP provider
   ▲
   │  outbound only, initiated from the LAN:
   │  HTTPS control connection + WireGuard tunnel to 51820/udp
   │
[ Proxmox VE 9 host (Debian 13) ]
   └─ pangolin-client LXC (Debian 13, nesting = true)
        role: pangolin_client
        fosrl/cli `pangolin up site` as user pangolin-site
        zero Linux capabilities, userspace WireGuard
           │  plain LAN connections to explicitly configured targets
           ▼
[ Internal LAN services ]
```

Here is what happens on a single request, step by step:

1. **DNS:** Public `A` and `AAAA` records (managed by the reusable `automation/terraform/modules/gcp-edge/` OpenTofu module through Gandi LiveDNS) point at the edge VM's static IPv4 and ephemeral IPv6. The residential WAN IP never appears in public DNS.
2. **TLS termination:** The client connects to `:443`. Gerbil's container publishes the ports, and Traefik runs with `network_mode: "service:gerbil"`, so Traefik answers inside Gerbil's network namespace. Traefik negotiates TLS 1.3 using a Let's Encrypt certificate obtained through the HTTP-01 challenge on `:80`.
3. **Auth and routing:** Traefik pulls its dynamic routers from Pangolin's internal API (`http://pangolin:3001/api/v1/traefik-config`, polled every 5 seconds). Each public resource runs through the `badger` middleware, which checks the request against Pangolin's auth and access rules before anything leaves the edge.
4. **Tunnel hop:** Authorized requests go down the WireGuard tunnel that Gerbil terminates on `51820/udp`. That tunnel was opened from the LAN side: the site connector makes an outbound HTTPS connection to the Pangolin endpoint, receives its tunnel configuration, and brings up WireGuard. Nothing on the residential router accepts inbound connections.
5. **Last mile:** The connector in the `pangolin-client` LXC proxies the request to the target defined for that resource in Pangolin (a specific LAN IP and port) and streams the response back up the tunnel.

### Separation of Duties

The two halves deliberately live in separate inventories and playbooks:

- **Cloud edge (`[edge_hosts]`):** `playbooks/bootstrap-edge.yaml` runs `admin_access`, `edge_host`, and `tailscale`; `playbooks/deploy-pangolin-edge.yaml` runs `docker_engine` and `pangolin_server`. The edge gets its own `become` password, its own `id_edge` SSH keypair (isolated from the LAN keypair with `IdentitiesOnly=yes`), and a single-use, tag-scoped Tailscale join key (`tag:edge`).
- **LAN connector (`[pangolin_clients]`):** `playbooks/deploy-pangolin-client.yaml` runs `pangolin_client` against a dedicated LXC provisioned by OpenTofu, using LAN-side `become` credentials kept separate from the edge's. It shares nothing with the edge except the site credentials the connector needs.
- **Private values:** Domains, the Pangolin `server.secret`, site credentials, and MaxMind credentials live in SOPS files inside **Flint Quill** (my private environment companion repository for live inventory and secrets). The public roles in this repo fail closed if any of those are empty.

On the Tailscale side, the live ACL policy grants admins inbound SSH to `tag:edge` and grants `tag:edge` zero outbound access to the LAN subnet or `tag:server` nodes. The edge can be managed over the mesh, but it can't use the mesh to reach the house.

## Hardening & Engineering Choices

### Cloud Edge OS Baseline (`edge_host` + `admin_access`)

The edge VM is the only thing in this design that accepts unsolicited internet traffic, so its baseline is intentionally boring and strict:

- **Rocky Linux 10 with SELinux enforcing, asserted on every run.** The role refuses to converge on anything older than EL 10 and fails if `ansible_facts['selinux']['mode']` isn't `enforcing`. I'd rather a run fail loudly than silently converge a permissive host.
- **Two firewall layers that agree with each other.** The GCP VPC firewall (from `gcp-edge`) only admits `80/tcp`, `443/tcp`, and `51820/udp` from the internet (plus `21820/udp` when the optional Olm client port is enabled), and limits `22/tcp` to Google's IAP range (`35.235.240.0/20`). Inside the VM, `edge_host` enforces `public` as the default `firewalld` zone with the same ports, disables `cockpit`, and places `tailscale0` in the `trusted` zone. The `ssh` service stays in `public` on purpose: IAP break-glass SSH arrives on the primary NIC, not `tailscale0`, and removing it would lock me out the one time Tailscale is down.
- **Unattended security updates.** `dnf-automatic` applies `security` updates only, on a systemd timer override (`*-*-* 03:00:00` with `60m` randomized delay), with `systemd_inhibit = yes` and `reboot = never`. I chose never-reboot deliberately: an unplanned reboot of the only public ingress at 3 AM is worse than a kernel that waits for me (see the kernel-module failure mode below).
- **Swap that survives the reality of 1 GiB.** A 2 GiB `/swapfile` with a persistent `swapfile_t` SELinux fcontext, mode `0600`, and `sw,nofail` in `/etc/fstab`, plus `vm.swappiness=10` in `/etc/sysctl.d/99-edge-host.conf`. The `nofail` matters more than it looks: the VM has the serial console disabled, so a boot that hangs on a broken swap entry is a boot I can't see or fix without detaching the disk.
- **Sudoers precedence over the cloud agent.** The Google guest agent drops `google_sudoers` (`%google-sudoers ALL=(ALL:ALL) NOPASSWD:ALL`) into `/etc/sudoers.d/`. Because `sudoers(5)` is last-match-wins, `admin_access` writes `/etc/sudoers.d/zz-admin-access-<user>` with an explicit `PASSWD: ALL` so it sorts after cloud-agent drop-ins and passwordless root can't sneak back in.
- **Zero cloud credentials on the VM.** The `gcp-edge` module deliberately omits `service_account`, and Traefik uses HTTP-01 instead of DNS-01, so the internet-facing box holds neither GCP API credentials nor a DNS write token.

### Hardened Container Engine & Pangolin Stack (`docker_engine` + `pangolin_server`)

**Docker Engine** comes from the official signed Docker CE EL repository (never `curl | bash`), with the RPM GPG key downloaded against a pinned SHA-256 digest and `repo_gpgcheck: true`. The rendered `/etc/docker/daemon.json` is validated with `dockerd --validate` before it lands and sets `selinux-enabled: true`, `icc: false`, `no-new-privileges: true`, `live-restore: true`, `userland-proxy: false`, and `json-file` log rotation (`10m` x `3`). `docker_engine_users` defaults to an empty list, because `docker` group membership is root-equivalent and would quietly bypass the `PASSWD: ALL` sudoers policy above.

**The Pangolin stack** lives under `/opt/pangolin` and is rendered by `pangolin_server`:

- **Pinned images by digest.** `fosrl/pangolin:1.29.1`, `fosrl/gerbil:1.6.1`, and `traefik:v3.8.3` are all pinned with `@sha256:` multi-arch digests. A retagged upstream image can't change what runs on the edge without a reviewed PR.
- **Minimal capabilities.** Every service starts from `cap_drop: [ALL]`. Gerbil adds back only `NET_ADMIN` (it manages the WireGuard interface), Traefik adds back only `NET_BIND_SERVICE`, and Pangolin gets nothing. `SYS_MODULE` is never granted: the role preloads the host `wireguard` kernel module through `/etc/modules-load.d/` instead of letting a container load kernel modules.
- **Per-service memory and PID limits sized for the box.** `768m` for Pangolin (the Node.js V8 heap needs real headroom; `512m` left it close to OOM), `192m` for Traefik, `128m` for Gerbil, with PID caps of `256` / `256` / `128`.
- **Split SELinux mount labels.** Writable state (Pangolin config and SQLite, Gerbil's key, Traefik's `acme.json`) mounts with `:Z` private relabeling. Traefik's config directory and plugin directory mount `:ro,Z`, so even a compromised Traefik process can't rewrite its own routing config or plugin code.
- **SHA-256-verified `badger` plugin, no runtime plugin pulls.** Instead of letting Traefik download its plugin from the internet at startup, the role fetches `github.com/fosrl/badger` `v1.7.0` against a pinned archive SHA-256, extracts it into a `localPlugins` directory, and records a marker so it only re-extracts when the pinned hash changes. The version and hash are also stamped as Traefik container labels, which forces a container recreate (and fresh `:ro,Z` labels) whenever the plugin changes.
- **Post-quantum-preferred TLS 1.3, zero TLS 1.2.** `minVersion: VersionTLS13` with `core.strictTLSOptions: true` and a curve preference list of `X25519MLKEM768`, `SecP256r1MLKEM768`, `SecP384r1MLKEM1024`, then classical `X25519` and `CurveP256`. I originally shipped this as PQ-only, then hit the obvious real-world problem: mobile apps built on OkHttp/BoringSSL didn't negotiate ML-KEM yet and simply failed to connect. The fix was to keep ML-KEM hybrids first (so capable clients get PQ key exchange) and allow classical TLS 1.3 groups as a fallback, while still rejecting TLS 1.2 entirely.
- **Proxy edge cases closed by default.** Both entrypoints set `aliasHeadersStrategy: reject` and disallow encoded slashes and encoded question marks, Traefik's dashboard and insecure API are off, `ping` is bound to loopback (`127.0.0.1:8082`), and the dashboard routes send HSTS for one year.
- **Quiet, invite-only control plane.** Pangolin and Traefik telemetry and version checks are disabled, the integration API is off, self-signup without an invite is disabled, and users can't create their own orgs.
- **Secrets never printed.** Every task that validates or renders `server.secret`, the ACME email, or MaxMind credentials uses `no_log: true`, and `config.yml` and `traefik_config.yml` render at mode `0600` under `0700` directories.
- **Host-side GeoIP updates instead of another container.** Pangolin can use MaxMind's `GeoLite2-Country` database for country-based access rules. The common pattern is a `geoipupdate` sidecar container, but an always-on container to do one download a week is a bad trade on 1 GiB of RAM. Instead, the role installs a host script (`/usr/local/libexec/pangolin-geoip-update.sh`) driven by a weekly `pangolin-geoip-update.timer` (`Sun 04:15 America/Chicago` with `15m` jitter, `NoNewPrivileges=true`, `PrivateTmp=true`). The script fetches the published SHA-256 first, skips the download entirely if it matches the stored marker, verifies the tarball with `sha256sum -c`, refuses archives with anything other than exactly one safely named `.mmdb` member (using `tar --no-wildcards --` to block option injection), installs atomically, recreates only the `pangolin` container, and only then commits the new SHA-256 marker. If the recreate fails, the marker stays stale and the next run retries. The MaxMind credentials live in a host-only `0600` `netrc` that is never mounted into any container, and only `./config/geoip` is mounted into Pangolin, read-only.
- **Fail-closed `server.secret` rotation guard.** Pangolin encrypts stored secrets in its SQLite database with `server.secret`. If that value changes after first startup (a SOPS typo, a restored backup, the wrong inventory), the database becomes undecryptable. Before rendering `config.yml`, the role checks whether `config/pangolin/db/db.sqlite` exists. If it does, the role reads the on-disk `config.yml` and refuses to continue when the secret differs, and it also refuses when the database exists but `config.yml` is missing (because it can't prove the secret matches). The only way past is an explicit `-e pangolin_server_confirm_secret_rotated=true` after following the rotation runbook.

### Non-Root LAN Site Connector (`pangolin_client`)

The connector is the only component inside the house that talks to the edge, so it gets the tightest box:

- **Checksum-pinned binary.** The role downloads the `fosrl/cli` `0.25.0` static binary from GitHub releases with a pinned SHA-256 and installs it as `root:root` `0755`. Upgrades require bumping `pangolin_client_version` and `pangolin_client_binary_sha256` together in the same PR. (Upstream now recommends `fosrl/cli` over the older standalone `newt` connector for new sites, so I started there.)
- **Dedicated non-root user with zero capabilities.** It runs `pangolin up site` as the `pangolin-site` system user (`/usr/sbin/nologin`). Because `fosrl/cli` implements WireGuard in userspace, it doesn't need `CAP_NET_ADMIN` or a kernel WireGuard interface, so the unit sets `CapabilityBoundingSet=` and `AmbientCapabilities=` to empty.
- **Strict systemd sandboxing.** `NoNewPrivileges=true`, `ProtectSystem=strict`, `ProtectHome=true`, `PrivateTmp=true`, `PrivateDevices=true`, `ProtectProc=invisible`, `MemoryDenyWriteExecute=true`, `RestrictNamespaces=true`, `RestrictSUIDSGID=true`, `RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX AF_NETLINK`, `SystemCallFilter=@system-service` minus `@privileged @resources`, `MemoryMax=256M`, and `TasksMax=128`. Some of these directives need `nesting = true` on the Proxmox VE 9 / Debian 13 LXC, which the OpenTofu container definition sets.
- **Secrets out of `argv` and out of reach of the service user.** The endpoint (`https://` only), site ID, and site secret render into `/etc/pangolin-site/pangolin-site.env` (`0600`, `root:root`, inside a `0700` root-owned directory, `no_log: true`). systemd reads the file as root and injects the values via `EnvironmentFile`, so the secret never shows up in `/proc/<pid>/cmdline` and the unprivileged `pangolin-site` user can't read the file on disk. The CLI does persist its own runtime state to `site.json` under a `0700` `StateDirectory` (`0600` via `UMask=0077`), and the environment file overrides it on every restart, so rotating the site secret is just a SOPS edit and a playbook run.

## Threat Model & Guardrails

Being explicit about what this design buys (and what it doesn't) keeps me honest about the risk I'm actually carrying:

- **What it protects against:**
  - Internet scanning and direct exploitation of the residential connection: the router forwards nothing, and the WAN IP isn't published in DNS for these services.
  - Supply-chain drift on the edge: images, the `badger` plugin, the Docker GPG key, the connector binary, and the GeoIP tarball are all verified against pinned digests before they run.
  - Lateral movement from a compromised edge into the house over the admin mesh: `tag:edge` has no outbound Tailscale grants to the LAN.
  - Cloud credential theft from the edge: there is no service account on the VM and no DNS write token.
  - Accidental self-inflicted outages: the `server.secret` guard, `dockerd --validate`, and SELinux/OS assertions fail closed before they can brick the stack.
- **What it does not protect against:**
  - **Compromise of the edge host or the Pangolin admin plane.** TLS terminates there, so an attacker with root on the VM sees plaintext for every proxied request and can reconfigure resources. Worse, they could point a resource at any LAN address the connector LXC can reach. Right now that LXC has no egress filtering (no Proxmox firewall rules restricting it to the intended targets), so the connector's network reach is the real blast radius. Scoping that down is the obvious next hardening step.
  - **Upstream dependencies.** A compromised Gandi account can repoint DNS, Let's Encrypt outages or rate limits block certificate renewal, and GCP controls the hypervisor and the network path to the VM. Tailscale's coordination servers remain a dependency for the admin path (with IAP as the fallback).
  - **Vulnerabilities in the exposed apps themselves.** Badger auth sits in front of each resource, but some mobile apps need API path bypass rules to work, and anything reachable through a bypass is only as safe as the app behind it.
  - **Outbound traffic from the LAN.** This hides the WAN IP from inbound discovery only. Anything the house initiates outbound (updates, email, API calls) still originates from the residential IP.
  - **Availability.** It's a single `e2-micro` in a single zone with no failover. If the VM dies, public access is down until I rebuild it (which the OpenTofu module and roles make a re-run, not a research project).

## Failure Modes, Operational Constraints & Verification

### 1. Disk-Swap Thrash on 1 GiB of RAM

This is the one that actually bit me. During an Ansible run with Traefik activity on the edge, Pangolin 2FA requests and the connector's token refresh started timing out (`499` in the logs). The box wasn't out of memory in the OOM-killer sense; it was thrashing:

- Load average around `7.1` to `7.8` on 2 shared vCPUs, roughly `90%` I/O wait, and 5 processes stuck in `D` state.
- About `570 MiB` of swap in use, with about `210 MiB` of Pangolin's Node.js main thread paged out to `/swapfile`.
- The 30 GiB `pd-standard` boot disk has a very low read IOPS ceiling (roughly 22 IOPS at that size), so paging that memory back in stalled everything, and the Google guest agent respawning its plugins under the stall made it worse.
- Traefik's original Compose healthcheck used a 5-second timeout, so spawning `traefik healthcheck` under the stall added process churn and tripped false-unhealthy states.

The immediate fix was to parameterize and relax the Traefik healthcheck for burstable VMs (`30s` interval, `10s` timeout, `3` retries, `15s` start period) and keep the per-container memory limits realistic. The durable fix (compressed in-RAM `zram` swap at a higher priority than `/swapfile`, plus trimming idle daemons) is **planned, not built**; `zram.ko` already ships with the Rocky Linux 10 kernel, so it's a role change, not a new dependency.

Quick diagnostics I reach for (run from the Ansible directory of the private inventory, so `become` comes from SOPS instead of a manual `sudo` prompt):

```bash
ansible edge_hosts -b -m ansible.builtin.command -a "vmstat 1 5"
```

```bash
ansible edge_hosts -b -m ansible.builtin.command -a "docker stats --no-stream"
```

High `wa` and non-zero `si`/`so` columns in `vmstat` mean paging, not CPU, is the bottleneck.

### 2. WireGuard Tunnel Drops

If the tunnel drops, public requests stop at the edge; nothing falls back to a direct path into the house, which is the point. The connector unit uses `Restart=always` with `RestartSec=5s`, and I've watched it reconnect on its own after Traefik was recreated on the edge. In steady state it has run for over 24 hours with `NRestarts=0` and roughly 12 to 22 MiB of RAM.

One caveat worth knowing: the unit also sets `StartLimitBurst=10` within `StartLimitIntervalSec=60`. If the binary exits immediately on every start (a revoked site secret, a wrong endpoint), systemd will eventually stop retrying and leave the unit `failed` until the config is fixed and the unit is reset. That's intentional (no hot crash loop), but it means "tunnel down" sometimes requires a playbook re-run, not just patience.

```bash
ansible pangolin_clients -b -m ansible.builtin.command -a "systemctl status pangolin-site --no-pager"
```

```bash
ansible pangolin_clients -b -m ansible.builtin.command -a "journalctl -u pangolin-site -n 50 --no-pager"
```

### 3. `server.secret` Mismatch (Fail-Closed by Design)

If the SOPS value for `pangolin_server_secret` no longer matches the initialized database, `deploy-pangolin-edge.yaml` stops with an explicit "Refusing to overwrite server.secret on an initialized Pangolin database" error before rendering anything. That's the desired behavior: the alternative is a running stack that can't decrypt its own stored secrets.

Intentional rotation follows a fixed sequence: stop and remove the `pangolin` container (`docker compose rm -sf pangolin`), back up `config/pangolin/db/`, run `pangctl rotate-server-secret` through a one-shot `docker compose run --rm --no-deps --env-file ...` with the env file on a `0700` RAM-backed `tmpfs` (so neither secret touches disk or `argv`), update SOPS interactively, and re-run the playbook with `-e pangolin_server_confirm_secret_rotated=true` so Docker re-applies `:Z` MCS labels cleanly on recreate.

### 4. GeoIP Update Verification

A weekly job that silently stops working is worse than no job, so I check both the timer and the script's own output:

```bash
ansible edge_hosts -b -m ansible.builtin.command -a "systemctl list-timers pangolin-geoip-update.timer --no-pager"
```

```bash
ansible edge_hosts -b -m ansible.builtin.command -a "journalctl -u pangolin-geoip-update.service -n 20 --no-pager"
```

The script prints either `GeoIP GeoLite2-Country already up to date (<sha-prefix>)` or `Updated GeoIP GeoLite2-Country (<sha-prefix>)`. Rotating the MaxMind license key and re-running with `--tags geoip` automatically runs the script with `--no-reload`, so a bad key fails during the Ansible run instead of silently at 4 AM on Sunday.

### 5. Kernel Updates vs. Docker's `xt_addrtype`

On EL 10, `dockerd`'s iptables rules need the `xt_addrtype` module from `kernel-modules-extra`. Because `dnf-automatic` installs security kernels but never reboots, the running kernel can fall behind the installed `kernel-modules-extra`. `docker_engine` checks `modprobe -n xt_addrtype` against the running kernel, tries to install the matching package, and fails with a clear "reboot into the updated kernel and re-run" message if it still can't find the module. Reboots are a manual, planned step today; a pending-reboot check playbook is on the future-work list.

### 6. CI and Idempotency Checks

Every role here has a Docker-based Molecule scenario (`destroy`, `syntax`, `create`, `prepare`, `converge`, `idempotence`, `verify`, `destroy`) wired into the `Ansible Role Molecule Tests` matrix behind the single merge-blocking `Required CI Checks Passed` gate. Being candid about what those tests can and can't prove:

- **What Molecule proves:** second-run idempotence (`changed=0`), steady-state and fresh-host `--check --diff` runs that leak no secrets, digest-pinned images, minimal caps, PID limits, healthchecks and split `:Z` / `:ro,Z` mounts in the parsed Compose file (plus `docker compose config --quiet`), PQ-preferred TLS 1.3 and hardened Traefik settings in the rendered configs, `systemd-analyze verify` on the GeoIP and connector units, the `server.secret` guard failing closed on mismatch and on missing `config.yml`, GeoIP updater rejection of corrupted digests, tar option-injection, and multi-member archives (against a local mock MaxMind HTTPS server), and, for the connector, a non-root user with zero capabilities and no `SITE_ID` or `SITE_SECRET` in `/proc/<pid>/cmdline`.
- **What it can't prove:** The containers don't run SELinux enforcing, can't `swapon`, and don't run the Compose stack itself (`pangolin_server_manage_stack: false` in CI, no Docker-in-Docker). The `edge_host` scenario even moves the swapfile to `/var/tmp/molecule-swapfile`, because GitHub's Ubuntu runners mount `/swapfile` on the host and it shows up in the container's `/proc/swaps`. Real SELinux labeling, real WireGuard, real ACME, and real memory pressure are only verified live.

## Outcome & Verification

- **Live-verified in operation (Built / Active):**
  - The GCP `e2-micro` edge VM is provisioned through the `gcp-edge` OpenTofu module (Shielded VM, no service account, dual-stack) and converged with `bootstrap-edge.yaml`, with Tailscale SSH on `tag:edge` and IAP break-glass SSH both tested.
  - The Pangolin stack is running with a production Let's Encrypt certificate on the dashboard hostname, answering `HTTP/2 200` over both IPv4 and IPv6 with a one-year HSTS header.
  - TLS posture checked live: ML-KEM hybrid groups negotiate for capable clients, classical TLS 1.3 works for mobile apps that lack ML-KEM, and TLS 1.2 handshakes are rejected with a `protocol_version` alert (SSL alert 70).
  - The dedicated `pangolin-client` LXC (Debian 13 on Proxmox VE 9) runs the connector with a repeat `--check --diff` reporting `changed=0`, and the first household app is reachable from the official mobile apps over both Wi-Fi and cellular, with Badger auth in front of the web UI.
  - Steady-state footprint on the edge: Pangolin around `165 MiB` of its `768 MiB` limit, Traefik around `47 MiB` of `192 MiB`, and Gerbil around `6 MiB` of `128 MiB`.
  - The weekly GeoIP timer is armed, the updater converged with `--check --diff` reporting `changed=0`, and country data shows up in the Pangolin dashboard.
  - A Standard-tier external IPv4 attached to an Always Free `e2-micro` billed at `$0.00` on my GCP invoice, so the cost constraint held.
- **Planned / not yet built:**
  - `zram` compressed swap and idle daemon trimming in `edge_host`.
  - Egress filtering on the connector LXC so it can only reach the intended service targets.
  - Routing public traffic into Kubernetes cluster ingress (still planned; see [ADR 0014](../adr/0014-kubernetes-distribution-kubeadm-and-ingress-evaluation.md)). Today the connector targets individual LAN services directly.
  - Moving the connector from its temporary Proxmox node to its long-term host once that node is online.

For spot checks from any workstation, these two commands cover the TLS floor (substitute a real public hostname; `-groups X25519MLKEM768` needs OpenSSL 3.5 or newer):

```bash
openssl s_client -connect app.example.com:443 -servername app.example.com -tls1_2 </dev/null
```

```bash
openssl s_client -connect app.example.com:443 -servername app.example.com -tls1_3 -groups X25519MLKEM768 </dev/null
```

The first should fail the handshake; the second should report `TLSv1.3` with the ML-KEM hybrid group.

## When This Design Stops Working

This setup is sized for a household: a handful of low-traffic apps, one operator, and tolerance for an occasional outage while I rebuild a VM. It stops being the right answer when:

- **Traffic or memory outgrows the free tier.** Sustained bandwidth beyond the free egress allowance or more Pangolin resources than 1 GiB can hold means paying for a bigger VM, at which point the cost argument against a managed tunnel weakens.
- **Availability starts to matter.** A single VM in a single zone is a single point of failure. If family members depend on these services the way they depend on email, I'd need a second edge and health-checked DNS, and that's a different design.
- **I can't keep up with upstream.** Pangolin, Gerbil, Traefik, and the connector all move quickly, and digest pinning means nothing updates unless I review and bump it. If patching falls behind, a pinned-but-stale edge is worse than a managed service that patches itself.

## Related Implementation & References

- [ADR 0001: Network Topology, Ingress, and External Exposure](../adr/0001-network-topology-ingress-and-external-exposure.md)
- [ADR 0005: Out-of-Band Management and Administrative Mesh](../adr/0005-out-of-band-oob-management-and-administrative-mesh.md)
- [ADR 0013: Internal DNS Namespace and IP Allocation](../adr/0013-internal-dns-namespace-and-ip-allocation.md)
- [Network Architecture](../architecture/network.md) and [Access & Privilege Matrix](../architecture/access-and-privilege-matrix.md)
- [GCP Edge Gateway OpenTofu Module (`gcp-edge`)](../../automation/terraform/modules/gcp-edge/README.md)
- Ansible roles: [`edge_host`](../../automation/ansible/roles/edge_host/), [`admin_access`](../../automation/ansible/roles/admin_access/), [`docker_engine`](../../automation/ansible/roles/docker_engine/), [`pangolin_server`](../../automation/ansible/roles/pangolin_server/), and [`pangolin_client`](../../automation/ansible/roles/pangolin_client/)
- [Ansible README: Cloud Edge, Pangolin Server, and Site Connector Notes](../../automation/ansible/README.md)
