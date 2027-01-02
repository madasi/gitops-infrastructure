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
TEST_STATE_PATH = "automation/terraform/proxmox/terraform.tfstate"


def load_key_provider_module():
    spec = importlib.util.spec_from_file_location("tofu_age_key_provider", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def invoke_provider(
    script: Path, payload: object, key_file: Path, cwd: Path | None = None
) -> dict:
    env = {**os.environ, "SOPS_AGE_KEY_FILE": str(key_file)}
    proc = subprocess.run(
        [sys.executable, str(script)],
        input=json.dumps(payload) + "\n",
        text=True,
        capture_output=True,
        check=True,
        cwd=str(cwd) if cwd is not None else None,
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
            recipients = mod.get_age_recipients(root, TEST_STATE_PATH)

        self.assertEqual(recipients, sorted([classic, post_quantum]))

    def test_ignores_commented_out_recipients_in_sops_yaml(self) -> None:
        mod = load_key_provider_module()
        retired = "age1" + "b" * 58
        active = "age1" + "c" * 58

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n"
                f"  # retired old key: {retired}\n"
                f"  - path_regex: terraform\\.tfstate$\n"
                f"    # age: '{retired}'\n"
                f"    age: '{active}'\n",
                encoding="utf-8",
            )
            recipients = mod.get_age_recipients(root, TEST_STATE_PATH)

        self.assertEqual(recipients, [active])

    def test_multi_rule_selects_only_explicit_state_matching_rule(self) -> None:
        mod = load_key_provider_module()
        sops_only_key = "age1" + "d" * 58
        state_key = "age1" + "e" * 58

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n"
                f"  - path_regex: .*\\.sops\\.yaml$\n"
                f"    age: '{sops_only_key}'\n"
                f"  - path_regex: terraform\\.tfstate$\n"
                f"    age: '{state_key}'\n",
                encoding="utf-8",
            )
            recipients = mod.get_age_recipients(root, TEST_STATE_PATH)

        self.assertEqual(recipients, [state_key])

    def test_single_unrelated_rule_fails_closed(self) -> None:
        mod = load_key_provider_module()
        sops_only_key = "age1" + "k" * 58

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n"
                f"  - path_regex: .*\\.sops\\.yaml$\n"
                f"    age: '{sops_only_key}'\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "matches OpenTofu state path"):
                mod.get_age_recipients(root, TEST_STATE_PATH)

    def test_multi_rule_fails_closed_when_no_rule_matches_state_path(self) -> None:
        mod = load_key_provider_module()
        key_a = "age1" + "f" * 58
        key_b = "age1" + "g" * 58

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n"
                f"  - path_regex: .*\\.sops\\.yaml$\n"
                f"    age: '{key_a}'\n"
                f"  - path_regex: other/.*\\.yaml$\n"
                f"    age: '{key_b}'\n",
                encoding="utf-8",
            )
            with self.assertRaises(RuntimeError):
                mod.get_age_recipients(root, TEST_STATE_PATH)

    def test_rejects_key_groups_and_shamir_threshold_rules(self) -> None:
        mod = load_key_provider_module()
        first = "age1" + "h" * 58
        second = "age1" + "j" * 58

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n"
                f"  - shamir_threshold: 2\n"
                f"    key_groups:\n"
                f"      - age:\n"
                f"          - '{first}'\n"
                f"      - age:\n"
                f"          - '{second}'\n",
                encoding="utf-8",
            )
            with self.assertRaises(RuntimeError):
                mod.get_age_recipients(root, TEST_STATE_PATH)

    def test_rejects_short_invalid_age_strings(self) -> None:
        mod = load_key_provider_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".sops.yaml").write_text(
                "creation_rules:\n  - age: 'age1tooshort'\n",
                encoding="utf-8",
            )
            with self.assertRaises(RuntimeError):
                mod.get_age_recipients(root, TEST_STATE_PATH)

    def test_fails_closed_when_sops_yaml_missing(self) -> None:
        mod = load_key_provider_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(RuntimeError):
                mod.get_age_recipients(root, TEST_STATE_PATH)

    def test_fails_closed_when_sops_yaml_has_no_age_recipients(self) -> None:
        mod = load_key_provider_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".sops.yaml").write_text(
                "creation_rules:\n  - path_regex: terraform\\.tfstate$\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "No valid age1"):
                mod.get_age_recipients(root, TEST_STATE_PATH)

    def test_repo_sops_yaml_example_matches_companion_state_paths(self) -> None:
        mod = load_key_provider_module()
        repo_root = Path(__file__).resolve().parents[2]
        self.assertFalse(
            (repo_root / ".sops.yaml").exists(),
            "Public repository must not track .sops.yaml; use .sops.yaml.example.",
        )
        example_cfg = repo_root / ".sops.yaml.example"
        self.assertTrue(example_cfg.is_file(), "Missing .sops.yaml.example template.")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            shutil.copy2(example_cfg, tmp_root / ".sops.yaml")
            for state_path in (
                "terraform/proxmox/terraform.tfstate",
                "terraform/gcp-edge/terraform.tfstate",
            ):
                recipients = mod.get_age_recipients(tmp_root, state_path)
                self.assertGreaterEqual(len(recipients), 1)
                for recipient in recipients:
                    self.assertTrue(recipient.startswith("age1pq1"), recipient)

    def test_rejects_filename_regex_in_sops_yaml(self) -> None:
        mod = load_key_provider_module()
        sops_key = "age1" + "m" * 58
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n  - filename_regex: .*\\.sops\\.yaml$\n    age: '{sops_key}'\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "unsupported filename_regex"):
                mod.get_age_recipients(root, TEST_STATE_PATH)

    def test_parses_comma_newline_separated_age_recipients_and_rejects_commaless_or_empty_segments(
        self,
    ) -> None:
        mod = load_key_provider_module()
        first = "age1" + "a" * 58
        second = "age1pq1" + "q" * 120

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n  - age: >-\n      {first},\n      {second}\n",
                encoding="utf-8",
            )
            self.assertEqual(mod.get_age_recipients(root, TEST_STATE_PATH), sorted([first, second]))

            (root / ".sops.yaml").write_text(
                f"creation_rules:\n  - age: >-\n      {first}\n      {second}\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "Invalid age recipient"):
                mod.get_age_recipients(root, TEST_STATE_PATH)

            (root / ".sops.yaml").write_text(
                f"creation_rules:\n  - age: '{first}, '\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "Empty age recipient segment"):
                mod.get_age_recipients(root, TEST_STATE_PATH)

            (root / ".sops.yaml").write_text(
                f"creation_rules:\n  - age:\n      - '{first}'\n      - ''\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "Empty age recipient entry"):
                mod.get_age_recipients(root, TEST_STATE_PATH)

    def test_sops_age_key_file_takes_precedence_over_xdg_config_home_and_ignores_blank_env(
        self,
    ) -> None:
        mod = load_key_provider_module()
        old_sops = os.environ.pop("SOPS_AGE_KEY_FILE", None)
        old_xdg = os.environ.pop("XDG_CONFIG_HOME", None)
        try:
            os.environ["XDG_CONFIG_HOME"] = "/nonexistent"
            os.environ["SOPS_AGE_KEY_FILE"] = "/custom/keys.txt"
            self.assertEqual(mod.get_age_key_file(), Path("/custom/keys.txt"))

            os.environ["SOPS_AGE_KEY_FILE"] = "   "
            self.assertEqual(mod.get_age_key_file(), Path("/nonexistent/sops/age/keys.txt"))

            os.environ["XDG_CONFIG_HOME"] = "   "
            self.assertEqual(
                mod.get_age_key_file(), Path.home() / ".config" / "sops" / "age" / "keys.txt"
            )
        finally:
            if old_sops is None:
                os.environ.pop("SOPS_AGE_KEY_FILE", None)
            else:
                os.environ["SOPS_AGE_KEY_FILE"] = old_sops
            if old_xdg is None:
                os.environ.pop("XDG_CONFIG_HOME", None)
            else:
                os.environ["XDG_CONFIG_HOME"] = old_xdg

    def test_get_age_key_file_respects_xdg_config_home(self) -> None:
        mod = load_key_provider_module()
        old_sops = os.environ.pop("SOPS_AGE_KEY_FILE", None)
        old_xdg = os.environ.get("XDG_CONFIG_HOME")
        try:
            os.environ["XDG_CONFIG_HOME"] = "/nonexistent"
            self.assertEqual(mod.get_age_key_file(), Path("/nonexistent/sops/age/keys.txt"))
        finally:
            if old_sops is not None:
                os.environ["SOPS_AGE_KEY_FILE"] = old_sops
            if old_xdg is None:
                os.environ.pop("XDG_CONFIG_HOME", None)
            else:
                os.environ["XDG_CONFIG_HOME"] = old_xdg

    def test_unwrap_key_rejects_invalid_base64(self) -> None:
        mod = load_key_provider_module()
        with tempfile.TemporaryDirectory() as tmp:
            key_file = Path(tmp) / "keys.txt"
            key_file.write_text("dummy\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                mod.unwrap_key("not!valid!base64", key_file)

    def test_rejects_duplicate_yaml_keys_in_sops_yaml(self) -> None:
        mod = load_key_provider_module()
        first = "age1" + "a" * 58
        second = "age1" + "b" * 58
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n  - path_regex: terraform\\.tfstate$\n    age: '{first}'\n    age: '{second}'\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "duplicate key"):
                mod.get_age_recipients(root, TEST_STATE_PATH)

    def test_rejects_unknown_creation_rule_keys_such_as_typoed_path_regex(self) -> None:
        mod = load_key_provider_module()
        key = "age1" + "a" * 58
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n  - path-regex: .*\\.sops\\.yaml$\n    age: '{key}'\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, r"unsupported key\(s\): path-regex"):
                mod.get_age_recipients(root, TEST_STATE_PATH)

    def test_validates_all_creation_rules_upfront_even_after_match(self) -> None:
        mod = load_key_provider_module()
        key = "age1" + "a" * 58
        cases = [
            (
                f"creation_rules:\n  - path_regex: terraform\\.tfstate$\n    age: '{key}'\n  - path_regex: never$\n    age: 'age1bad'\n",
                "Invalid age recipient",
            ),
            (
                f"creation_rules:\n  - path_regex: terraform\\.tfstate$\n    age: '{key}'\n  - path_regex: '[unclosed'\n    age: '{key}'\n",
                "Invalid path_regex",
            ),
            (
                f"creation_rules:\n  - path_regex: terraform\\.tfstate$\n    age: '{key}'\n  - path_regex: never$\n    key_groups:\n      - age:\n          - '{key}'\n",
                "key_groups/shamir_threshold",
            ),
            (
                f"creation_rules:\n  - path_regex: terraform\\.tfstate$\n    age: '{key}'\n  - path_regex: never$\n    age: '{key}'\n    extra_rule_key: true\n",
                r"unsupported key\(s\): extra_rule_key",
            ),
        ]
        for cfg_text, expected in cases:
            with self.subTest(expected=expected):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    (root / ".sops.yaml").write_text(cfg_text, encoding="utf-8")
                    with self.assertRaisesRegex(RuntimeError, expected):
                        mod.get_age_recipients(root, TEST_STATE_PATH)

    def test_extract_incoming_wrapped_b64_rejects_extra_inner_keys(self) -> None:
        mod = load_key_provider_module()
        with self.assertRaisesRegex(RuntimeError, "Malformed OpenTofu external_data payload"):
            mod._extract_incoming_wrapped_b64({"external_data": {"age": "YWJj", "extra": "leak"}})


class KeyProviderProtocolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.assertIsNotNone(shutil.which("age"), "'age' binary must be installed on PATH")
        self.assertIsNotNone(
            shutil.which("age-keygen"), "'age-keygen' binary must be installed on PATH"
        )

    def test_provider_fails_closed_without_falling_back_to_local_private_key(self) -> None:
        """Missing .sops.yaml must abort encryption rather than silently deriving
        recipients from SOPS_AGE_KEY_FILE."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts_dir = root / "scripts"
            scripts_dir.mkdir()
            copied_script = scripts_dir / "tofu-age-key-provider.py"
            shutil.copy2(SCRIPT_PATH, copied_script)
            module_dir = root / "automation" / "terraform" / "proxmox"
            module_dir.mkdir(parents=True)

            key_file = root / "keys.txt"
            subprocess.run(
                ["age-keygen", "-o", str(key_file)],
                check=True,
                capture_output=True,
            )

            with self.assertRaises(subprocess.CalledProcessError) as ctx:
                invoke_provider(copied_script, None, key_file, cwd=module_dir)
            self.assertIn("Required .sops.yaml not found", ctx.exception.stderr)
            self.assertEqual(len(ctx.exception.stdout.splitlines()), 1)

    def test_provider_fails_closed_when_working_directory_is_outside_repo(self) -> None:
        """Invoking the provider from outside the repository must fail closed
        rather than defaulting to another module's state path."""
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside_tmp:
            root = Path(tmp)
            outside = Path(outside_tmp)
            scripts_dir = root / "scripts"
            scripts_dir.mkdir()
            copied_script = scripts_dir / "tofu-age-key-provider.py"
            shutil.copy2(SCRIPT_PATH, copied_script)

            key_file = root / "keys.txt"
            subprocess.run(["age-keygen", "-o", str(key_file)], check=True, capture_output=True)
            pub_key = subprocess.run(
                ["age-keygen", "-y", str(key_file)], check=True, capture_output=True, text=True
            ).stdout.strip()
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n"
                f"  - path_regex: ^automation/terraform/.*/terraform\\.tfstate$\n"
                f"    age: '{pub_key}'\n",
                encoding="utf-8",
            )

            with self.assertRaises(subprocess.CalledProcessError) as ctx:
                invoke_provider(copied_script, None, key_file, cwd=outside)
            self.assertIn("outside repository root", ctx.exception.stderr)
            self.assertEqual(len(ctx.exception.stdout.splitlines()), 1)

    def test_provider_fails_closed_when_working_directory_is_repo_root(self) -> None:
        """Invoking the provider from the repository root must fail closed
        rather than guessing a module's state path."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts_dir = root / "scripts"
            scripts_dir.mkdir()
            copied_script = scripts_dir / "tofu-age-key-provider.py"
            shutil.copy2(SCRIPT_PATH, copied_script)

            key_file = root / "keys.txt"
            subprocess.run(["age-keygen", "-o", str(key_file)], check=True, capture_output=True)
            pub_key = subprocess.run(
                ["age-keygen", "-y", str(key_file)], check=True, capture_output=True, text=True
            ).stdout.strip()
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n"
                f"  - path_regex: ^automation/terraform/.*/terraform\\.tfstate$\n"
                f"    age: '{pub_key}'\n",
                encoding="utf-8",
            )

            with self.assertRaises(subprocess.CalledProcessError) as ctx:
                invoke_provider(copied_script, None, key_file, cwd=root)
            self.assertIn("repository root", ctx.exception.stderr)
            self.assertEqual(len(ctx.exception.stdout.splitlines()), 1)

    def test_multi_rule_isolation_prevents_unrelated_rule_key_from_decrypting_state(self) -> None:
        """When multiple rules exist, an unrelated rule's key must not be able to
        decrypt wrapped OpenTofu state metadata."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts_dir = root / "scripts"
            scripts_dir.mkdir()
            copied_script = scripts_dir / "tofu-age-key-provider.py"
            shutil.copy2(SCRIPT_PATH, copied_script)
            module_dir = root / "automation" / "terraform" / "proxmox"
            module_dir.mkdir(parents=True)

            key_other = root / "key-other.txt"
            key_state = root / "key-state.txt"
            subprocess.run(["age-keygen", "-o", str(key_other)], check=True, capture_output=True)
            subprocess.run(["age-keygen", "-o", str(key_state)], check=True, capture_output=True)
            pub_other = subprocess.run(
                ["age-keygen", "-y", str(key_other)], check=True, capture_output=True, text=True
            ).stdout.strip()
            pub_state = subprocess.run(
                ["age-keygen", "-y", str(key_state)], check=True, capture_output=True, text=True
            ).stdout.strip()

            (root / ".sops.yaml").write_text(
                f"creation_rules:\n"
                f"  - path_regex: .*\\.sops\\.yaml$\n"
                f"    age: '{pub_other}'\n"
                f"  - path_regex: terraform\\.tfstate$\n"
                f"    age: '{pub_state}'\n",
                encoding="utf-8",
            )

            result = invoke_provider(copied_script, None, key_state, cwd=module_dir)
            wrapped = result["meta"]["external_data"]["age"]

            # State key decrypts cleanly
            verified = invoke_provider(
                copied_script, {"external_data": {"age": wrapped}}, key_state, cwd=module_dir
            )
            self.assertEqual(verified["keys"]["decryption_key"], result["keys"]["encryption_key"])

            # Unrelated rule's key CANNOT decrypt state metadata
            with self.assertRaises(subprocess.CalledProcessError) as ctx:
                invoke_provider(
                    copied_script, {"external_data": {"age": wrapped}}, key_other, cwd=module_dir
                )
            self.assertIn("Cannot decrypt existing state DEK", ctx.exception.stderr)
            self.assertEqual(len(ctx.exception.stdout.splitlines()), 1)

    def test_multi_rule_resolves_state_path_from_invoking_root_module(self) -> None:
        """Invoking the provider from a root module inside the repo must match
        that module's relative terraform.tfstate path rather than a hardcoded one."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts_dir = root / "scripts"
            scripts_dir.mkdir()
            copied_script = scripts_dir / "tofu-age-key-provider.py"
            shutil.copy2(SCRIPT_PATH, copied_script)

            gcp_dir = root / "automation" / "terraform" / "gcp"
            gcp_dir.mkdir(parents=True)

            key_proxmox = root / "key-proxmox.txt"
            key_gcp = root / "key-gcp.txt"
            subprocess.run(["age-keygen", "-o", str(key_proxmox)], check=True, capture_output=True)
            subprocess.run(["age-keygen", "-o", str(key_gcp)], check=True, capture_output=True)
            pub_proxmox = subprocess.run(
                ["age-keygen", "-y", str(key_proxmox)], check=True, capture_output=True, text=True
            ).stdout.strip()
            pub_gcp = subprocess.run(
                ["age-keygen", "-y", str(key_gcp)], check=True, capture_output=True, text=True
            ).stdout.strip()

            (root / ".sops.yaml").write_text(
                f"creation_rules:\n"
                f"  - path_regex: automation/terraform/proxmox/terraform\\.tfstate$\n"
                f"    age: '{pub_proxmox}'\n"
                f"  - path_regex: automation/terraform/gcp/terraform\\.tfstate$\n"
                f"    age: '{pub_gcp}'\n",
                encoding="utf-8",
            )

            result = invoke_provider(copied_script, None, key_gcp, cwd=gcp_dir)
            wrapped = result["meta"]["external_data"]["age"]

            verified = invoke_provider(
                copied_script, {"external_data": {"age": wrapped}}, key_gcp, cwd=gcp_dir
            )
            self.assertEqual(verified["keys"]["decryption_key"], result["keys"]["encryption_key"])

            with self.assertRaises(subprocess.CalledProcessError) as ctx:
                invoke_provider(
                    copied_script, {"external_data": {"age": wrapped}}, key_proxmox, cwd=gcp_dir
                )
            self.assertIn("Cannot decrypt existing state DEK", ctx.exception.stderr)
            self.assertEqual(len(ctx.exception.stdout.splitlines()), 1)

    def test_rotation_from_classic_x25519_to_post_quantum_on_existing_metadata(self) -> None:
        """Supplying old metadata after changing .sops.yaml must return the old DEK
        for decryption and a fresh DEK wrapped exclusively for the new recipient."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts_dir = root / "scripts"
            scripts_dir.mkdir()
            copied_script = scripts_dir / "tofu-age-key-provider.py"
            shutil.copy2(SCRIPT_PATH, copied_script)
            module_dir = root / "automation" / "terraform" / "proxmox"
            module_dir.mkdir(parents=True)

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
            initial = invoke_provider(copied_script, None, key_old, cwd=module_dir)
            old_dek = initial["keys"]["encryption_key"]
            old_wrapped = initial["meta"]["external_data"]["age"]
            self.assertEqual(initial["keys"]["decryption_key"], old_dek)

            # 2. Switch .sops.yaml to post-quantum key_new and invoke WITH old metadata
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n  - age: '{pub_new}'\n", encoding="utf-8"
            )
            rotated = invoke_provider(
                copied_script, {"external_data": {"age": old_wrapped}}, key_both, cwd=module_dir
            )
            new_dek = rotated["keys"]["encryption_key"]
            new_wrapped = rotated["meta"]["external_data"]["age"]

            self.assertEqual(rotated["keys"]["decryption_key"], old_dek)
            self.assertNotEqual(new_dek, old_dek)
            self.assertNotEqual(new_wrapped, old_wrapped)

            # 3. Resulting metadata decrypts with ONLY key_new (old key can be retired)
            verified = invoke_provider(
                copied_script, {"external_data": {"age": new_wrapped}}, key_new, cwd=module_dir
            )
            self.assertEqual(verified["keys"]["decryption_key"], new_dek)

            # 4. Resulting metadata CANNOT be decrypted with ONLY key_old
            with self.assertRaises(subprocess.CalledProcessError) as ctx:
                invoke_provider(
                    copied_script, {"external_data": {"age": new_wrapped}}, key_old, cwd=module_dir
                )
            self.assertIn("Cannot decrypt existing state DEK", ctx.exception.stderr)
            self.assertEqual(len(ctx.exception.stdout.splitlines()), 1)

            # 5. Confirm an unrotated state (old_wrapped) fails distinctly on the
            #    NEWLY wrapped DEK self-check rather than falsely claiming old_wrapped
            #    could not be decrypted.
            with self.assertRaises(subprocess.CalledProcessError) as unrotated_ctx:
                invoke_provider(
                    copied_script, {"external_data": {"age": old_wrapped}}, key_old, cwd=module_dir
                )
            self.assertIn("cannot decrypt newly wrapped DEK", unrotated_ctx.exception.stderr)
            self.assertEqual(len(unrotated_ctx.exception.stdout.splitlines()), 1)

    def test_provider_aborts_before_lockout_when_identity_cannot_decrypt_new_recipient(self) -> None:
        """If .sops.yaml names a recipient the active key file cannot decrypt,
        the round-trip self-check must fail closed before OpenTofu writes state."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts_dir = root / "scripts"
            scripts_dir.mkdir()
            copied_script = scripts_dir / "tofu-age-key-provider.py"
            shutil.copy2(SCRIPT_PATH, copied_script)
            module_dir = root / "automation" / "terraform" / "proxmox"
            module_dir.mkdir(parents=True)

            key_local = root / "key-local.txt"
            key_other = root / "key-other.txt"
            subprocess.run(["age-keygen", "-o", str(key_local)], check=True, capture_output=True)
            subprocess.run(["age-keygen", "-o", str(key_other)], check=True, capture_output=True)
            pub_other = subprocess.run(
                ["age-keygen", "-y", str(key_other)], check=True, capture_output=True, text=True
            ).stdout.strip()

            (root / ".sops.yaml").write_text(
                f"creation_rules:\n  - path_regex: ^automation/terraform/.*/terraform\\.tfstate$\n    age: '{pub_other}'\n",
                encoding="utf-8",
            )

            with self.assertRaises(subprocess.CalledProcessError) as ctx:
                invoke_provider(copied_script, None, key_local, cwd=module_dir)
            self.assertIn("cannot decrypt newly wrapped DEK", ctx.exception.stderr)
            self.assertEqual(len(ctx.exception.stdout.splitlines()), 1)

    def test_rejects_malformed_or_null_external_data_payloads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts_dir = root / "scripts"
            scripts_dir.mkdir()
            copied_script = scripts_dir / "tofu-age-key-provider.py"
            shutil.copy2(SCRIPT_PATH, copied_script)
            module_dir = root / "automation" / "terraform" / "proxmox"
            module_dir.mkdir(parents=True)

            key_file = root / "keys.txt"
            subprocess.run(["age-keygen", "-o", str(key_file)], check=True, capture_output=True)
            pub_key = subprocess.run(
                ["age-keygen", "-y", str(key_file)], check=True, capture_output=True, text=True
            ).stdout.strip()
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n  - path_regex: ^automation/terraform/.*/terraform\\.tfstate$\n    age: '{pub_key}'\n",
                encoding="utf-8",
            )

            bad_payloads: list[object] = [
                {},
                [],
                {"external_data": {}},
                {"external_data": {"age": None}},
                {"external_data": {"age": ""}},
                {"external_data": {"age": False}},
                {"external_data": {"age": "YWJj", "extra": "leak"}},
                {"external_data": "corrupt"},
            ]
            for payload in bad_payloads:
                with self.subTest(payload=payload):
                    with self.assertRaises(subprocess.CalledProcessError) as ctx:
                        invoke_provider(copied_script, payload, key_file, cwd=module_dir)
                    self.assertIn("Malformed OpenTofu external_data payload", ctx.exception.stderr)
                    self.assertEqual(len(ctx.exception.stdout.splitlines()), 1)

    def test_rejects_duplicate_json_keys_on_stdin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts_dir = root / "scripts"
            scripts_dir.mkdir()
            copied_script = scripts_dir / "tofu-age-key-provider.py"
            shutil.copy2(SCRIPT_PATH, copied_script)
            module_dir = root / "automation" / "terraform" / "proxmox"
            module_dir.mkdir(parents=True)

            key_file = root / "keys.txt"
            subprocess.run(["age-keygen", "-o", str(key_file)], check=True, capture_output=True)
            pub_key = subprocess.run(
                ["age-keygen", "-y", str(key_file)], check=True, capture_output=True, text=True
            ).stdout.strip()
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n  - path_regex: ^automation/terraform/.*/terraform\\.tfstate$\n    age: '{pub_key}'\n",
                encoding="utf-8",
            )

            raw_payloads = [
                '{"external_data": null, "external_data": {"age": "YWJj"}}\n',
                '{"external_data": {"age": "YWJj", "age": "ZGVm"}}\n',
            ]
            env = {**os.environ, "SOPS_AGE_KEY_FILE": str(key_file)}
            for raw in raw_payloads:
                with self.subTest(raw=raw.strip()):
                    proc = subprocess.run(
                        [sys.executable, str(copied_script)],
                        input=raw,
                        text=True,
                        capture_output=True,
                        cwd=str(module_dir),
                        env=env,
                    )
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertIn("duplicate JSON key", proc.stderr)
                    self.assertEqual(len(proc.stdout.splitlines()), 1)

    def test_three_recipient_pq_state_wrap_and_independent_unwrap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts_dir = root / "scripts"
            scripts_dir.mkdir()
            copied_script = scripts_dir / "tofu-age-key-provider.py"
            shutil.copy2(SCRIPT_PATH, copied_script)
            module_dir = root / "automation" / "terraform" / "proxmox"
            module_dir.mkdir(parents=True)

            key_files = [root / f"key-{i}.txt" for i in range(1, 4)]
            pub_keys: list[str] = []
            for kf in key_files:
                subprocess.run(["age-keygen", "-o", str(kf)], check=True, capture_output=True)
                pub = subprocess.run(
                    ["age-keygen", "-y", str(kf)], check=True, capture_output=True, text=True
                ).stdout.strip()
                self.assertTrue(pub.startswith("age1pq1"))
                pub_keys.append(pub)

            age_list = "\n".join(f"      - '{pk}'" for pk in pub_keys)
            (root / ".sops.yaml").write_text(
                f"creation_rules:\n  - path_regex: ^automation/terraform/.*/terraform\\.tfstate$\n    age:\n{age_list}\n",
                encoding="utf-8",
            )

            # Workstation holds only key 1; round-trip self-check must still succeed.
            wrapped_res = invoke_provider(copied_script, None, key_files[0], cwd=module_dir)
            dek = wrapped_res["keys"]["encryption_key"]
            wrapped_b64 = wrapped_res["meta"]["external_data"]["age"]

            # Keys 2 and 3 must each independently unwrap the same DEK.
            for kf in key_files[1:]:
                unwrapped = invoke_provider(
                    copied_script, {"external_data": {"age": wrapped_b64}}, kf, cwd=module_dir
                )
                self.assertEqual(unwrapped["keys"]["decryption_key"], dek)


if __name__ == "__main__":
    unittest.main()
