# Secrets Management Architecture (SOPS + age)

## Overview
All sensitive configuration values (Proxmox API tokens, Technitium service credentials, `ansible_become_pass`, Tailscale auth keys, and application credentials) are encrypted at rest inside Git using **Mozilla SOPS** and **age** keys ([ADR 0002](../adr/0002-gitops-secret-management.md)). Plaintext secrets are never committed to repository history or stored in CI runners.

```text
[ Local Workstation ] ──(sops -e -i)──► [ Flint Quill Private Repo (*.sops.yaml) ]
                                                        │
                            ┌───────────────────────────┴───────────────────────────┐
                            ▼                                                       ▼
      [ Ansible vars_plugin (Auto-Decrypt) ]                      [ Argo CD Repo Server (Planned) ]
        └─ Loads *.sops.yaml in group_vars/                         └─ Decrypts via mounted age Secret
```

## Encryption Scope & `.sops.yaml` Policy
This public repository holds reusable automation, validation tooling (`scripts/`), and sanitized templates (`.sops.yaml.example`, `*.example`), while all live encrypted secrets and OpenTofu state files live in **Flint Quill**, a separate private environment companion repository. Keeping `.sops.yaml` out of this public repository ensures `scripts/check_sops_ciphertext.py` fails closed if any `*.sops.yaml` or `*.tfstate` file is accidentally committed here.

Encryption rules are enforced by `.sops.yaml` at the root of **Flint Quill**:
* **Two-File SOPS Split (plus group isolation):**
  * `secrets.sops.yaml` stores human-managed operator secrets (passwords, external API keys, static credentials), scoped per inventory group in **Flint Quill** (`group_vars/homelab/`, `group_vars/dns_servers/`, `group_vars/edge_hosts/`, `group_vars/pangolin_clients/`) so edge hosts never inherit LAN credentials.
  * `ansible/inventory/group_vars/proxmox_hosts/generated.sops.yaml` stores machine-minted credentials written automatically by Ansible (such as Proxmox API tokens from `proxmox_tofu_user`) so automated runs never reformat or overwrite operator comments in `secrets.sops.yaml`, and so `edge_hosts` and `lxc_hosts` never inherit Proxmox credentials. Humans do not hand-edit `generated.sops.yaml`.
  * See [Access & Privilege Traceability Matrix](access-and-privilege-matrix.md) for the scoped privileges, explicit exclusions, and lifecycle/expiry policies of every automation credential.
* **How Key Selection Works (Encryption vs. Decryption):**
  * **Decryption (`~/.config/sops/age/keys.txt`):** SOPS and the OpenTofu `age` key provider try every `AGE-SECRET-KEY-...` entry present in `keys.txt` until one matches the recipient metadata embedded in the encrypted file. Keys in `keys.txt` do not need "old" or "new" labels.
  * **Encryption (`.sops.yaml`):** SOPS and `scripts/tofu-age-key-provider.py` encrypt exclusively to the `age1...` (or post-quantum `age1pq1...`) public recipient(s) configured in `.sops.yaml` at the repository root, never to unlisted keys in `keys.txt`.
* **Encrypted Keys Only:** SOPS encrypts secret values while leaving YAML structure and metadata readable for clean `git diff` reviews and automated CI ciphertext verification (`scripts/check_sops_ciphertext.py`).
* **Sanitized Templates:** Public `.example` templates (such as `.sops.yaml.example`, `inventory.ini.example`, and `*.sops.yaml.example`) document required variable names without real values.

## Tooling Integration

### Ansible (`automation/ansible/` + private inventory)
* `ansible.cfg` enables both native group vars and SOPS decryption via:
  ```ini
  vars_plugins_enabled = host_group_vars,community.sops.sops
  ```
* Encrypted `*.sops.yaml` files inside **Flint Quill**'s `ansible/inventory/group_vars/` are decrypted transparently in memory during playbook runs using the operator's local `age` private key (`~/.config/sops/age/keys.txt`).
* All tasks handling secrets or API tokens enforce `no_log: true` and never output secret values via `debug`.

### OpenTofu (`automation/terraform/` + thin private root stacks)
* Reusable OpenTofu modules live in `automation/terraform/modules/`, and live root stacks live in **Flint Quill** under `terraform/<stack>/`. Sensitive provider credentials are read at runtime via the `carlpett/sops` provider from the encrypted SOPS files inside **Flint Quill**.
* OpenTofu state (`terraform.tfstate`) uses native client-side state encryption (`encryption {}` block in each root stack's `providers.tf`) wired to `scripts/tofu-age-key-provider.py`, which wraps and unwraps OpenTofu's 32-byte data encryption key (DEK) using `.sops.yaml` public recipient(s) and `~/.config/sops/age/keys.txt`.
  * **Strict recipient policy (fail closed):** `scripts/tofu-age-key-provider.py` parses `.sops.yaml` with `PyYAML` (ignoring comments), never falls back to local private keys, respects `SOPS_AGE_KEY_FILE` and `XDG_CONFIG_HOME` (so `XDG_CONFIG_HOME=/nonexistent` prevents silent fallback to `~/.config/sops/age/keys.txt`), rejects unsupported `filename_regex` (ignored by SOPS v3, which treats it as a catch-all), requires comma-separated strings or YAML lists for `age` recipients matching SOPS v3, rejects `key_groups`/`shamir_threshold` rules (which `age -r` cannot enforce), requires invocation from an OpenTofu module directory inside the repository (failing closed if run from outside the repo or the repo root), rejects malformed or null `external_data` payloads, and always selects the first `creation_rules` entry whose `path_regex` matches that module's relative `terraform.tfstate` path (or an explicit catch-all rule without `path_regex`), failing closed if none match. When decrypting existing state, it unwraps the existing DEK first (strict base64 validation) so rotation failures are unambiguous, then wraps the fresh DEK and performs a mandatory round-trip unwrap self-check against the active identity file before returning, preventing silent lockout from typoed or mismatched `.sops.yaml` recipients. CI also validates `.sops.yaml`, strict `sops:` metadata allowlists, and encrypted `*.tfstate` envelopes.
  * **Local runtime prerequisites:** The `python3` interpreter on `PATH` invoked by OpenTofu must have `PyYAML` installed (`python3 -m pip install -r requirements-ci-yaml.txt` or your OS `python3-yaml` / `python-yaml` package), alongside the `age` binary on `PATH`.
* Encrypted `terraform.tfstate` files are tracked in **Flint Quill** Git so state syncs across operator workstations, while `*.tfstate.*` backup files remain ignored via `.gitignore`.

### Kubernetes & Argo CD (Planned)
* During cluster bootstrap, the `age` private key will be injected once into the `argocd` namespace as a Kubernetes `Secret` (`helm-secrets-age-key`) so `argocd-repo-server` can decrypt SOPS-encrypted manifests in memory during reconciliation.

## Key Backup, Recovery & Rotation

### Key Storage & Offline Backup
* **Active Workstation Key:** `~/.config/sops/age/keys.txt` (restricted permissions `0600`, never synced to public cloud drives unencrypted).
* **Primary Backup:** Stored in an encrypted password manager entry containing both the `AGE-SECRET-KEY-1...` private key and the `age1...` public recipient.
* **Offline Recovery Copy:** Backed up to offline encrypted removable media stored separately from the primary workstation so encrypted secrets remain recoverable if both the workstation and Kubernetes cluster fail simultaneously.

### Key Rotation Procedure (SOPS Files + OpenTofu State in Flint Quill)
Run the following steps inside **Flint Quill**, the private environment companion repository (where all live `*.sops.yaml` and `terraform.tfstate` files reside):

1. **Back up the current key and state, then generate the new keypair without overwriting `keys.txt` yet:**
   ```bash
   cp -p ~/.config/sops/age/keys.txt ~/.config/sops/age/keys-old-backup.txt
   chmod 600 ~/.config/sops/age/keys-old-backup.txt
   cp terraform/proxmox/terraform.tfstate \
     ~/.config/sops/age/terraform.tfstate.pre-rotation.bak
   chmod 600 ~/.config/sops/age/terraform.tfstate.pre-rotation.bak
   age-keygen -pq -o ~/.config/sops/age/keys-new.txt
   chmod 600 ~/.config/sops/age/keys-new.txt
   ```
   Record the new post-quantum `age1pq1...` public recipient printed by `age-keygen`.
2. **Stage both private keys locally:** Append the new private key from `keys-new.txt` into `~/.config/sops/age/keys.txt` so SOPS and OpenTofu can decrypt with the old private key during transition:
   ```bash
   printf "\n" >> ~/.config/sops/age/keys.txt
   cat ~/.config/sops/age/keys-new.txt >> ~/.config/sops/age/keys.txt
   chmod 600 ~/.config/sops/age/keys.txt
   ```
3. **Update `.sops.yaml` to the new public recipient(s):** On a feature branch (`chore/rotate-age-key`) in **Flint Quill**, update `.sops.yaml` (for both the `*.sops.yaml` and `terraform.tfstate` creation rules) with the new comma-separated `age1pq1...` recipient list.
4. **Rotate data keys and recipients on all SOPS files (`sops rotate -i`, not `sops updatekeys`):** Use `sops rotate -i --add-age <new_pub> --rm-age <old_pub>` on every `*.sops.yaml` file in **Flint Quill**. Unlike `sops updatekeys` (which only re-wraps the *existing* AES-256 data key, leaving future edits decryptable by anyone holding the retired `age` key plus any historical Git commit), `sops rotate -i` mints a **brand-new AES-256 data key** and re-encrypts every value exclusively for the new recipient(s):
   ```bash
   env XDG_CONFIG_HOME=/nonexistent SOPS_AGE_KEY_FILE="$HOME/.config/sops/age/keys.txt" \
     sops rotate -i --add-age "<new_pub>" --rm-age "<old_pub>" \
     ansible/inventory/group_vars/homelab/secrets.sops.yaml
   env XDG_CONFIG_HOME=/nonexistent SOPS_AGE_KEY_FILE="$HOME/.config/sops/age/keys.txt" \
     sops rotate -i --add-age "<new_pub>" --rm-age "<old_pub>" \
     ansible/inventory/group_vars/dns_servers/secrets.sops.yaml
   env XDG_CONFIG_HOME=/nonexistent SOPS_AGE_KEY_FILE="$HOME/.config/sops/age/keys.txt" \
     sops rotate -i --add-age "<new_pub>" --rm-age "<old_pub>" \
     ansible/inventory/group_vars/proxmox_hosts/generated.sops.yaml
   ```
   *(Repeat for all remaining `*.sops.yaml` files in **Flint Quill**, and reserve `sops updatekeys` strictly for non-security recipient additions where no old key is being retired or compromised.)*
5. **Re-encrypt OpenTofu state:** Run `tofu apply -refresh-only` inside each root stack directory (for example, `terraform/proxmox/` and `terraform/gcp-edge/`). OpenTofu invokes `scripts/tofu-age-key-provider.py` to unwrap the existing state using the old private key, mints a fresh random 32-byte DEK wrapped exclusively for the recipient(s) in `.sops.yaml`, runs its mandatory round-trip decrypt self-check, and rewrites `terraform.tfstate`:
   ```bash
   cd ~/repos/flint-quill/terraform/proxmox
   tofu apply -refresh-only
   ```
6. **Verify before merging or retiring the old key:** Isolate SOPS from the default `~/.config/sops/age/keys.txt` file (which still holds both keys during transition) by overriding `XDG_CONFIG_HOME` alongside `SOPS_AGE_KEY_FILE`. Without `XDG_CONFIG_HOME=/nonexistent`, `sops` still reads `~/.config/sops/age/keys.txt` as a fallback even when `SOPS_AGE_KEY_FILE` is set, which can mask a failed re-encryption.
   ```bash
   # Confirm the new key alone decrypts every SOPS file
   env XDG_CONFIG_HOME=/nonexistent SOPS_AGE_KEY_FILE="$HOME/.config/sops/age/keys-new.txt" \
     sops -d ansible/inventory/group_vars/homelab/secrets.sops.yaml > /dev/null
   env XDG_CONFIG_HOME=/nonexistent SOPS_AGE_KEY_FILE="$HOME/.config/sops/age/keys-new.txt" \
     sops -d ansible/inventory/group_vars/proxmox_hosts/generated.sops.yaml > /dev/null
   python3 scripts/check_sops_ciphertext.py
   ```
   Verify the saved OpenTofu state and plan succeed with only `keys-new.txt`:
   ```bash
   cd ~/repos/flint-quill/terraform/proxmox
   env XDG_CONFIG_HOME=/nonexistent SOPS_AGE_KEY_FILE="$HOME/.config/sops/age/keys-new.txt" \
     tofu show -json > /dev/null
   env XDG_CONFIG_HOME=/nonexistent SOPS_AGE_KEY_FILE="$HOME/.config/sops/age/keys-new.txt" \
     tofu plan
   ```
   Also run the same `sops -d` and `tofu show -json` commands with `SOPS_AGE_KEY_FILE` pointed at `keys-old-backup.txt` and confirm every file is rejected. Keep the old key and a protected state backup until this succeeds. If any check fails, stop and investigate before committing and merging the PR to `main`.
7. **Distribute & retire the old key:**
   * Save the new private key in the password manager and offline encrypted media.
   * Update `~/.config/sops/age/keys.txt` on secondary operator workstations, pull `main`, and verify decryption.
   * Update the in-cluster `helm-secrets-age-key` Secret in Argo CD (once deployed).
   * Replace `~/.config/sops/age/keys.txt` with only the new key on all workstations and delete temporary backup files once recovery copies are confirmed:
     ```bash
     cp ~/.config/sops/age/keys-new.txt ~/.config/sops/age/keys.txt
     chmod 600 ~/.config/sops/age/keys.txt
     rm ~/.config/sops/age/keys-new.txt \
       ~/.config/sops/age/keys-old-backup.txt \
       ~/.config/sops/age/terraform.tfstate.pre-rotation.bak
     ```
