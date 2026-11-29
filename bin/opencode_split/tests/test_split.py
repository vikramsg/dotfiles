import io
import json
import subprocess
import urllib.parse
from pathlib import Path

import pytest
import split
from pydantic import TypeAdapter, ValidationError

PARENT = "ses_parent"
FORK = "ses_fork"
OPENCODE = Path("/usr/local/bin/opencode")


def user(id, text):
    return {"id": id, "type": "user", "text": text, "time": {}}


def call(command, status):
    state = {"status": status, "input": {"command": command}}
    if status == "streaming":
        state["input"] = json.dumps(state["input"])
    return {"type": "tool", "id": "t", "name": "shell", "state": state, "time": {}}


def step(id, *commands, status="completed", parts=()):
    return {
        "id": id,
        "type": "assistant",
        "content": [
            {"type": "reasoning", "text": "…"},
            *(call(command, status) for command in commands),
            *parts,
        ],
    }


def history(*oldest_first):
    """The messages as OpenCode returns them: newest first, parsed at the boundary."""
    return TypeAdapter(list[split.Message]).validate_python(
        list(reversed(oldest_first))
    )


@pytest.fixture
def prompt():
    return split.CommandPrompt(body="Run the split script")


def test_boundary_is_the_split_message_of_the_running_call(prompt):
    messages = history(
        user("m1", "earlier work"),
        step("m2", "ls"),
        user("m3", prompt.body),
        step("m4", "opencode-split", status="running"),
    )
    assert split.fork_boundary(messages, prompt) == "m3"


def test_user_input_after_split_is_not_the_boundary(prompt):
    # Typed while the agent worked, and delivered between /split and its call.
    messages = history(
        user("m1", "earlier work"),
        user("m2", prompt.body),
        user("m3", "unrelated follow-up"),
        {"id": "m3b", "type": "idle"},
        step("m4", "git status"),
        step("m5", "~/.local/bin/opencode-split", status="running"),
        user("m6", "typed while the script runs"),
    )
    assert split.fork_boundary(messages, prompt) == "m2"


def test_an_earlier_split_does_not_take_the_place_of_this_one(prompt):
    messages = history(
        user("m1", prompt.body),
        step("m2", "opencode-split"),
        user("m3", "more work"),
        user("m4", prompt.body),
        step("m5", "opencode-split", status="running"),
    )
    assert split.fork_boundary(messages, prompt) == "m4"


def test_a_split_message_already_used_by_a_run_is_refused(prompt):
    # The agent ran the script again without a new /split: the nearest /split message
    # belongs to the earlier run, and forking before it would drop the work since.
    messages = history(
        user("m1", prompt.body),
        step("m2", "opencode-split"),
        user("m3", "split again please"),
        step("m4", "opencode-split", status="running"),
    )
    with pytest.raises(RuntimeError, match="earlier opencode-split run"):
        split.fork_boundary(messages, prompt)


def test_a_call_still_streaming_counts_as_a_run(prompt):
    abandoned = step(
        "m2",
        parts=[
            {
                **call("x", "streaming"),
                "state": {
                    "status": "streaming",
                    "input": '{"command": "opencode-split',
                },
            }
        ],
    )
    messages = history(
        user("m1", prompt.body),
        abandoned,
        step("m3", "opencode-split", status="running"),
    )
    with pytest.raises(RuntimeError, match="earlier opencode-split run"):
        split.fork_boundary(messages, prompt)


@pytest.mark.parametrize("status", ["streaming", "completed", "error"])
def test_a_call_that_is_not_running_is_not_this_run(prompt, status):
    messages = history(
        user("m1", prompt.body), step("m2", "opencode-split", status=status)
    )
    with pytest.raises(RuntimeError, match="no running opencode-split call"):
        split.fork_boundary(messages, prompt)


def test_without_a_split_message_there_is_no_boundary(prompt):
    messages = history(
        user("m1", "run opencode-split for me"),
        step("m2", "opencode-split", status="running"),
    )
    with pytest.raises(RuntimeError, match="no /split message"):
        split.fork_boundary(messages, prompt)


def test_two_calls_in_one_step_are_ambiguous(prompt):
    messages = history(
        user("m1", prompt.body),
        step("m2", "opencode-split", "opencode-split", status="running"),
    )
    with pytest.raises(RuntimeError, match="more than one"):
        split.fork_boundary(messages, prompt)


def test_looking_at_the_script_is_not_a_run(prompt):
    messages = history(
        user("m1", prompt.body),
        step("m2", "command -v opencode-split", "cat ~/.local/bin/opencode-split"),
        step(
            "m3", 'sed -n 1,5p "$(command -v opencode-split)"', "rg opencode-split bin"
        ),
        # In the same step as the run, too.
        step("m4", "command -v opencode-split", "opencode-split", status="running"),
    )
    assert split.fork_boundary(messages, prompt) == "m1"


RUNS = [
    "opencode-split",
    "~/.local/bin/opencode-split",
    "/Users/me/.local/bin/opencode-split",
    "command opencode-split",
    "opencode-split\n",
]


@pytest.mark.parametrize("command", RUNS)
def test_an_earlier_run_in_the_supported_shape_counts(prompt, command):
    messages = history(
        user("m1", prompt.body),
        step("m2", command),
        step("m3", "opencode-split", status="running"),
    )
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
def test_other_commands_naming_the_script_are_not_earlier_runs(prompt, command):
    messages = history(
        user("m1", prompt.body),
        step("m2", command),
        step("m3", "opencode-split", status="running"),
    )
    assert split.fork_boundary(messages, prompt) == "m1"


@pytest.mark.parametrize("command", RUNS)
def test_this_run_in_the_supported_shape_is_found(prompt, command):
    messages = history(user("m1", prompt.body), step("m2", command, status="running"))
    assert split.fork_boundary(messages, prompt) == "m1"


@pytest.mark.parametrize(
    "command",
    [
        "cd /work && opencode-split",
        'bash -c "opencode-split"',
        "opencode-split | tee log",
    ],
)
def test_this_run_inside_another_command_is_refused(prompt, command):
    messages = history(user("m1", prompt.body), step("m2", command, status="running"))
    with pytest.raises(RuntimeError, match="on its own"):
        split.fork_boundary(messages, prompt)


def test_split_with_arguments_is_the_boundary(prompt):
    # OpenCode puts a command's arguments after its body and a blank line.
    messages = history(
        user("m1", "earlier work"),
        user("m2", f"{prompt.body}\n\nkeep working in the parent"),
        step("m3", "opencode-split", status="running"),
    )
    assert split.fork_boundary(messages, prompt) == "m2"


@pytest.mark.parametrize("suffix", [" now", "\nnow"])
def test_text_that_only_resembles_split_is_not_the_boundary(prompt, suffix):
    for text in (prompt.body + suffix, f"Please: {prompt.body}", prompt.body.lower()):
        messages = history(
            user("m1", text), step("m2", "opencode-split", status="running")
        )
        with pytest.raises(RuntimeError, match="no /split message"):
            split.fork_boundary(messages, prompt)


def test_a_tool_state_outside_opencodes_schema_is_refused():
    with pytest.raises(ValidationError):
        history(
            step(
                "m1",
                parts=[
                    {
                        **call("ls", "running"),
                        "state": {"status": "running", "input": "{}"},
                    }
                ],
            )
        )


def test_the_command_file_runs_the_script():
    # The script finds its /split message by the command file's body, and its run by the
    # shape of the command that body asks for.
    command_file = (
        Path(split.__file__).resolve().parents[2] / "opencode/commands/split.md"
    )
    prompt = split.CommandPrompt.from_command_file(command_file.read_text())
    assert not prompt.body.startswith("---")
    assert split.ScriptUse.RUNS in map(
        split.ToolState.script_use, prompt.body.splitlines()
    )


# --- A whole run, against fake commands ------------------------------------------------


class FakeShell(split.Shell):
    """opencode, hc and rex as the script runs them, recording each call in order."""

    def __init__(self, pages, layout=None):
        self.pages = pages
        self.layout = layout or {
            "spaces": [
                {"tabs": [{"root": {"type": "column", "children": [terminal("t1")]}}]}
            ]
        }
        self.calls = []

    def run(self, argv, input=None, timeout=None):
        self.calls.append(tuple(argv))
        if argv == ["hc", "connect"]:
            stdout = "\n".join(json.dumps(reply) for reply in self.rpc(input))
        else:
            stdout = json.dumps(self.reply(argv))
        return subprocess.CompletedProcess(argv, 0, stdout=stdout, stderr="")

    def rpc(self, input):
        request = json.loads(input.splitlines()[1])
        self.calls.append(("rpc", request["method"]))
        if request["method"] == "doc.get":
            return [
                {"id": 0, "result": {}},
                {"id": 1, "result": {"value": self.layout, "version": 1}},
            ]
        self.layout = request["params"]["value"]
        return [{"id": 0, "result": {}}, {"id": 1, "result": {}}]

    def reply(self, argv):
        match argv:
            case [opencode, "api", "get", path] if opencode == str(OPENCODE):
                cursor = urllib.parse.parse_qs(urllib.parse.urlparse(path).query).get(
                    "cursor"
                )
                index = int(cursor[0]) if cursor else 0
                more = index + 1 < len(self.pages)
                return {
                    "data": self.pages[index],
                    "cursor": {"next": str(index + 1) if more else None},
                }
            case [opencode, "api", "post", path, "--data", _] if opencode == str(
                OPENCODE
            ):
                if path.endswith("/fork"):
                    return {
                        "data": {
                            "id": FORK,
                            "location": {"directory": "/work", "project": "p"},
                        }
                    }
                return {"data": {}}
            case ["hc", "run", *_]:
                return {"address": "t2"}
            case ["hc", "kill" | "rm", _]:
                return {}
            case ["hc", "get", "--json", "t1"]:
                return {"labels": {"where": "space / tab"}}
            case ["rex", "split", *_]:
                return {"block_ids": ["block:new"], "window_id": None}
            case ["rex", "block", "inspect", "block:b1", "--json"]:
                return {"block": {"block_id": "block:b1", "window_id": "window:w2"}}
            case ["rex", "session", "inspect", "block:b1", "--json"]:
                return {
                    "label": "dotfiles",
                    "windows": [
                        {"window_id": "window:w1", "label": "Shell"},
                        {"window_id": "window:w2", "label": "Agents"},
                    ],
                }
        raise AssertionError(argv)

    def index(self, predicate):
        return next(i for i, c in enumerate(self.calls) if predicate(c))

    def posts(self):
        return [c for c in self.calls if c[1:3] == ("api", "post")]


def terminal(id, **fields):
    return {"type": "block", "content": {"terminal": id}, **fields}


def run(shell, pane, prompt):
    out = io.StringIO()
    placement = split.split(
        PARENT, pane, split.OpenCode(shell, OPENCODE), shell, prompt, out
    )
    return placement, out.getvalue()


def split_page(prompt):
    return list(
        reversed(
            [user("m1", prompt.body), step("m2", "opencode-split", status="running")]
        )
    )


def herdr():
    return split.HerdrPane(hc_terminal_id="t1")


def rex():
    return split.RexPane(rex_block="block:b1", term_program="rex")


def test_in_herdr_the_fork_is_prompted_before_its_pane_is_shown(prompt):
    # The /split message is on the second page of the parent's history.
    shell = FakeShell(
        [
            list(
                reversed(
                    [
                        user("m3", "typed after /split"),
                        step("m4", "opencode-split", status="running"),
                    ]
                )
            ),
            list(reversed([user("m1", "earlier work"), user("m2", prompt.body)])),
        ]
    )
    placement, out = run(shell, herdr(), prompt)

    fork, ask = shell.posts()
    assert fork[3] == f"/api/session/{PARENT}/fork"
    assert json.loads(fork[5]) == {"before": "m2"}
    assert ask[3] == f"/api/session/{FORK}/prompt"
    assert PARENT in json.loads(ask[5])["text"]

    asked = shell.index(lambda c: c == ask)
    started = shell.index(lambda c: c[:2] == ("hc", "run"))
    shown = shell.index(lambda c: c == ("rpc", "doc.set"))
    assert asked < started < shown
    assert shell.calls[started][-3:] == (str(OPENCODE), "--session", FORK)
    assert out == f"Forked OpenCode session: {FORK}\n"
    assert str(placement) == "Placed t2 right of t1 in space / tab"


def test_split_stops_reading_history_at_the_boundary(prompt):
    shell = FakeShell([split_page(prompt), [user("m0", "older")]])
    run(shell, herdr(), prompt)
    assert sum(c[1:3] == ("api", "get") for c in shell.calls) == 1


@pytest.mark.parametrize("pane", [herdr, rex])
@pytest.mark.parametrize(
    ("text", "command"), [("hello", "opencode-split"), (None, "cd / && opencode-split")]
)
def test_split_without_a_boundary_forks_nothing(prompt, pane, text, command):
    shell = FakeShell(
        [
            list(
                reversed(
                    [
                        user("m1", text or prompt.body),
                        step("m2", command, status="running"),
                    ]
                )
            )
        ]
    )
    with pytest.raises(RuntimeError):
        run(shell, pane(), prompt)
    assert not shell.posts()
    assert all(c[0] not in ("hc", "rex") for c in shell.calls)


def test_in_herdr_a_pane_in_a_column_becomes_a_row_with_the_fork(prompt):
    layout = {
        "theme": "kept",
        "spaces": [
            {
                "tabs": [
                    {
                        "root": {
                            "type": "column",
                            "children": [
                                terminal("t0"),
                                terminal("t1", size={"weight": 3}),
                            ],
                        }
                    }
                ]
            }
        ],
    }
    shell = FakeShell([split_page(prompt)], layout)
    run(shell, herdr(), prompt)

    assert shell.layout["theme"] == "kept"
    above, row = shell.layout["spaces"][0]["tabs"][0]["root"]["children"]
    assert above == terminal("t0")
    assert row["type"] == "row"
    assert row["size"] == {"weight": 3}
    caller, fork = row["children"]
    assert caller == terminal("t1")
    assert fork["content"] == {"terminal": "t2"}


def test_in_herdr_a_pane_in_a_row_shares_its_width_with_the_fork(prompt):
    layout = {
        "spaces": [
            {
                "tabs": [
                    {
                        "root": {
                            "type": "row",
                            "children": [terminal("t1"), terminal("t3")],
                        }
                    }
                ]
            }
        ]
    }
    shell = FakeShell([split_page(prompt)], layout)
    run(shell, herdr(), prompt)

    caller, fork, right = shell.layout["spaces"][0]["tabs"][0]["root"]["children"]
    assert caller == terminal("t1", size={"weight": 0.5})
    assert fork["content"] == {"terminal": "t2"} and fork["size"] == {"weight": 0.5}
    assert right == terminal("t3")


def test_in_herdr_the_only_pane_in_a_tab_becomes_a_row_with_the_fork(prompt):
    layout = {"spaces": [{"tabs": [{"root": terminal("t1")}]}]}
    shell = FakeShell([split_page(prompt)], layout)
    run(shell, herdr(), prompt)

    root = shell.layout["spaces"][0]["tabs"][0]["root"]
    assert root["type"] == "row"
    caller, fork = root["children"]
    assert caller == terminal("t1")
    assert fork["content"] == {"terminal": "t2"}


def test_in_herdr_a_terminal_the_layout_does_not_show_is_ended(prompt):
    layout = {"spaces": [{"tabs": [{"root": terminal("t9")}]}]}
    shell = FakeShell([split_page(prompt)], layout)
    with pytest.raises(RuntimeError, match="no pane in the app"):
        run(shell, herdr(), prompt)
    assert shell.calls[-2:] == [("hc", "kill", "t2"), ("hc", "rm", "t2")]


def test_in_rex_the_fork_opens_in_a_block_right_of_the_caller(prompt):
    shell = FakeShell([split_page(prompt)])
    placement, _ = run(shell, rex(), prompt)

    ask = shell.posts()[1]
    asked = shell.index(lambda c: c == ask)
    started = shell.index(lambda c: c[:2] == ("rex", "split"))
    assert asked < started

    argv = list(shell.calls[started])
    options, command = argv[: argv.index("--")], argv[argv.index("--") + 1 :]
    assert command == [str(OPENCODE), "--session", FORK]
    assert options[options.index("-b") + 1] == "block:b1"
    assert options[options.index("--split") + 1] == "right"
    assert options[options.index("--cwd") + 1] == "/work"
    assert options[options.index("--shell") + 1] == "none"
    assert "--focus=false" in options
    # Herdr needs neither its terminal nor its layout document.
    assert all(c[0] not in ("hc", "rpc") for c in shell.calls)
    assert str(placement) == "Placed block:new right of block:b1 in dotfiles / Agents"


@pytest.mark.parametrize(
    ("environment", "pane"),
    [
        ({"hc_terminal_id": "t1"}, herdr),
        ({"rex_block": "block:b1", "term_program": "rex"}, rex),
        # Both IDs: one was inherited from the outer app; TERM_PROGRAM names the inner one.
        ({"hc_terminal_id": "t1", "rex_block": "block:b1", "term_program": "rex"}, rex),
        (
            {
                "hc_terminal_id": "t1",
                "rex_block": "block:b1",
                "term_program": "ghostty",
            },
            herdr,
        ),
    ],
)
def test_the_pane_is_the_one_the_environment_describes(environment, pane):
    assert TypeAdapter(split.Pane).validate_python(environment) == pane()


@pytest.mark.parametrize(
    "environment", [{}, {"rex_block": "block:b1"}, {"term_program": "rex"}]
)
def test_outside_herdr_and_rex_there_is_no_pane(environment):
    with pytest.raises(ValidationError):
        TypeAdapter(split.Pane).validate_python(environment)
