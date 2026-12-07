"""State shared by the fake `hc`, `opencode`, `gh` and `rex` executables.

Each fake reads and writes one JSON file in `$FAKE_STATE` and appends every call it receives to `calls.jsonl` there, so
a test sets up the world by writing JSON and checks the effects by reading it back.
"""

import json
import os
import subprocess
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


def record(argv: list[str]) -> None:
    """Append one call to `calls.jsonl`."""
    with (Path(os.environ["FAKE_STATE"]) / "calls.jsonl").open("a") as calls:
        calls.write(json.dumps(argv) + "\n")


def fail(message: str, code: int = 1) -> NoReturn:
    """Exit like the real CLI does on an error."""
    print(message, file=sys.stderr)
    sys.exit(code)


def fail_not_found() -> NoReturn:
    """Exit like `hc` does for a terminal that does not exist."""
    fail('{"error":{"kind":"not_found","message":"not_found"}}', 3)


def start_program(argv: list[str], cwd: str) -> None:
    """Run only local fake worker executables, never the installed CLIs."""
    name = Path(argv[0]).name
    if name not in ("agy", "opencode"):
        return
    result = subprocess.run([str(Path(__file__).with_name(name)), *argv[1:]], cwd=cwd, capture_output=True, text=True)
    if result.returncode != 0:
        fail(result.stderr)


def mirror(settings_path: str, update: dict[str, Any]) -> None:
    state = load("agy")
    worker = state["workers"][settings_path]
    payload = worker["payload"]
    payload.update(update.get("payload", {}))
    transcript = Path(payload["transcript_path"])
    transcript.parent.mkdir(parents=True, exist_ok=True)
    if "records" in update:
        with transcript.open("a") as stream:
            for row in update["records"]:
                stream.write(json.dumps(row) + "\n")
    settings = json.loads(Path(settings_path).read_text())
    published = {key: value for key, value in payload.items() if key != "tool_confirmation_pending" or value is True}
    result = subprocess.run(
        ["/bin/sh", "-c", settings["statusLine"]["command"]],
        input=json.dumps(published) + "\n",
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        fail(f"statusline delegate failed: {result.stderr}")
    save("agy", state)


def observe_program(argv: list[str]) -> dict[str, Any]:
    if Path(argv[0]).name != "agy":
        return {}
    settings = argv[argv.index("--settings") + 1]
    state = load("agy")
    worker = state["workers"][settings]
    if worker.get("observations"):
        update = worker["observations"].pop(0)
        save("agy", state)
        mirror(settings, update)
        return update
    return {}


def submit_program(argv: list[str], line: str) -> None:
    if Path(argv[0]).name != "agy":
        return
    settings = argv[argv.index("--settings") + 1]
    state = load("agy")
    worker = state["workers"][settings]
    worker.setdefault("sent_lines", []).append(line)
    worker["observations"] = list(state.get("after_send", []))
    save("agy", state)
    if worker["payload"]["conversation_id"] == "":
        mirror(settings_path=settings, update={"payload": {"conversation_id": worker["conversation_id"]}})


def interrupt_program(argv: list[str]) -> None:
    if Path(argv[0]).name != "agy":
        return
    settings = argv[argv.index("--settings") + 1]
    state = load("agy")
    state["workers"][settings]["observations"] = []
    save("agy", state)
    mirror(
        settings,
        {
            "payload": {
                "agent_state": "idle",
                "tool_confirmation_pending": False,
                "subagents": [],
                **state.get("after_interrupt", {}),
            }
        },
    )
