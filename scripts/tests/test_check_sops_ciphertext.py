#!/usr/bin/env python3
"""Unit tests for scripts/check_sops_ciphertext.py."""

from __future__ import annotations

import base64
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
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
VALID_LIST_COMMENT_ENC = "ENC[AES256_GCM,data:YWJjZA==,iv:MTIzNDU2Nzg5MDEy,tag:QUJDREVGR0hJSktMTU5PUA==,type:comment]"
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
    meta_json = json.dumps({"external_data": {"age": VALID_ARMOR_BODY}}).encode("utf-8")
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

    def test_accepts_list_comment_ciphertext_and_rejects_comment_type_on_mapping_or_mac(self) -> None:
        mod = load_module()
        with_list_comment = make_valid_sops_yaml().replace(
            f"api_token: {VALID_ENC}\n",
            f"api_token: {VALID_ENC}\nitems:\n  - {VALID_LIST_COMMENT_ENC}\n  - {VALID_ENC}\n",
            1,
        )
        self.assertEqual(mod.check_sops_content(TEST_SOPS_PATH, with_list_comment, SOPS_CFG), [])

        on_mapping = make_valid_sops_yaml().replace(
            f"api_token: {VALID_ENC}",
            f"api_token: {VALID_LIST_COMMENT_ENC}",
            1,
        )
        errors_map = mod.check_sops_content(TEST_SOPS_PATH, on_mapping, SOPS_CFG)
        self.assertTrue(any("not valid SOPS ciphertext" in e for e in errors_map), errors_map)

        on_nested_mapping = make_valid_sops_yaml().replace(
            f"api_token: {VALID_ENC}\n",
            f"api_token: {VALID_ENC}\nitems:\n  - note: {VALID_LIST_COMMENT_ENC}\n",
            1,
        )
        errors_nested = mod.check_sops_content(TEST_SOPS_PATH, on_nested_mapping, SOPS_CFG)
        self.assertTrue(any("not valid SOPS ciphertext" in e for e in errors_nested), errors_nested)

        on_mac = make_valid_sops_yaml().replace(
            f"  mac: {VALID_ENC}",
            f"  mac: {VALID_LIST_COMMENT_ENC}",
            1,
        )
        errors_mac = mod.check_sops_content(TEST_SOPS_PATH, on_mac, SOPS_CFG)
        self.assertTrue(any("integrity MAC" in e for e in errors_mac), errors_mac)

    def test_accepts_bare_hash_spacer_and_rejects_nonempty_hash_comments(self) -> None:
        mod = load_module()
        with_spacers = (
            "#\n"
            + make_valid_sops_yaml()
            .replace("enc: |\n", "enc: | #\n", 1)
            .replace("  lastmodified:", "  #\n  lastmodified:", 1)
        )
        self.assertEqual(mod.check_sops_content(TEST_SOPS_PATH, with_spacers, SOPS_CFG), [])

        for bad_line in ("# x\n", "##\n"):
            with self.subTest(bad_line=bad_line):
                errors = mod.check_sops_content(
                    TEST_SOPS_PATH, bad_line + make_valid_sops_yaml(), SOPS_CFG
                )
                self.assertTrue(any("plaintext YAML comment" in e for e in errors), errors)

        bad_header = make_valid_sops_yaml().replace("enc: |\n", "enc: | # leak\n", 1)
        errors_header = mod.check_sops_content(TEST_SOPS_PATH, bad_header, SOPS_CFG)
        self.assertTrue(any("plaintext YAML comment" in e for e in errors_header), errors_header)

    def test_live_sops_encrypt_sequence_comments_and_bare_spacer(self) -> None:
        if shutil.which("sops") is None or shutil.which("age-keygen") is None:
            self.skipTest("sops or age-keygen not installed on PATH")
        mod = load_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key_file = root / "keys.txt"
            subprocess.run(["age-keygen", "-o", str(key_file)], check=True, capture_output=True)
            pub_key = subprocess.run(
                ["age-keygen", "-y", str(key_file)], check=True, capture_output=True, text=True
            ).stdout.strip()
            sops_cfg = f"creation_rules:\n  - path_regex: .*\\.sops\\.yaml$\n    age: '{pub_key}'\n"
            (root / ".sops.yaml").write_text(sops_cfg, encoding="utf-8")
            target = root / "sample.sops.yaml"
            target.write_text(
                "# header comment\n"
                "#\n"
                "items:\n"
                "  # full-line list comment\n"
                "  - one # inline list comment\n"
                "  - two\n"
                "scalar: hello # inline scalar comment\n",
                encoding="utf-8",
            )
            env = {
                **os.environ,
                "SOPS_AGE_KEY_FILE": str(key_file),
                "XDG_CONFIG_HOME": "/nonexistent",
            }
            subprocess.run(
                ["sops", "--encrypt", "--in-place", str(target)],
                cwd=root,
                env=env,
                check=True,
                capture_output=True,
            )
            encrypted = target.read_text(encoding="utf-8")
            self.assertEqual(mod.check_sops_content("sample.sops.yaml", encrypted, sops_cfg), [])

    def test_validates_sops_version_semver(self) -> None:
        mod = load_module()
        for valid_ver in ("3.13.3", "3.14.0-rc.1", "3.14.0-alpha.2", "3.14.0-beta.1"):
            with self.subTest(version=valid_ver):
                doc = make_valid_sops_yaml().replace("version: 3.13.3", f"version: {valid_ver}", 1)
                self.assertEqual(mod.check_sops_content(TEST_SOPS_PATH, doc, SOPS_CFG), [])

        for bad_ver in ('"not-semver"', '"3.13.3-leaked-secret"', '"3.13"', '""'):
            with self.subTest(version=bad_ver):
                doc = make_valid_sops_yaml().replace("version: 3.13.3", f"version: {bad_ver}", 1)
                errors = mod.check_sops_content(TEST_SOPS_PATH, doc, SOPS_CFG)
                self.assertTrue(any("valid semantic version" in e for e in errors), errors)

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
            (
                f"creation_rules:\n  - path_regex: .*\\.sops\\.yaml$\n    age: '{VALID_RECIPIENT}'\n    age: '{OTHER_RECIPIENT}'\n",
                "duplicate key",
            ),
            (
                f"creation_rules:\n  - path-regex: .*\\.sops\\.yaml$\n    age: '{VALID_RECIPIENT}'\n",
                "unsupported key(s): path-regex",
            ),
            (
                f"creation_rules:\n  - path_regex: .*\\.sops\\.yaml$\n    age: '{VALID_RECIPIENT}'\n  - path_regex: never$\n    key_groups:\n      - age:\n          - '{SECOND_RECIPIENT}'\n",
                "unsupported key_groups/shamir_threshold",
            ),
            (
                f"creation_rules:\n  - path_regex: .*\\.sops\\.yaml$\n    age: '{VALID_RECIPIENT}'\n  - path_regex: never$\n    age: 'age1bad'\n",
                "Malformed age recipient token",
            ),
            (
                f"creation_rules:\n  - path_regex: .*\\.sops\\.yaml$\n    age: '{VALID_RECIPIENT}'\n  - path_regex: '[unclosed'\n    age: '{SECOND_RECIPIENT}'\n",
                "Invalid path_regex",
            ),
            (
                f"creation_rules:\n  - path_regex: .*\\.sops\\.yaml$\n    age: '{VALID_RECIPIENT}'\n  - path_regex: never$\n    age: '{SECOND_RECIPIENT}'\n    extra_rule_key: true\n",
                "unsupported key(s): extra_rule_key",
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

    def test_rejects_invalid_tfstate_meta_envelope(self) -> None:
        mod = load_module()
        empty_obj_b64 = base64.b64encode(b"{}").decode("ascii")

        missing_provider = json.loads(make_valid_tfstate())
        missing_provider["meta"] = {"key_provider.other": empty_obj_b64}
        errors = mod.check_tfstate_content(TEST_STATE_PATH, json.dumps(missing_provider), SOPS_CFG)
        self.assertTrue(any("missing required 'key_provider.external.age'" in e for e in errors), errors)

        extra_meta_key = json.loads(make_valid_tfstate())
        extra_meta_key["meta"]["key_provider.external.age"] = base64.b64encode(
            json.dumps({"external_data": {"age": VALID_ARMOR_BODY}, "extra": "leak"}).encode("utf-8")
        ).decode("ascii")
        errors = mod.check_tfstate_content(TEST_STATE_PATH, json.dumps(extra_meta_key), SOPS_CFG)
        self.assertTrue(any("must contain only 'external_data'" in e for e in errors), errors)

        extra_ext_key = json.loads(make_valid_tfstate())
        extra_ext_key["meta"]["key_provider.external.age"] = base64.b64encode(
            json.dumps({"external_data": {"age": VALID_ARMOR_BODY, "extra": "leak"}}).encode("utf-8")
        ).decode("ascii")
        errors = mod.check_tfstate_content(TEST_STATE_PATH, json.dumps(extra_ext_key), SOPS_CFG)
        self.assertTrue(any("must contain only 'age'" in e for e in errors), errors)

        non_age_b64 = json.loads(make_valid_tfstate())
        non_age_b64["meta"]["key_provider.external.age"] = base64.b64encode(
            json.dumps({"external_data": {"age": "YWJj"}}).encode("utf-8")
        ).decode("ascii")
        errors = mod.check_tfstate_content(TEST_STATE_PATH, json.dumps(non_age_b64), SOPS_CFG)
        self.assertTrue(any("not a valid age payload" in e for e in errors), errors)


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

    def test_main_validates_sops_yaml_even_with_zero_files_worktree_and_staged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git_run(repo, "init")
            bad_cfg = f"creation_rules:\n  - path-regex: .*\\.sops\\.yaml$\n    age: '{VALID_RECIPIENT}'\n"
            (repo / ".sops.yaml").write_text(bad_cfg, encoding="utf-8")
            git_run(repo, "add", ".sops.yaml")

            for args in (["--allow-empty"], ["--staged", "--allow-empty"]):
                with self.subTest(args=args):
                    proc = subprocess.run(
                        [sys.executable, str(SCRIPT_PATH), *args],
                        cwd=repo,
                        capture_output=True,
                        text=True,
                    )
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertIn("unsupported key(s): path-regex", proc.stdout)

    def test_worktree_scan_from_subdirectory_scans_full_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self._init_repo(repo)
            subdir = repo / "automation" / "ansible"
            proc = subprocess.run(
                [sys.executable, str(SCRIPT_PATH)],
                cwd=subdir,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("Validated 1 SOPS YAML file(s) and 1 encrypted OpenTofu state file(s).", proc.stdout)

            (repo / TEST_STATE_PATH).write_text('{"resources": []}', encoding="utf-8")
            bad_proc = subprocess.run(
                [sys.executable, str(SCRIPT_PATH)],
                cwd=subdir,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(bad_proc.returncode, 0)
            self.assertIn("plaintext OpenTofu state", bad_proc.stdout)

    def test_worktree_scan_outside_git_repo_falls_back_to_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".sops.yaml").write_text(SOPS_CFG, encoding="utf-8")
            sops_file = root / TEST_SOPS_PATH
            sops_file.parent.mkdir(parents=True, exist_ok=True)
            sops_file.write_text(make_valid_sops_yaml(), encoding="utf-8")
            state_file = root / TEST_STATE_PATH
            state_file.parent.mkdir(parents=True, exist_ok=True)
            state_file.write_text(make_valid_tfstate(), encoding="utf-8")

            proc = subprocess.run(
                [sys.executable, str(SCRIPT_PATH)],
                cwd=root,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("Validated 1 SOPS YAML file(s) and 1 encrypted OpenTofu state file(s).", proc.stdout)


class ForbiddenFilenameDenylistTests(unittest.TestCase):
    @staticmethod
    def _extract_pattern(path: Path) -> str:
        text = path.read_text(encoding="utf-8")
        first = re.search(r"pattern='([^']+)'", text)
        parts = re.findall(r"pattern\+='([^']+)'", text)
        if not first or not parts:
            raise AssertionError(f"Could not extract denylist pattern from {path}")
        return first.group(1) + "".join(parts)

    def test_workflow_denylist_matches_forbidden_files_without_false_positives(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        pattern = self._extract_pattern(
            repo_root / ".github" / "workflows" / "ansible-validation.yml"
        )
        positive = [
            "keys.txt",
            "key.txt",
            "keys.txt.bak",
            "old-keys-backup.txt",
            "age_keys.txt",
            "keys2.txt",
            "dir/my_key.txt.bak",
            "crash.log",
            "crash-123.log",
            "crash_dump.log",
            ".sops.yaml",
            "nested/.sops.yml",
            "automation/ansible/inventory/group_vars/all/secrets.sops.yaml",
            "automation/terraform/examples/proxmox-homelab/terraform.tfstate",
        ]
        negative = [
            "monkeys.txt",
            "donkey.txt",
            "keywords.txt",
            "crashlytics.log",
            "docs/keys.md",
            ".env.example",
            ".sops.yaml.example",
            "automation/ansible/inventory/group_vars/all/secrets.sops.yaml.example",
            "automation/ansible/inventory/group_vars/proxmox_hosts/generated.sops.yaml.example",
        ]
        for filename in positive:
            with self.subTest(expected="blocked", filename=filename):
                proc = subprocess.run(
                    ["grep", "-Eiq", pattern],
                    input=filename + "\n",
                    env={**os.environ, "LC_ALL": "C"},
                    text=True,
                )
                self.assertEqual(proc.returncode, 0, f"Expected blocked: {filename}")
        for filename in negative:
            with self.subTest(expected="allowed", filename=filename):
                matched = subprocess.run(
                    ["grep", "-Ei", pattern],
                    input=filename + "\n",
                    env={**os.environ, "LC_ALL": "C"},
                    capture_output=True,
                    text=True,
                ).stdout
                after_allow = subprocess.run(
                    ["grep", "-Eiv", r"(^|/)(\.env|.*\.env)\.example$"],
                    input=matched,
                    env={**os.environ, "LC_ALL": "C"},
                    capture_output=True,
                    text=True,
                ).stdout
                self.assertEqual(after_allow, "", f"Unexpected false positive: {filename}")


if __name__ == "__main__":
    unittest.main()
