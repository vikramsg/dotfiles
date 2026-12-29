import sys
from typing import TYPE_CHECKING

import pytest

from .fakes import NativeCommands

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def native_commands(tmp_path: Path) -> NativeCommands:
    directory = tmp_path / "native"
    (directory / "active").mkdir(parents=True)
    script = (
        f"#!{sys.executable}\n"
        """
import json
import sys
from pathlib import Path

command = Path(sys.argv[0])
args = sys.argv[1:]
with command.with_suffix(".calls").open("a") as log:
    log.write(json.dumps(args) + "\\n")
if command.name == "launchctl" and args[0] == "list":
    raise SystemExit(0 if (command.parent / "active" / args[1]).exists() else 1)
if command.name == "systemctl" and args[1] == "is-active":
    raise SystemExit(0 if (command.parent / "active" / args[2]).exists() else 1)
if command.name == "tail" and "-F" not in args:
    sys.stdout.write(Path(args[-1]).read_text())
if command.name == "pager":
    command.with_suffix(".output").write_text(sys.stdin.read())
"""
    )
    for name in ("launchctl", "systemctl", "journalctl", "open", "tail", "pager"):
        executable = directory / name
        executable.write_text(script, encoding="utf-8")
        executable.chmod(0o755)
    return NativeCommands(tmp_path, directory)
