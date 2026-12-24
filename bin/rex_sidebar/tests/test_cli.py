import json
import re
import shlex
import subprocess
from pathlib import Path

import pytest

from rex_sidebar.cli import (
    BlockId,
    EditTarget,
    SidebarError,
    Tool,
    call_nvim,
    open_file,
    parser,
    remote_argv,
    show_tool,
    watch_argv,
)

UUID = "01a26f7a-a666-74d2-b36a-44dd49b44282"


class FakeCommands:
    """Answers `mise which` and `nvim --remote-expr` as given and records every call."""

    def __init__(self, *, mise: tuple[int, str, str], nvim: tuple[int, str] = (0, "")):
        self.mise, self.nvim, self.calls = mise, nvim, []

    def __call__(self, argv):
        self.calls.append(list(argv))
        if argv[0] == "mise":
            code, out, err = self.mise
            return subprocess.CompletedProcess(argv, code, out, err)
        code, err = self.nvim
        return subprocess.CompletedProcess(argv, code, "", err)


class FakeClock:
    def __init__(self):
        self.time = 0.0

    def now(self):
        return self.time

    def sleep(self, seconds):
        self.time += seconds


def payload_of(argv):
    """The JSON a remote call carries, read back the way Vim reads its string literal."""
    literal = re.search(r"json_decode\('(.*)'\)\)$", argv[-1]).group(1)
    return json.loads(literal.replace("''", "'"))


def test_the_socket_is_named_by_the_block_uuid_under_the_state_directory():
    socket = BlockId.parse(f"block:{UUID}").socket(Path("/state"))
    assert socket == Path(f"/state/rex-sidebar/{UUID}.sock")


@pytest.mark.parametrize("raw", ["", UUID, "window:" + UUID, "block:../../x"])
def test_anything_but_a_block_id_is_refused(raw):
    with pytest.raises(SidebarError):
        BlockId.parse(raw)


@pytest.mark.parametrize(
    ("args", "path", "line"),
    [
        (["+17", "/repo/a.txt"], "/repo/a.txt", 17),
        (["/repo/a.txt"], "/repo/a.txt", None),
        (["+3", "sub/b.txt"], "/cwd/sub/b.txt", 3),
    ],
)
def test_editor_arguments_name_an_absolute_path_and_an_optional_line(args, path, line):
    target = EditTarget.parse(args, Path("/cwd"))
    assert target == EditTarget(path=Path(path), line=line)


@pytest.mark.parametrize(
    "args", [[], ["+17"], ["a", "b"], ["+x", "a"], ["+1", "a", "b"]]
)
def test_other_editor_arguments_are_refused(args):
    with pytest.raises(SidebarError):
        EditTarget.parse(args, Path("/cwd"))


def test_a_remote_call_carries_quotes_in_the_payload_intact():
    target = EditTarget(path=Path('/it\'s/a "file".txt'), line=None)
    argv = remote_argv("/sock", "edit", target.payload())
    assert argv[:4] == ["nvim", "--server", "/sock", "--remote-expr"]
    assert payload_of(argv) == {"path": '/it\'s/a "file".txt'}


def test_a_tool_runs_without_multiplexer_variables_and_edits_through_rex_sidebar():
    editor = Path("/Users/me/my tools/rex-sidebar")
    argv = Tool.LEAF.terminal_argv(Path("/mise/leaf"), editor)
    unset = {argv[i + 1] for i, arg in enumerate(argv) if arg == "-u"}
    assert argv[0] == "env"
    assert unset == {
        "REX_BLOCK",
        "REX_SESSION",
        "HERDR_ENV",
        "HERDR_PANE_ID",
        "TMUX",
        "TMUX_PANE",
    }
    settings = dict(arg.split("=", 1) for arg in argv if "=" in arg)
    assert shlex.split(settings["EDITOR"]) == [str(editor), "edit"]
    assert settings["VISUAL"] == settings["EDITOR"]
    assert argv[-3:] == ["/mise/leaf", "diff", "--branch"]
    assert (
        Tool.REXDIFF.terminal_argv(Path("/mise/rexdiff"), editor)[-1] == "/mise/rexdiff"
    )


@pytest.mark.parametrize("toggle", [False, True])
def test_a_tool_is_shown_in_the_blocks_neovim_once_its_socket_exists(
    tmp_path, toggle, capsys
):
    block = BlockId.parse(f"block:{UUID}")
    socket = block.socket(tmp_path)
    clock = FakeClock()

    def sleep(seconds):
        clock.sleep(seconds)
        socket.parent.mkdir(parents=True, exist_ok=True)
        socket.touch()

    commands = FakeCommands(mise=(0, "/mise/rexdiff\n", ""))
    show_tool(
        commands,
        block=block,
        tool=Tool.REXDIFF,
        toggle=toggle,
        editor=Path("/bin/rex-sidebar"),
        state_home=tmp_path,
        now=clock.now,
        sleep=sleep,
    )
    assert commands.calls[0] == ["mise", "which", "rexdiff"]
    nvim = commands.calls[1]
    assert nvim[:3] == ["nvim", "--server", str(socket)]
    assert ".show(_A)" in nvim[-1]
    payload = payload_of(nvim)
    assert payload["toggle"] is toggle
    assert payload["argv"] == Tool.REXDIFF.terminal_argv(
        Path("/mise/rexdiff"), Path("/bin/rex-sidebar")
    )
    captured = capsys.readouterr()
    assert not captured.out
    lines = captured.err.splitlines()
    assert len(lines) == 6
    for stage, start, finish in zip(("mise", "socket", "rpc"), lines[::2], lines[1::2]):
        assert start == f"rex-sidebar progress: {stage} started"
        assert re.fullmatch(
            rf"rex-sidebar progress: {stage} finished in \d+(?:\.\d+)?s", finish
        )


def test_a_neovim_that_never_listens_fails_with_a_message(tmp_path):
    clock = FakeClock()
    commands = FakeCommands(mise=(0, "/mise/leaf\n", ""))
    with pytest.raises(SidebarError):
        show_tool(
            commands,
            block=BlockId.parse(f"block:{UUID}"),
            tool=Tool.LEAF,
            toggle=False,
            editor=Path("/bin/rex-sidebar"),
            state_home=tmp_path,
            now=clock.now,
            sleep=clock.sleep,
        )
    assert clock.time >= 5
    assert [call[0] for call in commands.calls] == ["mise"]


def test_a_missing_tool_fails_before_neovim_is_called(tmp_path, capsys):
    commands = FakeCommands(mise=(1, "", "mise ERROR rexdiff not found\n"))
    with pytest.raises(SidebarError, match="mise ERROR rexdiff not found"):
        show_tool(
            commands,
            block=BlockId.parse(f"block:{UUID}"),
            tool=Tool.REXDIFF,
            toggle=False,
            editor=Path("/bin/rex-sidebar"),
            state_home=tmp_path,
        )
    assert len(commands.calls) == 1
    assert re.fullmatch(
        r"rex-sidebar progress: mise started\nrex-sidebar progress: mise finished in \d+(?:\.\d+)?s\n",
        capsys.readouterr().err,
    )


def test_editor_rpc_does_not_print_progress(capsys):
    commands = FakeCommands(mise=(0, "", ""))
    call_nvim(commands, remote_argv("/sock", "edit", {"path": "/repo/file"}))
    assert capsys.readouterr().err == ""


def test_a_neovim_error_is_reported(tmp_path):
    block = BlockId.parse(f"block:{UUID}")
    block.socket(tmp_path).parent.mkdir(parents=True)
    block.socket(tmp_path).touch()
    commands = FakeCommands(
        mise=(0, "/mise/leaf\n", ""), nvim=(2, "E5108: module not found\n")
    )
    with pytest.raises(SidebarError, match="E5108: module not found"):
        show_tool(
            commands,
            block=block,
            tool=Tool.LEAF,
            toggle=False,
            editor=Path("/bin/rex-sidebar"),
            state_home=tmp_path,
        )


def test_open_waits_for_the_named_blocks_socket_and_edits_the_file(tmp_path):
    block = BlockId.parse(f"block:{UUID}")
    socket = block.socket(tmp_path)
    socket.parent.mkdir()
    clock = FakeClock()

    def sleep(seconds):
        clock.sleep(seconds)
        socket.touch()

    commands = FakeCommands(mise=(0, "", ""))
    args = parser().parse_args(
        ["open", f"block:{UUID}", "--line", "7", "--", "-it's a file"]
    )
    open_file(
        commands,
        block=BlockId.parse(args.block),
        target=EditTarget(path=Path("/repo") / args.path, line=args.line),
        state_home=tmp_path,
        now=clock.now,
        sleep=sleep,
    )
    assert clock.time > 0
    (argv,) = commands.calls
    assert argv[:3] == ["nvim", "--server", str(socket)]
    assert ".edit(_A)" in argv[-1]
    assert payload_of(argv) == {"path": "/repo/-it's a file", "line": 7}


def test_open_reports_a_neovim_error_and_omits_an_absent_line(tmp_path):
    block = BlockId.parse(f"block:{UUID}")
    socket = block.socket(tmp_path)
    socket.parent.mkdir()
    socket.touch()
    commands = FakeCommands(mise=(0, "", ""), nvim=(1, "can't read /repo/file\n"))
    with pytest.raises(SidebarError, match="can't read /repo/file"):
        open_file(
            commands,
            block=block,
            target=EditTarget(path=Path("/repo/file"), line=None),
            state_home=tmp_path,
        )
    assert payload_of(commands.calls[0]) == {"path": "/repo/file"}


def test_watch_listens_to_all_sessions_on_the_given_server_without_starting_one():
    argv = watch_argv("unix:///run/rex.sock")
    assert argv == [
        "rex",
        "--autostart=false",
        "-S",
        "unix:///run/rex.sock",
        "do",
        "--all",
        "./watch.lua",
        "rex_sidebar_watch=true",
    ]
