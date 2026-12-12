#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Check that the Azure key never reached the sandbox, and scrub it from outputs.

Usage: scrub-key.py SANDBOX_ROOT CONTROL_DIR

Reads the key from EVAL_AZURE_API_KEY and never prints it. Walks both trees
without following symlinks and reads regular files only. Every occurrence in
CONTROL_DIR is replaced with `<KEY>`. Exits 1 if the key occurred anywhere,
since neither the sandbox nor the relay's log should ever hold it.
"""

import os
import stat
import sys
from pathlib import Path

key = os.environ.get("EVAL_AZURE_API_KEY", "").encode()
if len(key) < 16:
    sys.exit("scrub-key: EVAL_AZURE_API_KEY is missing or too short to search for")


def regular_files(root):
    for dirpath, _, filenames in os.walk(root, followlinks=False):
        for name in filenames:
            path = Path(dirpath) / name
            if stat.S_ISREG(os.lstat(path).st_mode):
                yield path


found = {}
for label, root, scrub in (("sandbox", sys.argv[1], False), ("control", sys.argv[2], True)):
    for path in regular_files(root):
        data = path.read_bytes()
        if key in data:
            found[label] = found.get(label, 0) + 1
            if scrub:
                path.write_bytes(data.replace(key, b"<KEY>"))
for label, count in found.items():
    print(f"scrub-key: key found in {count} {label} file(s)", file=sys.stderr)
sys.exit(1 if found else 0)
