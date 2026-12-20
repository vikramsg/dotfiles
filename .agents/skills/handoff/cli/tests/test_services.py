"""The command-line service implementations: the commands they run and the errors they map."""

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import pytest
from fake_services import ScriptedCommands

from models import HandoffError, PermissionOnce, PermissionReject, ReviewRequest, SessionNotFoundError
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


def test_opencode_review_returns_the_final_reply_and_ignores_tool_steps() -> None:
    checkout = Path("/review/coordinator")
    worktree = Path("/review/worktree")
    request = ReviewRequest.from_cli(f"{'a' * 40}..{'b' * 40}", [["just check", "passed"]])
    events = "\n".join(
        [
            '{"type":"text","part":{"messageID":"first","text":"Inspecting the change"}}',
            '{"type":"step_finish","part":{"messageID":"first","reason":"tool-calls"}}',
            '{"type":"text","part":{"messageID":"final","text":"Approve."}}',
            '{"type":"text","part":{"messageID":"final","text":"No findings.\u2028No suggestions."}}',
            '{"type":"step_finish","part":{"messageID":"final","reason":"stop"}}',
        ]
    )
    commands = ScriptedCommands(environment={}, reply=lambda argv, _: subprocess.CompletedProcess(argv, 0, events, ""))

    report = OpenCodeCli(commands=commands).review(checkout, worktree, request)

    assert report == "Approve.\nNo findings.\u2028No suggestions."
    assert commands.calls == [
        (["opencode", "run", "--agent", "reviewer", "--format", "json", request.prompt(worktree)], checkout, "")
    ]


@pytest.mark.parametrize(
    ("exit_code", "stdout", "stderr", "error"),
    [
        (1, "", "model unavailable", "model unavailable"),
        (0, '{"type":"step_finish","part":{"messageID":"x","reason":"stop"}}', "", "without a final text reply"),
    ],
)
def test_opencode_review_reports_failed_runs(
    exit_code: int,
    stdout: str,
    stderr: str,
    error: str,
) -> None:
    commands = ScriptedCommands(
        environment={}, reply=lambda argv, _: subprocess.CompletedProcess(argv, exit_code, stdout, stderr)
    )
    request = ReviewRequest.from_cli(f"{'a' * 40}..{'b' * 40}", [])

    with pytest.raises(HandoffError, match=error):
        OpenCodeCli(commands=commands).review(Path("/review/coordinator"), Path("/review/worktree"), request)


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
