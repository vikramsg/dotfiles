import base64
import copy
import json
import subprocess
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from ocost.models import Cache, Tokens

from .payloads import ProjectRows, ReportOutput

if TYPE_CHECKING:
    from pydantic import JsonValue

    from .fakes import UsageService


def test_json_preserves_responses_and_authenticates_using_registration(
    api_server: UsageService,
    cli_environment: dict[str, str],
    executable: str,
    tmp_path: Path,
) -> None:
    # GIVEN
    days = 7
    api_server.data.pop("activeDays")
    api_server.data["active_days"] = "preserve unrecognized input"

    # WHEN
    result = subprocess.run(
        [executable, "--days", str(days), "--json"],
        env=cli_environment,
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=False,
    )

    # THEN
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    requests = api_server.requests
    expected_auth = "Basic " + base64.b64encode(b"opencode:fixture-password").decode()
    assert all(request.authorization == expected_auth for request in requests)
    stats_path = "/api/experimental/session/stats"
    assert {request.path for request in requests} == {"/api/project", stats_path}
    queries = [request.query for request in requests if request.path == stats_path]
    assert len(queries) == len(api_server.projects) + 1
    overall_query = next(query for query in queries if "project" not in query)
    project_query = next(query for query in queries if "project" in query)
    assert project_query["project"] == ["p&1"]
    assert overall_query["from"] == project_query["from"]
    assert overall_query["to"] == project_query["to"]
    duration_ms = int(overall_query["to"][0]) - int(overall_query["from"][0])
    assert duration_ms == timedelta(days=days) / timedelta(milliseconds=1)
    expected_usage = {
        **api_server.metadata,
        "data": {
            **api_server.data,
            "range": {"from": int(overall_query["from"][0]), "to": int(overall_query["to"][0])},
        },
    }
    assert json.loads(result.stdout) == {
        **expected_usage,
        "projects": [{"project": api_server.projects[0], "usage": expected_usage}],
    }


@pytest.mark.parametrize("arguments", [[], ["--days", "0"], ["--days", "7"]])
@pytest.mark.usefixtures("api_server")
def test_terminal_report_defaults_to_compact_project_and_model_costs(
    cli_environment: dict[str, str], executable: str, arguments: list[str]
) -> None:
    # GIVEN
    max_lines = 30

    # WHEN
    result = subprocess.run([executable, *arguments], env=cli_environment, text=True, capture_output=True, check=False)

    # THEN
    assert result.returncode == 0, result.stderr
    for text in [
        "OpenCode usage",
        "By project",
        "By model",
        "dotfiles",
        "azure",
        "medium",
        "other",
        "default",
        "$12.125000",
    ]:
        assert text in result.stdout
    assert "Total tokens" not in result.stdout
    assert "M = million tokens (rounded to 2 decimals)" not in result.stdout
    assert len(result.stdout.splitlines()) <= max_lines
    assert "\x1b[" not in result.stdout
    assert "fixture-password" not in result.stdout + result.stderr


@pytest.mark.usefixtures("api_server")
def test_verbose_terminal_report_includes_token_usage(cli_environment: dict[str, str], executable: str) -> None:
    # GIVEN
    arguments = [executable, "--verbose"]

    # WHEN
    result = subprocess.run(arguments, env=cli_environment, text=True, capture_output=True, check=False)

    # THEN
    assert result.returncode == 0, result.stderr
    assert "Total tokens" in result.stdout
    assert "0.01M" in result.stdout
    assert "M = million tokens (rounded to 2 decimals)" not in result.stdout


@pytest.mark.parametrize("selector", ["p&1", "/work/dotfiles", "dotfiles"])
@pytest.mark.usefixtures("api_server_with_archive")
def test_exclude_project_removes_selected_usage_from_json_totals(
    cli_environment: dict[str, str],
    executable: str,
    selector: str,
) -> None:
    # GIVEN
    zero_tokens = Tokens(input=0, output=0, reasoning=0, cache=Cache(read=0, write=0))

    # WHEN
    result = subprocess.run(
        [executable, "--json", "--exclude-project", selector],
        env=cli_environment,
        text=True,
        capture_output=True,
        check=False,
    )

    # THEN
    assert result.returncode == 0, result.stderr
    report = ReportOutput.model_validate_json(result.stdout)
    assert [row.project.id for row in report.projects] == ["archive"]
    totals = report.data
    assert totals.cost == totals.sessions == totals.subagents == totals.prompts == totals.steps == 0
    assert totals.tokens == zero_tokens
    assert totals.models == []
    assert totals.activity == []
    assert totals.active_days == 0
    assert totals.streak == 0
    assert totals.tools is not None
    assert totals.tools.model_extra == {"mode": "summary"}
    assert totals.tools.totals.model_dump() == {"calls": 0, "succeeded": 0, "failed": 0, "unfinished": 0}


def test_exclusion_accounts_for_duplicate_model_rows(
    api_server: UsageService, cli_environment: dict[str, str], executable: str
) -> None:
    # GIVEN
    models = api_server.data["models"]
    if not isinstance(models, list):
        pytest.fail("Expected a list of model usage rows")
    models.append(copy.deepcopy(models[0]))

    # WHEN
    result = subprocess.run(
        [executable, "--json", "--exclude-project", "dotfiles"],
        env=cli_environment,
        text=True,
        capture_output=True,
        check=False,
    )

    # THEN
    assert result.returncode == 0, result.stderr
    report = ReportOutput.model_validate_json(result.stdout)
    assert report.data.models == []


@pytest.mark.usefixtures("api_server_with_archive")
def test_repeated_exclusions_adjust_terminal_and_json_reports(cli_environment: dict[str, str], executable: str) -> None:
    # GIVEN
    arguments = ["--exclude-project", "p&1", "--exclude-project", "p&1", "--exclude-project", "archive"]

    # WHEN
    json_result = subprocess.run(
        [executable, "--json", *arguments], env=cli_environment, text=True, capture_output=True, check=False
    )
    terminal_result = subprocess.run(
        [executable, "--verbose", *arguments], env=cli_environment, text=True, capture_output=True, check=False
    )

    # THEN
    assert json_result.returncode == terminal_result.returncode == 0
    report = ProjectRows.model_validate_json(json_result.stdout)
    assert report.projects == []
    assert "No project usage in this window." in terminal_result.stdout
    assert "No model usage." in terminal_result.stdout


@pytest.mark.parametrize(
    ("selector", "additional_projects", "message"),
    [
        ("missing", [], "Unknown project selector"),
        ("dotfiles", [{"id": "other", "canonical": "/other/dotfiles", "sandboxes": []}], "Ambiguous project selector"),
    ],
)
def test_invalid_exclude_project_never_emits_partial_report(
    api_server: UsageService,
    cli_environment: dict[str, str],
    executable: str,
    selector: str,
    additional_projects: list[dict[str, JsonValue]],
    message: str,
) -> None:
    # GIVEN
    api_server.projects.extend(additional_projects)

    # WHEN
    result = subprocess.run(
        [executable, "--json", "--exclude-project", selector],
        env=cli_environment,
        text=True,
        capture_output=True,
        check=False,
    )

    # THEN
    assert result.returncode == 1
    assert result.stdout == ""
    assert message in result.stderr


@pytest.mark.parametrize(
    "arguments", [["--days", "-1"], ["--days", "1.5"], ["--days"], ["--days", "1000000"], ["--wat"]]
)
def test_invalid_arguments_never_contact_service(
    api_server: UsageService, cli_environment: dict[str, str], executable: str, arguments: list[str]
) -> None:
    # GIVEN
    click_usage_exit_code = 2

    # WHEN
    result = subprocess.run([executable, *arguments], env=cli_environment, text=True, capture_output=True, check=False)

    # THEN
    assert result.returncode == click_usage_exit_code
    assert api_server.requests == []


def test_help_works_without_registration(cli_environment: dict[str, str], executable: str) -> None:
    # GIVEN
    arguments = [executable, "--help"]

    # WHEN
    result = subprocess.run(arguments, env=cli_environment, text=True, capture_output=True, check=False)

    # THEN
    assert result.returncode == 0
    assert "--days" in result.stdout
    assert "--json" in result.stdout
    assert "--verbose" in result.stdout
    assert "--exclude-project" in result.stdout


@pytest.mark.parametrize("arguments", [[], ["--json"]])
def test_project_failure_never_emits_partial_report(
    api_server: UsageService, cli_environment: dict[str, str], executable: str, arguments: list[str]
) -> None:
    # GIVEN
    api_server.project_status = HTTPStatus.INTERNAL_SERVER_ERROR

    # WHEN
    result = subprocess.run([executable, *arguments], env=cli_environment, text=True, capture_output=True, check=False)

    # THEN
    assert result.returncode == 1
    assert result.stdout == ""
    assert "HTTP 500" in result.stderr
    assert "do not echo" not in result.stderr


def test_missing_registration_is_an_error_not_zero_usage(cli_environment: dict[str, str], executable: str) -> None:
    # GIVEN
    arguments = [executable]

    # WHEN
    result = subprocess.run(arguments, env=cli_environment, text=True, capture_output=True, check=False)

    # THEN
    assert result.returncode == 1
    assert result.stdout == ""
    assert "Start OpenCode V2" in result.stderr


@pytest.mark.parametrize("xdg_environment", [{}, {"XDG_STATE_HOME": ""}])
def test_default_registration_path_is_resolved_at_cli_boundary(
    api_server: UsageService,
    cli_environment: dict[str, str],
    executable: str,
    xdg_environment: dict[str, str],
) -> None:
    # GIVEN
    state = Path(cli_environment.pop("XDG_STATE_HOME"))
    cli_environment.update(xdg_environment)
    path = Path(cli_environment["HOME"]) / ".local/state/opencode/service.json"
    path.parent.mkdir(parents=True)
    (state / "opencode/service.json").rename(path)

    # WHEN
    result = subprocess.run([executable, "--json"], env=cli_environment, text=True, capture_output=True, check=False)

    # THEN
    assert result.returncode == 0, result.stderr
    report = ReportOutput.model_validate_json(result.stdout)
    assert report.data.cost == api_server.data["cost"]
    assert api_server.requests


@pytest.fixture
def api_server_with_archive(api_server: UsageService) -> UsageService:
    api_server.projects.append({"id": "archive", "canonical": "/work/archive", "sandboxes": []})
    api_server.project_data["archive"] = {
        **api_server.data,
        "cost": 0,
        "sessions": 0,
        "subagents": 0,
        "prompts": 0,
        "steps": 0,
        "models": [],
        "tokens": {"input": 0, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}},
    }
    return api_server
