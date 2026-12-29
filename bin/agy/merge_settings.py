#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# ///
r"""Merge repository-managed Antigravity CLI settings into a host-local settings.json.

Preserves host-local keys such as ``trustedWorkspaces`` while deep-merging managed objects,
unions managed permission lists with local rules and expands managed home-relative path rules,
writes the result atomically with mode ``0600`` (matching Antigravity CLI's own saves), and
refuses to touch symlinked or corrupted targets.

Usage:
    uv run --no-project --script bin/agy/merge_settings.py --source agy/settings.json \
        --target ~/.gemini/antigravity-cli/settings.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path
from typing import TypeGuard

type JsonValue = bool | int | float | str | list[JsonValue] | JsonObject | None
type JsonObject = dict[str, JsonValue]


def _is_decoded_json_object(value: object) -> TypeGuard[JsonObject]:
    # json.loads already guarantees string keys and JSON values.
    return isinstance(value, dict)


def _permission_rules(value: JsonValue, origin: str, category: str) -> list[str]:
    message = f"Expected a list of strings for {origin} permissions.{category}"
    if not isinstance(value, list):
        raise TypeError(message)
    rules: list[str] = []
    for rule in value:
        if not isinstance(rule, str):
            raise TypeError(message)
        rules.append(rule)
    return rules


def _write_json_atomic(path: Path, data: JsonObject, mode: int) -> None:
    """Leave the target untouched and remove the temporary file if writing fails."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(data, indent=2) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".settings.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        try:
            os.fchmod(fd, mode)
        except BaseException:
            os.close(fd)
            raise
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        tmp_path.replace(path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def load_json_object(path: Path) -> JsonObject:
    """Read a UTF-8 JSON file and require a top-level JSON object."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"Could not read {path}: {exc}") from exc
    try:
        parsed: object = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path}: {exc}") from exc
    if not _is_decoded_json_object(parsed):
        raise TypeError(f"Expected a JSON object in {path}, got {type(parsed).__name__}")
    return parsed


def deep_merge(base: JsonObject, override: JsonObject) -> JsonObject:
    """Return a new dict merging ``override`` onto ``base`` without mutating either."""
    merged = dict(base)
    for key, value in override.items():
        existing = merged.get(key)
        if isinstance(existing, dict) and isinstance(value, dict):
            merged[key] = deep_merge(existing, value)
        else:
            merged[key] = value
    return merged


def expand_path_rule(rule: str, home: Path) -> str:
    """Expand only leading ``~/`` targets in complete read/write file rules.

    Leave other rules and malformed wrappers verbatim; do not resolve paths or symlinks.
    """
    match = re.fullmatch(r"(read_file|write_file)\((~/.*)\)", rule)
    if match is None:
        return rule
    target = str(home).rstrip("/") + match.group(2)[1:]
    return f"{match.group(1)}({target})"


def merge_permissions(base: JsonValue, override: JsonValue, home: Path) -> JsonObject:
    """Union local and managed rule lists, keeping the first exact-string occurrence.

    Expand only managed path rules. Missing categories stay absent unless managed; explicit
    nulls, non-object permissions and categories other than string lists raise ``TypeError``.
    Unknown permission fields use the generic deep merge. Neither input is mutated.
    """
    if not isinstance(base, dict):
        raise TypeError("Expected an object for host-local permissions")
    if not isinstance(override, dict):
        raise TypeError("Expected an object for managed permissions")
    merged = deep_merge(base, override)
    for category in ("allow", "deny", "ask"):
        if category not in base and category not in override:
            continue
        local = _permission_rules(base.get(category, []), "host-local", category)
        managed = _permission_rules(override.get(category, []), "managed", category)
        combined = dict.fromkeys([*local, *(expand_path_rule(rule, home) for rule in managed)])
        merged[category] = list(combined)
    return merged


def merge_settings(source: Path, target: Path, home: Path) -> bool:
    """Merge ``source`` into ``target``, returning ``True`` if ``target`` was created or changed.

    Reject symlink targets and invalid JSON objects before modifying ``target``. Permission
    shapes are checked only when ``source`` manages permissions; managed home-relative path
    rules use ``home``.
    """
    managed = load_json_object(source)
    if target.is_symlink():
        raise ValueError(f"{target} is a symlink; replace it with a regular file before merging settings.")

    target_exists = target.exists()
    current = load_json_object(target) if target_exists else {}
    merged = deep_merge(current, managed)
    if "permissions" in managed:
        merged["permissions"] = merge_permissions(current.get("permissions", {}), managed["permissions"], home)
    owner_read_write = stat.S_IRUSR | stat.S_IWUSR
    if target_exists:
        current_mode = stat.S_IMODE(target.stat().st_mode)
        if merged == current and current_mode == owner_read_write:
            return False

    _write_json_atomic(target, merged, owner_read_write)
    return True


def main(argv: list[str]) -> int:
    """Report the merge result and return 1 if settings cannot be merged."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, required=True, help="repo-managed settings.json")
    parser.add_argument("--target", type=Path, required=True, help="host-local settings.json")
    args = parser.parse_args(argv)

    source = args.source.expanduser()
    target = args.target.expanduser()
    try:
        changed = merge_settings(source, target, Path.home())
    except (OSError, TypeError, ValueError) as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 1

    if changed:
        sys.stdout.write(f"Merged {source} into {target}\n")
    else:
        sys.stdout.write(f"{target}: already up to date\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
