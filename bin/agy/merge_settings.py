#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# ///
"""Merge repository-managed Antigravity CLI settings into a host-local settings.json.

Preserves host-local keys such as ``trustedWorkspaces`` while deep-merging managed objects,
writes the result atomically with mode ``0600`` (matching Antigravity CLI's own saves), and
refuses to touch symlinked or corrupted targets.

Usage:
    uv run --no-project --script bin/agy/merge_settings.py --source agy/settings.json --target ~/.gemini/antigravity-cli/settings.json
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any


def load_json_object(path: Path) -> dict[str, Any]:
    """Read a UTF-8 JSON file and require a top-level JSON object."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"Could not read {path}: {exc}") from exc
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"Expected a JSON object in {path}, got {type(parsed).__name__}")
    return parsed


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Return a new dict merging ``override`` onto ``base`` without mutating either."""
    merged: dict[str, Any] = dict(base)
    for key, value in override.items():
        existing = merged.get(key)
        if isinstance(existing, dict) and isinstance(value, dict):
            merged[key] = deep_merge(existing, value)
        else:
            merged[key] = value
    return merged


def write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    """Write ``data`` as formatted JSON with mode ``0600`` via same-directory atomic replace.

    Leaves ``path`` untouched and removes the temporary file if writing fails.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(data, indent=2) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".settings.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        try:
            os.fchmod(fd, 0o600)
        except BaseException:
            os.close(fd)
            raise
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def merge_settings(source: Path, target: Path) -> bool:
    """Merge ``source`` into ``target``, returning ``True`` if ``target`` was created or changed.

    Raises ``ValueError`` before modifying ``target`` if ``target`` is a symlink or if either file
    does not contain a valid JSON object.
    """
    managed = load_json_object(source)
    if target.is_symlink():
        raise ValueError(
            f"{target} is a symlink; replace it with a regular file before merging settings."
        )

    if target.exists():
        current = load_json_object(target)
        merged = deep_merge(current, managed)
        current_mode = stat.S_IMODE(target.stat().st_mode)
        if merged == current and current_mode == 0o600:
            return False
    else:
        merged = managed

    write_json_atomic(target, merged)
    return True


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, required=True, help="repo-managed settings.json")
    parser.add_argument("--target", type=Path, required=True, help="host-local settings.json")
    args = parser.parse_args(argv)

    source = args.source.expanduser()
    target = args.target.expanduser()
    try:
        changed = merge_settings(source, target)
    except (ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if changed:
        print(f"Merged {source} into {target}")
    else:
        print(f"{target}: already up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
