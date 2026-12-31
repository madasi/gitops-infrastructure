#!/usr/bin/env python3
"""Unit tests for scripts/check_sops_ciphertext.py."""

from __future__ import annotations

import base64
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "check_sops_ciphertext.py"
TEST_SOPS_PATH = "automation/ansible/inventory/group_vars/all/secrets.sops.yaml"
TEST_STATE_PATH = "automation/terraform/proxmox/terraform.tfstate"
VALID_RECIPIENT = "age1pq1" + "a" * 120
SECOND_RECIPIENT = "age1pq1" + "c" * 120
THIRD_RECIPIENT = "age1pq1" + "d" * 120
OTHER_RECIPIENT = "age1pq1" + "b" * 120
VALID_ENC = "ENC[AES256_GCM,data:YWJjZA==,iv:MTIzNDU2Nzg5MDEy,tag:QUJDREVGR0hJSktMTU5PUA==,type:str]"
VALID_TIME_ENC = "ENC[AES256_GCM,data:YWJjZA==,iv:MTIzNDU2Nzg5MDEy,tag:QUJDREVGR0hJSktMTU5PUA==,type:time]"
VALID_COMMENT_ENC = "#ENC[AES256_GCM,data:YWJjZA==,iv:MTIzNDU2Nzg5MDEy,tag:QUJDREVGR0hJSktMTU5PUA==,type:comment]"
VALID_ARMOR_BODY = base64.b64encode(b"age-encryption.org/v1\n-> fake\n--- fake\n").decode("ascii")
VALID_ARMOR_BLOCK = (
    f"-----BEGIN AGE ENCRYPTED FILE-----\n"
    f"        {VALID_ARMOR_BODY}\n"
    f"        -----END AGE ENCRYPTED FILE-----"
)
SOPS_CFG = (
    f"creation_rules:\n"
    f"  - path_regex: .*\\.sops\\.yaml$\n"
    f"    age: '{VALID_RECIPIENT}'\n"
    f"  - path_regex: ^automation/terraform/.*/terraform\\.tfstate$\n"
    f"    age: '{VALID_RECIPIENT}'\n"
)


def load_module():
    spec = importlib.util.spec_from_file_location("check_sops_ciphertext", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_valid_sops_yaml(recipients: list[str] | None = None) -> str:
    rec_list = recipients if recipients is not None else [VALID_RECIPIENT]
    age_entries = "\n".join(
        f"    - recipient: {recipient}\n      enc: |\n        {VALID_ARMOR_BLOCK}"
        for recipient in rec_list
    )
    return (
        f"{VALID_COMMENT_ENC}\n"
        f"api_token: {VALID_ENC}\n"
        f"expires_at: {VALID_TIME_ENC}\n"
        f"sops:\n"
        f"  age:\n"
        f"{age_entries}\n"
        f"  lastmodified: \"2026-12-30T12:00:00Z\"\n"
        f"  mac: {VALID_ENC}\n"
        f"  unencrypted_suffix: _unencrypted\n"
        f"  version: 3.13.3\n"
    )


def make_valid_tfstate() -> str:
    meta_json = json.dumps({"external_data": {"age": "YWJj"}}).encode("utf-8")
    meta_b64 = base64.b64encode(meta_json).decode("ascii")
    return json.dumps(
        {
            "serial": 1,
            "lineage": "00000000-0000-0000-0000-000000000001",
            "meta": {"key_provider.external.age": meta_b64},
            "encrypted_data": base64.b64encode(b"encrypted-payload").decode("ascii"),
            "encryption_version": "v0",
        }
    )


def git_run(repo: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test User",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test User",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    return subprocess.run(
        ["git", *args],
        cwd=cwd or repo,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )


class SopsCiphertextValidatorTests(unittest.TestCase):
    def test_accepts_valid_sops_yaml_with_encrypted_comments_and_time_type(self) -> None:
        mod = load_module()
        content = make_valid_sops_yaml().replace(
            f"api_token: {VALID_ENC}",
            f"api_token: {VALID_ENC} {VALID_COMMENT_ENC}",
            1,
        )
        errors = mod.check_sops_content(TEST_SOPS_PATH, content, SOPS_CFG)
        self.assertEqual(errors, [])

    def test_rejects_duplicate_yaml_key_shadowing_plaintext(self) -> None:
        mod = load_module()
        bad = f"api_token: plaintext-secret\n{make_valid_sops_yaml()}"
        errors = mod.check_sops_content(TEST_SOPS_PATH, bad, SOPS_CFG)
        self.assertTrue(any("duplicate key" in e for e in errors), errors)

    def test_rejects_plaintext_full_line_yaml_comments(self) -> None:
        mod = load_module()
        bad = f"# password: leaked-in-comment\n{make_valid_sops_yaml()}"
        errors = mod.check_sops_content(TEST_SOPS_PATH, bad, SOPS_CFG)
        self.assertTrue(any("plaintext YAML comment" in e for e in errors), errors)

    def test_rejects_plaintext_inline_yaml_comments(self) -> None:
        mod = load_module()
        bad = make_valid_sops_yaml().replace(
            f"api_token: {VALID_ENC}",
            f"api_token: {VALID_ENC} # leaked-inline-secret",
            1,
        )
        errors = mod.check_sops_content(TEST_SOPS_PATH, bad, SOPS_CFG)
        self.assertTrue(any("plaintext YAML comment" in e for e in errors), errors)

    def test_rejects_block_scalar_intermediate_indent_and_header_comments(self) -> None:
        mod = load_module()
        bad_intermediate = make_valid_sops_yaml().replace(
            "        -----END AGE ENCRYPTED FILE-----\n",
            "        -----END AGE ENCRYPTED FILE-----\n       # LEAKED AT INTERMEDIATE INDENT\n",
            1,
        )
        errors = mod.check_sops_content(TEST_SOPS_PATH, bad_intermediate, SOPS_CFG)
        self.assertTrue(any("plaintext YAML comment" in e for e in errors), errors)

        bad_header = make_valid_sops_yaml().replace(
            "enc: |\n",
            "enc: | # LEAKED IN HEADER\n",
            1,
        )
        errors = mod.check_sops_content(TEST_SOPS_PATH, bad_header, SOPS_CFG)
        self.assertTrue(any("plaintext YAML comment" in e for e in errors), errors)

    def test_rejects_apostrophe_inline_and_trailing_eof_comments(self) -> None:
        mod = load_module()
        bad_apostrophe = make_valid_sops_yaml().replace(
            f"api_token: {VALID_ENC}",
            f"it's_a_token: {VALID_ENC} # leaked-after-apostrophe",
            1,
        )
        errors = mod.check_sops_content(TEST_SOPS_PATH, bad_apostrophe, SOPS_CFG)
        self.assertTrue(any("plaintext YAML comment" in e for e in errors), errors)

        bad_eof = make_valid_sops_yaml().rstrip("\n") + "\n# trailing-eof-leak"
        errors = mod.check_sops_content(TEST_SOPS_PATH, bad_eof, SOPS_CFG)
        self.assertTrue(any("plaintext YAML comment" in e for e in errors), errors)

    def test_rejects_fake_enc_prefix_without_valid_sops_structure(self) -> None:
        mod = load_module()
        bad = make_valid_sops_yaml().replace(VALID_ENC, "ENC[not-real-ciphertext]", 1)
        errors = mod.check_sops_content(TEST_SOPS_PATH, bad, SOPS_CFG)
        self.assertTrue(any("not valid SOPS ciphertext" in e for e in errors), errors)

    def test_rejects_sops_metadata_smuggling_and_bad_age_entries(self) -> None:
        mod = load_module()
        extra_meta = make_valid_sops_yaml() + "  leaked_meta: plaintext\n"
        errors = mod.check_sops_content(TEST_SOPS_PATH, extra_meta, SOPS_CFG)
        self.assertTrue(any("unexpected SOPS metadata key" in e for e in errors), errors)

        bad_suffix = make_valid_sops_yaml().replace(
            "unencrypted_suffix: _unencrypted", "unencrypted_suffix: _raw", 1
        )
        errors = mod.check_sops_content(TEST_SOPS_PATH, bad_suffix, SOPS_CFG)
        self.assertTrue(any("unencrypted_suffix" in e for e in errors), errors)

        extra_age_key = make_valid_sops_yaml().replace(
            f"    - recipient: {VALID_RECIPIENT}\n",
            f"    - recipient: {VALID_RECIPIENT}\n      extra_leak: plaintext\n",
            1,
        )
        errors = mod.check_sops_content(TEST_SOPS_PATH, extra_age_key, SOPS_CFG)
        self.assertTrue(any("unexpected keys in SOPS age recipient entry" in e for e in errors), errors)

        dup_recipient = make_valid_sops_yaml([VALID_RECIPIENT, VALID_RECIPIENT])
        errors = mod.check_sops_content(TEST_SOPS_PATH, dup_recipient, SOPS_CFG)
        self.assertTrue(any("duplicate SOPS age recipient" in e for e in errors), errors)

        bad_armor = make_valid_sops_yaml().replace(VALID_ARMOR_BLOCK, "not-even-age-armor", 1)
        errors = mod.check_sops_content(TEST_SOPS_PATH, bad_armor, SOPS_CFG)
        self.assertTrue(any("malformed SOPS age armor" in e for e in errors), errors)

    def test_rejects_retired_or_partial_multi_recipient_drift(self) -> None:
        mod = load_module()
        stale = make_valid_sops_yaml([OTHER_RECIPIENT])
        errors = mod.check_sops_content(TEST_SOPS_PATH, stale, SOPS_CFG)
        self.assertTrue(any("do not match active .sops.yaml" in e for e in errors), errors)

        three_cfg = (
            f"creation_rules:\n"
            f"  - path_regex: .*\\.sops\\.yaml$\n"
            f"    age:\n"
            f"      - '{VALID_RECIPIENT}'\n"
            f"      - '{SECOND_RECIPIENT}'\n"
            f"      - '{THIRD_RECIPIENT}'\n"
        )
        self.assertEqual(
            mod.check_sops_content(
                TEST_SOPS_PATH,
                make_valid_sops_yaml([VALID_RECIPIENT, SECOND_RECIPIENT, THIRD_RECIPIENT]),
                three_cfg,
            ),
            [],
        )
        errors_partial = mod.check_sops_content(
            TEST_SOPS_PATH, make_valid_sops_yaml([VALID_RECIPIENT, SECOND_RECIPIENT]), three_cfg
        )
        self.assertTrue(any("do not match active .sops.yaml" in e for e in errors_partial), errors_partial)

        errors_extra = mod.check_sops_content(
            TEST_SOPS_PATH,
            make_valid_sops_yaml([VALID_RECIPIENT, SECOND_RECIPIENT, THIRD_RECIPIENT, OTHER_RECIPIENT]),
            three_cfg,
        )
        self.assertTrue(any("do not match active .sops.yaml" in e for e in errors_extra), errors_extra)

    def test_fails_closed_when_sops_config_missing(self) -> None:
        mod = load_module()
        errors = mod.check_sops_content(TEST_SOPS_PATH, make_valid_sops_yaml(), None)
        self.assertTrue(any("missing or empty" in e for e in errors), errors)

    def test_fails_closed_on_invalid_sops_config_rules(self) -> None:
        mod = load_module()
        cases = [
            (
                f"creation_rules:\n  - path_regex: .*\\.sops\\.yaml$\n    age: '{VALID_RECIPIENT},age1bad'\n",
                "Malformed age recipient token",
            ),
            (
                f"creation_rules:\n  - filename_regex: .*\\.sops\\.yaml$\n    age: '{VALID_RECIPIENT}'\n",
                "unsupported filename_regex",
            ),
            (
                f"creation_rules:\n  - path_regex: .*\\.sops\\.yaml$\n    age: >-\n      {VALID_RECIPIENT}\n      {SECOND_RECIPIENT}\n",
                "Malformed age recipient token",
            ),
            (
                f"creation_rules:\n  - path_regex: .*\\.sops\\.yaml$\n    age: '{VALID_RECIPIENT}, '\n",
                "Empty age recipient segment",
            ),
            (
                f"creation_rules:\n  - path_regex: false\n    age: '{VALID_RECIPIENT}'\n",
                "path_regex must be a string",
            ),
            (
                f"creation_rules:\n  - path_regex: '[unclosed'\n    age: '{VALID_RECIPIENT}'\n",
                "Invalid path_regex",
            ),
        ]
        for bad_cfg, expected_msg in cases:
            with self.subTest(expected=expected_msg):
                errors = mod.check_sops_content(TEST_SOPS_PATH, make_valid_sops_yaml(), bad_cfg)
                self.assertTrue(any(expected_msg in e for e in errors), errors)

    def test_accepts_encrypted_tfstate_envelope(self) -> None:
        mod = load_module()
        errors = mod.check_tfstate_content(TEST_STATE_PATH, make_valid_tfstate(), SOPS_CFG)
        self.assertEqual(errors, [])

    def test_rejects_plaintext_and_malformed_tfstate(self) -> None:
        mod = load_module()
        bad_state = json.dumps({"version": 4, "resources": [], "outputs": {}})
        errors = mod.check_tfstate_content(TEST_STATE_PATH, bad_state, SOPS_CFG)
        self.assertTrue(any("plaintext OpenTofu state" in e for e in errors), errors)
        self.assertTrue(any("encryption_version" in e for e in errors), errors)

        dup_json = '{"serial": 1, "serial": 2}'
        errors = mod.check_tfstate_content(TEST_STATE_PATH, dup_json, SOPS_CFG)
        self.assertTrue(any("duplicate JSON key" in e for e in errors), errors)

        extra_key = json.loads(make_valid_tfstate())
        extra_key["check_results"] = [{"leak": "plaintext"}]
        errors = mod.check_tfstate_content(TEST_STATE_PATH, json.dumps(extra_key), SOPS_CFG)
        self.assertTrue(any("unexpected top-level OpenTofu state key" in e for e in errors), errors)

        bad_b64 = json.loads(make_valid_tfstate())
        bad_b64["encrypted_data"] = "not!base64!"
        errors = mod.check_tfstate_content(TEST_STATE_PATH, json.dumps(bad_b64), SOPS_CFG)
        self.assertTrue(any("not valid base64" in e for e in errors), errors)

        bad_meta = json.loads(make_valid_tfstate())
        bad_meta["meta"]["key_provider.external.age"] = "not!base64!"
        errors = mod.check_tfstate_content(TEST_STATE_PATH, json.dumps(bad_meta), SOPS_CFG)
        self.assertTrue(any("meta['key_provider.external.age']" in e for e in errors), errors)

        errors_no_cfg = mod.check_tfstate_content(TEST_STATE_PATH, make_valid_tfstate(), None)
        self.assertTrue(any("missing or empty" in e for e in errors_no_cfg), errors_no_cfg)


class SopsCiphertextStagedTests(unittest.TestCase):
    def _init_repo(self, repo: Path) -> None:
        git_run(repo, "init")
        (repo / ".sops.yaml").write_text(SOPS_CFG, encoding="utf-8")
        sops_file = repo / TEST_SOPS_PATH
        sops_file.parent.mkdir(parents=True, exist_ok=True)
        sops_file.write_text(make_valid_sops_yaml(), encoding="utf-8")
        state_file = repo / TEST_STATE_PATH
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(make_valid_tfstate(), encoding="utf-8")
        git_run(repo, "add", ".sops.yaml", TEST_SOPS_PATH, TEST_STATE_PATH)
        git_run(repo, "commit", "-m", "initial")

    def test_staged_sops_yaml_rotation_checks_all_tracked_files_from_subdir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self._init_repo(repo)
            rotated_cfg = SOPS_CFG.replace(VALID_RECIPIENT, OTHER_RECIPIENT)
            (repo / ".sops.yaml").write_text(rotated_cfg, encoding="utf-8")
            git_run(repo, "add", ".sops.yaml")

            proc = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "--staged"],
                cwd=repo / "automation" / "ansible",
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("do not match active .sops.yaml", proc.stdout)

    def test_staged_sops_yaml_deletion_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self._init_repo(repo)
            git_run(repo, "rm", ".sops.yaml")

            proc = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "--staged"],
                cwd=repo,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("missing or empty", proc.stdout)

    def test_staged_symlink_type_change_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self._init_repo(repo)
            target = repo / TEST_SOPS_PATH
            target.unlink()
            target.symlink_to("/etc/hosts")
            git_run(repo, "add", TEST_SOPS_PATH)

            proc = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "--staged"],
                cwd=repo,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("symlink is not permitted", proc.stdout)

    def test_staged_nested_sops_config_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self._init_repo(repo)
            nested = repo / "automation" / ".sops.yaml"
            nested.write_text(SOPS_CFG, encoding="utf-8")
            git_run(repo, "add", "automation/.sops.yaml")

            proc = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "--staged"],
                cwd=repo,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("nested or .sops.yml config file is not permitted", proc.stdout)


if __name__ == "__main__":
    unittest.main()
