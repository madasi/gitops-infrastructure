#!/usr/bin/env python3
"""Validate SOPS YAML ciphertext files and encrypted OpenTofu state files.

This validates file structure without invoking SOPS or decrypting values:
- SOPS YAML files (`*.sops.yaml` / `*.sops.yml`):
  - Rejects duplicate YAML keys (prevents plaintext shadow keys).
  - Permits valid SOPS-encrypted comments (`#ENC[AES256_GCM,...,type:comment]`)
    while rejecting plaintext full-line AND inline `# ...` YAML comments.
  - Verifies strict SOPS `ENC[AES256_GCM,...]` ciphertext format on all payload
    leaves (supporting str/int/float/bool/bytes/time) and the SOPS `mac`.
  - Fails closed if `.sops.yaml` is missing, malformed, contains invalid age
    recipient tokens, or if `sops.age[].recipient` does not match the active
    `.sops.yaml` rule for that file path.
- OpenTofu state files (`*.tfstate`):
  - Requires valid JSON containing the OpenTofu client-side encryption envelope
    (`encryption_version`, `encrypted_data`, and `meta`) and forbids plaintext
    top-level state keys (`resources`, `outputs`).
- Supports `--staged` to inspect Git staged index blobs (`git show :path`),
  including checking ALL tracked SOPS files whenever `.sops.yaml` is staged.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import yaml

SOPS_CIPHERTEXT_RE = re.compile(
    r"^ENC\[AES256_GCM,data:[A-Za-z0-9+/=]*,iv:[A-Za-z0-9+/=]+,tag:[A-Za-z0-9+/=]+,type:(str|int|float|bool|bytes|time)\]$"
)
SOPS_COMMENT_RE = re.compile(
    r"^#ENC\[AES256_GCM,data:[A-Za-z0-9+/=]*,iv:[A-Za-z0-9+/=]+,tag:[A-Za-z0-9+/=]+,type:comment\]$"
)
AGE_RECIPIENT_RE = re.compile(r"^age1[0-9a-z]{58,}$")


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


def is_ciphertext(value: object) -> bool:
    return isinstance(value, str) and bool(SOPS_CIPHERTEXT_RE.fullmatch(value))


def payload_leaves(value: object):
    if isinstance(value, dict):
        for child in value.values():
            yield from payload_leaves(child)
    elif isinstance(value, list):
        for child in value:
            yield from payload_leaves(child)
    else:
        yield value


def _extract_age_recipients(raw_value: object, source: str) -> set[str]:
    if raw_value is None:
        return set()
    if isinstance(raw_value, str):
        tokens = [tok.strip() for tok in re.split(r"[\s,]+", raw_value) if tok.strip()]
    elif isinstance(raw_value, list):
        tokens = []
        for item in raw_value:
            if not isinstance(item, str):
                raise ValueError(f"Invalid non-string age recipient in {source}: {item!r}")
            tokens.extend(tok.strip() for tok in re.split(r"[\s,]+", item) if tok.strip())
    else:
        raise ValueError(f"Unsupported age recipient type in {source}: {type(raw_value).__name__}")

    recipients: set[str] = set()
    for tok in tokens:
        if not AGE_RECIPIENT_RE.fullmatch(tok):
            raise ValueError(f"Malformed age recipient token in {source}: {tok!r}")
        recipients.add(tok)
    return recipients


def expected_sops_recipients(sops_config_text: str | None, rel_path: str) -> set[str]:
    if not sops_config_text or not sops_config_text.strip():
        raise ValueError("Required .sops.yaml is missing or empty")
    try:
        doc = yaml.safe_load(sops_config_text)
    except yaml.YAMLError as exc:
        raise ValueError(f"Failed to parse .sops.yaml ({exc})") from exc
    if not isinstance(doc, dict):
        raise ValueError(".sops.yaml must be a YAML mapping with creation_rules")
    rules = doc.get("creation_rules")
    if not isinstance(rules, list) or not rules:
        raise ValueError(".sops.yaml must define a non-empty creation_rules list")

    file_name = Path(rel_path).name
    for idx, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise ValueError(f".sops.yaml creation_rules[{idx}] must be a mapping")
        path_regex = rule.get("path_regex")
        filename_regex = rule.get("filename_regex")
        if path_regex and not re.search(str(path_regex), rel_path):
            continue
        if filename_regex and not re.search(str(filename_regex), file_name):
            continue
        recipients = _extract_age_recipients(rule.get("age"), f".sops.yaml creation_rules[{idx}]")
        if not recipients:
            raise ValueError(f".sops.yaml creation_rules[{idx}] has no valid age recipients")
        return recipients
    raise ValueError(f"No .sops.yaml creation_rules entry matches {rel_path}")


def _line_has_unquoted_inline_comment(line: str) -> bool:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if in_double:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "#" and (idx == 0 or line[idx - 1].isspace()):
                return True
    return False


def find_plaintext_yaml_comments(raw_text: str) -> list[int]:
    """Return 1-based line numbers containing unencrypted YAML comments."""
    bad_lines: list[int] = []
    in_block_scalar = False
    block_indent = 0
    for lineno, line in enumerate(raw_text.splitlines(), start=1):
        stripped = line.lstrip()
        indent = len(line) - len(stripped)

        if in_block_scalar:
            if stripped == "" or indent > block_indent:
                continue
            in_block_scalar = False

        if not stripped:
            continue

        if stripped.startswith("#"):
            if not SOPS_COMMENT_RE.fullmatch(stripped):
                bad_lines.append(lineno)
            continue

        if _line_has_unquoted_inline_comment(line):
            bad_lines.append(lineno)
            continue

        # Detect literal/folded block scalar headers (e.g. `enc: |` or `key: >-`)
        if re.search(r":\s*[|>][+-]?\d*\s*$", line):
            in_block_scalar = True
            block_indent = indent

    return bad_lines


def check_sops_content(
    rel_path: str, raw_text: str, sops_config_text: str | None = None
) -> list[str]:
    errors: list[str] = []

    bad_comment_lines = find_plaintext_yaml_comments(raw_text)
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

    age_recipients = metadata.get("age")
    file_recipients: set[str] = set()
    if not isinstance(age_recipients, list) or not age_recipients:
        errors.append(f"{rel_path}: missing SOPS age recipient metadata")
    else:
        for recipient in age_recipients:
            if (
                not isinstance(recipient, dict)
                or not isinstance(recipient.get("recipient"), str)
                or not isinstance(recipient.get("enc"), str)
                or not AGE_RECIPIENT_RE.fullmatch(recipient["recipient"])
            ):
                errors.append(f"{rel_path}: malformed SOPS age recipient metadata")
            else:
                file_recipients.add(recipient["recipient"])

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
    if not isinstance(metadata.get("version"), str) or not metadata["version"].strip():
        errors.append(f"{rel_path}: missing SOPS version metadata")

    payload = {key: value for key, value in document.items() if key != "sops"}
    leaves = list(payload_leaves(payload))
    if not leaves:
        errors.append(f"{rel_path}: no encrypted payload values found")
    elif any(not is_ciphertext(value) for value in leaves):
        errors.append(f"{rel_path}: found payload value(s) that are not valid SOPS ciphertext")

    return errors


def check_tfstate_content(rel_path: str, raw_text: str) -> list[str]:
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as error:
        return [f"{rel_path}: cannot parse OpenTofu state JSON ({error})"]

    if not isinstance(data, dict):
        return [f"{rel_path}: expected a JSON object"]

    errors: list[str] = []
    if "resources" in data or "outputs" in data:
        errors.append(f"{rel_path}: plaintext OpenTofu state fields (resources/outputs) detected")

    if not isinstance(data.get("encryption_version"), str) or not data["encryption_version"].strip():
        errors.append(f"{rel_path}: missing OpenTofu encryption_version envelope")
    if not isinstance(data.get("encrypted_data"), str) or not data["encrypted_data"].strip():
        errors.append(f"{rel_path}: missing OpenTofu encrypted_data payload")
    if not isinstance(data.get("meta"), dict) or not data["meta"]:
        errors.append(f"{rel_path}: missing OpenTofu encryption metadata")

    return errors


def _read_staged_blob(rel_path: str) -> str:
    proc = subprocess.run(
        ["git", "show", f":{rel_path}"],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout


def _is_sops_data_path(rel_path: str) -> bool:
    name = Path(rel_path).name
    return (name.endswith(".sops.yaml") or name.endswith(".sops.yml")) and name not in {
        ".sops.yaml",
        ".sops.yml",
    }


def _collect_staged_paths() -> tuple[list[str], list[str], str | None]:
    diff_proc = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
        capture_output=True,
        text=True,
        check=True,
    )
    staged_all = [line.strip() for line in diff_proc.stdout.splitlines() if line.strip()]
    sops_cfg_staged = ".sops.yaml" in staged_all

    # Check if .sops.yaml is present in the Git index (never fall back to
    # untracked working-tree .sops.yaml if .sops.yaml was staged for deletion).
    sops_cfg: str | None = None
    index_check = subprocess.run(
        ["git", "ls-files", "--error-unmatch", ".sops.yaml"],
        capture_output=True,
        text=True,
    )
    if index_check.returncode == 0:
        sops_cfg = _read_staged_blob(".sops.yaml")

    sops_files: set[str] = set()
    state_files: set[str] = set()
    for rel in staged_all:
        if _is_sops_data_path(rel):
            sops_files.add(rel)
        elif Path(rel).name.endswith(".tfstate"):
            state_files.add(rel)

    # If .sops.yaml itself is being updated/rotated, validate ALL tracked SOPS
    # files in the Git index against the new staged .sops.yaml.
    if sops_cfg_staged:
        ls_proc = subprocess.run(
            ["git", "ls-files"],
            capture_output=True,
            text=True,
            check=True,
        )
        for rel in ls_proc.stdout.splitlines():
            rel = rel.strip()
            if rel and _is_sops_data_path(rel):
                sops_files.add(rel)

    return sorted(sops_files), sorted(state_files), sops_cfg


def _collect_worktree_paths() -> tuple[list[str], list[str], str | None]:
    sops_files = sorted(
        path.as_posix()
        for path in list(Path(".").rglob("*.sops.yaml")) + list(Path(".").rglob("*.sops.yml"))
        if ".git" not in path.parts and _is_sops_data_path(path.as_posix())
    )
    state_files = sorted(
        path.as_posix()
        for path in Path(".").rglob("*.tfstate")
        if ".git" not in path.parts and ".terraform" not in path.parts
    )
    sops_cfg_path = Path(".sops.yaml")
    sops_cfg = sops_cfg_path.read_text(encoding="utf-8") if sops_cfg_path.is_file() else None
    return sops_files, state_files, sops_cfg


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
        sops_files, state_files, sops_cfg = _collect_staged_paths()
        read_fn = _read_staged_blob
    else:
        sops_files, state_files, sops_cfg = _collect_worktree_paths()
        read_fn = lambda rel: Path(rel).read_text(encoding="utf-8")  # noqa: E731

    errors: list[str] = []
    for rel in sops_files:
        errors.extend(check_sops_content(rel, read_fn(rel), sops_cfg))
    for rel in state_files:
        errors.extend(check_tfstate_content(rel, read_fn(rel)))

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
