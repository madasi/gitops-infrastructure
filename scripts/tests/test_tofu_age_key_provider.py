#!/usr/bin/env python3
"""Unit tests for scripts/tofu-age-key-provider.py."""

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
    @unittest.skipUnless(
        shutil.which("age") and shutil.which("age-keygen"),
        "age and age-keygen binaries required for round-trip encryption test",
    )
    def test_wrap_unwrap_and_key_rotation_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts_dir = root / "scripts"
            scripts_dir.mkdir()
            copied_script = scripts_dir / "tofu-age-key-provider.py"
            shutil.copy2(SCRIPT_PATH, copied_script)

            key1 = root / "key1.txt"
            key2 = root / "key2.txt"
            subprocess.run(["age-keygen", "-o", str(key1)], check=True, capture_output=True)
            subprocess.run(["age-keygen", "-o", str(key2)], check=True, capture_output=True)
            pub1 = subprocess.run(
                ["age-keygen", "-y", str(key1)], check=True, capture_output=True, text=True
            ).stdout.strip()
            pub2 = subprocess.run(
                ["age-keygen", "-y", str(key2)], check=True, capture_output=True, text=True
            ).stdout.strip()

            (root / ".sops.yaml").write_text(
                f"creation_rules:\n  - age: '{pub1}'\n", encoding="utf-8"
            )
            env = {**os.environ, "SOPS_AGE_KEY_FILE": str(key1)}

            # Initial wrap (external_data = null)
            wrap_proc = subprocess.run(
                [sys.executable, str(copied_script)],
                input="null\n",
                text=True,
                capture_output=True,
                check=True,
                env=env,
            )
            lines = wrap_proc.stdout.strip().splitlines()
            self.assertEqual(len(lines), 2)
            header = json.loads(lines[0])
            payload = json.loads(lines[1])
            self.assertEqual(header["magic"], "OpenTofu-External-Key-Provider")
            self.assertEqual(header["version"], 1)
            wrapped_b64 = payload["meta"]["external_data"]["age"]
            dek_b64 = payload["keys"]["encryption_key"]

            # Unwrap with key1
            unwrap_proc = subprocess.run(
                [sys.executable, str(copied_script)],
                input=json.dumps({"external_data": {"age": wrapped_b64}}) + "\n",
                text=True,
                capture_output=True,
                check=True,
                env=env,
            )
            unwrap_payload = json.loads(unwrap_proc.stdout.strip().splitlines()[1])
            self.assertEqual(unwrap_payload["keys"]["decryption_key"], dek_b64)

            # Rotate .sops.yaml to pub2 and verify fresh wrap decrypts with key2 only
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n  - age: '{pub2}'\n", encoding="utf-8"
            )
            env_key2 = {**os.environ, "SOPS_AGE_KEY_FILE": str(key2)}
            wrap2_proc = subprocess.run(
                [sys.executable, str(copied_script)],
                input="null\n",
                text=True,
                capture_output=True,
                check=True,
                env=env_key2,
            )
            wrap2_payload = json.loads(wrap2_proc.stdout.strip().splitlines()[1])
            wrapped2_b64 = wrap2_payload["meta"]["external_data"]["age"]
            unwrap2_proc = subprocess.run(
                [sys.executable, str(copied_script)],
                input=json.dumps({"external_data": {"age": wrapped2_b64}}) + "\n",
                text=True,
                capture_output=True,
                check=True,
                env=env_key2,
            )
            unwrap2_payload = json.loads(unwrap2_proc.stdout.strip().splitlines()[1])
            self.assertEqual(
                unwrap2_payload["keys"]["decryption_key"],
                wrap2_payload["keys"]["encryption_key"],
            )


if __name__ == "__main__":
    unittest.main()
