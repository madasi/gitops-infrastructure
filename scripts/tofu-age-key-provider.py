#!/usr/bin/env python3
"""OpenTofu external key provider wrapping state DEKs with SOPS age keys.

Protocol spec: https://opentofu.org/docs/language/state/encryption/#external
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import yaml

# Matches both classic X25519 (62-char) and post-quantum (age1pq1...) recipients.
AGE_RECIPIENT_RE = re.compile(r"^age1[0-9a-z]{58,}$")


def get_age_key_file() -> Path:
    env_path = os.environ.get("SOPS_AGE_KEY_FILE")
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".config" / "sops" / "age" / "keys.txt"


def _extract_age_values(raw_value: object, source: str) -> list[str]:
    if raw_value is None:
        return []
    if isinstance(raw_value, str):
        tokens = [tok.strip() for tok in re.split(r"[\s,]+", raw_value) if tok.strip()]
    elif isinstance(raw_value, list):
        tokens = []
        for entry in raw_value:
            if not isinstance(entry, str):
                raise RuntimeError(f"Invalid non-string age recipient in {source}: {entry!r}")
            tokens.extend(tok.strip() for tok in re.split(r"[\s,]+", entry) if tok.strip())
    else:
        raise RuntimeError(f"Unsupported age recipient type in {source}: {type(raw_value).__name__}")

    for token in tokens:
        if not AGE_RECIPIENT_RE.fullmatch(token):
            raise RuntimeError(f"Invalid age recipient in {source}: {token!r}")
    return tokens


def get_age_recipients(repo_root: Path) -> list[str]:
    """Parse configured age recipients strictly from .sops.yaml (fail closed)."""
    sops_config = repo_root / ".sops.yaml"
    if not sops_config.is_file():
        raise RuntimeError(f"Required .sops.yaml not found at {sops_config}")

    try:
        doc = yaml.safe_load(sops_config.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise RuntimeError(f"Failed to parse {sops_config}: {exc}") from exc

    if not isinstance(doc, dict):
        raise RuntimeError(f"{sops_config} must contain a YAML mapping with creation_rules.")

    creation_rules = doc.get("creation_rules")
    if not isinstance(creation_rules, list) or not creation_rules:
        raise RuntimeError(f"{sops_config} must define a non-empty creation_rules list.")

    recipients: set[str] = set()
    for idx, rule in enumerate(creation_rules):
        if not isinstance(rule, dict):
            raise RuntimeError(f"{sops_config} creation_rules[{idx}] must be a mapping.")
        recipients.update(_extract_age_values(rule.get("age"), f".sops.yaml creation_rules[{idx}].age"))

        key_groups = rule.get("key_groups")
        if key_groups is not None:
            if not isinstance(key_groups, list):
                raise RuntimeError(f"{sops_config} creation_rules[{idx}].key_groups must be a list.")
            for kg_idx, group in enumerate(key_groups):
                if not isinstance(group, dict):
                    raise RuntimeError(
                        f"{sops_config} creation_rules[{idx}].key_groups[{kg_idx}] must be a mapping."
                    )
                recipients.update(
                    _extract_age_values(
                        group.get("age"),
                        f".sops.yaml creation_rules[{idx}].key_groups[{kg_idx}].age",
                    )
                )

    if not recipients:
        raise RuntimeError(
            f"No valid age1... recipients configured in {sops_config} creation_rules."
        )

    return sorted(recipients)


def wrap_key(raw_key: bytes, recipients: list[str]) -> str:
    cmd = ["age"]
    for recipient in recipients:
        cmd.extend(["-r", recipient])
    enc = subprocess.run(cmd, input=raw_key, capture_output=True, check=True)
    return base64.b64encode(enc.stdout).decode("ascii")


def unwrap_key(wrapped_b64: str, key_file: Path) -> bytes:
    if not key_file.is_file():
        raise RuntimeError(f"age private key not found at {key_file}")
    wrapped_bytes = base64.b64decode(wrapped_b64)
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

    # 2. Read input payload from OpenTofu: {"external_data": null | {...}}
    raw_request = sys.stdin.readline()
    if not raw_request:
        return 0

    incoming = json.loads(raw_request)
    ext_data = incoming.get("external_data") if isinstance(incoming, dict) else None
    incoming_wrapped_b64 = ext_data.get("age") if isinstance(ext_data, dict) else None

    # Always mint a fresh DEK wrapped exclusively for .sops.yaml creation_rules
    # recipients so key rotation works safely on both fresh and existing state.
    encryption_key = os.urandom(32)
    recipients = get_age_recipients(repo_root)
    new_wrapped_b64 = wrap_key(encryption_key, recipients)

    if incoming_wrapped_b64:
        decryption_key = unwrap_key(incoming_wrapped_b64, key_file)
    else:
        decryption_key = encryption_key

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
