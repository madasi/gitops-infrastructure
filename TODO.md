# Tactical Backlog & Action Items

## Immediate Next Steps (Hypervisor Bootstrap)
- [x] **Flash Installation Media:** Write Proxmox VE ISO to USB drive.
- [x] **Install Proxmox OS:** Provision base OS on `pve-dell01` laptop.
- [ ] **Install Proxmox OS:** Provision base OS on `pve-dell02` laptop.
- [ ] **Install Proxmox OS:** Provision base OS on `pve-acer` laptop.
- [x] **Configure Tailscale OOB (`pve-dell01`):** Install Tailscale directly on `pve-dell01` for emergency administrative mesh access.
- [ ] **Configure Tailscale OOB (`pve-acer`):** Install Tailscale directly on `pve-acer` for emergency administrative mesh access.
- [ ] **Configure Tailscale OOB (`pve-dell02`):** Install Tailscale directly on `pve-dell02` once provisioned.

## Documentation & Architecture
- [x] **Document IPAM:** Create `docs/architecture/network.md` and document Technitium/AT&T DHCP scopes and static infrastructure IP reservations.
- [x] **Define VZDump Retention Policy:** Documented daily/weekly VM backup retention counts per node in `docs/architecture/backups-and-dr.md`.
- [x] **Map Cross-Node Backup Targets:** Documented cross-node Proxmox backup targets in `docs/architecture/backups-and-dr.md`.
- [ ] **Establish Restore Testing Cadence:** Add a recurring task for dry-run worker VM restores from VZDump archives.

## Core Services Deployment
- [ ] **Deploy Centralized SMTP Relay:** Stand up a Postfix container/VM to route unauthenticated internal alerts out via Google Workspace.
- [ ] **Configure External Status Page:** Deploy Uptime Kuma on the GCP `e2-micro` instance.
- [ ] **Wire Prometheus to Status Page:** Configure Alertmanager webhooks to update Uptime Kuma automatically.

## Automation & CI/CD
- [ ] **GitHub Actions Mirroring:** GitLab mirror workflow is active (`.github/workflows/mirror-gitlab.yml`); internal Forgejo mirror remains planned once Forgejo is deployed.
