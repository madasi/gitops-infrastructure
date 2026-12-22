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
```

> **Note (`harden-proxmox.yaml` always-on repo preflight):** `playbooks/harden-proxmox.yaml` runs a `proxmox_host` repository preflight in `pre_tasks` tagged `always`. Even when you narrow a run with `--tags access` or `--tags ssh`, it validates Debian 12 / Proxmox VE 8 and removes Proxmox Enterprise APT repositories first (configuring No-Subscription repos without running `apt upgrade`) so `admin_access` will not fail on `apt update` on fresh Proxmox hosts.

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
