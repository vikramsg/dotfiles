"""The command-line service implementations: the commands they run and the errors they map."""

import json
import subprocess
from pathlib import Path

import pytest
from fake_services import ScriptedCommands

from models import HandoffError, SessionNotFoundError
from processes import Commands
from services import AgyCli, GitHubCli, OpenCodeCli


def test_opencode_calls_the_api_through_the_cli() -> None:
    commands = ScriptedCommands(
        environment={}, reply=lambda argv, _: subprocess.CompletedProcess(argv, 0, '{"data": {"id": "msg_1"}}', "")
    )

    message_id = OpenCodeCli(commands=commands).steer("ses_1", "brief")

    assert message_id == "msg_1"
    [(argv, _, _)] = commands.calls
    assert argv[:4] == ["opencode", "api", "post", "/api/session/ses_1/prompt"]
    assert json.loads(argv[argv.index("--data") + 1]) == {"text": "brief", "delivery": "steer"}


@pytest.mark.parametrize(
    ("stdout", "error"),
    [('{"_tag": "SessionNotFoundError"}', SessionNotFoundError), ('{"_tag": "Forbidden"}', HandoffError)],
)
def test_opencode_maps_a_missing_session_and_keeps_the_error_body(stdout: str, error: type[HandoffError]) -> None:
    commands = ScriptedCommands(
        environment={}, reply=lambda argv, _: subprocess.CompletedProcess(argv, 1, stdout, "HTTP 404")
    )

    with pytest.raises(error) as raised:
        OpenCodeCli(commands=commands).session("ses_1")

    assert type(raised.value) is error
    assert stdout in str(raised.value)


def test_github_edits_the_issue_body_from_stdin_in_the_checkout() -> None:
    commands = ScriptedCommands(environment={}, reply=lambda argv, _: subprocess.CompletedProcess(argv, 0, "", ""))

    GitHubCli(commands=commands, checkout=Path("/repo")).set_issue_body(5, "body")

    assert commands.calls == [(["gh", "issue", "edit", "5", "--body-file", "-"], Path("/repo"), "body")]


def test_agy_refuses_when_agy_is_not_on_path(tmp_path: Path) -> None:
    with pytest.raises(HandoffError, match="agy is not on PATH"):
        AgyCli(commands=Commands(environment={"PATH": str(tmp_path)})).require_installed()
