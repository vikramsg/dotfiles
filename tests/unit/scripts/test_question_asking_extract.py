"""The question-asking extractor on synthetic sessions: what a replay may hold and how it reads the handoff files."""

import importlib.util
import json
from pathlib import Path

SCRIPT_PATH = (
    Path(__file__).parents[3]
    / "evals"
    / "experiments"
    / "question-asking"
    / "extract_replay.py"
)
SPEC = importlib.util.spec_from_file_location("extract_replay", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

TOOL_ID = "toolu_abcdefghijklmnop"


def native(arguments: dict) -> dict:
    return {
        "uses": {TOOL_ID: {"name": "mcp__opencode__shell", "input": arguments}},
        "results": {TOOL_ID: {"content": [{"type": "text", "text": "ok"}]}},
        "reviewed": {},
        "pending": {},
        "mismatches": [],
    }


def test_a_secret_inside_json_in_a_tool_argument_is_redacted() -> None:
    arguments = {
        "command": json.dumps({"token": "abcd1234efgh5678ijkl"}),
        "description": "Post",
    }
    part = {
        "type": "tool",
        "id": TOOL_ID,
        "name": "shell",
        "state": {
            "status": "completed",
            "input": arguments,
            "content": [{"type": "text", "text": "ok"}],
        },
    }
    message = {"type": "assistant", "content": [part], "time": {"created": 0}}

    converted = MODULE.convert(
        message, MODULE.counter(), Path("."), [], native(arguments)
    )

    command = converted["parts"][0]["input"]["command"]
    assert "abcd1234efgh5678ijkl" not in command
    assert "<redacted-secret>" in command
    # The check for secrets left reads each string as it is, not escaped inside JSON.
    assert MODULE.secrets_in(arguments) == 1
    assert MODULE.secrets_in(converted) == 0


def test_cat_through_head_reads_the_first_lines_of_one_file() -> None:
    skill = MODULE.CHECKOUT + ".agents/skills/handoff/SKILL.md"
    one, unresolved = MODULE.tool_operations(
        "shell", {"command": f"cat {skill} | head -n 5"}
    )
    two, two_unresolved = MODULE.tool_operations(
        "shell", {"command": f"cat {skill} {skill} | head -5"}
    )

    assert one == [
        {
            "kind": "sed",
            "path": ".agents/skills/handoff/SKILL.md",
            "start": 1,
            "end": 5,
            "head": None,
        }
    ]
    assert unresolved == []
    assert two == []
    assert two_unresolved == [f"cat {skill} {skill} | head -5"]


def test_a_stored_assistant_message_keeps_its_own_text() -> None:
    stored = {
        "role": "assistant",
        "content": [
            {"type": "thinking", "thinking": "..."},
            {"type": "text", "text": "As Claude received it."},
            {"type": "tool_use", "id": TOOL_ID, "name": "x", "input": {}},
        ],
    }
    call = {
        "type": "tool_use",
        "id": MODULE.sanitize(TOOL_ID, MODULE.counter()),
        "name": "x",
        "input": {"a": 1},
    }
    rebuilt = {
        "role": "assistant",
        "content": [{"type": "text", "text": "As OpenCode exported it."}, call],
    }
    problems: list[str] = []

    message = MODULE.stored_assistant(stored, rebuilt, MODULE.counter(), 3, problems)

    assert message["content"] == [
        {"type": "text", "text": "As Claude received it."},
        call,
    ]
    assert problems == []
    other = {**stored, "content": [{"type": "text", "text": "No call."}]}
    MODULE.stored_assistant(other, rebuilt, MODULE.counter(), 4, problems)
    assert problems == ["message 4: tool calls differ from the stored message"]
