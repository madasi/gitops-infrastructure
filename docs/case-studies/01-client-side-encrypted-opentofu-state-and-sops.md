# Case Study: Client-Side Encrypted OpenTofu State and Two-File SOPS Secrets

## The Problem: Two Workstations, Zero Extra Infrastructure

Every IaC guide gives the same default advice: never put Terraform or OpenTofu state in Git; stand up an S3 bucket, Postgres database, or remote state backend instead. On a team, that advice exists for a good reason (state locking and concurrent runs).

In a single-operator homelab, the actual problem is much narrower. I only needed state synchronization because I work from two personal workstations. I am not running `tofu apply` from two machines at the same time, so real-time remote locking wasn't solving a real problem I had. Syncing through `git push` and `git pull` is fast enough as long as the state file itself is genuinely safe to commit.

Skipping a remote backend also keeps the critical path small. During a greenfield build or a full disaster recovery rebuild, you don't want to manually bootstrap a state server (or depend on an external cloud account) just to get your provisioning tooling off the ground.

## Evaluating the Alternatives (Two Separate Decisions)

It helps to separate **where state is stored** from **how secrets and state are encrypted**, because each has different trade-offs:

1. **State storage and sync (Git-tracked encrypted file vs. remote backend):**
   - A remote backend (S3, MinIO, Postgres, Terraform Cloud) solves concurrent runs and locking, but puts another stateful service or external cloud account directly on the bootstrap critical path.
   - Tracking an encrypted primary `terraform.tfstate` in Git gives workstation sync for free with zero extra services, as long as runs stay sequential.
2. **Encryption and key management (reusing `age` vs. Vault vs. GPG):**
   - **HashiCorp Vault:** Adds another stateful service to stand up, unseal, back up, and keep alive before the rest of your automation can even run. At the start of a build when no services exist yet, manually bootstrapping Vault just to run OpenTofu is a heavy ask.
   - **GPG:** Viable, but it introduces another required local install, a keyring to maintain, and a second set of private key material to back up and transfer out-of-band to every workstation.
   - **Reusing existing SOPS `age` keys:** Because Ansible secrets were already encrypted with **Mozilla SOPS** and an **`age`** keypair (`~/.config/sops/age/keys.txt` locally, public `age1...` recipient in `.sops.yaml`), reusing that exact same `age` identity for OpenTofu state solved a second problem without adding a single new secret or service to the critical path. The only extra moving part is a small external key-provider script (`scripts/tofu-age-key-provider.py`).

## Architecture & Mechanical Flow

```text
[ Workstation A / B ]
   │  reads ~/.config/sops/age/keys.txt (local only, 0600)
   ▼
[ OpenTofu (providers.tf: encryption { enforced = true }) ]
   ├──► scripts/tofu-age-key-provider.py
   │       ├─ Encrypt: reads .sops.yaml creation_rules (fail-closed)
   │       │           mints 32-byte DEK -> wraps via `age -r`
   │       └─ Decrypt: unwraps stored DEK via `age -d -i keys.txt`
   ├──► data.sops_file.generated (reads generated.sops.yaml in memory)
   ▼
[ Git Repository (Encrypted at Rest) ]
   ├─ automation/terraform/proxmox/terraform.tfstate  (AES-GCM ciphertext)
   ├─ .../group_vars/all/secrets.sops.yaml            (human-managed)
   └─ .../group_vars/all/generated.sops.yaml          (automation-managed)
```

OpenTofu wires up native client-side state encryption directly in `automation/terraform/proxmox/providers.tf`:

```hcl
encryption {
  key_provider "external" "age" {
    command = ["python3", "../../../scripts/tofu-age-key-provider.py"]
  }

  method "aes_gcm" "default" {
    keys = key_provider.external.age
  }

  state {
    method   = method.aes_gcm.default
    enforced = true
  }
}
```

Here is what happens step by step whenever OpenTofu reads or writes `terraform.tfstate`:

1. **Writing state (encryption):** OpenTofu invokes `scripts/tofu-age-key-provider.py`, which parses `.sops.yaml` strictly as YAML (ignoring comments and failing closed if no valid `age1...` recipient is configured in `creation_rules` - never falling back to local private keys). It generates a fresh 32-byte data encryption key (DEK), pipes it through `age -r <recipient>`, base64-encodes the wrapped ciphertext, and returns both the raw DEK (so OpenTofu encrypts the state payload in memory with AES-GCM) and the wrapped DEK metadata (stored alongside the encrypted state).
2. **Reading state (decryption):** OpenTofu hands that wrapped metadata back to the script, which runs `age -d -i ~/.config/sops/age/keys.txt` (or `SOPS_AGE_KEY_FILE` when overridden) to unwrap the original 32-byte DEK in memory so OpenTofu can decrypt the state payload.
3. **Hard enforcement:** `enforced = true` prevents OpenTofu from silently falling back to plaintext state if encryption is ever misconfigured.

Because decryption tries every `AGE-SECRET-KEY-1...` line present in `keys.txt` while encryption strictly targets the configured public recipient(s) in `.sops.yaml`, rotating keys does not require downtime or an intermediate plaintext file on disk. You stage both private keys in `keys.txt`, swap `.sops.yaml` to the new public recipient, run `sops updatekeys` on SOPS files and `tofu refresh` on state, and verify decryption with only the new key (`SOPS_AGE_KEY_FILE="$HOME/.config/sops/age/keys-new.txt" tofu show -json > /dev/null`) before retiring the old key.

## The Two-File SOPS Boundary

For Ansible and OpenTofu credentials, I split encrypted variables into two separate files under `automation/ansible/inventory/group_vars/all/`:

- **`secrets.sops.yaml` (human-managed):** Passwords, external API tokens, and static operator secrets edited with `sops`.
- **`generated.sops.yaml` (automation-managed):** Machine-minted credentials (such as the least-privilege `--privsep 1` Proxmox API token minted by Ansible's `proxmox_tofu_user` role and consumed by OpenTofu via `data "sops_file" "generated"`). Humans do not hand-edit this file.

The rationale is simple: I don't want any chance of an automated playbook clobbering the only copy of a secret I entered by hand, and I don't want a typo or bad manual edit on my part breaking automation-managed credentials. In many cases, the encrypted file in Git is the only copy of a secret value (meaning recovery requires digging through Git history or re-minting credentials). Recovery is painful and expensive; separation into two files is easy and cheap.

## Threat Model & Guardrails

Being explicit about what this design protects (and what it does not) keeps the security assumptions honest:

- **What it protects against:** Plaintext secrets or sensitive state attributes leaking via public GitHub/GitLab mirrors, accidental plaintext commits, silent fallback to unencrypted state, and cross-writes between human operators and automation.
- **What remains visible in public Git:** File layout, YAML key names in `*.sops.yaml` (values are encrypted), OpenTofu HCL/Ansible topology, and commit timing/history.
- **Consequences of key compromise vs. key loss:**
  - *Compromised `keys.txt`:* Because encrypted blobs live in public Git history, a leaked `age` private key exposes both current and historical ciphertexts. Incident response requires immediately rotating every encrypted secret (API tokens, passwords, auth keys) alongside generating a new `age` keypair.
  - *Lost `keys.txt`:* Encrypted `terraform.tfstate` and SOPS files are unrecoverable without the private key, making offline key custody (encrypted password manager entry plus separate offline encrypted removable media) a hard requirement.

The biggest day-to-day fear is a value missing the encryption step and landing in a commit unencrypted, followed by breaking decryption mid-rotation. To avoid relying on operator memory, the workflow layers several controls:

- **In-memory encryption:** `sops` edits in memory and re-encrypts before writing, and Ansible's `proxmox_tofu_user` role encrypts newly minted tokens directly in memory via `community.sops.sops_encrypt` (`no_log: true`).
- **Backup state files stay ignored:** `.gitignore` excludes `*.tfstate.backup` and `*.tfstate.*` so only the encrypted primary `terraform.tfstate` is tracked.
- **Automated CI verification:** Every PR runs `scripts/check_sops_ciphertext.py` (confirming valid SOPS metadata and `ENC[...]` ciphertext on every key in every `*.sops.yaml` file) alongside Gitleaks secret scanning.
- **Fail-closed recipient parsing and rotation unit tests:** `scripts/tests/test_tofu_age_key_provider.py` exercises strict `.sops.yaml` parsing (including ignoring commented-out keys, `key_groups`, invalid-key rejection, and failing closed when `.sops.yaml` is missing or empty) plus live DEK unwrap/rewrap rotation from classic X25519 to post-quantum `age`.

## Outcome & Verification

- **Live-verified in operation:**
  - Encrypted `terraform.tfstate` is tracked in Git and synced cleanly across workstations with `enforced = true`.
  - After rotating the Proxmox provisioning token to `--privsep 1`, Ansible wrote `generated.sops.yaml` directly in memory, `providers.tf` cut over cleanly to `data.sops_file.generated`, and live `tofu plan` refreshed existing Proxmox state with zero drift (`No changes.`).
  - Every pull request passes CI ciphertext validation (`check_sops_ciphertext.py`), key-provider unit tests, and Gitleaks scanning under the required `Required CI Checks Passed` branch protection gate.
- **Verified in automated tests (not yet run as a live production key rotation):**
  - `test_rotation_from_classic_x25519_to_post_quantum_on_existing_metadata` proves the exact rotation sequence against real `age` / `age-keygen` binaries (confirming old state decrypts with staged keys, re-wraps exclusively to the new recipient, decrypts with only the new key, and rejects the retired key).
  - Running an isolated clean-environment live `age` key recovery drill against the offline backup copy remains tracked as an operational hygiene check.

## When This Design Stops Working

This approach is intentionally scoped to a single operator working sequentially. The moment there is any real chance of kicking off OpenTofu runs from more than one machine at a time (whether that means a second operator or me remoting into a second workstation and forgetting to run `git pull` before or `git push` after), Git-tracked state stops being enough and it is time to move to a remote backend with state locking.

*(Separately, as live environment inventory grows, moving environment-specific runtime state into a private companion configuration repository keeps public infrastructure modules cleanly decoupled from live deployment state.)*

## Related Implementation & References

- [ADR 0002: GitOps Secret Management](../adr/0002-gitops-secret-management.md)
- [Secrets Management Architecture (SOPS + age)](../architecture/secrets-management.md)
- [OpenTofu Proxmox Provider & Encryption Config](../../automation/terraform/proxmox/providers.tf)
- [External `age` Key Provider Script](../../scripts/tofu-age-key-provider.py) and [Unit Tests](../../scripts/tests/test_tofu_age_key_provider.py)
- [SOPS Ciphertext CI Validator](../../scripts/check_sops_ciphertext.py)
