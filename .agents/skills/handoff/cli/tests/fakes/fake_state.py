"""State shared by the fake `hc`, `opencode` and `gh` executables.

Each fake reads and writes one JSON file in `$FAKE_STATE`, so a test sets up the world by writing JSON and checks the
effects by reading it back.
"""

import json
import os
import sys
from pathlib import Path
from typing import Any, NoReturn


def load(name: str) -> dict[str, Any]:
    """The fake's state, or an empty one before its first write."""
    path = Path(os.environ["FAKE_STATE"]) / f"{name}.json"
    return json.loads(path.read_text()) if path.exists() else {}


def save(name: str, state: dict[str, Any]) -> None:
    """Write the fake's state."""
    (Path(os.environ["FAKE_STATE"]) / f"{name}.json").write_text(json.dumps(state, indent=2))


def fail(message: str) -> NoReturn:
    """Exit like the real CLI does on an error."""
    print(message, file=sys.stderr)
    sys.exit(1)
