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
```

> **Note (`harden-proxmox.yaml` tag prerequisite):** On a fresh Proxmox VE 8.x host, run the full playbook or `--tags proxmox` *before* using `--tags access` or `--tags ssh` standalone. Running `--tags access` skips `proxmox_host` repository cleanup, which causes `admin_access`'s `apt` cache update to fail against the default Proxmox Enterprise repositories.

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
```
