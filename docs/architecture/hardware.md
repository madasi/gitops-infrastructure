# Physical Hardware Inventory

## Hypervisor Nodes

Consumer laptops repurposed as independent, standalone Proxmox VE 9.x hypervisors (see [ADR 0010](../adr/0010-proxmox-standalone-nodes.md)).

| Hostname | Role | Make / Model | CPU | RAM | Storage | Management IP | Primary MAC | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `pve-dell01` | Control Plane & Core LXC Host | Dell Inspiron 3542 | Intel Core i3-4030U @ 1.90 GHz (2c/4t) | 8 GB DDR3L | 500 GB Samsung 850 EVO SSD | `192.168.1.40` | `TBD` | **Active** |
| `pve-acer` | Heavy Worker & Docker VM Host | Acer Predator Helios 300 (`PH315-51-78NP` / `N17C1`) | Intel Core i7-8750H @ 2.20 GHz (6c/12t) | 16 GB DDR4 (verify on install) | NVMe + SATA (verify on install) | `192.168.1.41` | `TBD` | **Queued** |
| `pve-dell02` | Secondary Worker Host | Dell Inspiron 3542 | Verify on install | Verify on install | Verify on install | `192.168.1.42` | `TBD` | **Queued** |

### Physical & BIOS Hardening Checklist (Per Node)
* **Battery Safety:** External removable battery pack removed on the Dell Inspiron 3542 laptops (`pve-dell01`, `pve-dell02`) to eliminate thermal swelling risk under 24/7 AC operation.
* **BIOS Settings:** Intel Virtualization Technology (`VT-x` / `VT-d`) enabled; **AC Recovery / Power After AC Loss** set to `Power On` for unattended recovery after power flickers; keep the discrete GPU enabled on `pve-acer` for planned local LLM and/or Jellyfin hardware transcoding workloads on `docker-01`.
* **Host OS Baseline:** Proxmox VE 9.x (Debian 13 `trixie`) installed on `ext4` (avoiding ZFS ARC RAM overhead on 8 GB hosts), with `HandleLidSwitch=ignore` and `HandleLidSwitchExternalPower=ignore` configured via `/etc/systemd/logind.conf.d/10-proxmox-lid-ignore.conf`.

## Management Workstations

| Role | Environment | Notes |
| :--- | :--- | :--- |
| Primary Operator Workstation | Linux desktop workstation | Runs OpenTofu, Ansible, `kubectl`, and `sops`/`age` CLI tooling; kept outside cluster automation. |
| Secondary Operator Workstation | Portable laptop (Linux / WSL2) | Secondary workstation for remote management and repository sync. |
