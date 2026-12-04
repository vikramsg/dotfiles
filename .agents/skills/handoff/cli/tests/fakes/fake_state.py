"""State shared by the fake `hc`, `opencode`, `gh` and `rex` executables.

Each fake reads and writes one JSON file in `$FAKE_STATE` and appends every call it receives to `calls.jsonl` there, so
a test sets up the world by writing JSON and checks the effects by reading it back.
"""

import json
import os
import sys
from pathlib import Path
from typing import Any


def load(name: str) -> dict[str, Any]:
    """The fake's state, or an empty one before its first write."""
    path = Path(os.environ["FAKE_STATE"]) / f"{name}.json"
    return json.loads(path.read_text()) if path.exists() else {}


def save(name: str, state: dict[str, Any]) -> None:
    """Write the fake's state."""
    (Path(os.environ["FAKE_STATE"]) / f"{name}.json").write_text(json.dumps(state, indent=2))


def record(argv: list[str]) -> None:
    """Append one call to `calls.jsonl`."""
    with (Path(os.environ["FAKE_STATE"]) / "calls.jsonl").open("a") as calls:
        calls.write(json.dumps(argv) + "\n")


def fail(message: str, code: int = 1) -> None:
    """Exit like the real CLI does on an error."""
    print(message, file=sys.stderr)
    sys.exit(code)


def fail_not_found() -> None:
    """Exit like `hc` does for a terminal that does not exist."""
    fail('{"error":{"kind":"not_found","message":"not_found"}}', 3)
