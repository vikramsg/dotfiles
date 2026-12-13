"""Tests for sidebar-edit, run as the review apps run it, with a fake `rex` on PATH."""

import json
import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "sidebar_edit.py"


@pytest.fixture
def rex_log(tmp_path: Path) -> Path:
    return tmp_path / "rex.log"


@pytest.fixture
def env(rex_log: Path) -> dict[str, str]:
    """The environment with the fake `rex` first on PATH, logging to `rex_log`."""
    fakes = Path(__file__).parent / "fakes"
    return {
        **os.environ,
        "PATH": f"{fakes}{os.pathsep}{os.environ['PATH']}",
        "FAKE_REX_LOG": str(rex_log),
    }


@pytest.mark.parametrize(
    ("path", "expected"),
    [("src/it's a b.py", "{cwd}/src/it's a b.py"), ("/abs/x.py", "/abs/x.py")],
)
def test_opens_the_path_at_the_line_for_the_review_pane(
    env: dict[str, str], rex_log: Path, tmp_path: Path, path: str, expected: str
) -> None:
    result = subprocess.run(
        [SCRIPT, "+12", path],
        env={
            **env,
            "SIDEBAR_EDIT_SERVER": "unix:///rex.sock",
            "SIDEBAR_EDIT_BLOCK": "block:review",
        },
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    [command] = [json.loads(line) for line in rex_log.read_text().splitlines()]
    assert command[:10] == [
        "--autostart=false",
        "-S",
        "unix:///rex.sock",
        "do",
        "nvim_open_file",
        "-s",
        "block:review",
        "-b",
        "block:review",
        "--args",
    ]
    assert json.loads(command[10]) == {
        "path": expected.format(cwd=tmp_path),
        "line": 12,
    }


@pytest.mark.parametrize(
    ("argv", "variables"),
    [
        (
            ["file.py"],
            {
                "SIDEBAR_EDIT_SERVER": "unix:///rex.sock",
                "SIDEBAR_EDIT_BLOCK": "block:review",
            },
        ),
        (
            ["+x", "file.py"],
            {
                "SIDEBAR_EDIT_SERVER": "unix:///rex.sock",
                "SIDEBAR_EDIT_BLOCK": "block:review",
            },
        ),
        (
            ["+3", "a.py", "b.py"],
            {
                "SIDEBAR_EDIT_SERVER": "unix:///rex.sock",
                "SIDEBAR_EDIT_BLOCK": "block:review",
            },
        ),
        (["+3", "file.py"], {"SIDEBAR_EDIT_SERVER": "unix:///rex.sock"}),
        (["+3", "file.py"], {"SIDEBAR_EDIT_BLOCK": "block:review"}),
    ],
)
def test_refuses_other_calls_without_running_rex(
    env: dict[str, str], rex_log: Path, argv: list[str], variables: dict[str, str]
) -> None:
    result = subprocess.run(
        [SCRIPT, *argv],
        env={**env, **variables},
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 2 and not rex_log.exists()


def test_a_failed_open_shows_rexs_message_while_waiting_for_enter(
    env: dict[str, str],
) -> None:
    with subprocess.Popen(
        [SCRIPT, "+1", "/abs/a.py"],
        env={
            **env,
            "SIDEBAR_EDIT_SERVER": "unix:///rex.sock",
            "SIDEBAR_EDIT_BLOCK": "block:review",
            "FAKE_REX_STATUS": "1",
            "FAKE_REX_STDERR": "Error: Neovim didn't open the file\n",
        },
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    ) as process:
        assert process.stderr is not None and process.stdin is not None
        shown = process.stderr.readline()
        waiting = process.poll() is None
        process.stdin.write("\n")
        process.stdin.close()
        status = process.wait()

    assert "Neovim didn't open the file" in shown and waiting and status == 1
