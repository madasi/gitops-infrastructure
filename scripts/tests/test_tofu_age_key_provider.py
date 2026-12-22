#!/usr/bin/env python3
"""Unit and rotation tests for scripts/tofu-age-key-provider.py."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "tofu-age-key-provider.py"


def load_key_provider_module():
    spec = importlib.util.spec_from_file_location("tofu_age_key_provider", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def invoke_provider(script: Path, payload: object, key_file: Path) -> dict:
    env = {**os.environ, "SOPS_AGE_KEY_FILE": str(key_file)}
    proc = subprocess.run(
        [sys.executable, str(script)],
        input=json.dumps(payload) + "\n",
        text=True,
        capture_output=True,
        check=True,
        env=env,
    )
    lines = proc.stdout.strip().splitlines()
    if len(lines) != 2:
        raise AssertionError(f"Expected 2 protocol lines, got {len(lines)}: {proc.stdout!r}")
    header = json.loads(lines[0])
    if header != {"magic": "OpenTofu-External-Key-Provider", "version": 1}:
        raise AssertionError(f"Unexpected protocol header: {header!r}")
    return json.loads(lines[1])


class KeyProviderRecipientTests(unittest.TestCase):
    def test_parses_classic_and_post_quantum_age_recipients_without_truncation(self) -> None:
        mod = load_key_provider_module()
        classic = "age1" + "a" * 58
        post_quantum = "age1pq1" + "q" * 120

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n  - age: '{classic},{post_quantum}'\n",
                encoding="utf-8",
            )
            recipients = mod.get_age_recipients(root, root / "missing.txt")

        self.assertEqual(recipients, sorted([classic, post_quantum]))

    def test_rejects_short_invalid_age_strings(self) -> None:
        mod = load_key_provider_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".sops.yaml").write_text("age: 'age1tooshort'\n", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                mod.get_age_recipients(root, root / "missing.txt")


class KeyProviderProtocolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.assertIsNotNone(shutil.which("age"), "'age' binary must be installed on PATH")
        self.assertIsNotNone(
            shutil.which("age-keygen"), "'age-keygen' binary must be installed on PATH"
        )

    def test_rotation_from_classic_x25519_to_post_quantum_on_existing_metadata(self) -> None:
        """Supplying old metadata after changing .sops.yaml must return the old DEK
        for decryption and a fresh DEK wrapped exclusively for the new recipient."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts_dir = root / "scripts"
            scripts_dir.mkdir()
            copied_script = scripts_dir / "tofu-age-key-provider.py"
            shutil.copy2(SCRIPT_PATH, copied_script)

            key_old = root / "key-classic.txt"
            key_new = root / "key-pq.txt"
            key_both = root / "keys-both.txt"

            subprocess.run(
                ["age-keygen", "-pq=false", "-o", str(key_old)],
                check=True,
                capture_output=True,
            )
            subprocess.run(
                ["age-keygen", "-o", str(key_new)],
                check=True,
                capture_output=True,
            )
            pub_old = subprocess.run(
                ["age-keygen", "-y", str(key_old)],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
            pub_new = subprocess.run(
                ["age-keygen", "-y", str(key_new)],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
            self.assertEqual(len(pub_old), 62)
            self.assertTrue(pub_new.startswith("age1pq1"))
            self.assertGreater(len(pub_new), 1000)

            key_both.write_text(
                key_old.read_text(encoding="utf-8") + key_new.read_text(encoding="utf-8"),
                encoding="utf-8",
            )

            # 1. Initial encryption under classic key_old
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n  - age: '{pub_old}'\n", encoding="utf-8"
            )
            initial = invoke_provider(copied_script, None, key_old)
            old_dek = initial["keys"]["encryption_key"]
            old_wrapped = initial["meta"]["external_data"]["age"]
            self.assertEqual(initial["keys"]["decryption_key"], old_dek)

            # 2. Switch .sops.yaml to post-quantum key_new and invoke WITH old metadata
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n  - age: '{pub_new}'\n", encoding="utf-8"
            )
            rotated = invoke_provider(
                copied_script, {"external_data": {"age": old_wrapped}}, key_both
            )
            new_dek = rotated["keys"]["encryption_key"]
            new_wrapped = rotated["meta"]["external_data"]["age"]

            self.assertEqual(rotated["keys"]["decryption_key"], old_dek)
            self.assertNotEqual(new_dek, old_dek)
            self.assertNotEqual(new_wrapped, old_wrapped)

            # 3. Resulting metadata decrypts with ONLY key_new (old key can be retired)
            verified = invoke_provider(
                copied_script, {"external_data": {"age": new_wrapped}}, key_new
            )
            self.assertEqual(verified["keys"]["decryption_key"], new_dek)

            # 4. Resulting metadata CANNOT be decrypted with ONLY key_old
            with self.assertRaises(subprocess.CalledProcessError):
                invoke_provider(
                    copied_script, {"external_data": {"age": new_wrapped}}, key_old
                )


if __name__ == "__main__":
    unittest.main()
