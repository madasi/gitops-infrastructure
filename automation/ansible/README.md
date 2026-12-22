# Ansible Automation Usage

## Running Playbooks (Role & SOPS Config Discovery)

`ansible.cfg` lives inside `automation/ansible/` and configures `inventory/inventory.ini`, `roles_path = roles`, and the `community.sops.sops` vars plugin.

Run Ansible from inside `automation/ansible/` so Ansible loads `automation/ansible/ansible.cfg` automatically:

```bash
cd automation/ansible
ansible-playbook playbooks/baseline-access.yaml --syntax-check
ansible-playbook playbooks/baseline-access.yaml --limit dns-primary --tags access
ansible-playbook playbooks/harden-proxmox.yaml --limit pve-acer
ansible-playbook playbooks/harden-proxmox.yaml --limit pve-dell01 --tags proxmox
ansible-playbook playbooks/configure-dns.yaml --tags install -e technitium_dns_installer_sha256=<sha256>
ansible-playbook playbooks/configure-dns.yaml
ansible-playbook playbooks/configure-dns.yaml -e technitium_api_http_fallback=true
```

> **Note (`harden-proxmox.yaml` always-on repo preflight):** `playbooks/harden-proxmox.yaml` runs a `proxmox_host` repository preflight in `pre_tasks` tagged `always`. Even when you narrow a run with `--tags access` or `--tags ssh`, it validates Debian 12 / Proxmox VE 8 and removes Proxmox Enterprise APT repositories first (configuring No-Subscription repos without running `apt upgrade`) so `admin_access` will not fail on `apt update` on fresh Proxmox hosts.

### Technitium DNS Notes (`playbooks/configure-dns.yaml`)

- **Fresh bootstrap order (`--tags install`):** On a brand-new DNS LXC, `technitium_api_token` does not exist until Technitium is installed and running. Run `--tags install` first so the install exits cleanly (`failed=0`), mint the least-privilege `ansible-svc` API token (Zones + Settings) in Technitium's UI, encrypt it into `inventory/group_vars/all/secrets.sops.yaml`, and then run the full `playbooks/configure-dns.yaml` playbook. *(An untagged run on a fresh host will still install and start `dns.service` first, then stop at the API token assertion.)*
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

If invoking `ansible-playbook` from the repository root, explicitly pass `ANSIBLE_CONFIG`:

```bash
ANSIBLE_CONFIG=automation/ansible/ansible.cfg \
  ansible-playbook automation/ansible/playbooks/baseline-access.yaml --syntax-check
```

## Installing Pinned Collections

```bash
ansible-galaxy collection install -r automation/ansible/requirements.yml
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
```
