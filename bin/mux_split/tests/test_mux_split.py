import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from mux_split import apps, cli, herdr, rex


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
# opencode-native reports OSC 7577 from its own process.
NATIVE_FOREGROUND = {
    "pid": 69613,
    "name": "opencode-native",
    "path": "/me/mise/installs/opencode/opencode-native",
    "argv0": "opencode-native",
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


@pytest.mark.parametrize(
    ("program", "foreground", "flags", "server", "session", "path"),
    [
        ("opencode", OPENCODE_FOREGROUND, ["--auto"], None, "ses_shown", "ses_shown"),
        (
            "opencode",
            OPENCODE_FOREGROUND,
            ["--auto"],
            "http://host:1234/",
            "ses_shown",
            "ses_shown",
        ),
        # opencode-native reports neither --auto nor a --server; a session ID only
        # starts with `ses`, and goes into the API path encoded.
        ("opencode-native", NATIVE_FOREGROUND, [], None, "ses shown", "ses%20shown"),
    ],
)
def test_rex_fork_forks_the_full_reported_session_into_the_captured_profile_pane(
    program, foreground, flags, server, session, path
):
    connection = ["--server", server] if server else []
    shell, rex = rex_key_shell(
        records=[
            rex_record("ses_background", pid=70000),
            # The foreground launched A, but its current route report is B.
            rex_record(
                session,
                name=foreground["name"],
                chosen=False,
                trusted=False,
                command=[program, *flags, *connection, "--session", session],
            ),
        ],
        foreground=foreground,
    )
    opencode = "/me/bin/opencode"
    fork = {"data": {"id": "ses_fork", "location": {"directory": "/work with spaces"}}}
    wait = f"You were forked from OpenCode session {session} in Rex block block:anchor. Stop and wait for instructions."
    api = (opencode, *connection, "api", "post")
    fork_call = (*api, f"/api/session/{path}/fork", "--data", "{}")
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
        program,
        *flags,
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
        opencode=Path(opencode),
        out=out,
    )
    assert result == apps.Placement(
        new="block:new", anchor="block:anchor", where="profile / Agents"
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
        (
            [
                rex_record(
                    name="opencode-native",
                    command=["opencode-native", "--standalone", "--session", "ses_a"],
                )
            ],
            NATIVE_FOREGROUND,
            [],
            ["--cwd", "/reported", "--", "opencode-native", "--standalone"],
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
        new="block:new", anchor="block:anchor", where="profile / Agents"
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
            opencode=Path("/me/bin/opencode"),
            out=out,
        )
    assert out.getvalue() == ""
    assert rex_unchanged(shell)


@pytest.mark.parametrize(
    ("command", "foreground"),
    [
        (["opencode-native"], NATIVE_FOREGROUND),
        (["opencode-native", "--standalone"], NATIVE_FOREGROUND),
        (["opencode", "--auto"], OPENCODE_FOREGROUND),
    ],
)
def test_rex_a_session_less_opencode_report_opens_the_app_with_its_flags_and_fork_refuses(
    command, foreground
):
    records = [rex_record(name=foreground["name"], command=command)]
    shell, rex = rex_key_shell(records=records, foreground=foreground)
    split_call = rex_split(rex, "--cwd", "/reported", "--", *command, focus=True)
    shell.outputs[split_call] = ['{"block_ids":["block:new"]}']

    cli.new_in_rex(shell, block_id="block:anchor", session_id="session:captured")
    assert [argv for argv, _ in shell.calls if "split" in argv] == [split_call]

    shell, _ = rex_key_shell(records=records, foreground=foreground)
    out = io.StringIO()
    with pytest.raises(apps.ForkRefused, match="no active session"):
        cli.fork_in_rex(
            shell,
            block_id="block:anchor",
            session_id="session:captured",
            opencode=Path("/me/bin/opencode"),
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
        (["agy", "--model", "m", "--conversation", "c1"], AGY_FOREGROUND, []),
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
    with pytest.raises(
        apps.ForkRefused, match="standalone|agy does not support forking"
    ):
        cli.fork_in_rex(
            shell,
            block_id="block:anchor",
            session_id="session:captured",
            opencode=Path("/me/bin/opencode"),
            out=io.StringIO(),
        )
    assert rex_unchanged(shell)


@pytest.mark.parametrize(
    "record",
    [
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
            opencode=Path("/me/bin/opencode"),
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
                opencode=Path("/me/bin/opencode"),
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


@pytest.fixture
def prompt_refused_after_fork():
    """A Rex block showing ses_shown, whose fork succeeds and whose wait prompt fails."""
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
    return shell, Path(opencode)


def test_rex_fork_reports_the_existing_fork_if_placement_fails(
    prompt_refused_after_fork,
):
    shell, opencode = prompt_refused_after_fork
    out = io.StringIO()
    with pytest.raises(RuntimeError, match="prompt refused"):
        cli.fork_in_rex(
            shell,
            block_id="block:anchor",
            session_id="session:captured",
            opencode=opencode,
            out=out,
        )
    assert out.getvalue() == "Forked OpenCode session: ses_fork\n"
    assert not any("split" in argv for argv, _ in shell.calls)


def test_rex_json_fork_reports_the_existing_fork_as_json_if_placement_fails(
    prompt_refused_after_fork,
):
    shell, opencode = prompt_refused_after_fork
    out = io.StringIO()
    with pytest.raises(RuntimeError, match="prompt refused"):
        cli.fork_in_rex(
            shell,
            block_id="block:anchor",
            session_id="session:captured",
            opencode=opencode,
            out=out,
            as_json=True,
        )
    assert [json.loads(line) for line in out.getvalue().splitlines()] == [
        {"forked": "ses_fork"}
    ]
    assert not any("split" in argv for argv, _ in shell.calls)


def test_rex_json_reports_a_failure_as_one_json_object():
    result = subprocess.run(
        [sys.executable, "-c", "from mux_split.cli import main; main()", "fork"]
        + ["--json", "--rex-block", "block:anchor", "--rex-session", "session:s"],
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert result.stderr == ""
    assert [json.loads(line) for line in result.stdout.splitlines()] == [
        {"error": "opencode is not on PATH"}
    ]


@pytest.mark.parametrize(
    "target",
    [
        ["--rex-block", "block:anchor", "--rex-session", "session:s"],
        ["--json", "--terminal", "t1"],
        ["--terminal", "t1"],
    ],
)
def test_other_runs_report_a_failure_on_stderr(target):
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from mux_split.cli import main; main()",
            "fork",
            *target,
        ],
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "mux-split: opencode is not on PATH\n"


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


# --- Herdr keys: what a terminal shows, and what to open -------------------------------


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
    with pytest.raises(apps.ForkRefused, match="agy does not support forking"):
        state.forkable()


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
            apps.Launch(cwd=Path("/reported"), argv=("opencode", "--auto")),
        ),
        (
            ["opencode-native"],
            {"100": record(100, ["opencode-native", "--session", "ses_a"], offset=10)},
            apps.Launch(cwd=Path("/reported"), argv=("opencode-native",)),
        ),
        # opencode-native's Home reports no session.
        (
            ["opencode-native"],
            {"100": record(100, ["opencode-native", "--standalone"], offset=10)},
            apps.Launch(
                cwd=Path("/reported"), argv=("opencode-native", "--standalone")
            ),
        ),
        (AGY_WRAPPER, {}, apps.Launch(cwd=Path("/work/foreground"), argv=("agy",))),
        # A shell gets a shell: the app opens the machine's own when given no program.
        (["zsh"], {}, apps.Launch(cwd=Path("/work/foreground"))),
    ],
)
def test_herdr_new_returns_the_launch_for_the_app_to_open(
    tmp_path, foreground, words, launch
):
    shell = live_terminal(100, foreground)
    file = saved_terminals(tmp_path, {"address": "t1", "resume": {"words": words}})

    result = cli.new_in_herdr(shell, terminal="t1", terminals_file=file)

    assert result == launch
    assert [argv for argv, _ in shell.calls] == [("hc", "get", "--json", "t1")]


@pytest.mark.parametrize(
    ("argv", "refusal"),
    [
        (["opencode", "--standalone", "--session", "ses_a"], "standalone"),
        (
            ["opencode-native", "--standalone", "--session", "ses_a"],
            "standalone",
        ),
        (["opencode-native"], "opencode-native has no active session"),
    ],
)
def test_herdr_fork_refuses_before_any_change(tmp_path, argv, refusal):
    words = {"100": record(100, argv, offset=10)}
    file = saved_terminals(tmp_path, {"address": "t1", "resume": {"words": words}})
    shell = live_terminal(100, [argv[0]])
    out = io.StringIO()

    with pytest.raises(apps.ForkRefused, match=refusal):
        cli.fork_in_herdr(
            shell,
            terminal="t1",
            opencode=Path("/bin/opencode"),
            terminals_file=file,
            out=out,
        )
    assert [argv for argv, _ in shell.calls] == [("hc", "get", "--json", "t1")]
    assert out.getvalue() == ""


@pytest.mark.parametrize(
    ("program", "flags", "server"),
    [
        ("opencode", ["--auto"], None),
        ("opencode", ["--auto"], "http://host:1234/"),
        # opencode-native reports neither --auto nor a --server.
        ("opencode-native", [], None),
    ],
)
def test_a_terminal_forks_all_of_its_session_for_the_app_to_open(
    tmp_path, program, flags, server
):
    connection = ["--server", server] if server else []
    argv = [program, *flags, *connection, "--session", "ses_parent"]
    words = {"100": record(100, argv, offset=10)}
    file = saved_terminals(tmp_path, {"address": "t1", "resume": {"words": words}})
    opencode = "/usr/local/bin/opencode"
    api = (opencode, *connection, "api", "post")
    wait = (
        "You were forked from OpenCode session ses_parent in Herdr terminal t1. "
        "Stop and wait for instructions."
    )
    shell = live_terminal(100, [f"/bin/{program}"])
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

    launch = cli.fork_in_herdr(
        shell,
        terminal="t1",
        opencode=Path("/usr/local/bin/opencode"),
        terminals_file=file,
        out=out,
    )

    assert out.getvalue() == "Forked OpenCode session: ses_fork\n"
    assert launch == apps.Launch(
        # A remote server's session directory may be on another machine.
        cwd=Path("/reported" if server else "/work"),
        argv=(program, *flags, *connection, "--session", "ses_fork"),
    )
    # The fork is told to wait before the app opens it; no terminal is started here.
    calls = [argv for argv, _ in shell.calls]
    assert [c for c in calls if c[0] == "hc"] == [("hc", "get", "--json", "t1")]
    assert "/api/session/ses_fork/prompt" in calls[-1]


def test_in_herdr_a_fork_whose_wait_message_fails_still_reports_the_fork(tmp_path):
    words = {"100": record(100, "ses_parent", offset=10)}
    file = saved_terminals(tmp_path, {"address": "t1", "resume": {"words": words}})
    api = ("/usr/local/bin/opencode", "api", "post")
    wait = (
        "You were forked from OpenCode session ses_parent in Herdr terminal t1. "
        "Stop and wait for instructions."
    )
    shell = live_terminal(100, ["/bin/opencode"])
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
            ): [subprocess.CompletedProcess([], 1, stdout="", stderr="HTTP 500")],
        }
    )
    out = io.StringIO()

    with pytest.raises(RuntimeError, match="HTTP 500"):
        cli.fork_in_herdr(
            shell,
            terminal="t1",
            opencode=Path("/usr/local/bin/opencode"),
            terminals_file=file,
            out=out,
        )
    assert out.getvalue() == "Forked OpenCode session: ses_fork\n"


def test_the_herdr_key_prints_the_launch_as_json(tmp_path):
    """The JSON line the Herdr mods parse, from the installed command's entry point."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    hc = bin_dir / "hc"
    live = {"foreground": {"pid": 100, "name": "zsh", "argv": ["zsh"], "cwd": "/work"}}
    hc.write_text(f"#!/bin/sh\necho '{json.dumps(live)}'\n")
    hc.chmod(0o755)
    state = tmp_path / "state" / "herdr-core" / "s1"
    state.mkdir(parents=True)
    (state / "terminals.json").write_text(
        json.dumps({"terminals": {"1": {"address": "t1"}}})
    )

    result = subprocess.run(
        [sys.executable, "-c", "from mux_split.cli import main; main()"]
        + ["new", "--json", "--terminal", "t1"],
        env={
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "XDG_STATE_HOME": str(tmp_path / "state"),
            "HC_SESSION": "s1",
        },
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"cwd": "/work", "argv": []}
