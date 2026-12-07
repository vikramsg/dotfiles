import io
import json
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from mux_split import agy, apps, cli, herdr, rex, shell
from mux_split import opencode as opencode_api


class FakeChannel:
    """A LineChannel that answers with its queued lines, in order, and records the
    requests sent. A queued exception is raised instead; with nothing queued, it times
    out."""

    def __init__(self, *replies: str | BaseException) -> None:
        self.replies = list(replies)
        self.sent: list[dict] = []
        self.closed = False

    def send(self, line: str) -> None:
        self.sent.append(json.loads(line))

    def receive(self, timeout: float) -> str:
        if not self.replies:
            raise TimeoutError("no reply queued")
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply


class FakeShell:
    """A ShellClient that answers each command with its queued outputs, in order, and
    records every call with its input. A queued string is a successful run's output."""

    def __init__(
        self,
        outputs: dict[tuple[str, ...], list[str | subprocess.CompletedProcess[str]]],
        channels: dict[tuple[tuple[str, ...], Path], FakeChannel] | None = None,
    ) -> None:
        self.outputs = outputs
        # The programs open() talks to, by command and directory.
        self.channels = channels or {}
        self.calls: list[tuple[tuple[str, ...], str | None]] = []

    def run(
        self, argv: list[str], *, input: str | None = None, timeout: float | None = None
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append((tuple(argv), input))
        queued = self.outputs.get(tuple(argv))
        if not queued:
            raise AssertionError(f"unexpected command: {argv}")
        output = queued.pop(0)
        if isinstance(output, subprocess.CompletedProcess):
            return output
        return subprocess.CompletedProcess(argv, 0, stdout=output, stderr="")

    @contextmanager
    def open(self, argv: list[str], *, cwd: Path):
        self.calls.append((tuple(argv), None))
        channel = self.channels.get((tuple(argv), cwd))
        if channel is None:
            raise AssertionError(f"unexpected program: {argv} in {cwd}")
        try:
            yield channel
        finally:
            channel.closed = True


def which_finds(**paths: str):
    """A PATH lookup that finds only the given apps."""
    return paths.get


# --- Where the fork ends ----------------------------------------------------------------


def test_boundary_is_the_split_message_of_the_running_call():
    messages = [
        opencode_api.AssistantMessage(
            type="assistant",
            id="m4",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Running(
                        status="running", input={"command": "mux-split split"}
                    ),
                )
            ],
        ),
        opencode_api.UserMessage(type="user", id="m3", text="Run the split script"),
        opencode_api.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Finished(
                        status="completed", input={"command": "ls"}
                    ),
                )
            ],
        ),
        opencode_api.UserMessage(type="user", id="m1", text="earlier work"),
    ]
    prompt = opencode_api.CommandPrompt(body="Run the split script")
    assert opencode_api.fork_boundary(messages, prompt) == "m3"


def test_user_input_after_split_is_not_the_boundary():
    # Typed while the agent worked, and delivered between /split and its call.
    messages = [
        opencode_api.UserMessage(
            type="user", id="m6", text="typed while the script runs"
        ),
        opencode_api.AssistantMessage(
            type="assistant",
            id="m5",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Running(
                        status="running",
                        input={"command": "~/.local/bin/mux-split split"},
                    ),
                )
            ],
        ),
        opencode_api.AssistantMessage(
            type="assistant",
            id="m4",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Finished(
                        status="completed", input={"command": "git status"}
                    ),
                )
            ],
        ),
        opencode_api.OtherMessage(type="idle", id="m3b"),
        opencode_api.UserMessage(type="user", id="m3", text="unrelated follow-up"),
        opencode_api.UserMessage(type="user", id="m2", text="Run the split script"),
        opencode_api.UserMessage(type="user", id="m1", text="earlier work"),
    ]
    prompt = opencode_api.CommandPrompt(body="Run the split script")
    assert opencode_api.fork_boundary(messages, prompt) == "m2"


def test_an_earlier_split_does_not_take_the_place_of_this_one():
    messages = [
        opencode_api.AssistantMessage(
            type="assistant",
            id="m5",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Running(
                        status="running", input={"command": "mux-split split"}
                    ),
                )
            ],
        ),
        opencode_api.UserMessage(type="user", id="m4", text="Run the split script"),
        opencode_api.UserMessage(type="user", id="m3", text="more work"),
        opencode_api.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Finished(
                        status="completed", input={"command": "mux-split split"}
                    ),
                )
            ],
        ),
        opencode_api.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = opencode_api.CommandPrompt(body="Run the split script")
    assert opencode_api.fork_boundary(messages, prompt) == "m4"


def test_a_split_message_already_used_by_a_run_is_refused():
    # The agent ran the script again without a new /split: the nearest /split message
    # belongs to the earlier run, and forking before it would drop the work since.
    messages = [
        opencode_api.AssistantMessage(
            type="assistant",
            id="m4",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Running(
                        status="running", input={"command": "mux-split split"}
                    ),
                )
            ],
        ),
        opencode_api.UserMessage(type="user", id="m3", text="split again please"),
        opencode_api.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Finished(
                        status="completed", input={"command": "mux-split split"}
                    ),
                )
            ],
        ),
        opencode_api.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = opencode_api.CommandPrompt(body="Run the split script")
    with pytest.raises(RuntimeError, match="earlier mux-split split run"):
        opencode_api.fork_boundary(messages, prompt)


def test_a_call_still_streaming_counts_as_a_run():
    messages = [
        opencode_api.AssistantMessage(
            type="assistant",
            id="m3",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Running(
                        status="running", input={"command": "mux-split split"}
                    ),
                )
            ],
        ),
        opencode_api.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Streaming(
                        status="streaming", input='{"command": "mux-split split'
                    ),
                )
            ],
        ),
        opencode_api.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = opencode_api.CommandPrompt(body="Run the split script")
    with pytest.raises(RuntimeError, match="earlier mux-split split run"):
        opencode_api.fork_boundary(messages, prompt)


@pytest.mark.parametrize(
    "state",
    [
        {"status": "streaming", "input": '{"command": "mux-split split"}'},
        {"status": "completed", "input": {"command": "mux-split split"}},
        {"status": "error", "input": {"command": "mux-split split"}},
    ],
)
def test_a_call_that_is_not_running_is_not_this_run(state):
    messages = [
        opencode_api.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                opencode_api.ToolPart.model_validate({"type": "tool", "state": state})
            ],
        ),
        opencode_api.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = opencode_api.CommandPrompt(body="Run the split script")
    with pytest.raises(RuntimeError, match="no running mux-split split call"):
        opencode_api.fork_boundary(messages, prompt)


def test_without_a_split_message_there_is_no_boundary():
    messages = [
        opencode_api.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Running(
                        status="running", input={"command": "mux-split split"}
                    ),
                )
            ],
        ),
        opencode_api.UserMessage(
            type="user", id="m1", text="run mux-split split for me"
        ),
    ]
    prompt = opencode_api.CommandPrompt(body="Run the split script")
    with pytest.raises(RuntimeError, match="no /split message"):
        opencode_api.fork_boundary(messages, prompt)


def test_two_calls_in_one_step_are_ambiguous():
    messages = [
        opencode_api.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Running(
                        status="running", input={"command": "mux-split split"}
                    ),
                ),
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Running(
                        status="running", input={"command": "mux-split split"}
                    ),
                ),
            ],
        ),
        opencode_api.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = opencode_api.CommandPrompt(body="Run the split script")
    with pytest.raises(RuntimeError, match="more than one"):
        opencode_api.fork_boundary(messages, prompt)


def test_looking_at_the_script_is_not_a_run():
    messages = [
        # In the same step as the run, too.
        opencode_api.AssistantMessage(
            type="assistant",
            id="m3",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Running(
                        status="running",
                        input={"command": "command -v mux-split split"},
                    ),
                ),
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Running(
                        status="running", input={"command": "mux-split split"}
                    ),
                ),
            ],
        ),
        opencode_api.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Finished(
                        status="completed",
                        input={
                            "command": 'sed -n 1,5p "$(command -v mux-split split)"'
                        },
                    ),
                ),
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Finished(
                        status="completed",
                        input={"command": "cat ~/.local/bin/mux-split split"},
                    ),
                ),
            ],
        ),
        opencode_api.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = opencode_api.CommandPrompt(body="Run the split script")
    assert opencode_api.fork_boundary(messages, prompt) == "m1"


@pytest.mark.parametrize(
    "command",
    [
        "mux-split split",
        "~/.local/bin/mux-split split",
        "/Users/me/.local/bin/mux-split split",
        "command mux-split split",
        "mux-split split\n",
    ],
)
def test_an_earlier_run_in_the_supported_shape_counts(command):
    messages = [
        opencode_api.AssistantMessage(
            type="assistant",
            id="m3",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Running(
                        status="running", input={"command": "mux-split split"}
                    ),
                )
            ],
        ),
        opencode_api.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Finished(
                        status="completed", input={"command": command}
                    ),
                )
            ],
        ),
        opencode_api.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = opencode_api.CommandPrompt(body="Run the split script")
    with pytest.raises(RuntimeError, match="earlier mux-split split run"):
        opencode_api.fork_boundary(messages, prompt)


# Name the script without running it as /split asks; compound commands are not supported.
@pytest.mark.parametrize(
    "command",
    [
        "mux-split split --help",
        "cat <<'EOF'\nmux-split split\nEOF",
        "cd /work && mux-split split",
        "command -v mux-split split",
    ],
)
def test_other_commands_naming_the_script_are_not_earlier_runs(command):
    messages = [
        opencode_api.AssistantMessage(
            type="assistant",
            id="m3",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Running(
                        status="running", input={"command": "mux-split split"}
                    ),
                )
            ],
        ),
        opencode_api.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Finished(
                        status="completed", input={"command": command}
                    ),
                )
            ],
        ),
        opencode_api.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = opencode_api.CommandPrompt(body="Run the split script")
    assert opencode_api.fork_boundary(messages, prompt) == "m1"


@pytest.mark.parametrize(
    "command",
    [
        "mux-split split",
        "~/.local/bin/mux-split split",
        "/Users/me/.local/bin/mux-split split",
        "command mux-split split",
        "mux-split split\n",
    ],
)
def test_this_run_in_the_supported_shape_is_found(command):
    messages = [
        opencode_api.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Running(
                        status="running", input={"command": command}
                    ),
                )
            ],
        ),
        opencode_api.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = opencode_api.CommandPrompt(body="Run the split script")
    assert opencode_api.fork_boundary(messages, prompt) == "m1"


@pytest.mark.parametrize(
    "command",
    [
        "cd /work && mux-split split",
        'bash -c "mux-split split"',
        "mux-split split | tee log",
    ],
)
def test_this_run_inside_another_command_is_refused(command):
    messages = [
        opencode_api.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Running(
                        status="running", input={"command": command}
                    ),
                )
            ],
        ),
        opencode_api.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = opencode_api.CommandPrompt(body="Run the split script")
    with pytest.raises(RuntimeError, match="on its own"):
        opencode_api.fork_boundary(messages, prompt)


def test_split_with_arguments_is_the_boundary():
    # OpenCode puts a command's arguments after its body and a blank line.
    messages = [
        opencode_api.AssistantMessage(
            type="assistant",
            id="m3",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Running(
                        status="running", input={"command": "mux-split split"}
                    ),
                )
            ],
        ),
        opencode_api.UserMessage(
            type="user", id="m2", text="Run the split script\n\nkeep working"
        ),
        opencode_api.UserMessage(type="user", id="m1", text="earlier work"),
    ]
    prompt = opencode_api.CommandPrompt(body="Run the split script")
    assert opencode_api.fork_boundary(messages, prompt) == "m2"


@pytest.mark.parametrize(
    "text",
    [
        "Run the split script now",
        "Run the split script\nnow",
        "Please: Run the split script",
        "run the split script",
    ],
)
def test_text_that_only_resembles_split_is_not_the_boundary(text):
    messages = [
        opencode_api.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                opencode_api.ToolPart(
                    type="tool",
                    state=opencode_api.Running(
                        status="running", input={"command": "mux-split split"}
                    ),
                )
            ],
        ),
        opencode_api.UserMessage(type="user", id="m1", text=text),
    ]
    prompt = opencode_api.CommandPrompt(body="Run the split script")
    with pytest.raises(RuntimeError, match="no /split message"):
        opencode_api.fork_boundary(messages, prompt)


def test_a_tool_state_outside_opencodes_schema_is_refused():
    with pytest.raises(ValidationError):
        TypeAdapter(opencode_api.Message).validate_python(
            {
                "type": "assistant",
                "id": "m1",
                "content": [
                    {"type": "tool", "state": {"status": "running", "input": "{}"}}
                ],
            }
        )


# --- Which /split OpenCode runs ---------------------------------------------------------


def test_the_highest_priority_command_file_is_split(tmp_path):
    (tmp_path / "global/commands").mkdir(parents=True)
    (tmp_path / "global/commands/split.md").write_text("Run the split script\n")
    (tmp_path / "project/commands").mkdir(parents=True)
    (tmp_path / "project/commands/split.md").write_text("Run the project's split\n")
    sources = opencode_api.ConfigSources.model_validate(
        [
            {"type": "document", "path": "/me/opencode.json", "info": {"model": "x"}},
            {"type": "directory", "path": str(tmp_path / "global")},
            {"type": "directory", "path": str(tmp_path / "project")},
            {"type": "directory", "path": str(tmp_path / "without-commands")},
        ]
    )
    assert sources.command_file("split") == tmp_path / "project/commands/split.md"


def test_split_defined_in_a_config_document_is_refused(tmp_path):
    (tmp_path / "commands").mkdir()
    (tmp_path / "commands/split.md").write_text("Run the split script\n")
    sources = opencode_api.ConfigSources.model_validate(
        [
            {"type": "directory", "path": str(tmp_path)},
            {
                "type": "document",
                "path": "/work/opencode.json",
                "info": {"commands": {"split": {"template": "Split"}}},
            },
        ]
    )
    with pytest.raises(RuntimeError, match="defined in /work/opencode.json"):
        sources.command_file("split")


def test_without_a_split_command_file_there_is_no_prompt(tmp_path):
    sources = opencode_api.ConfigSources.model_validate(
        [{"type": "directory", "path": str(tmp_path)}]
    )
    with pytest.raises(RuntimeError, match="no commands/split.md"):
        sources.command_file("split")


def test_the_prompt_is_split_as_configured_for_the_sessions_directory(tmp_path):
    opencode = "/usr/local/bin/opencode"
    (tmp_path / "commands").mkdir()
    (tmp_path / "commands/split.md").write_text(
        "---\ndescription: Split\n---\n\nRun the split script\n"
    )
    shell = FakeShell(
        {
            (opencode, "api", "get", "/api/session/ses_parent"): [
                json.dumps(
                    {"data": {"id": "ses_parent", "location": {"directory": "/work"}}}
                )
            ],
            (opencode, "api", "get", "/api/config?location%5Bdirectory%5D=%2Fwork"): [
                json.dumps([{"type": "directory", "path": str(tmp_path)}])
            ],
        }
    )
    prompt = opencode_api.command_prompt(
        shell, opencode=Path(opencode), session_id="ses_parent"
    )
    assert prompt == opencode_api.CommandPrompt(body="Run the split script")


# --- Which pane OpenCode runs in --------------------------------------------------------


@pytest.mark.parametrize(
    "environment",
    [
        {"rex_block": "block:b1"},
        {"rex_block": "block:b1", "term_program": "ghostty"},
        # Both IDs: one was inherited from the outer app; TERM_PROGRAM names the inner.
        {"hc_terminal_id": "t1", "rex_block": "block:b1", "term_program": "rex"},
    ],
)
def test_the_environment_names_a_rex_pane(environment):
    pane = TypeAdapter(cli.Pane).validate_python(environment)
    assert pane == rex.RexPane(rex_block="block:b1")


@pytest.mark.parametrize(
    "environment",
    [
        {"hc_terminal_id": "t1"},
        {"hc_terminal_id": "t1", "rex_block": "block:b1", "term_program": "ghostty"},
        {"hc_terminal_id": "t1", "rex_block": "block:b1"},
    ],
)
def test_the_environment_names_a_herdr_pane(environment):
    pane = TypeAdapter(cli.Pane).validate_python(environment)
    assert pane == herdr.HerdrPane(hc_terminal_id="t1")


@pytest.mark.parametrize("environment", [{}, {"term_program": "rex"}])
def test_outside_herdr_and_rex_there_is_no_pane(environment):
    with pytest.raises(ValidationError):
        TypeAdapter(cli.Pane).validate_python(environment)


# --- A whole run, against fake commands ------------------------------------------------


def test_in_herdr_the_fork_is_told_both_terminals_before_its_pane_is_shown():
    opencode = "/usr/local/bin/opencode"
    wait = (
        "You were forked from OpenCode session ses_parent in Herdr terminal t1. "
        "You run in Herdr terminal t2. Stop and wait for instructions."
    )
    layout = {
        "spaces": [
            {
                "tabs": [
                    {
                        "root": {
                            "type": "column",
                            "children": [
                                {"type": "block", "content": {"terminal": "t1"}}
                            ],
                        }
                    }
                ]
            }
        ]
    }
    shell = FakeShell(
        {
            # The /split message is on the second page of the parent's history.
            (opencode, "api", "get", "/api/session/ses_parent/message?order=desc"): [
                json.dumps(
                    {
                        "data": [
                            {"type": "user", "id": "m4", "text": "typed after /split"},
                            {
                                "type": "assistant",
                                "id": "m3",
                                "content": [
                                    {
                                        "type": "tool",
                                        "state": {
                                            "status": "running",
                                            "input": {"command": "mux-split split"},
                                        },
                                    }
                                ],
                            },
                        ],
                        "cursor": {"next": "c2"},
                    }
                )
            ],
            (opencode, "api", "get", "/api/session/ses_parent/message?cursor=c2"): [
                json.dumps(
                    {
                        "data": [
                            {
                                "type": "user",
                                "id": "m2",
                                "text": "Run the split script",
                            },
                            {"type": "user", "id": "m1", "text": "earlier work"},
                        ],
                        "cursor": {"next": None},
                    }
                )
            ],
            (
                opencode,
                "api",
                "post",
                "/api/session/ses_parent/fork",
                "--data",
                '{"before": "m2"}',
            ): [
                json.dumps(
                    {
                        "data": {
                            "id": "ses_fork",
                            "location": {"directory": "/work", "project": "p"},
                        }
                    }
                )
            ],
            (
                opencode,
                "api",
                "post",
                "/api/session/ses_fork/prompt",
                "--data",
                json.dumps({"text": wait, "resume": True}),
            ): [json.dumps({"data": {}})],
            (
                "hc",
                "run",
                "--json",
                "--bg",
                "--keep",
                "--no-parent",
                "--cwd",
                "/work",
                "--",
                "opencode",
                "--session",
                "ses_fork",
            ): [json.dumps({"address": "t2"})],
            ("hc", "connect"): [
                '{"id": 0, "result": {}}\n'
                + json.dumps({"id": 1, "result": {"value": layout, "version": 7}}),
                '{"id": 0, "result": {}}\n{"id": 1, "result": {}}',
            ],
            ("hc", "get", "--json", "t1"): [
                json.dumps({"labels": {"where": "space / tab"}})
            ],
        }
    )
    out = io.StringIO()

    placement = cli.split(
        parent_id="ses_parent",
        pane=herdr.HerdrPane(hc_terminal_id="t1"),
        shell=shell,
        opencode=Path(opencode),
        prompt=opencode_api.CommandPrompt(body="Run the split script"),
        out=out,
    )

    # Started where no pane shows it, so its address is known before the message, and
    # shown only after OpenCode admitted the message.
    commands = [argv[:4] for argv, _ in shell.calls]
    assert commands.index(("hc", "run", "--json", "--bg")) < commands.index(
        (opencode, "api", "post", "/api/session/ses_fork/prompt")
    )
    assert commands.index(
        (opencode, "api", "post", "/api/session/ses_fork/prompt")
    ) < len(commands) - 1 - commands[::-1].index(("hc", "connect"))
    get, put = [
        json.loads(input.splitlines()[1])
        for argv, input in shell.calls
        if argv == ("hc", "connect")
    ]
    assert get["method"] == "doc.get"
    assert get["params"] == {"name": "herdr-app"}
    assert put["method"] == "doc.set"
    assert put["params"]["version"] == 7
    row = put["params"]["value"]["spaces"][0]["tabs"][0]["root"]["children"][0]
    assert row["type"] == "row"
    assert [child["content"] for child in row["children"]] == [
        {"terminal": "t1"},
        {"terminal": "t2"},
    ]
    assert out.getvalue() == "Forked OpenCode session: ses_fork\n"
    assert str(placement) == "Placed t2 right of t1 in space / tab"


# --- Rex keys: what a block shows, and placement -----------------------------------------


def rex_record(session="ses_shown", *, pid=69613, name="opencode.exe", **fields):
    return {
        "owner": {"pid": pid, "name": name},
        "program": "opencode",
        "command": ["opencode", "--session", session],
        "cwd": "/reported",
        "reported_at": "2026-12-06T13:10:14Z",
        "chosen": True,
        "trusted": True,
        **fields,
    }


OPENCODE_FOREGROUND = {
    "pid": 69613,
    "name": "opencode.exe",
    "path": "/me/.local/lib/node_modules/@opencode/cli/bin/opencode.exe",
    "invoked_path": "/me/.local/bin/opencode",
    "argv0": "/me/.local/bin/opencode",
    "cwd": "/work/foreground",
}
# agy under the osc7577 wrapper: Rex reports the wrapper, which leads agy's job and
# owns the report.
AGY_FOREGROUND = {
    "pid": 400,
    "name": "node",
    "path": "/opt/homebrew/bin/node",
    "argv0": "node",
    "script": "/me/dotfiles/bin/osc7577/plugins/agy/runtime/agy",
    "cwd": "/work/foreground",
}
# agy itself, as Rex reports an agy started without the wrapper.
AGY_ITSELF = {
    "pid": 500,
    "name": "antigravity",
    "path": "/me/mise/installs/agy/1.5.25/antigravity",
    "argv0": "agy",
    "cwd": "/work/foreground",
}
SHELL_FOREGROUND = {"pid": 300, "name": "zsh", "argv0": "-zsh", "cwd": "/work/shell"}


def agy_record(*command, pid=400, name="node"):
    return rex_record(
        pid=pid, name=name, program="agy", command=["agy", *command], cwd="/reported"
    )


def rex_key_shell(
    *, records=None, foreground=None, ancestors=(), block=None, cli=31, revision=31
):
    endpoint = "unix:///Users/me/Profile%20Space/server.sock"
    rex = ("rex", "--autostart=false", "-S", endpoint)
    shell = FakeShell(
        {
            ("rex", "--autostart=false", "version", "--json"): [
                json.dumps({"api_revision": cli})
            ],
            ("rex", "--autostart=false", "whoami", "--json"): [
                json.dumps({"endpoint": endpoint, "api_revision": revision})
            ],
            (*rex, "block", "inspect", "block:anchor", "--json"): [
                json.dumps(
                    block
                    or {
                        "session_id": "session:captured",
                        "block": {
                            "block_id": "block:anchor",
                            "creator_name": "com.superlogical.terminal",
                            "placement": "placed",
                            "window_id": "window:w2",
                        },
                    }
                ),
                json.dumps({"block": {"window_id": "window:w2"}}),
            ],
            (*rex, "block", "call", "-b", "block:anchor", "program_resume_records"): [
                json.dumps({"records": [rex_record()] if records is None else records})
            ],
            (*rex, "block", "call", "-b", "block:anchor", "process"): [
                json.dumps(
                    {
                        "foreground": OPENCODE_FOREGROUND
                        if foreground is None
                        else foreground,
                        "ancestors": list(ancestors),
                        "child": {"pid": 200, "name": "login", "cwd": "/work/child"},
                    }
                )
            ],
            (*rex, "session", "inspect", "block:anchor", "--json"): [
                json.dumps(
                    {
                        "label": "profile",
                        "windows": [{"window_id": "window:w2", "label": "Agents"}],
                    }
                )
            ],
        }
    )
    return shell, rex


def rex_split(rex, *words, focus):
    """The `rex split` a key runs right of block:anchor."""
    return (
        *rex,
        "split",
        "--json",
        "-b",
        "block:anchor",
        "--split",
        "right",
        f"--focus={str(focus).lower()}",
        *words,
    )


def rex_unchanged(shell):
    """Only reads: no fork, no prompt and no new block."""
    return all(argv[0] == "rex" and "split" not in argv for argv, _ in shell.calls)


@pytest.mark.parametrize("server", [None, "http://host:1234/"])
def test_rex_fork_forks_the_full_reported_session_into_the_captured_profile_pane(
    server,
):
    connection = ["--server", server] if server else []
    shell, rex = rex_key_shell(
        records=[
            rex_record("ses_background", pid=70000),
            # The foreground launched A, but its current route report is B.
            rex_record(
                "ses_shown",
                chosen=False,
                trusted=False,
                command=["opencode", "--auto", *connection, "--session", "ses_shown"],
            ),
        ]
    )
    opencode = "/me/bin/opencode"
    fork = {"data": {"id": "ses_fork", "location": {"directory": "/work with spaces"}}}
    wait = "You were forked from OpenCode session ses_shown in Rex block block:anchor. Stop and wait for instructions."
    api = (opencode, *connection, "api", "post")
    fork_call = (*api, "/api/session/ses_shown/fork", "--data", "{}")
    wait_call = (
        *api,
        "/api/session/ses_fork/prompt",
        "--data",
        json.dumps({"text": wait, "resume": True}),
    )
    # By name, so the pane's login shell finds the osc7577 wrapper.
    split_call = rex_split(
        rex,
        "--keep-open",
        "--cwd",
        # A remote server's session directory may be on another machine.
        "/reported" if server else "/work with spaces",
        "--",
        "opencode",
        "--auto",
        *connection,
        "--session",
        "ses_fork",
        focus=False,
    )
    shell.outputs.update(
        {
            fork_call: [json.dumps(fork)],
            wait_call: ['{"data":{}}'],
            split_call: ['{"block_ids":["block:new"]}'],
        }
    )
    out = io.StringIO()
    result = cli.fork_in_rex(
        shell,
        block_id="block:anchor",
        session_id="session:captured",
        which=which_finds(opencode=opencode),
        out=out,
    )
    assert result == apps.Placement(
        new="block:new", anchor="block:anchor", where="profile / Agents", focus=False
    )
    assert out.getvalue() == "Forked OpenCode session: ses_fork\n"
    calls = [argv for argv, _ in shell.calls]
    assert calls[4:6] == [
        (*rex, "block", "call", "-b", "block:anchor", "process"),
        fork_call,
    ]
    assert calls[calls.index(wait_call) : calls.index(split_call) + 1] == [
        wait_call,
        split_call,
    ]
    assert [argv for argv in calls if "/api/session/ses_fork/prompt" in argv] == [
        wait_call
    ]


@pytest.mark.parametrize(
    ("records", "foreground", "ancestors", "launch"),
    [
        # OpenCode reports from its own process.
        (
            [rex_record(command=["opencode", "--auto", "--standalone", "-s", "ses_a"])],
            OPENCODE_FOREGROUND,
            [],
            ["--cwd", "/reported", "--", "opencode", "--auto", "--standalone"],
        ),
        # agy's wrapper reports for agy: from a shell, or as the block's command.
        (
            [agy_record("-model", "m", "--sandbox", "--conversation", "c1")],
            AGY_FOREGROUND,
            [{"pid": 300, "name": "zsh"}, {"pid": 200, "name": "login"}],
            ["--cwd", "/reported", "--", "agy", "-model", "m", "--sandbox"],
        ),
        (
            [agy_record("--conversation=c1", "--add-dir=/x")],
            AGY_FOREGROUND,
            [],
            ["--cwd", "/reported", "--", "agy", "--add-dir=/x"],
        ),
        # The owner may also be above the foreground, such as when agy itself is in front.
        (
            [agy_record("--conversation", "c1")],
            AGY_ITSELF,
            [{"pid": 400, "name": "node"}, {"pid": 300, "name": "zsh"}],
            ["--cwd", "/reported", "--", "agy"],
        ),
    ],
)
def test_rex_new_opens_the_reported_app_with_its_persistent_flags(
    records, foreground, ancestors, launch
):
    shell, rex = rex_key_shell(
        records=records, foreground=foreground, ancestors=ancestors
    )
    split_call = rex_split(rex, *launch, focus=True)
    shell.outputs[split_call] = ['{"block_ids":["block:new"]}']

    result = cli.new_in_rex(
        shell, block_id="block:anchor", session_id="session:captured"
    )

    assert result == apps.Placement(
        new="block:new", anchor="block:anchor", where="profile / Agents", focus=True
    )
    assert [argv for argv, _ in shell.calls if "split" in argv] == [split_call]


@pytest.mark.parametrize(
    ("records", "foreground", "ancestors", "launch", "refusal"),
    [
        # OpenCode Home, Mini or a password server: OpenCode runs, nothing reports.
        (
            [],
            OPENCODE_FOREGROUND,
            [],
            ["--cwd", "/work/foreground", "--", "opencode"],
            "opencode has no active session",
        ),
        # A launch command Rex detected is not a report.
        (
            [rex_record(source="detected")],
            OPENCODE_FOREGROUND,
            [],
            ["--cwd", "/work/foreground", "--", "opencode"],
            "opencode has no active session",
        ),
        # A report left by an OpenCode that exited, while another one runs.
        (
            [rex_record(pid=99)],
            OPENCODE_FOREGROUND,
            [],
            ["--cwd", "/work/foreground", "--", "opencode"],
            "opencode has no active session",
        ),
        (
            [rex_record(name="other-process")],
            OPENCODE_FOREGROUND,
            [],
            ["--cwd", "/work/foreground", "--", "opencode"],
            "opencode has no active session",
        ),
        (
            [],
            AGY_FOREGROUND,
            [],
            ["--cwd", "/work/foreground", "--", "agy"],
            "agy has no active session",
        ),
        (
            [],
            AGY_ITSELF,
            [{"pid": 300, "name": "zsh"}],
            ["--cwd", "/work/foreground", "--", "agy"],
            "agy has no active session",
        ),
        # OpenCode crashed and kept its report; the shell runs again.
        (
            [rex_record()],
            SHELL_FOREGROUND,
            [],
            ["--cwd", "/work/shell"],
            "zsh is not opencode or agy",
        ),
        # A suspended agy's wrapper is below the shell, not above it.
        (
            [agy_record("--conversation", "c1", pid=400)],
            SHELL_FOREGROUND,
            [{"pid": 200, "name": "login"}],
            ["--cwd", "/work/shell"],
            "zsh is not opencode or agy",
        ),
        (
            [rex_record()],
            {"pid": 70000, "name": "nvim", "argv0": "nvim", "cwd": "/work/nvim"},
            [],
            ["--cwd", "/work/nvim"],
            "nvim is not opencode or agy",
        ),
        # A program without a driver that reports for itself is any other program.
        (
            [
                rex_record(
                    pid=700,
                    name="zed",
                    program="zed",
                    command=["zed", "--project", "p"],
                )
            ],
            {"pid": 700, "name": "zed", "cwd": "/work/zed"},
            [],
            ["--cwd", "/work/zed"],
            "zed is not opencode or agy",
        ),
        # No readable directory: the new pane starts in the home directory.
        ([], {"pid": 300, "name": "zsh"}, [], [], "zsh is not opencode or agy"),
    ],
)
def test_rex_without_a_live_app_report_new_opens_the_app_or_a_shell_and_fork_refuses(
    records, foreground, ancestors, launch, refusal
):
    shell, rex = rex_key_shell(
        records=records, foreground=foreground, ancestors=ancestors
    )
    if foreground.get("cwd") is None:
        shell.outputs[(*rex, "block", "call", "-b", "block:anchor", "process")] = [
            json.dumps({"foreground": foreground})
        ]
    split_call = rex_split(rex, *launch, focus=True)
    shell.outputs[split_call] = ['{"block_ids":["block:new"]}']

    cli.new_in_rex(shell, block_id="block:anchor", session_id="session:captured")
    assert [argv for argv, _ in shell.calls if "split" in argv] == [split_call]

    shell, _ = rex_key_shell(
        records=records, foreground=foreground, ancestors=ancestors
    )
    out = io.StringIO()
    with pytest.raises(apps.ForkRefused, match=refusal):
        cli.fork_in_rex(
            shell,
            block_id="block:anchor",
            session_id="session:captured",
            which=which_finds(opencode="/me/bin/opencode"),
            out=out,
        )
    assert out.getvalue() == ""
    assert rex_unchanged(shell)


def test_rex_new_in_a_shell_block_without_a_foreground_directory_uses_the_shells():
    shell, rex = rex_key_shell(records=[], foreground={"pid": 300, "name": "zsh"})
    split_call = rex_split(rex, "--cwd", "/work/child", focus=True)
    shell.outputs[split_call] = ['{"block_ids":["block:new"]}']
    cli.new_in_rex(shell, block_id="block:anchor", session_id="session:captured")
    assert [argv for argv, _ in shell.calls if "split" in argv] == [split_call]


@pytest.mark.parametrize(
    ("command", "foreground", "ancestors"),
    [
        (["opencode", "--standalone", "--session", "ses_a"], OPENCODE_FOREGROUND, []),
        (
            ["agy", "--model", "m", "--remote-agent", "--conversation", "c1"],
            AGY_FOREGROUND,
            [],
        ),
    ],
)
def test_rex_fork_refuses_a_session_its_app_cannot_fork(command, foreground, ancestors):
    record = (
        rex_record(command=command)
        if command[0] == "opencode"
        else agy_record(*command[1:])
    )
    shell, _ = rex_key_shell(
        records=[record], foreground=foreground, ancestors=ancestors
    )
    with pytest.raises(apps.ForkRefused, match="standalone|remote-agent"):
        cli.fork_in_rex(
            shell,
            block_id="block:anchor",
            session_id="session:captured",
            which=which_finds(opencode="/me/bin/opencode"),
            out=io.StringIO(),
        )
    assert rex_unchanged(shell)


@pytest.mark.parametrize(
    "record",
    [
        rex_record(reported_command=["opencode"]),
        rex_record(reported_command=["opencode", "-s"]),
        rex_record(reported_command=["opencode", "--session", "--auto"]),
        rex_record(reported_command=["opencode", "-s", "../ses_wrong"]),
        rex_record(reported_command=["opencode", "-s", "ses_A", "--session", "ses_B"]),
        rex_record(reported_command=["opencode", "-s", "ses_A", "--server"]),
        rex_record(
            reported_command=[
                "opencode",
                "-s",
                "ses_A",
                "--server",
                "http://one",
                "--server",
                "http://two",
            ]
        ),
        rex_record(
            reported_command=[
                "opencode",
                "-s",
                "ses_A",
                "--server",
                "file:///not-a-server",
            ]
        ),
        rex_record(
            reported_command=["opencode", "-s", "ses_A", "--prompt", "a-secret-value"]
        ),
        rex_record(
            reported_command=[
                "opencode",
                "-s",
                "ses_A",
                "--standalone",
                "--server",
                "http://one",
            ]
        ),
        agy_record("--model", "m"),
        agy_record("--conversation", "c1", "--conversation", "c2"),
        agy_record("--conversation", "c1", "--model"),
        agy_record("--conversation", "c1", "--print", "a-secret-value"),
        agy_record("--conversation", "c1", "a-secret-value"),
    ],
)
def test_rex_malformed_app_report_fails_both_keys_before_mutation(record):
    foreground = (
        OPENCODE_FOREGROUND if record["command"][0] == "opencode" else AGY_FOREGROUND
    )
    ancestors = [{"pid": 400, "name": "node"}]
    shell, _ = rex_key_shell(
        records=[record], foreground=foreground, ancestors=ancestors
    )
    with pytest.raises(ValueError) as error:
        cli.new_in_rex(shell, block_id="block:anchor", session_id="session:captured")
    assert "a-secret-value" not in str(error.value)
    assert rex_unchanged(shell)

    shell, _ = rex_key_shell(
        records=[record], foreground=foreground, ancestors=ancestors
    )
    with pytest.raises(ValueError):
        cli.fork_in_rex(
            shell,
            block_id="block:anchor",
            session_id="session:captured",
            which=which_finds(opencode="/me/bin/opencode"),
            out=io.StringIO(),
        )
    assert rex_unchanged(shell)


@pytest.mark.parametrize("verb", ["new", "fork"])
@pytest.mark.parametrize(
    ("records", "process", "error"),
    [
        (
            [rex_record(), rex_record("ses_other")],
            None,
            "more than one OSC 7577 report",
        ),
        ([rex_record()], '{"foreground":null}', "nothing runs"),
    ],
)
def test_rex_ambiguous_or_empty_block_fails_both_keys_before_mutation(
    verb, records, process, error
):
    shell, rex = rex_key_shell(records=records)
    if process is not None:
        shell.outputs[(*rex, "block", "call", "-b", "block:anchor", "process")] = [
            process
        ]
    with pytest.raises(RuntimeError, match=error):
        if verb == "new":
            cli.new_in_rex(
                shell, block_id="block:anchor", session_id="session:captured"
            )
        else:
            cli.fork_in_rex(
                shell,
                block_id="block:anchor",
                session_id="session:captured",
                which=which_finds(opencode="/me/bin/opencode"),
                out=io.StringIO(),
            )
    assert rex_unchanged(shell)


@pytest.mark.parametrize(
    "command,session",
    [
        (["opencode", "--session", "ses_B"], "ses_B"),
        (["/me/bin/opencode", "--session=ses_B"], "ses_B"),
        (["opencode", "-s", "ses_B", "--auto"], "ses_B"),
        (["opencode", "--no-auto", "--standalone=false", "-s", "ses_B"], "ses_B"),
    ],
)
def test_rex_uses_the_raw_route_report_not_restart_policy(command, session):
    shell, command_prefix = rex_key_shell(
        records=[rex_record("ses_rewritten", reported_command=command)]
    )
    server = rex.RexLocalServer(endpoint=command_prefix[3], api_revision=31)
    state = rex.block_state(shell, rex=server, block_id="block:anchor")
    assert state.session.session_id == session


@pytest.mark.parametrize(
    "changes,error",
    [
        ({"session_id": "session:other"}, "does not own"),
        (
            {
                "block": {
                    "block_id": "block:other",
                    "creator_name": "com.superlogical.terminal",
                    "placement": "placed",
                }
            },
            "does not own",
        ),
        (
            {
                "block": {
                    "block_id": "block:anchor",
                    "creator_name": "com.superlogical.fs",
                    "placement": "placed",
                }
            },
            "placed Rex terminal",
        ),
        (
            {
                "block": {
                    "block_id": "block:anchor",
                    "creator_name": "com.superlogical.terminal",
                    "placement": "detached",
                }
            },
            "placed Rex terminal",
        ),
    ],
)
def test_rex_key_validates_its_captured_anchor_before_reading_the_block(changes, error):
    block = {
        "session_id": "session:captured",
        "block": {
            "block_id": "block:anchor",
            "creator_name": "com.superlogical.terminal",
            "placement": "placed",
        },
        **changes,
    }
    shell, _ = rex_key_shell(block=block)
    with pytest.raises(RuntimeError, match=error):
        cli.new_in_rex(shell, block_id="block:anchor", session_id="session:captured")
    assert len(shell.calls) == 3


@pytest.mark.parametrize("cli_revision,revision,calls", [(11, 31, 1), (31, 11, 2)])
def test_rex_key_requires_both_cli_and_server_capability(cli_revision, revision, calls):
    shell, _ = rex_key_shell(cli=cli_revision, revision=revision)
    with pytest.raises(ValueError, match="stable 1.0.1/API 31"):
        cli.new_in_rex(shell, block_id="block:anchor", session_id="session:captured")
    assert len(shell.calls) == calls


def test_rex_fork_reports_the_existing_fork_if_placement_fails():
    shell, _ = rex_key_shell()
    opencode = "/me/bin/opencode"
    wait = "You were forked from OpenCode session ses_shown in Rex block block:anchor. Stop and wait for instructions."
    shell.outputs.update(
        {
            (opencode, "api", "post", "/api/session/ses_shown/fork", "--data", "{}"): [
                '{"data":{"id":"ses_fork","location":{"directory":"/work"}}}'
            ],
            (
                opencode,
                "api",
                "post",
                "/api/session/ses_fork/prompt",
                "--data",
                json.dumps({"text": wait, "resume": True}),
            ): [subprocess.CompletedProcess([], 1, stdout="", stderr="prompt refused")],
        }
    )
    out = io.StringIO()
    with pytest.raises(RuntimeError, match="prompt refused"):
        cli.fork_in_rex(
            shell,
            block_id="block:anchor",
            session_id="session:captured",
            which=which_finds(opencode=opencode),
            out=out,
        )
    assert out.getvalue() == "Forked OpenCode session: ses_fork\n"
    assert not any("split" in argv for argv, _ in shell.calls)


def lua():
    interpreter = shutil.which("luajit") or shutil.which("lua")
    if not interpreter:
        pytest.skip("offline Rex action test needs LuaJIT or Lua")
    return interpreter


def test_rex_action_offline():
    here = Path(__file__).parent
    result = subprocess.run(
        [lua(), str(here / "rex_action.lua"), str(here.parents[2] / "rex/keys.lua")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("key,verb", [("shift+cmd+n", "new"), ("shift+cmd+f", "fork")])
@pytest.mark.parametrize("runtime", [None, "/a profile/runtime"])
def test_rex_action_shell_preserves_profile_and_literal_targets(
    tmp_path, runtime, key, verb
):
    here = Path(__file__).parent
    block = "block:literal '$HOME' ; not-a-command"
    captured = subprocess.run(
        [
            lua(),
            str(here / "rex_action.lua"),
            str(here.parents[2] / "rex/keys.lua"),
            "argv",
            key,
            block,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    login = tmp_path / "login-shell"
    login.write_text(
        "#!/bin/sh\n"
        "export REX_SERVER=wrong REX_HOME=wrong REX_RUNTIME_DIR=wrong\n"
        'export PATH="$(dirname "$0"):/usr/bin:/bin"\n'
        'exec /bin/sh -c "$2" "$3" "$4" "$5" "$6" "$7" "$8"\n'
    )
    helper = tmp_path / "mux-split"
    helper.write_text(
        "#!/bin/sh\n"
        'printf "%s\\n" "$@" "${REX_SERVER-unset}" "${REX_HOME-unset}" "${REX_RUNTIME_DIR-unset}" "$REX_BLOCK"\n'
    )
    for executable in (login, helper):
        executable.chmod(0o700)
    result = subprocess.run(
        captured.stdout.splitlines(),
        env={
            "HOME": str(tmp_path),
            "PATH": "/usr/bin:/bin",
            "SHELL": str(login),
            "REX_SERVER": "wrong",
            "REX_HOME": "wrong",
            **({"REX_RUNTIME_DIR": runtime} if runtime is not None else {}),
            "REX_BLOCK": block,
        },
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.splitlines() == [
        verb,
        "--rex-block",
        block,
        "--rex-session",
        "session:captured",
        "unset",
        "unset",
        runtime if runtime is not None else "unset",
        block,
    ]


def test_rex_reads_a_fresh_route_report_after_an_in_pane_session_switch():
    shell, command = rex_key_shell()
    records = (
        *command,
        "block",
        "call",
        "-b",
        "block:anchor",
        "program_resume_records",
    )
    process = (*command, "block", "call", "-b", "block:anchor", "process")
    shell.outputs[records] = [
        json.dumps({"records": [rex_record("ses_A")]}),
        json.dumps({"records": [rex_record("ses_B")]}),
    ]
    shell.outputs[process] *= 2
    server = rex.RexLocalServer(endpoint=command[3], api_revision=31)
    assert (
        rex.block_state(shell, rex=server, block_id="block:anchor").session.session_id
        == "ses_A"
    )
    assert (
        rex.block_state(shell, rex=server, block_id="block:anchor").session.session_id
        == "ses_B"
    )
    assert [argv for argv, _ in shell.calls] == [records, process, records, process]


def test_an_opencode_script_under_an_interpreter_can_report_its_displayed_route():
    shell, command = rex_key_shell(
        foreground={
            "pid": 69613,
            "name": "bun",
            "path": "/bin/bun",
            "script": "/bin/opencode",
        },
        records=[rex_record(name="bun")],
    )
    server = rex.RexLocalServer(endpoint=command[3], api_revision=31)
    state = rex.block_state(shell, rex=server, block_id="block:anchor")
    assert state.session.session_id == "ses_shown"


def test_bad_native_record_validation_does_not_expose_its_command():
    with pytest.raises(ValidationError) as error:
        rex.RexResumeRecords.model_validate(
            {"records": [rex_record(command=[{"token": "never-log-this"}])]}
        )
    assert "never-log-this" not in str(error.value)


@pytest.mark.parametrize("verb", ["new", "fork"])
@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--rex-block", "block:anchor"],
        ["--rex-session", "session:captured"],
        ["--rex-block", "", "--rex-session", ""],
        ["--terminal", ""],
        ["--terminal", "t1", "--rex-session", "session:captured"],
        [
            "--terminal",
            "t1",
            "--rex-block",
            "block:anchor",
            "--rex-session",
            "session:captured",
        ],
    ],
)
def test_cli_rejects_incomplete_targets_instead_of_using_an_inherited_session(
    verb, args
):
    result = subprocess.run(
        [sys.executable, "-c", "from mux_split.cli import main; main()", verb, *args],
        env={"PATH": "", "OPENCODE_SESSION_ID": "ses_stale", "HC_TERMINAL_ID": "t1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert result.stdout == ""


def test_history_stops_fetching_and_parsing_at_the_boundary():
    opencode = "/usr/local/bin/opencode"
    shell = FakeShell(
        {
            (opencode, "api", "get", "/api/session/ses_parent/message?order=desc"): [
                json.dumps(
                    {
                        "data": [
                            {
                                "type": "assistant",
                                "id": "m2",
                                "content": [
                                    {
                                        "type": "tool",
                                        "state": {
                                            "status": "running",
                                            "input": {"command": "mux-split split"},
                                        },
                                    }
                                ],
                            },
                            {
                                "type": "user",
                                "id": "m1",
                                "text": "Run the split script",
                            },
                            # Older than the boundary, and in no shape OpenCode sends.
                            {"type": "unknown", "id": "m0"},
                        ],
                        "cursor": {"next": "c2"},
                    }
                )
            ],
        }
    )
    messages = opencode_api.history(
        shell, opencode=Path(opencode), session_id="ses_parent"
    )
    prompt = opencode_api.CommandPrompt(body="Run the split script")
    assert opencode_api.fork_boundary(messages, prompt) == "m1"
    assert len(shell.calls) == 1


@pytest.mark.parametrize(
    "environment", [{"hc_terminal_id": "t1"}, {"rex_block": "block:b1"}]
)
def test_split_without_a_boundary_forks_nothing(environment):
    opencode = "/usr/local/bin/opencode"
    shell = FakeShell(
        {
            (opencode, "api", "get", "/api/session/ses_parent/message?order=desc"): [
                json.dumps(
                    {
                        "data": [
                            {
                                "type": "assistant",
                                "id": "m2",
                                "content": [
                                    {
                                        "type": "tool",
                                        "state": {
                                            "status": "running",
                                            "input": {
                                                "command": "cd / && mux-split split"
                                            },
                                        },
                                    }
                                ],
                            },
                            {
                                "type": "user",
                                "id": "m1",
                                "text": "Run the split script",
                            },
                        ],
                        "cursor": {"next": None},
                    }
                )
            ],
        }
    )
    with pytest.raises(RuntimeError, match="on its own"):
        cli.split(
            parent_id="ses_parent",
            pane=TypeAdapter(cli.Pane).validate_python(environment),
            shell=shell,
            opencode=Path(opencode),
            prompt=opencode_api.CommandPrompt(body="Run the split script"),
            out=io.StringIO(),
        )
    assert [argv[1:3] for argv, _ in shell.calls] == [("api", "get")]


def test_in_rex_a_fork_whose_wait_message_fails_is_not_placed():
    opencode = "/usr/local/bin/opencode"
    wait = (
        "You were forked from OpenCode session ses_parent in Rex block block:b1. "
        "Stop and wait for instructions."
    )
    shell = FakeShell(
        {
            (opencode, "api", "get", "/api/session/ses_parent/message?order=desc"): [
                json.dumps(
                    {
                        "data": [
                            {
                                "type": "assistant",
                                "id": "m2",
                                "content": [
                                    {
                                        "type": "tool",
                                        "state": {
                                            "status": "running",
                                            "input": {"command": "mux-split split"},
                                        },
                                    }
                                ],
                            },
                            {
                                "type": "user",
                                "id": "m1",
                                "text": "Run the split script",
                            },
                        ],
                        "cursor": {"next": None},
                    }
                )
            ],
            (
                opencode,
                "api",
                "post",
                "/api/session/ses_parent/fork",
                "--data",
                '{"before": "m1"}',
            ): [
                json.dumps(
                    {
                        "data": {
                            "id": "ses_fork",
                            "location": {"directory": "/work", "project": "p"},
                        }
                    }
                )
            ],
            (
                opencode,
                "api",
                "post",
                "/api/session/ses_fork/prompt",
                "--data",
                json.dumps({"text": wait, "resume": True}),
            ): [subprocess.CompletedProcess([], 1, stdout="", stderr="HTTP 500")],
        }
    )
    out = io.StringIO()
    with pytest.raises(RuntimeError, match="HTTP 500"):
        cli.split(
            parent_id="ses_parent",
            pane=rex.RexPane(rex_block="block:b1"),
            shell=shell,
            opencode=Path(opencode),
            prompt=opencode_api.CommandPrompt(body="Run the split script"),
            out=out,
        )
    # The fork exists, so its ID is reported, but no pane shows it.
    assert out.getvalue() == "Forked OpenCode session: ses_fork\n"
    assert all(argv[0] not in ("hc", "rex") for argv, _ in shell.calls)


def test_in_rex_the_fork_opens_in_a_block_right_of_the_caller():
    opencode = "/usr/local/bin/opencode"
    wait = (
        "You were forked from OpenCode session ses_parent in Rex block block:b1. "
        "Stop and wait for instructions."
    )
    prompt = (opencode, "api", "post", "/api/session/ses_fork/prompt", "--data")
    told_to_wait = (*prompt, json.dumps({"text": wait, "resume": True}))
    # Rex gives the block's ID only once the block is shown, so its ID follows as a
    # message that starts no turn.
    told_its_block = (
        *prompt,
        json.dumps({"text": "You run in Rex block block:new.", "resume": False}),
    )
    rex_split = (
        "rex", "split", "--json", "-b", "block:b1", "--split", "right", "--focus=false", "--keep-open",
        "--cwd", "/work", "--", "opencode", "--session", "ses_fork",
    )  # fmt: skip
    shell = FakeShell(
        {
            (opencode, "api", "get", "/api/session/ses_parent/message?order=desc"): [
                json.dumps(
                    {
                        "data": [
                            {
                                "type": "assistant",
                                "id": "m2",
                                "content": [
                                    {
                                        "type": "tool",
                                        "state": {
                                            "status": "running",
                                            "input": {"command": "mux-split split"},
                                        },
                                    }
                                ],
                            },
                            {
                                "type": "user",
                                "id": "m1",
                                "text": "Run the split script",
                            },
                        ],
                        "cursor": {"next": None},
                    }
                )
            ],
            (
                opencode,
                "api",
                "post",
                "/api/session/ses_parent/fork",
                "--data",
                '{"before": "m1"}',
            ): [
                json.dumps(
                    {
                        "data": {
                            "id": "ses_fork",
                            "location": {"directory": "/work", "project": "p"},
                        }
                    }
                )
            ],
            told_to_wait: [json.dumps({"data": {}})],
            told_its_block: [json.dumps({"data": {}})],
            rex_split: [json.dumps({"block_ids": ["block:new"], "window_id": None})],
            ("rex", "block", "inspect", "block:b1", "--json"): [
                json.dumps(
                    {"block": {"block_id": "block:b1", "window_id": "window:w2"}}
                )
            ],
            ("rex", "session", "inspect", "block:b1", "--json"): [
                json.dumps(
                    {
                        "label": "dotfiles",
                        "windows": [
                            {"window_id": "window:w1", "label": "Shell"},
                            {"window_id": "window:w2", "label": "Agents"},
                        ],
                    }
                )
            ],
        }
    )

    placement = cli.split(
        parent_id="ses_parent",
        pane=rex.RexPane(rex_block="block:b1"),
        shell=shell,
        opencode=Path(opencode),
        prompt=opencode_api.CommandPrompt(body="Run the split script"),
        out=io.StringIO(),
    )

    commands = [argv for argv, _ in shell.calls]
    assert commands.index(told_to_wait) + 1 == commands.index(rex_split)
    assert commands.index(rex_split) + 1 == commands.index(told_its_block)
    assert all(argv[0] != "hc" for argv in commands)
    assert str(placement) == "Placed block:new right of block:b1 in dotfiles / Agents"


# --- Herdr's layout -----------------------------------------------------------------


def test_in_herdr_a_pane_in_a_column_becomes_a_row_with_the_fork():
    layout = {
        "theme": "kept",
        "spaces": [
            {
                "tabs": [
                    {
                        "root": {
                            "type": "column",
                            "children": [
                                {"type": "block", "content": {"terminal": "t0"}},
                                {
                                    "type": "block",
                                    "content": {"terminal": "t1"},
                                    "size": {"weight": 3},
                                },
                            ],
                        }
                    }
                ]
            }
        ],
    }
    shell = FakeShell(
        {
            ("hc", "connect"): [
                '{"id": 0, "result": {}}\n'
                + json.dumps({"id": 1, "result": {"value": layout, "version": 1}}),
                '{"id": 0, "result": {}}\n{"id": 1, "result": {}}',
            ],
        }
    )

    herdr.show_in_herdr_layout(
        shell, pane=herdr.HerdrPane(hc_terminal_id="t1"), new="t2"
    )

    written = json.loads(shell.calls[1][1].splitlines()[1])["params"]["value"]
    assert written["theme"] == "kept"
    above, row = written["spaces"][0]["tabs"][0]["root"]["children"]
    assert above == {"type": "block", "content": {"terminal": "t0"}}
    assert row["type"] == "row"
    assert row["size"] == {"weight": 3}
    caller, fork = row["children"]
    assert caller == {"type": "block", "content": {"terminal": "t1"}}
    assert fork["content"] == {"terminal": "t2"}


def test_in_herdr_a_pane_in_a_row_shares_its_width_with_the_fork():
    layout = {
        "spaces": [
            {
                "tabs": [
                    {
                        "root": {
                            "type": "row",
                            "children": [
                                {"type": "block", "content": {"terminal": "t1"}},
                                {"type": "block", "content": {"terminal": "t3"}},
                            ],
                        }
                    }
                ]
            }
        ]
    }
    shell = FakeShell(
        {
            ("hc", "connect"): [
                '{"id": 0, "result": {}}\n'
                + json.dumps({"id": 1, "result": {"value": layout, "version": 1}}),
                '{"id": 0, "result": {}}\n{"id": 1, "result": {}}',
            ],
        }
    )

    herdr.show_in_herdr_layout(
        shell, pane=herdr.HerdrPane(hc_terminal_id="t1"), new="t2"
    )

    written = json.loads(shell.calls[1][1].splitlines()[1])["params"]["value"]
    caller, fork, right = written["spaces"][0]["tabs"][0]["root"]["children"]
    assert caller == {
        "type": "block",
        "content": {"terminal": "t1"},
        "size": {"weight": 0.5},
    }
    assert fork["content"] == {"terminal": "t2"}
    assert fork["size"] == {"weight": 0.5}
    assert right == {"type": "block", "content": {"terminal": "t3"}}


def test_in_herdr_the_only_pane_in_a_tab_becomes_a_row_with_the_fork():
    layout = {
        "spaces": [
            {"tabs": [{"root": {"type": "block", "content": {"terminal": "t1"}}}]}
        ]
    }
    shell = FakeShell(
        {
            ("hc", "connect"): [
                '{"id": 0, "result": {}}\n'
                + json.dumps({"id": 1, "result": {"value": layout, "version": 1}}),
                '{"id": 0, "result": {}}\n{"id": 1, "result": {}}',
            ],
        }
    )

    herdr.show_in_herdr_layout(
        shell, pane=herdr.HerdrPane(hc_terminal_id="t1"), new="t2"
    )

    root = json.loads(shell.calls[1][1].splitlines()[1])["params"]["value"]["spaces"][
        0
    ]["tabs"][0]["root"]
    assert root["type"] == "row"
    caller, fork = root["children"]
    assert caller == {"type": "block", "content": {"terminal": "t1"}}
    assert fork["content"] == {"terminal": "t2"}


def test_in_herdr_a_conflicting_write_is_retried_on_the_new_version():
    layout = {
        "spaces": [
            {"tabs": [{"root": {"type": "block", "content": {"terminal": "t1"}}}]}
        ]
    }
    shell = FakeShell(
        {
            ("hc", "connect"): [
                '{"id": 0, "result": {}}\n'
                + json.dumps({"id": 1, "result": {"value": layout, "version": 1}}),
                '{"id": 0, "result": {}}\n{"id": 1, "error": {"code": 1, "data": {"kind": "conflict"}}}',
                '{"id": 0, "result": {}}\n'
                + json.dumps({"id": 1, "result": {"value": layout, "version": 2}}),
                '{"id": 0, "result": {}}\n{"id": 1, "result": {}}',
            ],
        }
    )

    herdr.show_in_herdr_layout(
        shell, pane=herdr.HerdrPane(hc_terminal_id="t1"), new="t2"
    )

    requests = [json.loads(input.splitlines()[1]) for _, input in shell.calls]
    assert [r["method"] for r in requests] == [
        "doc.get",
        "doc.set",
        "doc.get",
        "doc.set",
    ]
    assert [r["params"]["version"] for r in requests if r["method"] == "doc.set"] == [
        1,
        2,
    ]


@pytest.mark.parametrize(
    ("admitted", "error"),
    [
        # The message is admitted, but t1 has no pane to place the fork beside.
        (json.dumps({"data": {}}), "no pane in the app"),
        # OpenCode refuses the message, so the terminal is never shown.
        (subprocess.CompletedProcess([], 1, stdout="", stderr="HTTP 500"), "HTTP 500"),
    ],
)
def test_in_herdr_a_terminal_the_layout_does_not_show_is_ended(admitted, error):
    opencode = "/usr/local/bin/opencode"
    wait = (
        "You were forked from OpenCode session ses_parent in Herdr terminal t1. "
        "You run in Herdr terminal t2. Stop and wait for instructions."
    )
    layout = {
        "spaces": [
            {"tabs": [{"root": {"type": "block", "content": {"terminal": "t9"}}}]}
        ]
    }
    shell = FakeShell(
        {
            (
                "hc",
                "run",
                "--json",
                "--bg",
                "--keep",
                "--no-parent",
                "--cwd",
                "/work",
                "--",
                "opencode",
                "--session",
                "ses_fork",
            ): [json.dumps({"address": "t2"})],
            (
                opencode,
                "api",
                "post",
                "/api/session/ses_fork/prompt",
                "--data",
                json.dumps({"text": wait, "resume": True}),
            ): [admitted],
            ("hc", "connect"): [
                '{"id": 0, "result": {}}\n'
                + json.dumps({"id": 1, "result": {"value": layout, "version": 1}})
            ],
            ("hc", "kill", "t2"): [""],
            ("hc", "rm", "t2"): [""],
        }
    )
    fork = apps.Fork.model_validate(
        {"id": "ses_fork", "location": {"directory": "/work"}}
    )

    with pytest.raises(RuntimeError, match=error):
        cli.fork_into_herdr(
            shell,
            pane=herdr.HerdrPane(hc_terminal_id="t1"),
            fork=fork,
            source=apps.ForkableOpenCode(
                session_id="ses_parent", auto=False, remote=None
            ),
            opencode=Path(opencode),
        )

    assert [argv for argv, _ in shell.calls[-2:]] == [
        ("hc", "kill", "t2"),
        ("hc", "rm", "t2"),
    ]


# --- Herdr keys: what a terminal shows, and placement -------------------------------------


def saved_terminals(tmp_path, terminal):
    """herdr-core's terminals.json with one terminal, plus another that is not t1."""
    path = tmp_path / "terminals.json"
    other = {"address": "t9", "resume": {"words": {}}}
    path.write_text(json.dumps({"terminals": {"9": other, "1": terminal}}))
    return path


def record(pid, argv, offset, ancestors=()):
    if isinstance(argv, str):
        argv = ["opencode", "--session", argv]
    return {
        "time": 1,
        "offset": offset,
        "record": {
            "owner": {"pid": pid, "start": pid * 10},
            "ancestors": [{"pid": a, "start": a * 10} for a in ancestors],
            "argv": argv,
            "reported_cwd": "/reported",
            "owner_cwd": "/work",
            "gone_since": None,
        },
    }


def live_terminal(pid, argv, name=None, cwd="/work/foreground"):
    foreground = {
        "pid": pid,
        "name": name or Path(argv[0]).name,
        "argv": argv,
        "cwd": cwd,
    }
    return FakeShell(
        {("hc", "get", "--json", "t1"): [json.dumps({"foreground": foreground})]}
    )


# The osc7577 agy wrapper leads its job, so herdr-core reports it as the foreground.
AGY_WRAPPER = [
    "node",
    "/me/dotfiles/bin/osc7577/plugins/agy/bin/../runtime/agy",
]


def state_of(tmp_path, terminal, shell):
    file = saved_terminals(tmp_path, terminal)
    return herdr.terminal_state(shell, terminal="t1", terminals_file=file)


def test_the_terminal_shows_the_session_opencode_last_reported(tmp_path):
    # Started on ses_a and switched to ses_b in the TUI: the report wins.
    words = {"100": record(100, "ses_b", offset=20)}
    shell = live_terminal(100, ["/bin/opencode", "-s", "ses_a"])

    state = state_of(tmp_path, {"address": "t1", "resume": {"words": words}}, shell)
    assert state.session.session_id == "ses_b"


def test_an_opencode_started_inside_another_does_not_take_its_place(tmp_path):
    # OpenCode 200 runs in a shell inside OpenCode 100, and reported later.
    words = {
        "100": record(100, "ses_outer", offset=10),
        "200": record(200, "ses_inner", offset=30, ancestors=(150, 100)),
    }
    shell = live_terminal(100, ["/bin/opencode"])

    state = state_of(tmp_path, {"address": "t1", "resume": {"words": words}}, shell)
    assert state.session.session_id == "ses_outer"


def test_opencode_run_under_a_wrapper_shows_its_session(tmp_path):
    # `zsh -lc 'opencode; :'`: the wrapper 150 leads the foreground job, under shell 90.
    resume = {
        "root": {"pid": 90, "start": 900},
        "words": {"100": record(100, "ses_a", offset=10, ancestors=(150, 90))},
    }
    shell = live_terminal(150, ["zsh", "-lc", "opencode; :"])

    assert (
        state_of(
            tmp_path, {"address": "t1", "resume": resume}, shell
        ).session.session_id
        == "ses_a"
    )


def test_agy_reported_by_its_wrapper_shows_its_conversation(tmp_path):
    argv = ["agy", "--model", "m", "-sandbox", "--conversation", "c1"]
    resume = {
        "root": {"pid": 100, "start": 1000},
        "words": {"100": record(100, argv, offset=10)},
    }
    shell = live_terminal(100, AGY_WRAPPER)

    state = state_of(tmp_path, {"address": "t1", "resume": resume}, shell)
    assert state.new() == apps.Launch(
        cwd=Path("/reported"), argv=("agy", "--model", "m", "-sandbox")
    )
    assert state.forkable() == apps.ForkableAgy(
        conversation_id="c1", flags=("--model", "m", "-sandbox"), cwd=Path("/reported")
    )


@pytest.mark.parametrize(
    ("words", "foreground", "launch", "refusal"),
    [
        # OpenCode crashed, so its report stayed; the terminal's shell runs again.
        (
            {"100": record(100, "ses_old", offset=10, ancestors=(90,))},
            (90, ["zsh", "-l"]),
            (),
            "zsh is not opencode or agy",
        ),
        # OpenCode quit and cleared its report; the shell runs.
        (
            {"100": {"time": 1, "offset": 10, "record": None}},
            (90, ["zsh", "-l"]),
            (),
            "zsh is not opencode or agy",
        ),
        # A report from an OpenCode that is no longer what runs there.
        (
            {"100": record(100, "ses_old", offset=10)},
            (300, ["/bin/opencode"]),
            ("opencode",),
            "opencode has no active session",
        ),
        # agy on its home screen: the wrapper cleared its report.
        (
            {"100": {"time": 1, "offset": 10, "record": None}},
            (100, AGY_WRAPPER),
            ("agy",),
            "agy has no active session",
        ),
        # A program without a driver that reports for itself.
        (
            {"100": record(100, ["zed", "--project", "p"], offset=10)},
            (100, ["zed"]),
            (),
            "zed is not opencode or agy",
        ),
        ({}, (100, ["nvim", "notes.md"]), (), "nvim is not opencode or agy"),
    ],
)
def test_without_a_live_app_report_new_opens_the_app_or_a_shell_and_fork_refuses(
    tmp_path, words, foreground, launch, refusal
):
    resume = {"root": {"pid": 90, "start": 900}, "words": words}
    state = state_of(
        tmp_path, {"address": "t1", "resume": resume}, live_terminal(*foreground)
    )

    assert state.new() == apps.Launch(cwd=Path("/work/foreground"), argv=launch)
    with pytest.raises(apps.ForkRefused, match=refusal):
        state.forkable()


@pytest.mark.parametrize(
    ("argv", "launch"),
    [
        # Without reports, the launch command's session does not count.
        (["/home/me/.local/bin/opencode", "-s", "ses_a"], ("opencode",)),
        (AGY_WRAPPER, ("agy",)),
        (["ssh", "-s", "subsystem"], ()),
    ],
)
def test_a_terminal_without_reports_is_read_from_its_foreground(tmp_path, argv, launch):
    state = state_of(tmp_path, {"address": "t1"}, live_terminal(100, argv))
    assert state.new() == apps.Launch(cwd=Path("/work/foreground"), argv=launch)
    with pytest.raises(apps.ForkRefused):
        state.forkable()


@pytest.mark.parametrize(
    "argv",
    [
        ["opencode", "--session"],
        ["opencode", "--session", "ses_a", "--bogus"],
        ["agy", "--model", "m"],
        ["agy", "--conversation", "c1", "--conversation", "c2"],
    ],
)
def test_a_malformed_app_report_is_invalid(tmp_path, argv):
    words = {"100": record(100, argv, offset=10)}
    with pytest.raises(ValueError):
        state_of(
            tmp_path,
            {"address": "t1", "resume": {"words": words}},
            live_terminal(100, argv),
        )


def herdr_key_shell(foreground_argv, words, *, run, layout):
    shell = FakeShell(
        {
            ("hc", "get", "--json", "t1"): [
                json.dumps(
                    {
                        "foreground": {
                            "pid": 100,
                            "name": Path(foreground_argv[0]).name,
                            "argv": foreground_argv,
                            "cwd": "/work/foreground",
                        }
                    }
                ),
                json.dumps({"labels": {"where": "space / tab"}}),
            ],
            run: [json.dumps({"address": "t2"})],
            ("hc", "connect"): [
                '{"id": 0, "result": {}}\n'
                + json.dumps({"id": 1, "result": {"value": layout, "version": 1}}),
                '{"id": 0, "result": {}}\n{"id": 1, "result": {}}',
            ],
        }
    )
    return shell


@pytest.mark.parametrize(
    ("foreground", "words", "launch"),
    [
        (
            ["opencode"],
            {
                "100": record(
                    100, ["opencode", "--auto", "--session", "ses_a"], offset=10
                )
            },
            ["--cwd", "/reported", "--", "opencode", "--auto"],
        ),
        (AGY_WRAPPER, {}, ["--cwd", "/work/foreground", "--", "agy"]),
        # A shell gets a shell: hc runs the machine's own when given no program.
        (["zsh"], {}, ["--cwd", "/work/foreground"]),
    ],
)
def test_herdr_new_starts_the_launch_right_of_the_pane_for_the_app_to_focus(
    tmp_path, foreground, words, launch
):
    layout = {
        "spaces": [
            {"tabs": [{"root": {"type": "block", "content": {"terminal": "t1"}}}]}
        ]
    }
    run = ("hc", "run", "--json", "--bg", "--keep", "--no-parent", *launch)
    shell = herdr_key_shell(foreground, words, run=run, layout=layout)
    file = saved_terminals(tmp_path, {"address": "t1", "resume": {"words": words}})

    placement = cli.new_in_herdr(
        shell, pane=herdr.HerdrPane(hc_terminal_id="t1"), terminals_file=file
    )

    assert placement == apps.Placement(
        new="t2", anchor="t1", where="space / tab", focus=True
    )
    assert run in [argv for argv, _ in shell.calls]


def test_herdr_fork_refuses_before_any_change(tmp_path):
    words = {
        "100": record(
            100, ["opencode", "--standalone", "--session", "ses_a"], offset=10
        )
    }
    file = saved_terminals(tmp_path, {"address": "t1", "resume": {"words": words}})
    shell = live_terminal(100, ["opencode"])
    out = io.StringIO()

    with pytest.raises(apps.ForkRefused, match="standalone"):
        cli.fork_in_herdr(
            shell,
            pane=herdr.HerdrPane(hc_terminal_id="t1"),
            which=which_finds(opencode="/bin/opencode"),
            terminals_file=file,
            out=out,
        )
    assert [argv for argv, _ in shell.calls] == [("hc", "get", "--json", "t1")]
    assert out.getvalue() == ""


@pytest.mark.parametrize("server", [None, "http://host:1234/"])
def test_a_terminal_forks_all_of_its_session_right_of_its_pane(tmp_path, server):
    opencode = "/usr/local/bin/opencode"
    connection = ["--server", server] if server else []
    argv = ["opencode", "--auto", *connection, "--session", "ses_parent"]
    words = {"100": record(100, argv, offset=10)}
    file = saved_terminals(tmp_path, {"address": "t1", "resume": {"words": words}})
    layout = {
        "spaces": [
            {"tabs": [{"root": {"type": "block", "content": {"terminal": "t1"}}}]}
        ]
    }
    wait = (
        "You were forked from OpenCode session ses_parent in Herdr terminal t1. "
        "You run in Herdr terminal t2. Stop and wait for instructions."
    )
    run = (
        # A remote server's session directory may be on another machine.
        "hc", "run", "--json", "--bg", "--keep", "--no-parent",
        "--cwd", "/reported" if server else "/work",
        "--", "opencode", "--auto", *connection, "--session", "ses_fork",
    )  # fmt: skip
    shell = herdr_key_shell(["/bin/opencode"], words, run=run, layout=layout)
    api = (opencode, *connection, "api", "post")
    shell.outputs.update(
        {
            (*api, "/api/session/ses_parent/fork", "--data", "{}"): [
                json.dumps(
                    {"data": {"id": "ses_fork", "location": {"directory": "/work"}}}
                )
            ],
            (
                *api,
                "/api/session/ses_fork/prompt",
                "--data",
                json.dumps({"text": wait, "resume": True}),
            ): [json.dumps({"data": {}})],
        }
    )
    out = io.StringIO()

    placement = cli.fork_in_herdr(
        shell,
        pane=herdr.HerdrPane(hc_terminal_id="t1"),
        which=which_finds(opencode=opencode),
        terminals_file=file,
        out=out,
    )

    assert out.getvalue() == "Forked OpenCode session: ses_fork\n"
    assert placement == apps.Placement(
        new="t2", anchor="t1", where="space / tab", focus=False
    )


# --- agy: forking through ACP ------------------------------------------------------------


def acp_result(id, result):
    return json.dumps({"jsonrpc": "2.0", "id": id, "result": result})


def acp_error(id, message):
    return json.dumps(
        {"jsonrpc": "2.0", "id": id, "error": {"code": -32000, "message": message}}
    )


def agy_path():
    return "/me/bin/agy"


def initialized():
    """agy acp's reply to initialize, with session/fork among its capabilities."""
    return acp_result(
        0,
        {
            "protocolVersion": 1,
            "agentCapabilities": {"sessionCapabilities": {"resume": {}, "fork": {}}},
        },
    )


def agy_source():
    return apps.ForkableAgy(
        conversation_id="c1", flags=("-model", "m"), cwd=Path("/reported")
    )


def fork_request():
    """The session/fork request for agy_source()."""
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "session/fork",
        "params": {"sessionId": "c1", "cwd": "/reported", "mcpServers": []},
    }


def acp_shell(channel):
    return FakeShell({}, {((agy_path(), "acp"), Path("/reported")): channel})


def test_agy_forks_the_conversation_after_checking_acp_can():
    channel = FakeChannel(
        initialized(),
        # The agent's own notifications and requests are not replies, even with an
        # id this client also uses.
        json.dumps({"jsonrpc": "2.0", "method": "session/update", "params": {}}),
        json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": "fs/read_text_file", "params": {}}
        ),
        acp_result(1, {"sessionId": "c2"}),
    )
    fork = agy.fork_conversation(
        acp_shell(channel), agy=Path(agy_path()), source=agy_source()
    )

    assert fork == "c2"
    assert channel.sent == [
        {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "initialize",
            "params": {"protocolVersion": 1, "clientCapabilities": {}},
        },
        fork_request(),
    ]
    assert channel.closed


def test_agy_without_session_fork_is_refused_before_forking():
    channel = FakeChannel(
        acp_result(0, {"agentCapabilities": {"sessionCapabilities": {"resume": {}}}})
    )
    with pytest.raises(apps.ForkRefused, match="session/fork"):
        agy.fork_conversation(
            acp_shell(channel), agy=Path(agy_path()), source=agy_source()
        )
    assert [request["method"] for request in channel.sent] == ["initialize"]
    assert channel.closed


@pytest.mark.parametrize(
    ("replies", "error", "match", "sent"),
    [
        ([acp_error(0, "Unsupported protocol")], RuntimeError, "initialize: Unsup", 1),
        (
            [initialized(), acp_error(1, "Session not found: c1")],
            RuntimeError,
            "session/fork: Session not found",
            2,
        ),
        ([initialized(), acp_result(1, {"id": "c2"})], ValueError, "sessionId", 2),
        ([initialized(), "not json"], ValueError, "Expecting value", 2),
        ([initialized()], TimeoutError, "session/fork", 2),
        ([initialized(), EOFError()], RuntimeError, "exited before replying", 2),
    ],
)
def test_an_agy_fork_that_fails_releases_agy_acp(replies, error, match, sent):
    channel = FakeChannel(*replies)
    with pytest.raises(error, match=match):
        agy.fork_conversation(
            acp_shell(channel), agy=Path(agy_path()), source=agy_source()
        )
    assert len(channel.sent) == sent
    assert channel.closed


def test_a_program_opened_from_the_shell_is_spoken_to_a_line_at_a_time(tmp_path):
    echo = "import sys\nfor line in sys.stdin:\n    print(line.strip().upper(), flush=True)"
    with shell.SubprocessShell().open([sys.executable, "-c", echo], cwd=tmp_path) as c:
        c.send("hello")
        assert c.receive(timeout=10) == "HELLO"
    # Its stdin closed, so it exited and its output ended.
    with pytest.raises(EOFError):
        c.receive(timeout=0)


def test_a_program_that_does_not_exit_is_killed_and_reaped(tmp_path):
    # Says its pid, then ignores both stdin's end and SIGTERM.
    stuck = (
        "import os, signal, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "print(os.getpid(), flush=True)\n"
        "time.sleep(60)"
    )
    shell_client = shell.SubprocessShell(close_timeout=0.2)
    argv = [sys.executable, "-c", stuck]
    with pytest.raises(TimeoutError), shell_client.open(argv, cwd=tmp_path) as c:
        pid = int(c.receive(timeout=10))
        c.receive(timeout=0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    with pytest.raises(EOFError):
        c.receive(timeout=0)


def agy_rex_shell(*command):
    shell, rex = rex_key_shell(
        records=[agy_record(*command)], foreground=AGY_FOREGROUND
    )
    channel = FakeChannel(initialized(), acp_result(1, {"sessionId": "c2"}))
    shell.channels[((agy_path(), "acp"), Path("/reported"))] = channel
    return shell, rex, channel


def test_rex_fork_forks_the_agy_conversation_into_a_block_right_of_it():
    shell, rex, channel = agy_rex_shell(
        "-model", "m", "--sandbox", "--conversation", "c1"
    )
    split_call = rex_split(
        rex,
        "--keep-open",
        "--cwd",
        "/reported",
        "--",
        "agy", "-model", "m", "--sandbox", "--conversation", "c2",
        focus=False,
    )  # fmt: skip
    shell.outputs[split_call] = ['{"block_ids":["block:new"]}']
    out = io.StringIO()

    placement = cli.fork_in_rex(
        shell,
        block_id="block:anchor",
        session_id="session:captured",
        # opencode is not needed to fork agy.
        which=which_finds(agy=agy_path()),
        out=out,
    )

    assert placement == apps.Placement(
        new="block:new", anchor="block:anchor", where="profile / Agents", focus=False
    )
    assert out.getvalue() == "Forked agy conversation: c2\n"
    assert channel.sent[1] == fork_request()
    assert channel.closed
    calls = [argv for argv, _ in shell.calls]
    assert calls.index((agy_path(), "acp")) < calls.index(split_call)


def test_rex_agy_fork_reports_the_existing_fork_if_placement_fails():
    shell, rex, _ = agy_rex_shell("--conversation", "c1")
    split_call = rex_split(
        rex, "--keep-open", "--cwd", "/reported", "--", "agy", "--conversation", "c2",
        focus=False,
    )  # fmt: skip
    shell.outputs[split_call] = [
        subprocess.CompletedProcess([], 1, stdout="", stderr="split refused")
    ]
    out = io.StringIO()
    with pytest.raises(RuntimeError, match="split refused"):
        cli.fork_in_rex(
            shell,
            block_id="block:anchor",
            session_id="session:captured",
            which=which_finds(agy=agy_path()),
            out=out,
        )
    assert out.getvalue() == "Forked agy conversation: c2\n"


def test_rex_fork_without_the_shown_app_on_path_changes_nothing():
    shell, _, channel = agy_rex_shell("--conversation", "c1")
    with pytest.raises(RuntimeError, match="agy is not on PATH"):
        cli.fork_in_rex(
            shell,
            block_id="block:anchor",
            session_id="session:captured",
            which=which_finds(opencode="/me/bin/opencode"),
            out=io.StringIO(),
        )
    assert channel.sent == []
    assert rex_unchanged(shell)


def test_herdr_fork_forks_the_agy_conversation_right_of_its_pane(tmp_path):
    argv = ["agy", "-model", "m", "--conversation", "c1"]
    words = {"100": record(100, argv, offset=10)}
    file = saved_terminals(tmp_path, {"address": "t1", "resume": {"words": words}})
    layout = {
        "spaces": [
            {"tabs": [{"root": {"type": "block", "content": {"terminal": "t1"}}}]}
        ]
    }
    run = (
        "hc", "run", "--json", "--bg", "--keep", "--no-parent", "--cwd", "/reported",
        "--", "agy", "-model", "m", "--conversation", "c2",
    )  # fmt: skip
    shell = herdr_key_shell(AGY_WRAPPER, words, run=run, layout=layout)
    channel = FakeChannel(initialized(), acp_result(1, {"sessionId": "c2"}))
    shell.channels[((agy_path(), "acp"), Path("/reported"))] = channel
    out = io.StringIO()

    placement = cli.fork_in_herdr(
        shell,
        pane=herdr.HerdrPane(hc_terminal_id="t1"),
        which=which_finds(agy=agy_path()),
        terminals_file=file,
        out=out,
    )

    assert placement == apps.Placement(
        new="t2", anchor="t1", where="space / tab", focus=False
    )
    assert out.getvalue() == "Forked agy conversation: c2\n"
    assert channel.closed
    calls = [argv for argv, _ in shell.calls]
    assert calls.index((agy_path(), "acp")) < calls.index(run)
    # Shown by the layout edit, and nothing is said to the fork.
    assert calls.count(("hc", "connect")) == 2


def test_herdr_fork_refuses_a_remote_agent_before_any_change(tmp_path):
    argv = ["agy", "--remote-agent", "--conversation", "c1"]
    words = {"100": record(100, argv, offset=10)}
    file = saved_terminals(tmp_path, {"address": "t1", "resume": {"words": words}})
    shell = live_terminal(100, AGY_WRAPPER)
    out = io.StringIO()

    with pytest.raises(apps.ForkRefused, match="remote-agent"):
        cli.fork_in_herdr(
            shell,
            pane=herdr.HerdrPane(hc_terminal_id="t1"),
            which=which_finds(agy=agy_path()),
            terminals_file=file,
            out=out,
        )
    assert [argv for argv, _ in shell.calls] == [("hc", "get", "--json", "t1")]
    assert out.getvalue() == ""
