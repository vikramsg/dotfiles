#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# ///
"""Open a file at a line in the Rex tab's sidebar Neovim, as the editor of a sidebar review app.

The Rex sidebar (rex/sidebar_apps.lua) starts Leaf diff and rexdiff with EDITOR and VISUAL set
to this command, and with SIDEBAR_EDIT_BLOCK and SIDEBAR_EDIT_SERVER naming the review's own
pane and the Rex server that owns it. Their `e` then runs `sidebar-edit +LINE PATH`, which asks
that server's nvim_open_file action to open PATH at LINE in the tab's Neovim and show it.

If the action fails, Rex's message stays on screen until Enter is pressed: the review app
redraws as soon as its editor exits, which would hide it.

Usage:
    sidebar-edit +LINE PATH
"""

import json
import os
import subprocess
import sys


def main() -> int:
    server = os.environ.get("SIDEBAR_EDIT_SERVER")
    block = os.environ.get("SIDEBAR_EDIT_BLOCK")
    match sys.argv[1:]:
        case [plus, path] if (
            plus.startswith("+") and plus[1:].isdecimal() and path and server and block
        ):
            line = int(plus[1:])
        case _:
            print(
                "usage: sidebar-edit +LINE PATH, run by a Rex sidebar review app as its editor",
                file=sys.stderr,
            )
            return 2
    args = json.dumps({"path": os.path.abspath(path), "line": line})
    result = subprocess.run(
        [
            "rex",
            "--autostart=false",
            "-S",
            server,
            "do",
            "nvim_open_file",
            "-s",
            block,
            "-b",
            block,
            "--args",
            args,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        return 0
    print(
        result.stderr.strip() or f"rex exited with status {result.returncode}",
        file=sys.stderr,
    )
    input("Press Enter to return.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
