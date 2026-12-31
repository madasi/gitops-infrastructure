#!/usr/bin/env python3
"""Validate SOPS YAML ciphertext files and encrypted OpenTofu state files.

This validates file structure without invoking SOPS or decrypting values:
- SOPS YAML files (`*.sops.yaml` / `*.sops.yml`):
  - Rejects duplicate YAML keys (prevents plaintext shadow keys).
  - Scans comments via PyYAML's lexer (`yaml.scan`), permitting valid
    SOPS-encrypted full-line and inline comments (`#ENC[AES256_GCM,...,type:comment]`)
    and bare `#` spacer lines while rejecting plaintext YAML comments everywhere
    (including block-scalar headers, intermediate-indent lines, apostrophe
    scalars, and trailing EOF).
  - Verifies strict SOPS `ENC[AES256_GCM,...]` ciphertext format on all payload
    leaves (supporting str/int/float/bool/bytes/time, plus `type:comment` on YAML
    list elements as serialized by `sops 3.13.3`) and the SOPS `mac`.
  - Allowlists `sops:` metadata keys (`age`, `lastmodified`, `mac`,
    `unencrypted_suffix: _unencrypted`, `version` as semver) and `sops.age[]`
    keys (`recipient`, `enc`), rejects duplicate recipients, and validates age armor.
  - Fails closed if `.sops.yaml` is missing, malformed, has duplicate YAML keys,
    contains `filename_regex`, `key_groups`, `shamir_threshold`, or unknown
    `creation_rules` keys, contains invalid or comma-less age recipient tokens,
    or if `sops.age[].recipient` does not match the active `.sops.yaml` rule.
    Validates every `creation_rules` entry upfront whenever `.sops.yaml` exists,
    even when zero SOPS/state files are checked.
- OpenTofu state files (`*.tfstate`):
  - Rejects duplicate JSON keys, plaintext keys (`resources`, `outputs`), and
    unexpected top-level keys outside the OpenTofu client-side encryption envelope.
  - Validates base64 encoding on `encrypted_data`, base64-encoded JSON objects
    in `meta`, required `key_provider.external.age` with exact `external_data`
    and `age` key sets and an `age-encryption.org/v1\n` payload prefix, and
    `.sops.yaml` rule coverage for the state file path.
- Supports `--staged` to inspect Git staged index blobs (`git show :path`) from
  any working directory inside the repository, checking ALL tracked SOPS and
  `.tfstate` files whenever `.sops.yaml`/`.sops.yml` is staged or deleted, and
  rejecting symlinks, nested `.sops.yaml`, and `.sops.yml` config files.
- Non-staged worktree scans resolve the Git repo root via
  `git rev-parse --show-toplevel` (falling back to `.` outside Git repos) so
  subdirectory invocations scan the full repo with root-relative paths.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
from pathlib import Path
import re
import subprocess
import yaml

SOPS_CIPHERTEXT_RE = re.compile(
    r"^ENC\[AES256_GCM,data:[A-Za-z0-9+/=]*,iv:[A-Za-z0-9+/=]+,tag:[A-Za-z0-9+/=]+,type:(str|int|float|bool|bytes|time)\]$"
)
SOPS_COMMENT_CIPHERTEXT_RE = re.compile(
    r"^ENC\[AES256_GCM,data:[A-Za-z0-9+/=]*,iv:[A-Za-z0-9+/=]+,tag:[A-Za-z0-9+/=]+,type:comment\]$"
)
SOPS_COMMENT_RE = re.compile(
    r"^#ENC\[AES256_GCM,data:[A-Za-z0-9+/=]*,iv:[A-Za-z0-9+/=]+,tag:[A-Za-z0-9+/=]+,type:comment\]$"
)
AGE_RECIPIENT_RE = re.compile(r"^age1[0-9a-z]{58,}$")
ISO8601_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)\.\d+)?$")
AGE_ARMOR_BEGIN = "-----BEGIN AGE ENCRYPTED FILE-----"
AGE_ARMOR_END = "-----END AGE ENCRYPTED FILE-----"
ALLOWED_CREATION_RULE_KEYS = {"path_regex", "age"}
ALLOWED_SOPS_METADATA_KEYS = {"age", "lastmodified", "mac", "unencrypted_suffix", "version"}
ALLOWED_SOPS_AGE_ENTRY_KEYS = {"recipient", "enc"}
ALLOWED_TFSTATE_KEYS = {"serial", "lineage", "meta", "encrypted_data", "encryption_version"}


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
            raise ValueError(f"found duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def is_ciphertext(value: object, *, allow_comment: bool = False) -> bool:
    if not isinstance(value, str):
        return False
    if SOPS_CIPHERTEXT_RE.fullmatch(value):
        return True
    return allow_comment and bool(SOPS_COMMENT_CIPHERTEXT_RE.fullmatch(value))


def _iter_payload_leaves(value: object, *, in_list: bool = False):
    if isinstance(value, dict):
        for child in value.values():
            yield from _iter_payload_leaves(child, in_list=False)
    elif isinstance(value, list):
        for child in value:
            yield from _iter_payload_leaves(child, in_list=True)
    else:
        yield value, in_list


def _parse_age_string(value: str, source: str) -> set[str]:
    if not value.strip():
        return set()
    recipients: set[str] = set()
    for part in value.split(","):
        tok = part.strip()
        if not tok:
            raise ValueError(f"Empty age recipient segment in {source}: {value!r}")
        if not AGE_RECIPIENT_RE.fullmatch(tok):
            raise ValueError(f"Malformed age recipient token in {source}: {tok!r}")
        recipients.add(tok)
    return recipients


def _extract_age_recipients(raw_value: object, source: str) -> set[str]:
    if raw_value is None:
        return set()
    if isinstance(raw_value, str):
        return _parse_age_string(raw_value, source)
    if isinstance(raw_value, list):
        recipients: set[str] = set()
        for item in raw_value:
            if not isinstance(item, str):
                raise ValueError(f"Invalid non-string age recipient in {source}: {item!r}")
            parsed = _parse_age_string(item, source)
            if not parsed:
                raise ValueError(f"Empty age recipient entry in {source}: {item!r}")
            recipients.update(parsed)
        return recipients
    raise ValueError(f"Unsupported age recipient type in {source}: {type(raw_value).__name__}")


def parse_sops_config(
    sops_config_text: str | None,
) -> list[tuple[re.Pattern[str] | None, set[str]]]:
    if not sops_config_text or not sops_config_text.strip():
        raise ValueError("Required .sops.yaml is missing or empty")
    try:
        doc = yaml.load(sops_config_text, Loader=UniqueKeyLoader)
    except yaml.YAMLError as exc:
        raise ValueError(f"Failed to parse .sops.yaml ({exc})") from exc
    if not isinstance(doc, dict):
        raise ValueError(".sops.yaml must be a YAML mapping with creation_rules")
    rules = doc.get("creation_rules")
    if not isinstance(rules, list) or not rules:
        raise ValueError(".sops.yaml must define a non-empty creation_rules list")

    parsed_rules: list[tuple[re.Pattern[str] | None, set[str]]] = []
    for idx, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise ValueError(f".sops.yaml creation_rules[{idx}] must be a mapping")
        if "filename_regex" in rule:
            raise ValueError(
                f".sops.yaml creation_rules[{idx}] uses unsupported filename_regex "
                "(ignored by SOPS v3, which treats it as a catch-all); use path_regex instead"
            )
        if "key_groups" in rule or "shamir_threshold" in rule:
            raise ValueError(
                f".sops.yaml creation_rules[{idx}] uses unsupported key_groups/shamir_threshold"
            )
        unexpected = sorted(str(k) for k in set(rule.keys()) - ALLOWED_CREATION_RULE_KEYS)
        if unexpected:
            raise ValueError(
                f".sops.yaml creation_rules[{idx}] contains unsupported key(s): "
                f"{', '.join(unexpected)}"
            )

        path_regex = rule.get("path_regex")
        if path_regex is None:
            compiled: re.Pattern[str] | None = None
        else:
            if not isinstance(path_regex, str):
                raise ValueError(
                    f".sops.yaml creation_rules[{idx}].path_regex must be a string"
                )
            try:
                compiled = re.compile(path_regex)
            except re.error as exc:
                raise ValueError(
                    f"Invalid path_regex in .sops.yaml creation_rules[{idx}]: {exc}"
                ) from exc

        recipients = _extract_age_recipients(rule.get("age"), f".sops.yaml creation_rules[{idx}]")
        if not recipients:
            raise ValueError(f".sops.yaml creation_rules[{idx}] has no valid age recipients")
        parsed_rules.append((compiled, recipients))

    return parsed_rules


def expected_sops_recipients(sops_config_text: str | None, rel_path: str) -> set[str]:
    for compiled, recipients in parse_sops_config(sops_config_text):
        if compiled is None or compiled.search(rel_path):
            return recipients
    raise ValueError(f"No .sops.yaml creation_rules entry matches {rel_path}")


def _is_allowed_yaml_comment(comment: str) -> bool:
    return comment == "#" or bool(SOPS_COMMENT_RE.fullmatch(comment))


def _scan_comment_gap(raw_text: str, start: int, end: int, bad_lines: set[int]) -> None:
    if end <= start:
        return
    gap = raw_text[start:end]
    if "#" not in gap:
        return
    base_lineno = raw_text[:start].count("\n") + 1
    for line_offset, seg in enumerate(gap.splitlines()):
        hash_idx = seg.find("#")
        if hash_idx == -1:
            continue
        comment = seg[hash_idx:].strip()
        if not _is_allowed_yaml_comment(comment):
            bad_lines.add(base_lineno + line_offset)


def find_plaintext_yaml_comments(raw_text: str) -> list[int]:
    """Return 1-based line numbers containing unencrypted YAML comments.

    Uses PyYAML's lexer (`yaml.scan`) so inter-token gaps and block-scalar
    header lines are inspected with exact YAML grammar semantics.
    """
    bad_lines: set[int] = set()
    prev_end = 0
    for token in yaml.scan(raw_text, Loader=UniqueKeyLoader):
        tok_start = token.start_mark.index
        _scan_comment_gap(raw_text, prev_end, tok_start, bad_lines)

        if isinstance(token, yaml.ScalarToken) and token.style in ("|", ">"):
            header_end = raw_text.find("\n", tok_start)
            if header_end == -1:
                header_end = len(raw_text)
            header_end = min(header_end, token.end_mark.index)
            header = raw_text[tok_start:header_end]
            hash_idx = header.find("#")
            if hash_idx != -1:
                comment = header[hash_idx:].strip()
                if not _is_allowed_yaml_comment(comment):
                    bad_lines.add(token.start_mark.line + 1)

        if token.end_mark.index > prev_end:
            prev_end = token.end_mark.index

    _scan_comment_gap(raw_text, prev_end, len(raw_text), bad_lines)
    return sorted(bad_lines)


def _is_valid_age_armor(enc_value: object) -> bool:
    if not isinstance(enc_value, str):
        return False
    lines = enc_value.strip().splitlines()
    if len(lines) < 3 or lines[0] != AGE_ARMOR_BEGIN or lines[-1] != AGE_ARMOR_END:
        return False
    body = "".join(lines[1:-1])
    if not body:
        return False
    try:
        decoded = base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError):
        return False
    return decoded.startswith(b"age-encryption.org/v1\n")


def _is_valid_base64(value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return False
    return True


def check_sops_content(
    rel_path: str, raw_text: str, sops_config_text: str | None = None
) -> list[str]:
    errors: list[str] = []

    try:
        bad_comment_lines = find_plaintext_yaml_comments(raw_text)
    except yaml.YAMLError as error:
        return [f"{rel_path}: cannot parse YAML ({error})"]

    if bad_comment_lines:
        lines_str = ", ".join(str(n) for n in bad_comment_lines)
        errors.append(
            f"{rel_path}: plaintext YAML comment(s) detected on line(s) {lines_str}"
        )

    try:
        document = yaml.load(raw_text, Loader=UniqueKeyLoader)
    except yaml.YAMLError as error:
        return errors + [f"{rel_path}: cannot parse YAML ({error})"]

    if not isinstance(document, dict):
        return errors + [f"{rel_path}: expected a YAML mapping"]

    metadata = document.get("sops")
    if not isinstance(metadata, dict):
        errors.append(f"{rel_path}: missing SOPS metadata mapping")
        return errors

    unexpected_meta = sorted(set(metadata.keys()) - ALLOWED_SOPS_METADATA_KEYS)
    if unexpected_meta:
        errors.append(
            f"{rel_path}: unexpected SOPS metadata key(s): {', '.join(unexpected_meta)}"
        )

    if "unencrypted_suffix" in metadata and metadata["unencrypted_suffix"] != "_unencrypted":
        errors.append(
            f"{rel_path}: sops.unencrypted_suffix must equal '_unencrypted'"
        )

    if "lastmodified" in metadata:
        lastmodified = metadata["lastmodified"]
        if not isinstance(lastmodified, str) or not ISO8601_RE.fullmatch(lastmodified):
            errors.append(f"{rel_path}: sops.lastmodified must be a valid ISO-8601 timestamp")

    age_recipients = metadata.get("age")
    file_recipients: set[str] = set()
    if not isinstance(age_recipients, list) or not age_recipients:
        errors.append(f"{rel_path}: missing SOPS age recipient metadata")
    else:
        for idx, recipient in enumerate(age_recipients):
            if not isinstance(recipient, dict):
                errors.append(f"{rel_path}: malformed SOPS age recipient metadata at index {idx}")
                continue
            if set(recipient.keys()) != ALLOWED_SOPS_AGE_ENTRY_KEYS:
                errors.append(
                    f"{rel_path}: unexpected keys in SOPS age recipient entry at index {idx}"
                )
                continue
            rec_key = recipient.get("recipient")
            enc_val = recipient.get("enc")
            if not isinstance(rec_key, str) or not AGE_RECIPIENT_RE.fullmatch(rec_key):
                errors.append(f"{rel_path}: malformed SOPS age recipient at index {idx}")
                continue
            if rec_key in file_recipients:
                errors.append(f"{rel_path}: duplicate SOPS age recipient entry at index {idx}")
                continue
            if not _is_valid_age_armor(enc_val):
                errors.append(f"{rel_path}: malformed SOPS age armor payload at index {idx}")
                continue
            file_recipients.add(rec_key)

    try:
        expected = expected_sops_recipients(sops_config_text, rel_path)
    except ValueError as exc:
        errors.append(f"{rel_path}: {exc}")
    else:
        if file_recipients != expected:
            errors.append(
                f"{rel_path}: SOPS age recipient(s) do not match active .sops.yaml rule"
            )

    if not is_ciphertext(metadata.get("mac")):
        errors.append(f"{rel_path}: missing or malformed encrypted SOPS integrity MAC")
    version = metadata.get("version")
    if not isinstance(version, str) or not SEMVER_RE.fullmatch(version):
        errors.append(f"{rel_path}: sops.version must be a valid semantic version")

    payload = {key: value for key, value in document.items() if key != "sops"}
    leaves = list(_iter_payload_leaves(payload))
    if not leaves:
        errors.append(f"{rel_path}: no encrypted payload values found")
    elif any(not is_ciphertext(value, allow_comment=allow_comment) for value, allow_comment in leaves):
        errors.append(f"{rel_path}: found payload value(s) that are not valid SOPS ciphertext")

    return errors


def check_tfstate_content(
    rel_path: str, raw_text: str, sops_config_text: str | None = None
) -> list[str]:
    try:
        data = json.loads(raw_text, object_pairs_hook=_unique_json_object_pairs)
    except (json.JSONDecodeError, ValueError) as error:
        return [f"{rel_path}: cannot parse OpenTofu state JSON ({error})"]

    if not isinstance(data, dict):
        return [f"{rel_path}: expected a JSON object"]

    errors: list[str] = []
    if "resources" in data or "outputs" in data:
        errors.append(f"{rel_path}: plaintext OpenTofu state fields (resources/outputs) detected")

    unexpected_keys = sorted(set(data.keys()) - ALLOWED_TFSTATE_KEYS)
    if unexpected_keys:
        errors.append(
            f"{rel_path}: unexpected top-level OpenTofu state key(s): {', '.join(unexpected_keys)}"
        )

    if not isinstance(data.get("encryption_version"), str) or not data["encryption_version"].strip():
        errors.append(f"{rel_path}: missing OpenTofu encryption_version envelope")

    encrypted_data = data.get("encrypted_data")
    if not isinstance(encrypted_data, str) or not encrypted_data.strip():
        errors.append(f"{rel_path}: missing OpenTofu encrypted_data payload")
    elif not _is_valid_base64(encrypted_data):
        errors.append(f"{rel_path}: OpenTofu encrypted_data is not valid base64")

    meta = data.get("meta")
    if not isinstance(meta, dict) or not meta:
        errors.append(f"{rel_path}: missing OpenTofu encryption metadata")
    else:
        if "key_provider.external.age" not in meta:
            errors.append(
                f"{rel_path}: OpenTofu meta missing required 'key_provider.external.age' entry"
            )
        for key, value in meta.items():
            if not _is_valid_base64(value):
                errors.append(f"{rel_path}: OpenTofu meta[{key!r}] must be valid base64")
                continue
            try:
                decoded = base64.b64decode(value, validate=True).decode("utf-8")
                meta_obj = json.loads(decoded, object_pairs_hook=_unique_json_object_pairs)
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
                errors.append(
                    f"{rel_path}: OpenTofu meta[{key!r}] must decode to a valid JSON object ({error})"
                )
                continue
            if not isinstance(meta_obj, dict):
                errors.append(f"{rel_path}: OpenTofu meta[{key!r}] must decode to a JSON object")
                continue
            if key == "key_provider.external.age":
                if set(meta_obj.keys()) != {"external_data"}:
                    errors.append(
                        f"{rel_path}: OpenTofu meta[{key!r}] must contain only 'external_data'"
                    )
                    continue
                ext_data = meta_obj.get("external_data")
                if not isinstance(ext_data, dict) or set(ext_data.keys()) != {"age"}:
                    errors.append(
                        f"{rel_path}: OpenTofu meta[{key!r}].external_data must contain only 'age'"
                    )
                    continue
                raw_age = ext_data.get("age")
                if not _is_valid_base64(raw_age):
                    errors.append(
                        f"{rel_path}: OpenTofu meta[{key!r}] missing valid base64 external_data.age"
                    )
                else:
                    decoded_age = base64.b64decode(raw_age, validate=True)
                    if not decoded_age.startswith(b"age-encryption.org/v1\n"):
                        errors.append(
                            f"{rel_path}: OpenTofu meta[{key!r}] external_data.age is not a valid age payload"
                        )

    try:
        expected_sops_recipients(sops_config_text, rel_path)
    except ValueError as exc:
        errors.append(f"{rel_path}: {exc}")

    return errors


def _read_staged_blob(rel_path: str, repo_root: Path) -> str:
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=false", "show", f":{rel_path}"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout


def _is_sops_config_path(rel_path: str) -> bool:
    return Path(rel_path).name.lower() in {".sops.yaml", ".sops.yml"}


def _is_sops_data_path(rel_path: str) -> bool:
    name = Path(rel_path).name.lower()
    return (name.endswith(".sops.yaml") or name.endswith(".sops.yml")) and name not in {
        ".sops.yaml",
        ".sops.yml",
    }


def _is_tfstate_path(rel_path: str) -> bool:
    return Path(rel_path).name.lower().endswith(".tfstate")


def _split_nul(output: str) -> list[str]:
    return [entry for entry in output.split("\0") if entry]


def _collect_staged_paths(
    cwd: Path | None = None,
) -> tuple[list[str], list[str], str | None, list[str], Path]:
    repo_root = Path(
        subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    )
    pre_errors: list[str] = []

    diff_any_proc = subprocess.run(
        ["git", "-c", "core.quotepath=false", "diff", "--cached", "--name-only", "-z"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    staged_any = _split_nul(diff_any_proc.stdout)
    sops_cfg_touched = any(_is_sops_config_path(rel) for rel in staged_any)

    diff_active_proc = subprocess.run(
        [
            "git",
            "-c",
            "core.quotepath=false",
            "diff",
            "--cached",
            "--name-only",
            "--diff-filter=ACMRT",
            "-z",
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    staged_active = _split_nul(diff_active_proc.stdout)

    ls_stage_proc = subprocess.run(
        ["git", "-c", "core.quotepath=false", "ls-files", "--stage", "-z"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    index_modes: dict[str, str] = {}
    for entry in _split_nul(ls_stage_proc.stdout):
        meta_part, rel_path = entry.split("\t", 1)
        mode = meta_part.split(" ", 1)[0]
        index_modes[rel_path] = mode

    for rel in sorted(index_modes):
        if _is_sops_config_path(rel) and rel != ".sops.yaml":
            pre_errors.append(
                f"{rel}: nested or .sops.yml config file is not permitted; use root .sops.yaml"
            )

    sops_cfg: str | None = None
    if ".sops.yaml" in index_modes:
        if index_modes[".sops.yaml"] == "120000":
            pre_errors.append(".sops.yaml: symlink is not permitted")
        else:
            sops_cfg = _read_staged_blob(".sops.yaml", repo_root)

    sops_files: set[str] = set()
    state_files: set[str] = set()
    for rel in staged_active:
        if _is_sops_data_path(rel):
            sops_files.add(rel)
        elif _is_tfstate_path(rel):
            state_files.add(rel)

    # Whenever root or nested .sops.yaml/.sops.yml is modified, added, renamed,
    # or deleted, validate ALL tracked SOPS and OpenTofu state files in the index.
    if sops_cfg_touched:
        for rel in index_modes:
            if _is_sops_data_path(rel):
                sops_files.add(rel)
            elif _is_tfstate_path(rel):
                state_files.add(rel)

    clean_sops: list[str] = []
    for rel in sorted(sops_files):
        if index_modes.get(rel) == "120000":
            pre_errors.append(f"{rel}: symlink is not permitted for encrypted SOPS file")
        else:
            clean_sops.append(rel)

    clean_state: list[str] = []
    for rel in sorted(state_files):
        if index_modes.get(rel) == "120000":
            pre_errors.append(f"{rel}: symlink is not permitted for encrypted OpenTofu state file")
        else:
            clean_state.append(rel)

    return clean_sops, clean_state, sops_cfg, pre_errors, repo_root


def _resolve_worktree_root(cwd: Path | None = None) -> Path:
    fallback = cwd or Path(".")
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return fallback
    root_str = proc.stdout.strip()
    return Path(root_str) if root_str else fallback


def _collect_worktree_paths(
    cwd: Path | None = None,
) -> tuple[list[str], list[str], str | None, list[str], Path]:
    repo_root = _resolve_worktree_root(cwd)
    pre_errors: list[str] = []
    sops_files: list[str] = []
    state_files: list[str] = []

    for path in sorted(repo_root.rglob("*")):
        rel_path = path.relative_to(repo_root)
        if ".git" in rel_path.parts or ".terraform" in rel_path.parts:
            continue
        rel = rel_path.as_posix()
        if _is_sops_config_path(rel):
            if rel != ".sops.yaml":
                pre_errors.append(
                    f"{rel}: nested or .sops.yml config file is not permitted; use root .sops.yaml"
                )
            elif path.is_symlink():
                pre_errors.append(".sops.yaml: symlink is not permitted")
            continue
        if _is_sops_data_path(rel):
            if path.is_symlink():
                pre_errors.append(f"{rel}: symlink is not permitted for encrypted SOPS file")
            elif path.is_file():
                sops_files.append(rel)
        elif _is_tfstate_path(rel):
            if path.is_symlink():
                pre_errors.append(
                    f"{rel}: symlink is not permitted for encrypted OpenTofu state file"
                )
            elif path.is_file():
                state_files.append(rel)

    sops_cfg_path = repo_root / ".sops.yaml"
    sops_cfg: str | None = None
    if sops_cfg_path.is_file() and not sops_cfg_path.is_symlink():
        sops_cfg = sops_cfg_path.read_text(encoding="utf-8")
    return sops_files, state_files, sops_cfg, pre_errors, repo_root


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--allow-empty",
        action="store_true",
        help="Return 0 when no *.sops.yaml / *.sops.yml files exist yet.",
    )
    parser.add_argument(
        "--staged",
        action="store_true",
        help="Validate staged Git index blobs (git show :path) instead of working tree files.",
    )
    args = parser.parse_args()

    if args.staged:
        sops_files, state_files, sops_cfg, errors, repo_root = _collect_staged_paths()
        read_fn = lambda rel: _read_staged_blob(rel, repo_root)  # noqa: E731
    else:
        sops_files, state_files, sops_cfg, errors, repo_root = _collect_worktree_paths()
        read_fn = lambda rel: (repo_root / rel).read_text(encoding="utf-8")  # noqa: E731

    if sops_cfg is not None:
        try:
            parse_sops_config(sops_cfg)
        except ValueError as exc:
            errors.append(f".sops.yaml: {exc}")

    for rel in sops_files:
        errors.extend(check_sops_content(rel, read_fn(rel), sops_cfg))
    for rel in state_files:
        errors.extend(check_tfstate_content(rel, read_fn(rel), sops_cfg))

    if errors:
        print("\n".join(errors))
        return 1

    if not sops_files and not state_files:
        if args.allow_empty or args.staged:
            print("No SOPS YAML or OpenTofu state files to validate.")
            return 0
        print("No SOPS YAML files found.")
        return 1

    print(
        f"Validated {len(sops_files)} SOPS YAML file(s) and "
        f"{len(state_files)} encrypted OpenTofu state file(s)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
