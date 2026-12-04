import io
import json
import subprocess
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from opencode_split import split


class FakeShell:
    """A ShellClient that answers each command with its queued outputs, in order, and
    records every call with its input. A queued string is a successful run's output."""

    def __init__(
        self,
        outputs: dict[tuple[str, ...], list[str | subprocess.CompletedProcess[str]]],
    ) -> None:
        self.outputs = outputs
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


# --- Where the fork ends ----------------------------------------------------------------


def test_boundary_is_the_split_message_of_the_running_call():
    messages = [
        split.AssistantMessage(
            type="assistant",
            id="m4",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Running(
                        status="running", input={"command": "opencode-split"}
                    ),
                )
            ],
        ),
        split.UserMessage(type="user", id="m3", text="Run the split script"),
        split.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Finished(status="completed", input={"command": "ls"}),
                )
            ],
        ),
        split.UserMessage(type="user", id="m1", text="earlier work"),
    ]
    prompt = split.CommandPrompt(body="Run the split script")
    assert split.fork_boundary(messages, prompt) == "m3"


def test_user_input_after_split_is_not_the_boundary():
    # Typed while the agent worked, and delivered between /split and its call.
    messages = [
        split.UserMessage(type="user", id="m6", text="typed while the script runs"),
        split.AssistantMessage(
            type="assistant",
            id="m5",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Running(
                        status="running",
                        input={"command": "~/.local/bin/opencode-split"},
                    ),
                )
            ],
        ),
        split.AssistantMessage(
            type="assistant",
            id="m4",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Finished(
                        status="completed", input={"command": "git status"}
                    ),
                )
            ],
        ),
        split.OtherMessage(type="idle", id="m3b"),
        split.UserMessage(type="user", id="m3", text="unrelated follow-up"),
        split.UserMessage(type="user", id="m2", text="Run the split script"),
        split.UserMessage(type="user", id="m1", text="earlier work"),
    ]
    prompt = split.CommandPrompt(body="Run the split script")
    assert split.fork_boundary(messages, prompt) == "m2"


def test_an_earlier_split_does_not_take_the_place_of_this_one():
    messages = [
        split.AssistantMessage(
            type="assistant",
            id="m5",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Running(
                        status="running", input={"command": "opencode-split"}
                    ),
                )
            ],
        ),
        split.UserMessage(type="user", id="m4", text="Run the split script"),
        split.UserMessage(type="user", id="m3", text="more work"),
        split.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Finished(
                        status="completed", input={"command": "opencode-split"}
                    ),
                )
            ],
        ),
        split.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = split.CommandPrompt(body="Run the split script")
    assert split.fork_boundary(messages, prompt) == "m4"


def test_a_split_message_already_used_by_a_run_is_refused():
    # The agent ran the script again without a new /split: the nearest /split message
    # belongs to the earlier run, and forking before it would drop the work since.
    messages = [
        split.AssistantMessage(
            type="assistant",
            id="m4",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Running(
                        status="running", input={"command": "opencode-split"}
                    ),
                )
            ],
        ),
        split.UserMessage(type="user", id="m3", text="split again please"),
        split.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Finished(
                        status="completed", input={"command": "opencode-split"}
                    ),
                )
            ],
        ),
        split.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = split.CommandPrompt(body="Run the split script")
    with pytest.raises(RuntimeError, match="earlier opencode-split run"):
        split.fork_boundary(messages, prompt)


def test_a_call_still_streaming_counts_as_a_run():
    messages = [
        split.AssistantMessage(
            type="assistant",
            id="m3",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Running(
                        status="running", input={"command": "opencode-split"}
                    ),
                )
            ],
        ),
        split.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Streaming(
                        status="streaming", input='{"command": "opencode-split'
                    ),
                )
            ],
        ),
        split.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = split.CommandPrompt(body="Run the split script")
    with pytest.raises(RuntimeError, match="earlier opencode-split run"):
        split.fork_boundary(messages, prompt)


@pytest.mark.parametrize(
    "state",
    [
        {"status": "streaming", "input": '{"command": "opencode-split"}'},
        {"status": "completed", "input": {"command": "opencode-split"}},
        {"status": "error", "input": {"command": "opencode-split"}},
    ],
)
def test_a_call_that_is_not_running_is_not_this_run(state):
    messages = [
        split.AssistantMessage(
            type="assistant",
            id="m2",
            content=[split.ToolPart.model_validate({"type": "tool", "state": state})],
        ),
        split.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = split.CommandPrompt(body="Run the split script")
    with pytest.raises(RuntimeError, match="no running opencode-split call"):
        split.fork_boundary(messages, prompt)


def test_without_a_split_message_there_is_no_boundary():
    messages = [
        split.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Running(
                        status="running", input={"command": "opencode-split"}
                    ),
                )
            ],
        ),
        split.UserMessage(type="user", id="m1", text="run opencode-split for me"),
    ]
    prompt = split.CommandPrompt(body="Run the split script")
    with pytest.raises(RuntimeError, match="no /split message"):
        split.fork_boundary(messages, prompt)


def test_two_calls_in_one_step_are_ambiguous():
    messages = [
        split.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Running(
                        status="running", input={"command": "opencode-split"}
                    ),
                ),
                split.ToolPart(
                    type="tool",
                    state=split.Running(
                        status="running", input={"command": "opencode-split"}
                    ),
                ),
            ],
        ),
        split.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = split.CommandPrompt(body="Run the split script")
    with pytest.raises(RuntimeError, match="more than one"):
        split.fork_boundary(messages, prompt)


def test_looking_at_the_script_is_not_a_run():
    messages = [
        # In the same step as the run, too.
        split.AssistantMessage(
            type="assistant",
            id="m3",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Running(
                        status="running", input={"command": "command -v opencode-split"}
                    ),
                ),
                split.ToolPart(
                    type="tool",
                    state=split.Running(
                        status="running", input={"command": "opencode-split"}
                    ),
                ),
            ],
        ),
        split.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Finished(
                        status="completed",
                        input={"command": 'sed -n 1,5p "$(command -v opencode-split)"'},
                    ),
                ),
                split.ToolPart(
                    type="tool",
                    state=split.Finished(
                        status="completed",
                        input={"command": "cat ~/.local/bin/opencode-split"},
                    ),
                ),
            ],
        ),
        split.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = split.CommandPrompt(body="Run the split script")
    assert split.fork_boundary(messages, prompt) == "m1"


@pytest.mark.parametrize(
    "command",
    [
        "opencode-split",
        "~/.local/bin/opencode-split",
        "/Users/me/.local/bin/opencode-split",
        "command opencode-split",
        "opencode-split\n",
    ],
)
def test_an_earlier_run_in_the_supported_shape_counts(command):
    messages = [
        split.AssistantMessage(
            type="assistant",
            id="m3",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Running(
                        status="running", input={"command": "opencode-split"}
                    ),
                )
            ],
        ),
        split.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Finished(
                        status="completed", input={"command": command}
                    ),
                )
            ],
        ),
        split.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = split.CommandPrompt(body="Run the split script")
    with pytest.raises(RuntimeError, match="earlier opencode-split run"):
        split.fork_boundary(messages, prompt)


# Name the script without running it as /split asks; compound commands are not supported.
@pytest.mark.parametrize(
    "command",
    [
        "opencode-split --help",
        "cat <<'EOF'\nopencode-split\nEOF",
        "cd /work && opencode-split",
        "command -v opencode-split",
    ],
)
def test_other_commands_naming_the_script_are_not_earlier_runs(command):
    messages = [
        split.AssistantMessage(
            type="assistant",
            id="m3",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Running(
                        status="running", input={"command": "opencode-split"}
                    ),
                )
            ],
        ),
        split.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Finished(
                        status="completed", input={"command": command}
                    ),
                )
            ],
        ),
        split.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = split.CommandPrompt(body="Run the split script")
    assert split.fork_boundary(messages, prompt) == "m1"


@pytest.mark.parametrize(
    "command",
    [
        "opencode-split",
        "~/.local/bin/opencode-split",
        "/Users/me/.local/bin/opencode-split",
        "command opencode-split",
        "opencode-split\n",
    ],
)
def test_this_run_in_the_supported_shape_is_found(command):
    messages = [
        split.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Running(status="running", input={"command": command}),
                )
            ],
        ),
        split.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = split.CommandPrompt(body="Run the split script")
    assert split.fork_boundary(messages, prompt) == "m1"


@pytest.mark.parametrize(
    "command",
    [
        "cd /work && opencode-split",
        'bash -c "opencode-split"',
        "opencode-split | tee log",
    ],
)
def test_this_run_inside_another_command_is_refused(command):
    messages = [
        split.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Running(status="running", input={"command": command}),
                )
            ],
        ),
        split.UserMessage(type="user", id="m1", text="Run the split script"),
    ]
    prompt = split.CommandPrompt(body="Run the split script")
    with pytest.raises(RuntimeError, match="on its own"):
        split.fork_boundary(messages, prompt)


def test_split_with_arguments_is_the_boundary():
    # OpenCode puts a command's arguments after its body and a blank line.
    messages = [
        split.AssistantMessage(
            type="assistant",
            id="m3",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Running(
                        status="running", input={"command": "opencode-split"}
                    ),
                )
            ],
        ),
        split.UserMessage(
            type="user", id="m2", text="Run the split script\n\nkeep working"
        ),
        split.UserMessage(type="user", id="m1", text="earlier work"),
    ]
    prompt = split.CommandPrompt(body="Run the split script")
    assert split.fork_boundary(messages, prompt) == "m2"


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
        split.AssistantMessage(
            type="assistant",
            id="m2",
            content=[
                split.ToolPart(
                    type="tool",
                    state=split.Running(
                        status="running", input={"command": "opencode-split"}
                    ),
                )
            ],
        ),
        split.UserMessage(type="user", id="m1", text=text),
    ]
    prompt = split.CommandPrompt(body="Run the split script")
    with pytest.raises(RuntimeError, match="no /split message"):
        split.fork_boundary(messages, prompt)


def test_a_tool_state_outside_opencodes_schema_is_refused():
    with pytest.raises(ValidationError):
        TypeAdapter(split.Message).validate_python(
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
    sources = split.ConfigSources.model_validate(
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
    sources = split.ConfigSources.model_validate(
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
    sources = split.ConfigSources.model_validate(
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
    prompt = split.command_prompt(
        shell, opencode=Path(opencode), session_id="ses_parent"
    )
    assert prompt == split.CommandPrompt(body="Run the split script")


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
    pane = TypeAdapter(split.Pane).validate_python(environment)
    assert pane == split.RexPane(rex_block="block:b1")


@pytest.mark.parametrize(
    "environment",
    [
        {"hc_terminal_id": "t1"},
        {"hc_terminal_id": "t1", "rex_block": "block:b1", "term_program": "ghostty"},
        {"hc_terminal_id": "t1", "rex_block": "block:b1"},
    ],
)
def test_the_environment_names_a_herdr_pane(environment):
    pane = TypeAdapter(split.Pane).validate_python(environment)
    assert pane == split.HerdrPane(hc_terminal_id="t1")


@pytest.mark.parametrize("environment", [{}, {"term_program": "rex"}])
def test_outside_herdr_and_rex_there_is_no_pane(environment):
    with pytest.raises(ValidationError):
        TypeAdapter(split.Pane).validate_python(environment)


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
                                            "input": {"command": "opencode-split"},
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
                opencode,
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

    placement = split.split(
        parent_id="ses_parent",
        pane=split.HerdrPane(hc_terminal_id="t1"),
        shell=shell,
        opencode=Path(opencode),
        prompt=split.CommandPrompt(body="Run the split script"),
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
                                            "input": {"command": "opencode-split"},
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
    messages = split.history(shell, opencode=Path(opencode), session_id="ses_parent")
    prompt = split.CommandPrompt(body="Run the split script")
    assert split.fork_boundary(messages, prompt) == "m1"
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
                                                "command": "cd / && opencode-split"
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
        split.split(
            parent_id="ses_parent",
            pane=TypeAdapter(split.Pane).validate_python(environment),
            shell=shell,
            opencode=Path(opencode),
            prompt=split.CommandPrompt(body="Run the split script"),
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
                                            "input": {"command": "opencode-split"},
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
        split.split(
            parent_id="ses_parent",
            pane=split.RexPane(rex_block="block:b1"),
            shell=shell,
            opencode=Path(opencode),
            prompt=split.CommandPrompt(body="Run the split script"),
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
        "--cwd", "/work", "--shell", "none", "--", opencode, "--session", "ses_fork",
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
                                            "input": {"command": "opencode-split"},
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

    placement = split.split(
        parent_id="ses_parent",
        pane=split.RexPane(rex_block="block:b1"),
        shell=shell,
        opencode=Path(opencode),
        prompt=split.CommandPrompt(body="Run the split script"),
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

    split.show_in_herdr_layout(
        shell, pane=split.HerdrPane(hc_terminal_id="t1"), new="t2"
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

    split.show_in_herdr_layout(
        shell, pane=split.HerdrPane(hc_terminal_id="t1"), new="t2"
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

    split.show_in_herdr_layout(
        shell, pane=split.HerdrPane(hc_terminal_id="t1"), new="t2"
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

    split.show_in_herdr_layout(
        shell, pane=split.HerdrPane(hc_terminal_id="t1"), new="t2"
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
                opencode,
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
    fork = split.Fork.model_validate(
        {"id": "ses_fork", "location": {"directory": "/work"}}
    )

    with pytest.raises(RuntimeError, match=error):
        split.place_in_herdr(
            shell,
            pane=split.HerdrPane(hc_terminal_id="t1"),
            fork=fork,
            parent_id="ses_parent",
            opencode=Path(opencode),
        )

    assert [argv for argv, _ in shell.calls[-2:]] == [
        ("hc", "kill", "t2"),
        ("hc", "rm", "t2"),
    ]


# --- The session a Herdr terminal shows -------------------------------------------------


def saved_terminals(tmp_path, terminal):
    """herdr-core's terminals.json with one terminal, plus another that is not t1."""
    path = tmp_path / "terminals.json"
    other = {"address": "t9", "resume": {"words": {}}}
    path.write_text(json.dumps({"terminals": {"9": other, "1": terminal}}))
    return path


def record(pid, session, offset, ancestors=()):
    return {
        "time": 1,
        "offset": offset,
        "record": {
            "owner": {"pid": pid, "start": pid * 10},
            "ancestors": [{"pid": a, "start": a * 10} for a in ancestors],
            "argv": ["opencode", "--session", session],
            "reported_cwd": "/work",
            "owner_cwd": "/work",
            "gone_since": None,
        },
    }


def live_terminal(pid, argv):
    return FakeShell(
        {
            ("hc", "get", "--json", "t1"): [
                json.dumps({"foreground": {"pid": pid, "argv": argv}})
            ]
        }
    )


def test_the_terminal_shows_the_session_opencode_last_reported(tmp_path):
    # Started on ses_a and switched to ses_b in the TUI: the report wins.
    words = {"100": record(100, "ses_b", offset=20)}
    file = saved_terminals(tmp_path, {"address": "t1", "resume": {"words": words}})
    shell = live_terminal(100, ["/bin/opencode", "-s", "ses_a"])

    assert split.open_session(shell, terminal="t1", terminals_file=file) == "ses_b"


def test_an_opencode_started_inside_another_does_not_take_its_place(tmp_path):
    # OpenCode 200 runs in a shell inside OpenCode 100, and reported later.
    words = {
        "100": record(100, "ses_outer", offset=10),
        "200": record(200, "ses_inner", offset=30, ancestors=(150, 100)),
    }
    file = saved_terminals(tmp_path, {"address": "t1", "resume": {"words": words}})
    shell = live_terminal(100, ["/bin/opencode"])

    assert split.open_session(shell, terminal="t1", terminals_file=file) == "ses_outer"


def test_opencode_run_under_a_wrapper_shows_its_session(tmp_path):
    # `zsh -lc 'opencode; :'`: the wrapper 150 leads the foreground job, under shell 90.
    resume = {
        "root": {"pid": 90, "start": 900},
        "words": {"100": record(100, "ses_a", offset=10, ancestors=(150, 90))},
    }
    file = saved_terminals(tmp_path, {"address": "t1", "resume": resume})
    shell = live_terminal(150, ["zsh", "-lc", "opencode; :"])

    assert split.open_session(shell, terminal="t1", terminals_file=file) == "ses_a"


@pytest.mark.parametrize(
    ("words", "foreground"),
    [
        # OpenCode crashed, so its report stayed; the terminal's shell runs again.
        (
            {"100": record(100, "ses_old", offset=10, ancestors=(90,))},
            (90, ["zsh", "-l"]),
        ),
        # OpenCode quit and cleared its report; the shell runs.
        ({"100": {"time": 1, "offset": 10, "record": None}}, (90, ["zsh", "-l"])),
        # A report from an OpenCode that is no longer what runs there.
        ({"100": record(100, "ses_old", offset=10)}, (300, ["/bin/opencode"])),
    ],
)
def test_without_a_report_from_what_runs_there_no_session_is_open(
    tmp_path, words, foreground
):
    resume = {"root": {"pid": 90, "start": 900}, "words": words}
    file = saved_terminals(tmp_path, {"address": "t1", "resume": resume})
    shell = live_terminal(*foreground)

    with pytest.raises(
        RuntimeError, match="no OpenCode session is open in Herdr terminal t1"
    ):
        split.open_session(shell, terminal="t1", terminals_file=file)


@pytest.mark.parametrize(
    ("argv", "session"),
    [
        (["/home/me/.local/bin/opencode", "-s", "ses_a"], "ses_a"),
        (["opencode", "--session=ses_a"], "ses_a"),
        (["opencode"], None),
        (["ssh", "-s", "subsystem"], None),
    ],
)
def test_a_terminal_without_reports_shows_the_session_opencode_was_started_on(
    tmp_path, argv, session
):
    file = saved_terminals(tmp_path, {"address": "t1"})
    shell = live_terminal(100, argv)

    if session:
        assert split.open_session(shell, terminal="t1", terminals_file=file) == session
    else:
        with pytest.raises(RuntimeError, match="no OpenCode session"):
            split.open_session(shell, terminal="t1", terminals_file=file)


def test_a_terminal_forks_all_of_its_session_right_of_its_pane(tmp_path):
    opencode = "/usr/local/bin/opencode"
    words = {"100": record(100, "ses_parent", offset=10)}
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
    run = ["hc", "run", "--json", "--bg", "--keep", "--no-parent", "--cwd", "/work"]
    shell = FakeShell(
        {
            ("hc", "get", "--json", "t1"): [
                json.dumps({"foreground": {"pid": 100, "argv": ["/bin/opencode"]}}),
                json.dumps({"labels": {"where": "space / tab"}}),
            ],
            (opencode, "api", "post", "/api/session/ses_parent/fork", "--data", "{}"): [
                json.dumps(
                    {"data": {"id": "ses_fork", "location": {"directory": "/work"}}}
                )
            ],
            (*run, "--", opencode, "--session", "ses_fork"): [
                json.dumps({"address": "t2"})
            ],
            (
                opencode,
                "api",
                "post",
                "/api/session/ses_fork/prompt",
                "--data",
                json.dumps({"text": wait, "resume": True}),
            ): [json.dumps({"data": {}})],
            ("hc", "connect"): [
                '{"id": 0, "result": {}}\n'
                + json.dumps({"id": 1, "result": {"value": layout, "version": 1}}),
                '{"id": 0, "result": {}}\n{"id": 1, "result": {}}',
            ],
        }
    )
    out = io.StringIO()

    placement = split.split_terminal(
        pane=split.HerdrPane(hc_terminal_id="t1"),
        shell=shell,
        opencode=Path(opencode),
        terminals_file=file,
        out=out,
    )

    assert out.getvalue() == "Forked OpenCode session: ses_fork\n"
    assert str(placement) == "Placed t2 right of t1 in space / tab"
