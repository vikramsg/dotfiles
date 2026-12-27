"""The command-line service implementations: the commands they run and the errors they map."""

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import pytest
from fake_services import ScriptedCommands

from models import AssistantMessage, HandoffError, PermissionOnce, PermissionReject, SessionNotFoundError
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
    ("messages", "expected"),
    [
        ([], None),
        (
            [
                {
                    "id": "msg_1",
                    "finish": "stop",
                    "time": {"completed": 1},
                    "content": [
                        {"type": "text", "text": "First"},
                        {"type": "tool", "name": "read"},
                        {"type": "text", "text": "Last"},
                    ],
                }
            ],
            AssistantMessage(id="msg_1", finish="stop", completed=True, text="First\nLast"),
        ),
        (
            [{"id": "msg_2", "time": {}, "content": [{"type": "text", "text": "Streaming"}]}],
            AssistantMessage(id="msg_2", finish=None, completed=False, text="Streaming"),
        ),
    ],
)
def test_opencode_parses_the_latest_assistant_message_at_the_boundary(
    messages: list[dict[str, Any]], expected: AssistantMessage | None
) -> None:
    commands = ScriptedCommands(
        environment={},
        reply=lambda argv, _: subprocess.CompletedProcess(argv, 0, json.dumps({"data": messages}), ""),
    )

    assert OpenCodeCli(commands=commands).latest_assistant_message("ses_1") == expected


def test_opencode_rejects_invalid_assistant_text_at_the_boundary() -> None:
    messages = [{"id": "msg_1", "time": {}, "content": [{"type": "text", "text": 42}]}]
    commands = ScriptedCommands(
        environment={},
        reply=lambda argv, _: subprocess.CompletedProcess(argv, 0, json.dumps({"data": messages}), ""),
    )

    with pytest.raises(HandoffError, match="assistant text is not a string"):
        OpenCodeCli(commands=commands).latest_assistant_message("ses_1")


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


@pytest.mark.parametrize(
    ("reply", "method", "route", "query", "body"),
    [
        (
            lambda cli: cli.reply_permission("ses_1", "per_1", PermissionReject(message="no")),
            "post",
            "/api/session/ses_1/permission/per_1/reply",
            {},
            {"decision": "reject", "message": "no"},
        ),
        (
            lambda cli: cli.reply_permission("ses_1", "per_1", PermissionOnce()),
            "post",
            "/api/session/ses_1/permission/per_1/reply",
            {},
            {"decision": "once"},
        ),
        (
            lambda cli: cli.reply_form("ses_1", "frm_1", {"pick": ["a"]}),
            "post",
            "/api/session/ses_1/form/frm_1/reply",
            {},
            {"answer": {"pick": ["a"]}},
        ),
        (
            lambda cli: cli.cancel_form("ses_1", "frm_a#b", "not now & later"),
            "delete",
            "/api/session/ses_1/form/frm_a%23b",
            {"message": ["not now & later"]},
            None,
        ),
    ],
)
def test_opencode_replies_to_pending_requests(
    reply: Callable[[OpenCodeCli], None],
    method: str,
    route: str,
    query: dict[str, list[str]],
    body: dict[str, Any] | None,
) -> None:
    commands = ScriptedCommands(environment={}, reply=lambda argv, _: subprocess.CompletedProcess(argv, 0, "", ""))

    reply(OpenCodeCli(commands=commands))

    [(argv, _, _)] = commands.calls
    sent_route, _, sent_query = argv[3].partition("?")
    assert argv[:3] == ["opencode", "api", method]
    assert (sent_route, parse_qs(sent_query)) == (route, query)
    assert (json.loads(argv[argv.index("--data") + 1]) if "--data" in argv else None) == body


def test_github_edits_the_issue_body_from_stdin_in_the_checkout() -> None:
    commands = ScriptedCommands(environment={}, reply=lambda argv, _: subprocess.CompletedProcess(argv, 0, "", ""))

    GitHubCli(commands=commands, checkout=Path("/repo")).set_issue_body(5, "body")

    assert commands.calls == [(["gh", "issue", "edit", "5", "--body-file", "-"], Path("/repo"), "body")]


def test_agy_refuses_when_agy_is_not_on_path(tmp_path: Path) -> None:
    with pytest.raises(HandoffError, match="agy is not on PATH"):
        AgyCli(commands=Commands(environment={"PATH": str(tmp_path)})).require_installed()
