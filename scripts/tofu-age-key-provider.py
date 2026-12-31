#!/usr/bin/env python3
"""OpenTofu external key provider wrapping state DEKs with SOPS age keys.

Protocol spec: https://opentofu.org/docs/language/state/encryption/#external

Recipient selection & safety policy (fail closed):
- Reads `.sops.yaml` strictly as YAML using PyYAML with duplicate-key rejection
  (comments ignored) and enforces an allowlist on `creation_rules` entry keys.
- Never falls back to deriving recipients from local private keys in `keys.txt`.
- Respects `SOPS_AGE_KEY_FILE` and `XDG_CONFIG_HOME` (so `XDG_CONFIG_HOME=/nonexistent`
  prevents silent fallback to `~/.config/sops/age/keys.txt`).
- Rejects `filename_regex` (ignored by SOPS v3, which treats it as a catch-all)
  and requires comma-separated strings or YAML lists for `age`, matching SOPS v3.
- Rejects `key_groups` and `shamir_threshold` because `age -r` cannot enforce
  SOPS threshold cryptography, and validates every `creation_rules` entry upfront.
- Requires invocation from an OpenTofu module directory inside the repository
  (fails closed if run from outside the repository or from the repository root).
- Selects only the first `creation_rules` entry whose `path_regex` matches the
  invoking module's relative `terraform.tfstate` path (or an explicit catch-all
  rule without `path_regex`), regardless of rule count, and fails closed if none
  match.
- Rejects duplicate JSON keys on stdin and validates incoming OpenTofu
  `external_data` payloads strictly (exact `{"age"}` inner key set) so malformed
  or null `external_data.age` values never fail open into fresh-state mode.
- Performs a mandatory round-trip unwrap self-check on the newly wrapped DEK
  using the active identity file before responding, preventing silent lockout
  from a typoed or mismatched `.sops.yaml` recipient.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys

try:
    import yaml
except ImportError as exc:
    raise SystemExit(
        "PyYAML is required by scripts/tofu-age-key-provider.py to parse .sops.yaml safely. "
        "Install it for the python3 interpreter OpenTofu invokes via "
        "'python3 -m pip install -r requirements-ci-yaml.txt' or your OS package manager "
        "(for example, python-yaml / python3-yaml)."
    ) from exc

# Matches both classic X25519 (62-char) and post-quantum (age1pq1...) recipients.
AGE_RECIPIENT_RE = re.compile(r"^age1[0-9a-z]{58,}$")
ALLOWED_CREATION_RULE_KEYS = {"path_regex", "age"}


class UniqueKeyLoader(yaml.SafeLoader):
    """YAML SafeLoader that fails closed on duplicate mapping keys."""


def _construct_unique_mapping(loader: UniqueKeyLoader, node: yaml.MappingNode, deep: bool = False):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"found duplicate key {key!r}",
                key_node.start_mark,
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)


def _unique_json_object_pairs(pairs: list[tuple[str, object]]) -> dict:
    obj: dict = {}
    for key, value in pairs:
        if key in obj:
            raise RuntimeError(
                f"Malformed OpenTofu external_data payload: duplicate JSON key {key!r}."
            )
        obj[key] = value
    return obj


def get_age_key_file() -> Path:
    env_path = (os.environ.get("SOPS_AGE_KEY_FILE") or "").strip()
    if env_path:
        return Path(env_path).expanduser()
    xdg_config = (os.environ.get("XDG_CONFIG_HOME") or "").strip()
    if xdg_config:
        return Path(xdg_config).expanduser() / "sops" / "age" / "keys.txt"
    return Path.home() / ".config" / "sops" / "age" / "keys.txt"


def _parse_age_string(value: str, source: str) -> list[str]:
    if not value.strip():
        return []
    parts = value.split(",")
    tokens: list[str] = []
    for part in parts:
        tok = part.strip()
        if not tok:
            raise RuntimeError(f"Empty age recipient segment in {source}: {value!r}")
        if not AGE_RECIPIENT_RE.fullmatch(tok):
            raise RuntimeError(f"Invalid age recipient in {source}: {tok!r}")
        tokens.append(tok)
    return tokens


def _extract_age_values(raw_value: object, source: str) -> list[str]:
    if raw_value is None:
        return []
    if isinstance(raw_value, str):
        return _parse_age_string(raw_value, source)
    if isinstance(raw_value, list):
        tokens: list[str] = []
        for entry in raw_value:
            if not isinstance(entry, str):
                raise RuntimeError(f"Invalid non-string age recipient in {source}: {entry!r}")
            parsed = _parse_age_string(entry, source)
            if not parsed:
                raise RuntimeError(f"Empty age recipient entry in {source}: {entry!r}")
            tokens.extend(parsed)
        return tokens
    raise RuntimeError(f"Unsupported age recipient type in {source}: {type(raw_value).__name__}")


def _validate_and_select_state_rule(
    creation_rules: list[object],
    sops_config: Path,
    state_path: str,
) -> list[str]:
    validated_rules: list[tuple[re.Pattern[str] | None, list[str]]] = []
    for idx, rule in enumerate(creation_rules):
        if not isinstance(rule, dict):
            raise RuntimeError(f"{sops_config} creation_rules[{idx}] must be a mapping.")
        if "filename_regex" in rule:
            raise RuntimeError(
                f"{sops_config} creation_rules[{idx}] uses unsupported filename_regex "
                "(ignored by SOPS v3, which treats it as a catch-all); use path_regex instead."
            )
        if "key_groups" in rule or "shamir_threshold" in rule:
            raise RuntimeError(
                f"{sops_config} creation_rules[{idx}] uses key_groups/shamir_threshold, which "
                "cannot be enforced by age -r in tofu-age-key-provider.py. Define an explicit "
                "age recipient list for OpenTofu state without threshold key_groups."
            )
        unexpected = sorted(str(k) for k in set(rule.keys()) - ALLOWED_CREATION_RULE_KEYS)
        if unexpected:
            raise RuntimeError(
                f"{sops_config} creation_rules[{idx}] contains unsupported key(s): "
                f"{', '.join(unexpected)}."
            )

        path_regex = rule.get("path_regex")
        if path_regex is None:
            compiled: re.Pattern[str] | None = None
        else:
            if not isinstance(path_regex, str):
                raise RuntimeError(
                    f"{sops_config} creation_rules[{idx}].path_regex must be a string."
                )
            try:
                compiled = re.compile(path_regex)
            except re.error as exc:
                raise RuntimeError(
                    f"Invalid path_regex in {sops_config} creation_rules[{idx}]: {exc}"
                ) from exc

        recipients = sorted(
            set(_extract_age_values(rule.get("age"), f".sops.yaml creation_rules[{idx}].age"))
        )
        if not recipients:
            raise RuntimeError(
                f"No valid age1... recipients configured in {sops_config} creation_rules[{idx}]."
            )
        validated_rules.append((compiled, recipients))

    for compiled, recipients in validated_rules:
        if compiled is None or compiled.search(state_path):
            return recipients

    raise RuntimeError(
        f"No creation_rules entry in {sops_config} matches OpenTofu state path "
        f"{state_path!r}. Add an explicit creation_rules entry with a path_regex matching "
        f"terraform.tfstate (or a catch-all rule without path_regex)."
    )


def _resolve_state_path(repo_root: Path, cwd: Path | None = None) -> str:
    current = (cwd or Path.cwd()).resolve()
    root = repo_root.resolve()
    try:
        rel = current.relative_to(root)
    except ValueError as exc:
        raise RuntimeError(
            f"OpenTofu working directory {current} is outside repository root {root}; "
            "refusing to guess a .sops.yaml state rule."
        ) from exc
    if rel == Path("."):
        raise RuntimeError(
            f"OpenTofu working directory {current} is the repository root rather than an "
            "OpenTofu module directory; refusing to guess a .sops.yaml state rule."
        )
    return (rel / "terraform.tfstate").as_posix()


def get_age_recipients(repo_root: Path, state_path: str) -> list[str]:
    """Parse configured age recipients strictly from .sops.yaml (fail closed)."""
    sops_config = repo_root / ".sops.yaml"
    if not sops_config.is_file():
        raise RuntimeError(f"Required .sops.yaml not found at {sops_config}")

    try:
        doc = yaml.load(sops_config.read_text(encoding="utf-8"), Loader=UniqueKeyLoader)
    except yaml.YAMLError as exc:
        raise RuntimeError(f"Failed to parse {sops_config}: {exc}") from exc

    if not isinstance(doc, dict):
        raise RuntimeError(f"{sops_config} must contain a YAML mapping with creation_rules.")

    creation_rules = doc.get("creation_rules")
    if not isinstance(creation_rules, list) or not creation_rules:
        raise RuntimeError(f"{sops_config} must define a non-empty creation_rules list.")

    return _validate_and_select_state_rule(creation_rules, sops_config, state_path)


def _extract_incoming_wrapped_b64(incoming: object) -> str | None:
    if incoming is None or (isinstance(incoming, dict) and incoming == {"external_data": None}):
        return None

    if not isinstance(incoming, dict) or set(incoming.keys()) != {"external_data"}:
        raise RuntimeError(
            "Malformed OpenTofu external_data payload: expected null or "
            "{'external_data': {'age': '<non-empty base64>'}}."
        )

    ext_data = incoming["external_data"]
    if not isinstance(ext_data, dict) or set(ext_data.keys()) != {"age"}:
        raise RuntimeError(
            "Malformed OpenTofu external_data payload: expected null or "
            "{'external_data': {'age': '<non-empty base64>'}}."
        )

    wrapped = ext_data.get("age")
    if not isinstance(wrapped, str) or not wrapped.strip():
        raise RuntimeError(
            "Malformed OpenTofu external_data payload: expected null or "
            "{'external_data': {'age': '<non-empty base64>'}}."
        )
    return wrapped


def wrap_key(raw_key: bytes, recipients: list[str]) -> str:
    cmd = ["age"]
    for recipient in recipients:
        cmd.extend(["-r", recipient])
    enc = subprocess.run(cmd, input=raw_key, capture_output=True, check=True)
    return base64.b64encode(enc.stdout).decode("ascii")


def unwrap_key(wrapped_b64: str, key_file: Path) -> bytes:
    if not isinstance(wrapped_b64, str) or not wrapped_b64.strip():
        raise RuntimeError("Wrapped state DEK must be a non-empty base64 string.")
    if not key_file.is_file():
        raise RuntimeError(f"age private key not found at {key_file}")
    wrapped_bytes = base64.b64decode(wrapped_b64, validate=True)
    dec = subprocess.run(
        ["age", "-d", "-i", str(key_file)],
        input=wrapped_bytes,
        capture_output=True,
        check=True,
    )
    return dec.stdout


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    key_file = get_age_key_file()

    # 1. Protocol handshake
    sys.stdout.write(json.dumps({"magic": "OpenTofu-External-Key-Provider", "version": 1}) + "\n")
    sys.stdout.flush()

    # 2. Read input payload from OpenTofu: null | {"external_data": null | {"age": "..."}}
    raw_request = sys.stdin.readline()
    if not raw_request:
        return 0

    incoming = json.loads(raw_request, object_pairs_hook=_unique_json_object_pairs)
    incoming_wrapped_b64 = _extract_incoming_wrapped_b64(incoming)

    # Always mint a fresh DEK wrapped exclusively for the selected .sops.yaml
    # recipient(s) so key rotation works safely on both fresh and existing state.
    encryption_key = os.urandom(32)
    recipients = get_age_recipients(repo_root, state_path=_resolve_state_path(repo_root))

    # 1. Unwrap any existing state metadata FIRST so a negative rotation check
    #    with an old key fails unambiguously on existing state decryption rather
    #    than masking an unrotated state file behind the .sops.yaml self-check.
    if incoming_wrapped_b64 is not None:
        try:
            decryption_key = unwrap_key(incoming_wrapped_b64, key_file)
        except Exception as exc:
            raise RuntimeError(
                f"Cannot decrypt existing state DEK with identity {key_file} ({exc})."
            ) from exc
    else:
        decryption_key = encryption_key

    # 2. Wrap the new DEK and perform a mandatory round-trip self-check before
    #    OpenTofu writes state, preventing silent lockout from a typoed or
    #    mismatched .sops.yaml recipient.
    new_wrapped_b64 = wrap_key(encryption_key, recipients)
    try:
        verified_new_key = unwrap_key(new_wrapped_b64, key_file)
    except Exception as exc:
        raise RuntimeError(
            f"Refusing to return wrapped state DEK: cannot decrypt newly wrapped DEK "
            f"for .sops.yaml recipient(s) with identity {key_file} ({exc})."
        ) from exc
    if verified_new_key != encryption_key:
        raise RuntimeError("Round-trip DEK verification failed: decrypted bytes mismatch.")

    response = {
        "keys": {
            "encryption_key": base64.b64encode(encryption_key).decode("ascii"),
            "decryption_key": base64.b64encode(decryption_key).decode("ascii"),
        },
        "meta": {
            "external_data": {
                "age": new_wrapped_b64,
            }
        },
    }
    sys.stdout.write(json.dumps(response) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
