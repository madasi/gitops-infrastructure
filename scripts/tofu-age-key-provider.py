#!/usr/bin/env python3
"""OpenTofu external key provider wrapping state DEKs with SOPS age keys.

Protocol spec: https://opentofu.org/docs/language/state/encryption/#external
"""

import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def get_age_key_file() -> Path:
    env_path = os.environ.get("SOPS_AGE_KEY_FILE")
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".config" / "sops" / "age" / "keys.txt"


def get_age_recipients(repo_root: Path, key_file: Path) -> list[str]:
    sops_config = repo_root / ".sops.yaml"
    if sops_config.is_file():
        content = sops_config.read_text(encoding="utf-8")
        # Match both classic X25519 (62-char) and post-quantum (age1pq1...) recipients.
        recipients = sorted(set(re.findall(r"\bage1[0-9a-z]{58,}\b", content)))
        if recipients:
            return recipients

    if key_file.is_file():
        res = subprocess.run(
            ["age-keygen", "-y", str(key_file)],
            capture_output=True,
            text=True,
            check=True,
        )
        recipients = [line.strip() for line in res.stdout.splitlines() if line.strip()]
        if recipients:
            return recipients

    raise RuntimeError("No age1... recipient found in .sops.yaml or age key file.")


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

    # Always mint a fresh DEK wrapped for the currently configured recipient(s)
    # so key rotation works on both fresh-wrap and existing-metadata calls.
    encryption_key = os.urandom(32)
    recipients = get_age_recipients(repo_root, key_file)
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
