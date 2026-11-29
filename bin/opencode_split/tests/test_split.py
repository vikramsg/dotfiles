import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "split.py"
PARENT = "ses_parent"
FORK = "ses_fork"
OPENCODE = "/usr/local/bin/opencode"


@pytest.fixture
def split():
    spec = importlib.util.spec_from_file_location("opencode_split", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PROMPT = "Run the split script"


def user(id, text):
    return {"id": id, "type": "user", "text": text}


def step(id, *commands, status="completed"):
    return {
        "id": id,
        "type": "assistant",
        "content": [
            {
                "type": "tool",
                "id": f"{id}-{n}",
                "name": "shell",
                "state": {"status": status, "input": {"command": command}},
            }
            for n, command in enumerate(commands)
        ],
    }


def newest_first(*messages):
    return list(reversed(messages))


def test_boundary_is_the_split_message_of_the_running_call(split):
    messages = newest_first(
        user("m1", "earlier work"),
        step("m2", "ls"),
        user("m3", PROMPT),
        step("m4", "opencode-split", status="running"),
    )
    assert split.fork_boundary(messages, PROMPT) == "m3"


def test_user_input_after_split_is_not_the_boundary(split):
    # Typed while the agent worked, and delivered between /split and its call.
    messages = newest_first(
        user("m1", "earlier work"),
        user("m2", PROMPT),
        user("m3", "unrelated follow-up"),
        step("m4", "git status"),
        step("m5", "~/.local/bin/opencode-split", status="running"),
        user("m6", "typed while the script runs"),
    )
    assert split.fork_boundary(messages, PROMPT) == "m2"


def test_an_earlier_split_does_not_take_the_place_of_this_one(split):
    messages = newest_first(
        user("m1", PROMPT),
        step("m2", "opencode-split"),
        user("m3", "more work"),
        user("m4", PROMPT),
        step("m5", "opencode-split", status="running"),
    )
    assert split.fork_boundary(messages, PROMPT) == "m4"


def test_a_split_message_already_used_by_a_run_is_refused(split):
    # The agent ran the script again without a new /split: the nearest /split message
    # belongs to the earlier run, and forking before it would drop the work since.
    messages = newest_first(
        user("m1", PROMPT),
        step("m2", "opencode-split"),
        user("m3", "split again please"),
        step("m4", "opencode-split", status="running"),
    )
    with pytest.raises(RuntimeError, match="earlier opencode-split run"):
        split.fork_boundary(messages, PROMPT)


def test_a_call_still_streaming_counts_as_a_run(split):
    abandoned = {
        "id": "m2",
        "type": "assistant",
        "content": [
            {
                "type": "tool",
                "id": "t",
                "name": "shell",
                "state": {
                    "status": "streaming",
                    "input": '{"command": "opencode-split',
                },
            }
        ],
    }
    messages = newest_first(
        user("m1", PROMPT), abandoned, step("m3", "opencode-split", status="running")
    )
    with pytest.raises(RuntimeError, match="earlier opencode-split run"):
        split.fork_boundary(messages, PROMPT)


def test_without_a_running_call_there_is_no_boundary(split):
    messages = newest_first(user("m1", PROMPT), step("m2", "opencode-split"))
    with pytest.raises(RuntimeError, match="no running opencode-split call"):
        split.fork_boundary(messages, PROMPT)


def test_without_a_split_message_there_is_no_boundary(split):
    messages = newest_first(
        user("m1", "run opencode-split for me"),
        step("m2", "opencode-split", status="running"),
    )
    with pytest.raises(RuntimeError, match="no /split message"):
        split.fork_boundary(messages, PROMPT)


def test_two_calls_in_one_step_are_ambiguous(split):
    messages = newest_first(
        user("m1", PROMPT),
        step("m2", "opencode-split", "opencode-split", status="running"),
    )
    with pytest.raises(RuntimeError, match="more than one"):
        split.fork_boundary(messages, PROMPT)


def test_looking_at_the_script_is_not_a_run(split):
    messages = newest_first(
        user("m1", PROMPT),
        step("m2", "command -v opencode-split", "cat ~/.local/bin/opencode-split"),
        step(
            "m3", 'sed -n 1,5p "$(command -v opencode-split)"', "rg opencode-split bin"
        ),
        # In the same step as the run, too.
        step("m4", "command -v opencode-split", "opencode-split", status="running"),
    )
    assert split.fork_boundary(messages, PROMPT) == "m1"


RUNS = [
    "opencode-split",
    "~/.local/bin/opencode-split",
    "/Users/me/.local/bin/opencode-split",
    "command opencode-split",
    "opencode-split\n",
]

# Name the script without running it as /split asks; compound commands are not supported.
NOT_RUNS = [
    "opencode-split --help",
    "cat <<'EOF'\nopencode-split\nEOF",
    "cd /work && opencode-split",
    "command -v opencode-split",
]


@pytest.mark.parametrize("command", RUNS)
def test_an_earlier_run_in_the_supported_shape_counts(split, command):
    messages = newest_first(
        user("m1", PROMPT),
        step("m2", command),
        step("m3", "opencode-split", status="running"),
    )
    with pytest.raises(RuntimeError, match="earlier opencode-split run"):
        split.fork_boundary(messages, PROMPT)


@pytest.mark.parametrize("command", NOT_RUNS)
def test_other_commands_naming_the_script_are_not_earlier_runs(split, command):
    messages = newest_first(
        user("m1", PROMPT),
        step("m2", command),
        step("m3", "opencode-split", status="running"),
    )
    assert split.fork_boundary(messages, PROMPT) == "m1"


@pytest.mark.parametrize("command", RUNS)
def test_this_run_in_the_supported_shape_is_found(split, command):
    messages = newest_first(user("m1", PROMPT), step("m2", command, status="running"))
    assert split.fork_boundary(messages, PROMPT) == "m1"


@pytest.mark.parametrize(
    "command",
    [
        "cd /work && opencode-split",
        'bash -c "opencode-split"',
        "opencode-split | tee log",
    ],
)
def test_this_run_inside_another_command_is_refused(split, command):
    messages = newest_first(user("m1", PROMPT), step("m2", command, status="running"))
    with pytest.raises(RuntimeError, match="on its own"):
        split.fork_boundary(messages, PROMPT)


def test_a_call_that_has_not_started_is_not_this_run(split):
    def unstarted(id, status, args):
        return {
            "id": id,
            "type": "assistant",
            "content": [
                {
                    "type": "tool",
                    "id": "t",
                    "name": "shell",
                    "state": {"status": status, "input": args},
                }
            ],
        }

    for status, args in [
        ("streaming", '{"command": "opencode-split"}'),
        ("running", '{"command": "opencode-split"}'),
        ("completed", {"command": "opencode-split"}),
    ]:
        messages = newest_first(user("m1", PROMPT), unstarted("m2", status, args))
        with pytest.raises(RuntimeError, match="no running opencode-split call"):
            split.fork_boundary(messages, PROMPT)


def test_split_with_arguments_is_the_boundary(split):
    # OpenCode puts a command's arguments after its body and a blank line.
    messages = newest_first(
        user("m1", "earlier work"),
        user("m2", f"{PROMPT}\n\nkeep working in the parent"),
        step("m3", "opencode-split", status="running"),
    )
    assert split.fork_boundary(messages, PROMPT) == "m2"


@pytest.mark.parametrize(
    "text",
    [f"{PROMPT} now", f"{PROMPT}\nnow", f"Please: {PROMPT}", PROMPT.lower()],
)
def test_text_that_only_resembles_split_is_not_the_boundary(split, text):
    messages = newest_first(
        user("m1", text), step("m2", "opencode-split", status="running")
    )
    with pytest.raises(RuntimeError, match="no /split message"):
        split.fork_boundary(messages, PROMPT)


def test_the_command_file_runs_the_script(split):
    # The script finds its /split message by the command file's body, and its run by the
    # shape of the command that body asks for.
    prompt = split.command_prompt()
    assert not prompt.startswith("---")
    assert any(split.RUN.fullmatch(line) for line in prompt.splitlines())


class Fake:
    """opencode and hc, recording each call in order."""

    def __init__(self, pages):
        self.pages = pages
        self.calls = []
        self.layout = {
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

    def run_json(self, *argv):
        self.calls.append(argv)
        match argv:
            case ("opencode", "api", "get", path):
                query = path.partition("?")[2]
                cursor = dict(p.split("=") for p in query.split("&")).get("cursor")
                index = int(cursor) if cursor else 0
                more = index + 1 < len(self.pages)
                return {
                    "data": self.pages[index],
                    "cursor": {"next": str(index + 1) if more else None},
                }
            case ("opencode", "api", "post", path, "--data", _):
                if path.endswith("/fork"):
                    return {"data": {"id": FORK, "location": {"directory": "/work"}}}
                return {"data": {}}
            case ("hc", "run", *_):
                return {"address": "t2"}
            case ("hc", "get", *_):
                return {"labels": {"where": "space / tab"}}
            case ("rex", "split", *_):
                return {"block_ids": ["block:new"], "window_id": None}
            case ("rex", "block", "inspect", "block:b1", "--json"):
                return {"block": {"block_id": "block:b1", "window_id": "window:w2"}}
            case ("rex", "session", "inspect", "block:b1", "--json"):
                return {
                    "label": "dotfiles",
                    "windows": [
                        {"window_id": "window:w1", "label": "Shell"},
                        {"window_id": "window:w2", "label": "Agents"},
                    ],
                }
        raise AssertionError(argv)

    def rpc(self, method, params):
        self.calls.append(("rpc", method))
        if method == "doc.get":
            return {"result": {"value": self.layout, "version": 1}}
        return {"result": {}}


@pytest.fixture
def fake(split, monkeypatch, tmp_path):
    command = tmp_path / "split.md"
    command.write_text(f"---\ndescription: Split\n---\n\n{PROMPT}\n")
    monkeypatch.setattr(split, "COMMAND", command)
    monkeypatch.setattr(split.shutil, "which", lambda name: OPENCODE)
    monkeypatch.setenv("OPENCODE_SESSION_ID", PARENT)
    # Herdr by default; the shell running these tests may itself be in Rex.
    monkeypatch.setenv("HC_TERMINAL_ID", "t1")
    monkeypatch.delenv("REX_BLOCK", raising=False)
    monkeypatch.delenv("TERM_PROGRAM", raising=False)

    def install(pages):
        fake = Fake(pages)
        monkeypatch.setattr(split, "run_json", fake.run_json)
        monkeypatch.setattr(split, "rpc", fake.rpc)
        return fake

    return install


def test_split_forks_before_the_prompt_then_prompts_the_fork_before_its_pane(
    split, fake
):
    # The /split message is on the second page of the parent's history.
    fake = fake(
        [
            newest_first(
                user("m3", "typed after /split"),
                step("m4", "opencode-split", status="running"),
            ),
            newest_first(user("m1", "earlier work"), user("m2", PROMPT)),
        ]
    )
    split.split()

    posts = [c for c in fake.calls if c[:3] == ("opencode", "api", "post")]
    assert posts[0][3] == f"/api/session/{PARENT}/fork"
    assert json.loads(posts[0][5]) == {"before": "m2"}
    assert posts[1][3] == f"/api/session/{FORK}/prompt"
    assert PARENT in json.loads(posts[1][5])["text"]

    def at(predicate):
        return next(i for i, c in enumerate(fake.calls) if predicate(c))

    fork = at(
        lambda c: c[:4] == ("opencode", "api", "post", f"/api/session/{PARENT}/fork")
    )
    prompt = at(
        lambda c: c[:4] == ("opencode", "api", "post", f"/api/session/{FORK}/prompt")
    )
    pane = at(lambda c: c[:2] == ("hc", "run"))
    shown = at(lambda c: c == ("rpc", "doc.set"))
    assert fork < prompt < pane < shown
    assert (OPENCODE, "--session", FORK) == fake.calls[pane][-3:]


def test_split_stops_reading_history_at_the_boundary(split, fake):
    fake = fake(
        [
            newest_first(
                user("m1", PROMPT), step("m2", "opencode-split", status="running")
            ),
            [user("m0", "older")],
        ]
    )
    split.split()
    assert sum(c[:3] == ("opencode", "api", "get") for c in fake.calls) == 1


@pytest.mark.parametrize(
    "messages",
    [
        newest_first(
            user("m1", "hello"), step("m2", "opencode-split", status="running")
        ),
        newest_first(
            user("m1", PROMPT), step("m2", "cd / && opencode-split", status="running")
        ),
    ],
)
def test_split_without_a_boundary_forks_nothing(split, fake, messages):
    fake = fake([messages])
    with pytest.raises(RuntimeError):
        split.split()
    assert not [c for c in fake.calls if c[:3] == ("opencode", "api", "post")]
    assert not [c for c in fake.calls if c[0] in ("hc", "rex")]


SPLIT_STEP = [
    newest_first(user("m1", PROMPT), step("m2", "opencode-split", status="running"))
]


def in_rex(monkeypatch):
    monkeypatch.delenv("HC_TERMINAL_ID")
    monkeypatch.setenv("REX_BLOCK", "block:b1")


def test_in_rex_the_fork_opens_in_a_block_right_of_the_caller(
    split, fake, monkeypatch, capsys
):
    in_rex(monkeypatch)
    fake = fake(SPLIT_STEP)
    split.split()

    def at(predicate):
        return next(i for i, c in enumerate(fake.calls) if predicate(c))

    prompt = at(
        lambda c: c[:4] == ("opencode", "api", "post", f"/api/session/{FORK}/prompt")
    )
    pane = at(lambda c: c[:2] == ("rex", "split"))
    assert prompt < pane

    argv = list(fake.calls[pane])
    options, command = argv[: argv.index("--")], argv[argv.index("--") + 1 :]
    assert command == [OPENCODE, "--session", FORK]
    assert options[options.index("-b") + 1] == "block:b1"
    assert options[options.index("--split") + 1] == "right"
    assert options[options.index("--cwd") + 1] == "/work"
    assert options[options.index("--shell") + 1] == "none"
    assert "--focus=false" in options
    # Herdr needs neither its terminal nor its layout document.
    assert not [c for c in fake.calls if c[0] in ("hc", "rpc")]
    assert capsys.readouterr().out.splitlines()[-1] == (
        "Placed block:new right of block:b1 in dotfiles / Agents"
    )


@pytest.mark.parametrize(
    ("env", "kind"),
    [
        ({"HC_TERMINAL_ID": "t1"}, "herdr"),
        ({"REX_BLOCK": "block:b1"}, "rex"),
        # Both set: an outer multiplexer's ID was inherited; TERM_PROGRAM names the inner.
        (
            {"HC_TERMINAL_ID": "t1", "REX_BLOCK": "block:b1", "TERM_PROGRAM": "rex"},
            "rex",
        ),
        ({"HC_TERMINAL_ID": "t1", "REX_BLOCK": "block:b1"}, "herdr"),
    ],
)
def test_the_pane_kind_comes_from_the_environment(split, monkeypatch, env, kind):
    for name in ("HC_TERMINAL_ID", "REX_BLOCK", "TERM_PROGRAM"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert split.pane_from(split.Env()).kind == kind


def test_outside_herdr_and_rex_nothing_is_forked(split, fake, monkeypatch):
    monkeypatch.delenv("HC_TERMINAL_ID")
    fake = fake(SPLIT_STEP)
    with pytest.raises(RuntimeError, match="Herdr or Rex pane"):
        split.split()
    assert not fake.calls
