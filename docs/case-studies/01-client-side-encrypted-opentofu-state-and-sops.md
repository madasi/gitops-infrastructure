# Case Study: Client-Side Encrypted OpenTofu State and Two-File SOPS Secrets

## The Problem: Two Workstations, Zero Extra Infrastructure

Every IaC guide gives the same default advice: never put Terraform or OpenTofu state in Git; stand up an S3 bucket, Postgres database, or remote state backend instead. On a team, that advice exists for a good reason (state locking and concurrent runs).

In a single-operator homelab, the actual problem is much narrower. I only needed state synchronization because I work from two personal workstations. I am not running `tofu apply` from two machines at the same time, so real-time remote locking wasn't solving a real problem I had. Syncing through `git push` and `git pull` is fast enough as long as the state file itself is genuinely safe to commit.

Skipping a remote backend also keeps the critical path small. During a greenfield build or a full disaster recovery rebuild, you don't want to manually bootstrap a state server (or depend on an external cloud account) just to get your provisioning tooling off the ground.

## Why OpenTofu + `age` Instead of Vault or GPG

Two standard alternatives came up early, and I passed on both for the same operational reason: critical-path overhead.

- **HashiCorp Vault:** Adds another stateful service to stand up, unseal, back up, and keep alive before the rest of your automation can even run. At the start of a build when no services exist yet, manually bootstrapping Vault just to run OpenTofu is a heavy ask.
- **GPG:** Viable, but it introduces another required local install, a keyring to maintain, and a second set of private key material to back up and transfer out-of-band to every workstation.

Because Ansible secrets were already encrypted with **Mozilla SOPS** and an **`age`** keypair (`~/.config/sops/age/keys.txt` locally, public `age1...` recipient in `.sops.yaml`), reusing that exact same `age` identity for OpenTofu state solved a second problem without adding a single new secret or service to the critical path. The only extra moving part is a small external key-provider script (`scripts/tofu-age-key-provider.py`).

## How the Encryption Works Mechanically

OpenTofu supports native client-side state encryption directly in `automation/terraform/proxmox/providers.tf`:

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

1. **Writing state (encryption):** OpenTofu invokes `scripts/tofu-age-key-provider.py`, which generates a fresh 32-byte data encryption key (DEK) and reads the public `age1...` recipient(s) from `.sops.yaml` at the repository root. It pipes the raw DEK through `age -r <recipient>`, base64-encodes the wrapped ciphertext, and returns both the raw DEK (for OpenTofu to encrypt the state payload in memory with AES-GCM) and the wrapped DEK metadata (stored alongside the encrypted state).
2. **Reading state (decryption):** OpenTofu hands that wrapped metadata back to the script, which runs `age -d -i ~/.config/sops/age/keys.txt` (or `SOPS_AGE_KEY_FILE` when overridden) to unwrap the original 32-byte DEK in memory so OpenTofu can decrypt the state payload.
3. **Hard enforcement:** `enforced = true` prevents OpenTofu from silently falling back to plaintext state if encryption is ever misconfigured.

Because decryption tries every `AGE-SECRET-KEY-1...` line present in `keys.txt` while encryption always targets the public recipient in `.sops.yaml`, rotating keys does not require downtime or an intermediate plaintext file on disk. You stage both private keys in `keys.txt`, swap `.sops.yaml` to the new public recipient, run `sops updatekeys` on SOPS files and `tofu refresh` on state, and verify decryption with only the new key (`SOPS_AGE_KEY_FILE="$HOME/.config/sops/age/keys-new.txt" tofu show -json > /dev/null`) before retiring the old key.

## The Two-File SOPS Boundary

For Ansible and OpenTofu credentials, I split encrypted variables into two separate files under `automation/ansible/inventory/group_vars/all/`:

- **`secrets.sops.yaml` (human-managed):** Passwords, external API tokens, and static operator secrets edited with `sops`.
- **`generated.sops.yaml` (automation-managed):** Machine-minted credentials (such as the least-privilege `--privsep 1` Proxmox API token minted by Ansible's `proxmox_tofu_user` role and consumed by OpenTofu via `data "sops_file" "generated"`). Humans do not hand-edit this file.

The rationale is simple: I don't want any chance of an automated playbook clobbering the only copy of a secret I entered by hand, and I don't want a typo or bad manual edit on my part breaking automation-managed credentials. In many cases, the encrypted file in Git is the only copy of a secret value (meaning recovery requires digging through Git history or re-minting credentials). Recovery is painful and expensive; separation into two files is easy and cheap.

## Failure Modes and Guardrails

The biggest risk with keeping encrypted state and secrets in a public repository is a value missing the encryption step and landing in a commit in plaintext. The second is losing the `age` private key or breaking state decryption mid-rotation.

To guard against both, the workflow relies on layered checks rather than operator memory:

- **No plaintext on disk during normal edits:** `sops` edits in memory and re-encrypts before writing, and Ansible's `proxmox_tofu_user` role encrypts newly minted tokens directly in memory via `community.sops.sops_encrypt` (`no_log: true`).
- **Backup state files stay ignored:** `.gitignore` excludes `*.tfstate.backup` and `*.tfstate.*` so only the encrypted primary `terraform.tfstate` is tracked.
- **Automated CI verification:** Every PR runs `scripts/check_sops_ciphertext.py` (confirming valid SOPS metadata and `ENC[...]` ciphertext on every key in every `*.sops.yaml` file) alongside Gitleaks secret scanning.
- **Automated key-rotation unit tests:** `scripts/tests/test_tofu_age_key_provider.py` exercises classic X25519 and post-quantum `age` recipient parsing, invalid-key rejection, and live unwrap/rewrap rotation against existing wrapped metadata.
- **Offline key custody:** The `age` private key lives in an encrypted password manager entry plus offline encrypted removable media, and rotation procedures explicitly require verifying decryption with only the new key before retiring the old one (see [Secrets Management Architecture](../architecture/secrets-management.md)).

## When This Design Stops Working

This approach is intentionally scoped to a single operator working sequentially. The moment there is any real chance of kicking off OpenTofu runs from more than one machine at a time (whether that means a second operator or me remoting into a second workstation and forgetting to run `git pull` before or `git push` after), Git-tracked state stops being enough and it is time to move to a remote backend with state locking.

*(Separately, as live environment inventory grows, moving environment-specific runtime state into a private companion configuration repository keeps public infrastructure modules cleanly decoupled from live deployment state.)*

## Related Implementation & References

- [ADR 0002: GitOps Secret Management](../adr/0002-gitops-secret-management.md)
- [Secrets Management Architecture (SOPS + age)](../architecture/secrets-management.md)
- [OpenTofu Proxmox Provider & Encryption Config](../../automation/terraform/proxmox/providers.tf)
- [External `age` Key Provider Script](../../scripts/tofu-age-key-provider.py) and [Unit Tests](../../scripts/tests/test_tofu_age_key_provider.py)
- [SOPS Ciphertext CI Validator](../../scripts/check_sops_ciphertext.py)
