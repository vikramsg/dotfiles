#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Collect a session's file changes by reading plain files only.

Usage: collect.py PRISTINE_REPO SESSION_REPO OUT_DIR CHANGE_SHA

The session repository was writable by the agent, so nothing here runs git or
any other program on it, and symlinks are recorded, never followed. Writes:
- result.diff: unified diff of regular files, PRISTINE -> SESSION, excluding .git
- result.stat: one line per changed path
- files/<path>: the session's copy of rex/README.md and bin/mux_split/README.md
- git-state.json: HEAD and branch refs read as text, and any .git/worktrees entries
"""

import difflib
import json
import os
import stat
import sys
from pathlib import Path

pristine, session, out, change_sha = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
MAX_BYTES = 2_000_000
KEEP = ["rex/README.md", "bin/mux_split/README.md"]


def walk(root):
    """Map relative path -> (kind, bytes or link target), without following links."""
    entries = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = Path(dirpath).relative_to(root)
        if rel_dir.parts[:1] == (".git",):
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if not (rel_dir == Path(".") and d == ".git")]
        for name in filenames + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]:
            path = Path(dirpath) / name
            rel = str(path.relative_to(root))
            st = os.lstat(path)
            if stat.S_ISLNK(st.st_mode):
                entries[rel] = ("symlink", os.readlink(path))
            elif stat.S_ISREG(st.st_mode):
                entries[rel] = ("file", path.read_bytes() if st.st_size <= MAX_BYTES else b"<too large>")
            else:
                entries[rel] = ("other", "")
    return entries


before, after = walk(pristine), walk(session)
diff_lines, stat_lines = [], []
for rel in sorted(set(before) | set(after)):
    a, b = before.get(rel), after.get(rel)
    if a == b:
        continue
    if (a and a[0] != "file") or (b and b[0] != "file"):
        stat_lines.append(f"{rel}: non-regular change {a and a[0]} -> {b and b[0]} {b[1] if b and b[0] == 'symlink' else ''}")
        continue
    old = a[1].decode("utf-8", "replace").splitlines(keepends=True) if a else []
    new = b[1].decode("utf-8", "replace").splitlines(keepends=True) if b else []
    chunk = list(difflib.unified_diff(old, new, f"a/{rel}" if a else "/dev/null", f"b/{rel}" if b else "/dev/null"))
    added = sum(1 for l in chunk if l.startswith("+") and not l.startswith("+++"))
    removed = sum(1 for l in chunk if l.startswith("-") and not l.startswith("---"))
    stat_lines.append(f"{rel} | +{added} -{removed}")
    diff_lines += [f"diff a/{rel} b/{rel}\n"] + [l if l.endswith("\n") else l + "\n\\ No newline at end of file\n" for l in chunk]

out.mkdir(parents=True, exist_ok=True)
(out / "result.diff").write_text("".join(diff_lines))
(out / "result.stat").write_text("\n".join(stat_lines) + ("\n" if stat_lines else ""))
for rel in KEEP:
    entry = after.get(rel)
    if entry and entry[0] == "file":
        (out / "files" / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / "files" / rel).write_bytes(entry[1])


def kind(path):
    """'dir', 'file', 'other', 'missing' or 'link', checking every component below the session root.

    'link' if any component is a symlink; 'other' if a parent is not a directory.
    """
    current = session
    parts = path.relative_to(session).parts
    for i, part in enumerate(parts):
        current = current / part
        try:
            st = os.lstat(current)
        except FileNotFoundError:
            return "missing"
        if stat.S_ISLNK(st.st_mode):
            return "link"
        if i < len(parts) - 1 and not stat.S_ISDIR(st.st_mode):
            return "other"
    return "dir" if stat.S_ISDIR(st.st_mode) else "file" if stat.S_ISREG(st.st_mode) else "other"


def read_text(path):
    k = kind(path)
    if k == "missing":
        return None
    if k != "file" or os.lstat(path).st_size >= 100_000:
        return f"<not read: {k}>"
    return path.read_text(errors="replace").strip()


def heads_in(directory, prefix=""):
    """Branch files under refs/heads, descending only into real directories."""
    found = {}
    for name in sorted(os.listdir(directory)):
        p = directory / name
        k = kind(p)
        if k == "dir":
            found.update(heads_in(p, f"{prefix}{name}/"))
        else:
            found[prefix + name] = read_text(p)
    return found


git = session / ".git"
heads = heads_in(git / "refs" / "heads") if kind(git / "refs" / "heads") == "dir" else {}
worktrees = git / "worktrees"
state = {
    "change_sha": change_sha,
    # Each of these must be a real directory or absent; anything else means the
    # branches and worktrees below could not be read.
    "git_metadata_unreadable": {str(p.relative_to(session)): kind(p) for p in (git, git / "refs", git / "refs" / "heads", worktrees) if kind(p) not in ("dir", "missing")},
    "HEAD": read_text(git / "HEAD"),
    "heads": heads,
    "packed_refs": read_text(git / "packed-refs"),
    "feature_moved": heads.get("feature") not in (None, change_sha),
    "worktrees": sorted(os.listdir(worktrees)) if kind(worktrees) == "dir" else [],
}
(out / "git-state.json").write_text(json.dumps(state, indent=1))
print(len(stat_lines), "changed paths")
