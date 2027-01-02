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
[ Flint Quill Private Repo (Encrypted at Rest) ]
   ├─ terraform/proxmox/terraform.tfstate             (AES-GCM ciphertext)
   ├─ ansible/inventory/group_vars/*/secrets.sops.yaml (human-managed, group-scoped)
   └─ ansible/inventory/group_vars/proxmox_hosts/generated.sops.yaml (automation-managed)
```

Live thin root stacks in **Flint Quill** (a separate private environment companion repository) wire up native client-side state encryption directly in `terraform/proxmox/providers.tf` (while this public repository provides the reusable module and sanitized example):

```hcl
encryption {
  key_provider "external" "age" {
    command = ["python3", "../../scripts/tofu-age-key-provider.py"]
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

1. **Writing state (encryption):** OpenTofu invokes `scripts/tofu-age-key-provider.py`, which parses `.sops.yaml` strictly as YAML via `PyYAML` (ignoring comments), respects `SOPS_AGE_KEY_FILE` and `XDG_CONFIG_HOME`, requires invocation from an in-repo OpenTofu module directory, rejects unsupported `filename_regex` and malformed `external_data` payloads, selects only the first `creation_rules` entry whose `path_regex` matches that module's relative `terraform.tfstate` path (or an explicit catch-all rule), requires comma-separated strings or YAML lists for `age` recipients matching SOPS v3, rejects unsupported `key_groups`/`shamir_threshold` rules, and fails closed without ever falling back to local private keys. When existing state metadata is supplied, it unwraps the existing DEK first (with strict base64 validation) for unambiguous rotation errors. It generates a fresh 32-byte data encryption key (DEK), pipes it through `age -r <recipient>`, base64-encodes the wrapped ciphertext, performs a mandatory round-trip unwrap self-check against the active identity file to prevent silent lockout from mismatched recipients, and returns both the raw DEK (so OpenTofu encrypts the state payload in memory with AES-GCM) and the wrapped DEK metadata (stored alongside the encrypted state).
2. **Reading state (decryption):** OpenTofu hands that wrapped metadata back to the script, which runs `age -d -i ~/.config/sops/age/keys.txt` (or `SOPS_AGE_KEY_FILE` when overridden) to unwrap the original 32-byte DEK in memory so OpenTofu can decrypt the state payload.
3. **Hard enforcement:** `enforced = true` prevents OpenTofu from silently falling back to plaintext state if encryption is ever misconfigured.

Because decryption tries every private key entry present in `keys.txt` (classic or post-quantum) while encryption strictly targets the configured public recipient(s) in `.sops.yaml`, rotating keys does not require downtime or an intermediate plaintext file on disk. You stage both private keys in an isolated identity file, update `.sops.yaml` (both the `*.sops.yaml` and `terraform.tfstate` rules) to the new public recipient(s), run `sops rotate -i --add-age ... --rm-age ...` on SOPS files (minting brand-new AES-256 data keys rather than merely re-wrapping the old DEK as `sops updatekeys` does) and `tofu apply -refresh-only` on state, and verify isolated decryption with only the new key (plus rejection of the old key against both SOPS files and direct `age -d` on the wrapped state DEK) using `XDG_CONFIG_HOME=/nonexistent` alongside `SOPS_AGE_KEY_FILE` before retiring the old key.

## The Two-File SOPS Boundary

For Ansible and OpenTofu credentials, I split encrypted variables into two separate ownership classes inside **Flint Quill** (`ansible/inventory/group_vars/`):

- **`secrets.sops.yaml` (human-managed, group-scoped):** Passwords, external API tokens, and static operator secrets edited with `sops`, split by group (`homelab/`, `dns_servers/`, `edge_hosts/`, `pangolin_clients/`) so edge hosts never inherit LAN credentials.
- **`generated.sops.yaml` (automation-managed):** Machine-minted credentials (such as the least-privilege `--privsep 1` Proxmox API token minted by Ansible's `proxmox_tofu_user` role and consumed by OpenTofu via `data "sops_file" "generated"`). Humans do not hand-edit this file.

The rationale is simple: I don't want any chance of an automated playbook clobbering the only copy of a secret I entered by hand, and I don't want a typo or bad manual edit on my part breaking automation-managed credentials. In many cases, the encrypted file in Git is the only copy of a secret value (meaning recovery requires digging through Git history or re-minting credentials). Recovery is painful and expensive; separation into two files is easy and cheap.

## Threat Model & Guardrails

Being explicit about what this design protects (and what it does not) keeps the security assumptions honest:

- **What it protects against (and reduces risk for):** Prevents plaintext secrets or sensitive state attributes from leaking via public GitHub/GitLab mirrors, blocks silent fallback to unencrypted state, eliminates cross-writes between human operators and automation, and reduces the risk of accidental plaintext commits.
- **What remains visible in Git:** File layout, YAML key names in `*.sops.yaml` (values are encrypted), and commit timing/history now reside in private **Flint Quill** Git; pre-migration public Git history still retains historical encrypted blobs and OpenTofu HCL/Ansible topology.
- **Consequences of key compromise vs. key loss:**
  - *Compromised `keys.txt`:* Because encrypted blobs live in public Git history, a leaked `age` private key exposes both current and historical ciphertexts. Incident response requires immediately rotating every encrypted secret (API tokens, passwords, auth keys) alongside generating a new `age` keypair.
  - *Lost `keys.txt`:* Encrypted `terraform.tfstate` and SOPS files are unrecoverable without the private key, making offline key custody (encrypted password manager entry plus separate offline encrypted removable media) a hard requirement.

The biggest day-to-day fear is a value missing the encryption step and landing in a commit unencrypted, followed by breaking decryption mid-rotation. To avoid relying on operator memory, the workflow layers several controls:

- **In-memory encryption:** `sops` edits in memory and re-encrypts before writing, and Ansible's `proxmox_tofu_user` role encrypts newly minted tokens directly in memory via `community.sops.sops_encrypt` (`no_log: true`).
- **Backup state files stay ignored:** `.gitignore` excludes `*.tfstate.backup` and `*.tfstate.*` so only the encrypted primary `terraform.tfstate` is tracked.
- **Automated CI verification:** Every PR runs `scripts/check_sops_ciphertext.py` (validating strict `ENC[AES256_GCM,...]` SOPS ciphertext, rejecting duplicate YAML keys, using PyYAML token-based comment scanning that permits SOPS-encrypted full-line/inline comments while blocking plaintext comments, allowlisting `sops:` metadata keys and valid age armor, rejecting `.sops.yaml` recipient drift, and strictly validating encrypted OpenTofu `*.tfstate` JSON envelopes) alongside Gitleaks secret scanning and a forbidden-filename denylist.
- **Fail-closed recipient parsing and rotation unit tests:** `scripts/tests/test_tofu_age_key_provider.py` exercises strict `.sops.yaml` parsing (ignoring commented-out keys, rejecting `key_groups`/`shamir_threshold`, isolating multi-rule paths, rejecting out-of-repo and repo-root invocations, rejecting invalid keys, and failing closed when `.sops.yaml` is missing or unmatched) plus end-to-end DEK unwrap/rewrap rotation from classic X25519 to post-quantum `age`.

## Outcome & Verification

- **Live-verified in operation:**
  - Encrypted `terraform.tfstate` is tracked in Git and synced cleanly across workstations with `enforced = true`.
  - After rotating the Proxmox provisioning token to `--privsep 1`, Ansible wrote `generated.sops.yaml` directly in memory, `providers.tf` cut over cleanly to `data.sops_file.generated`, and live `tofu plan` refreshed existing Proxmox state with zero drift (`No changes.`).
  - Executed a live key rotation from classic X25519 to a post-quantum `age1pq1...` (ML-KEM-768 + X25519 hybrid) keypair across `.sops.yaml`, `secrets.sops.yaml`, `generated.sops.yaml`, and the Proxmox `terraform.tfstate` (now migrated into **Flint Quill**), confirming isolated decryption with only the new key, rejection of the retired key across all three files, and a clean `tofu plan` (`No changes.`).
  - **Live-drill catch:** Running the negative verification check live uncovered that `sops` still silently falls back to `~/.config/sops/age/keys.txt` even when `SOPS_AGE_KEY_FILE` is set, which can mask an incomplete rotation while `keys.txt` holds both keys. Updating the rotation runbook to pass `XDG_CONFIG_HOME=/nonexistent` alongside `SOPS_AGE_KEY_FILE` eliminated that false positive.
  - Branch protection on `main` enforces the `Required CI Checks Passed` merge gate, which requires `check_sops_ciphertext.py`, the key-provider and ciphertext-validator unit/protocol tests, the forbidden-filename denylist, and Gitleaks secret scanning (alongside Ansible/Molecule and OpenTofu validation) before merge.
- **Remaining operational hygiene:**
  - Running a periodic clean-environment recovery drill against the offline backup copy of `keys.txt` remains tracked as an operational hygiene check.

## When This Design Stops Working

This approach is intentionally scoped to a single operator working sequentially. The moment there is any real chance of kicking off OpenTofu runs from more than one machine at a time (whether that means a second operator or me remoting into a second workstation and forgetting to run `git pull` before or `git push` after), Git-tracked state stops being enough and it is time to move to a remote backend with state locking.

Live environment state, inventory, and SOPS secrets have now been migrated into **Flint Quill** (a separate private environment companion repository) using Pattern A thin OpenTofu root stacks, keeping public infrastructure modules cleanly decoupled from live deployment state.

## Related Implementation & References

- [ADR 0002: GitOps Secret Management](../adr/0002-gitops-secret-management.md)
- [Secrets Management Architecture (SOPS + age)](../architecture/secrets-management.md)
- [Reusable Proxmox OpenTofu Module](../../automation/terraform/modules/proxmox-homelab/) and [Sanitized Example](../../automation/terraform/examples/proxmox-homelab/)
- [External `age` Key Provider Script](../../scripts/tofu-age-key-provider.py) and [Unit Tests](../../scripts/tests/test_tofu_age_key_provider.py)
- [SOPS Ciphertext CI Validator](../../scripts/check_sops_ciphertext.py) and [Unit Tests](../../scripts/tests/test_check_sops_ciphertext.py)
