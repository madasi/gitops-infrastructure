#!/usr/bin/env python3
"""Unit tests for scripts/check_sops_ciphertext.py."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import unittest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "check_sops_ciphertext.py"
TEST_SOPS_PATH = "automation/ansible/inventory/group_vars/all/secrets.sops.yaml"
TEST_STATE_PATH = "automation/terraform/proxmox/terraform.tfstate"
VALID_RECIPIENT = "age1pq1" + "a" * 120
OTHER_RECIPIENT = "age1pq1" + "b" * 120
VALID_ENC = "ENC[AES256_GCM,data:YWJjZA==,iv:MTIzNDU2Nzg5MDEy,tag:QUJDREVGR0hJSktMTU5PUA==,type:str]"
VALID_TIME_ENC = "ENC[AES256_GCM,data:YWJjZA==,iv:MTIzNDU2Nzg5MDEy,tag:QUJDREVGR0hJSktMTU5PUA==,type:time]"
VALID_COMMENT_ENC = "#ENC[AES256_GCM,data:YWJjZA==,iv:MTIzNDU2Nzg5MDEy,tag:QUJDREVGR0hJSktMTU5PUA==,type:comment]"
SOPS_CFG = f"creation_rules:\n  - path_regex: .*\\.sops\\.yaml$\n    age: '{VALID_RECIPIENT}'\n"


def load_module():
    spec = importlib.util.spec_from_file_location("check_sops_ciphertext", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_valid_sops_yaml(recipient: str = VALID_RECIPIENT) -> str:
    return (
        f"{VALID_COMMENT_ENC}\n"
        f"api_token: {VALID_ENC}\n"
        f"expires_at: {VALID_TIME_ENC}\n"
        f"sops:\n"
        f"  age:\n"
        f"    - recipient: {recipient}\n"
        f"      enc: |\n"
        f"        -----BEGIN AGE ENCRYPTED FILE-----\n"
        f"        abc\n"
        f"        -----END AGE ENCRYPTED FILE-----\n"
        f"  mac: {VALID_ENC}\n"
        f"  version: 3.13.3\n"
    )


class SopsCiphertextValidatorTests(unittest.TestCase):
    def test_accepts_valid_sops_yaml_with_encrypted_comment_and_time_type(self) -> None:
        mod = load_module()
        errors = mod.check_sops_content(TEST_SOPS_PATH, make_valid_sops_yaml(), SOPS_CFG)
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

    def test_rejects_fake_enc_prefix_without_valid_sops_structure(self) -> None:
        mod = load_module()
        bad = make_valid_sops_yaml().replace(VALID_ENC, "ENC[not-real-ciphertext]", 1)
        errors = mod.check_sops_content(TEST_SOPS_PATH, bad, SOPS_CFG)
        self.assertTrue(any("not valid SOPS ciphertext" in e for e in errors), errors)

    def test_rejects_retired_or_mismatched_age_recipient(self) -> None:
        mod = load_module()
        stale = make_valid_sops_yaml(recipient=OTHER_RECIPIENT)
        errors = mod.check_sops_content(TEST_SOPS_PATH, stale, SOPS_CFG)
        self.assertTrue(any("do not match active .sops.yaml" in e for e in errors), errors)

    def test_fails_closed_when_sops_config_missing(self) -> None:
        mod = load_module()
        errors = mod.check_sops_content(TEST_SOPS_PATH, make_valid_sops_yaml(), None)
        self.assertTrue(any("missing or empty" in e for e in errors), errors)

    def test_fails_closed_on_malformed_recipient_in_sops_config(self) -> None:
        mod = load_module()
        bad_cfg = f"creation_rules:\n  - path_regex: .*\\.sops\\.yaml$\n    age: '{VALID_RECIPIENT},age1bad'\n"
        errors = mod.check_sops_content(TEST_SOPS_PATH, make_valid_sops_yaml(), bad_cfg)
        self.assertTrue(any("Malformed age recipient token" in e for e in errors), errors)

    def test_accepts_encrypted_tfstate_envelope(self) -> None:
        mod = load_module()
        good_state = json.dumps(
            {
                "meta": {"key_provider.external.age": {"age": "YWJj"}},
                "encrypted_data": "ZW5jcnlwdGVk",
                "encryption_version": "v0",
            }
        )
        errors = mod.check_tfstate_content(TEST_STATE_PATH, good_state)
        self.assertEqual(errors, [])

    def test_rejects_plaintext_tfstate(self) -> None:
        mod = load_module()
        bad_state = json.dumps({"version": 4, "resources": [], "outputs": {}})
        errors = mod.check_tfstate_content(TEST_STATE_PATH, bad_state)
        self.assertTrue(any("plaintext OpenTofu state" in e for e in errors), errors)
        self.assertTrue(any("encryption_version" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
