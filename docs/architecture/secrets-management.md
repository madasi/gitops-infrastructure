# Secrets Management Architecture (SOPS + age)

## Overview
All sensitive configuration values (Proxmox API tokens, Technitium service credentials, `ansible_become_pass`, Tailscale auth keys, and application credentials) are encrypted at rest inside Git using **Mozilla SOPS** and **age** keys ([ADR 0002](../adr/0002-gitops-secret-management.md)). Plaintext secrets are never committed to repository history or stored in CI runners.

```text
[ Local Workstation ] ──(sops -e -i)──► [ Git Repo (*.sops.yaml) ]
                                                │
                        ┌───────────────────────┴───────────────────────┐
                        ▼                                               ▼
      [ Ansible vars_plugin (Auto-Decrypt) ]          [ Argo CD Repo Server (Planned) ]
        └─ Loads *.sops.yaml in group_vars/all/         └─ Decrypts via mounted age Secret
```

## Encryption Scope & `.sops.yaml` Policy
Encryption rules are enforced by `.sops.yaml` at the repository root:
* **Two-File SOPS Split:**
  * `automation/ansible/group_vars/all/secrets.sops.yaml` stores human-managed operator secrets (passwords, external API keys, static credentials).
  * `automation/ansible/group_vars/all/generated.sops.yaml` stores machine-minted credentials written automatically by Ansible (such as Proxmox API tokens) so automated runs never reformat or overwrite operator comments in `secrets.sops.yaml`.
* **Encrypted Keys Only:** SOPS encrypts secret values while leaving YAML structure and metadata readable for clean `git diff` reviews and automated CI ciphertext verification (`scripts/check_sops_ciphertext.py`).
* **Sanitized Templates:** Public `.example` templates (such as `terraform.tfvars.example` and `.env.example`) document required variable names without real values.

## Tooling Integration

### Ansible (`automation/ansible/`)
* `ansible.cfg` enables both native group vars and SOPS decryption via:
  ```ini
  vars_plugins_enabled = host_group_vars,community.sops.sops
  ```
* All `*.sops.yaml` files inside `automation/ansible/group_vars/all/` (`secrets.sops.yaml` and `generated.sops.yaml`) are decrypted transparently in memory during playbook runs using the operator's local `age` private key (`~/.config/sops/age/keys.txt`).
* All tasks handling secrets or API tokens enforce `no_log: true` and never output secret values via `debug`.

### OpenTofu (`automation/terraform/`)
* Sensitive provider credentials are read at runtime via the `carlpett/sops` provider from the encrypted SOPS files in `automation/ansible/group_vars/all/`.
* OpenTofu state (`terraform.tfstate` and backups) uses native client-side state encryption (`encryption {}` block in `providers.tf`) so encrypted state can be safely committed to Git without leaking sensitive resource attributes in plaintext.

### Kubernetes & Argo CD (Planned)
* During cluster bootstrap, the `age` private key will be injected once into the `argocd` namespace as a Kubernetes `Secret` (`helm-secrets-age-key`) so `argocd-repo-server` can decrypt SOPS-encrypted manifests in memory during reconciliation.

## Key Backup, Recovery & Rotation

### Key Storage & Offline Backup
* **Active Workstation Key:** `~/.config/sops/age/keys.txt` (restricted permissions `0600`, never synced to public cloud drives unencrypted).
* **Primary Backup:** Stored in a dedicated **1Password** vault entry (`Homelab SOPS age Master Key`) containing both the `AGE-SECRET-KEY-1...` private key and the `age1...` public recipient.
* **Offline Recovery Copy:** Backed up to offline encrypted removable media stored separately from the primary workstation so encrypted secrets remain recoverable if both the workstation and Kubernetes cluster fail simultaneously.

### Key Rotation Procedure
1. Generate a new `age` keypair (`age-keygen -o ~/.config/sops/age/keys-new.txt`) and record the new `age1...` public key.
2. Update `.sops.yaml` with the new public recipient (or temporarily include both old and new recipients during transition).
3. Re-encrypt every `*.sops.yaml` file in the repository using `sops updatekeys <file>`.
4. Verify decryption (`sops -d <file> > /dev/null`) and CI ciphertext checks (`python3 scripts/check_sops_ciphertext.py`).
5. Back up the new private key to 1Password and offline media, update the in-cluster Argo CD secret (once deployed), and retire the old key.
