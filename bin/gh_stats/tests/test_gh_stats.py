from datetime import UTC, date, datetime, timedelta
from functools import partial
from io import StringIO
from re import findall
from typing import TYPE_CHECKING

import pytest
from click import ClickException
from click.testing import CliRunner
from rich.console import Console

from gh_stats.cli import (
    PullRequest,
    WeekGroup,
    _run_gh,
    aggregate_pull_requests,
    fetch_authenticated_user,
    fetch_pull_requests,
    render_results,
    report_command,
    week_bucket_starts,
)

if TYPE_CHECKING:
    from pathlib import Path


def test_default_view_uses_10_weeks_and_monday_date(now: datetime, login_response: str) -> None:
    # GIVEN
    responses = GhResponses(
        login_response,
        """{"data":{"search":{"issueCount":1,"pageInfo":{"hasNextPage":false,"endCursor":null},"nodes":[
            {"id":"PR1","mergedAt":"2026-07-15T09:00:00Z","repository":{"nameWithOwner":"acme/widgets"},
             "additions":10,"deletions":3}
        ]}}}""",
    )
    command = report_command(responses.run, lambda: now)
    expected_weeks = 10

    # WHEN
    result = CliRunner().invoke(command)

    # THEN
    assert result.exit_code == 0
    assert responses.calls[0] == ["api", "user"]
    assert 'queryString=is:pr is:merged author:"octocat" merged:2026-05-11..2026-07-17' in responses.calls[1]
    assert "╭" in result.output
    assert "Week Start" in result.output
    assert "2026-07-13" in result.output
    assert "2026-W29" not in result.output
    assert "acme/widgets" not in result.output
    assert len(findall(r"\b\d{4}-\d{2}-\d{2}\b", result.output)) == expected_weeks


def test_week_view_has_exactly_n_monday_buckets_including_inactive_weeks(
    now: datetime, login_response: str, july_7_response: str
) -> None:
    # GIVEN
    responses = GhResponses(login_response, july_7_response)
    command = report_command(responses.run, lambda: now)

    # WHEN
    starts = week_bucket_starts(datetime(2026, 6, 29, tzinfo=UTC), 3)
    result = CliRunner().invoke(command, ["--weeks", "3"])

    # THEN
    assert starts == [date(2026, 6, 29), date(2026, 7, 6), date(2026, 7, 13)]
    assert result.exit_code == 0
    assert tuple(result.output.count(monday) for monday in ("2026-06-29", "2026-07-06", "2026-07-13")) == (1, 1, 1)
    assert "2026-07-13 │   0" in result.output


def test_per_repo_view_calculates_weekly_repository_aggregates(now: datetime, login_response: str) -> None:
    # GIVEN
    responses = GhResponses(
        login_response,
        """{"data":{"search":{"issueCount":3,"pageInfo":{"hasNextPage":false,"endCursor":null},"nodes":[
            {"id":"PR1","mergedAt":"2026-07-15T09:00:00Z","repository":{"nameWithOwner":"acme/widgets"},
             "additions":10,"deletions":3},
            {"id":"PR2","mergedAt":"2026-07-08T09:00:00Z","repository":{"nameWithOwner":"acme/widgets"},
             "additions":4,"deletions":9},
            {"id":"PR3","mergedAt":"2026-07-14T09:00:00Z","repository":{"nameWithOwner":"acme/api"},
             "additions":8,"deletions":1}
        ]}}}""",
    )
    command = report_command(responses.run, lambda: now)

    # WHEN
    result = CliRunner().invoke(command, ["--weeks", "2", "--per-repo"])

    # THEN
    assert result.exit_code == 0
    assert "Repository" in result.output
    assert "acme/widgets" in result.output
    assert "acme/api" in result.output
    assert "2026-07-06" in result.output
    assert "2026-07-13" in result.output
    assert "Overall Summary" not in result.output


def test_aggregation_keeps_weeks_and_repositories_separate() -> None:
    # GIVEN
    pull_requests = [
        PullRequest(
            github_id="PR1",
            merged_at=datetime(2026, 7, 15, 9, tzinfo=UTC),
            repository="acme/widgets",
            additions=10,
            deletions=3,
        ),
        PullRequest(
            github_id="PR2",
            merged_at=datetime(2026, 7, 8, 9, tzinfo=UTC),
            repository="acme/widgets",
            additions=4,
            deletions=9,
        ),
        PullRequest(
            github_id="PR3",
            merged_at=datetime(2026, 7, 14, 9, tzinfo=UTC),
            repository="acme/api",
            additions=8,
            deletions=1,
        ),
    ]

    # WHEN
    groups = aggregate_pull_requests(pull_requests, per_repo=True)

    # THEN
    widgets_week = groups[WeekGroup(monday=date(2026, 7, 13), repository="acme/widgets")]
    assert (widgets_week.prs, widgets_week.additions) == (1, 10)


def test_per_repo_view_only_shows_rows_with_prs(now: datetime, login_response: str, july_7_response: str) -> None:
    # GIVEN
    responses = GhResponses(login_response, july_7_response)
    command = report_command(responses.run, lambda: now)

    # WHEN
    result = CliRunner().invoke(command, ["--weeks", "3", "--per-repo"])

    # THEN
    assert result.exit_code == 0
    assert "2026-07-06" in result.output
    assert "acme/api" in result.output
    assert "2026-06-29" not in result.output
    assert "2026-07-13" not in result.output


def test_per_repo_view_separates_weeks_and_sorts_each_week_by_net(now: datetime, login_response: str) -> None:
    # GIVEN
    responses = GhResponses(
        login_response,
        """{"data":{"search":{"issueCount":3,"pageInfo":{"hasNextPage":false,"endCursor":null},"nodes":[
            {"id":"PR1","mergedAt":"2026-07-06T09:00:00Z","repository":{"nameWithOwner":"acme/lower-net"},
             "additions":10,"deletions":8},
            {"id":"PR2","mergedAt":"2026-07-07T09:00:00Z","repository":{"nameWithOwner":"acme/higher-net"},
             "additions":20,"deletions":1},
            {"id":"PR3","mergedAt":"2026-07-13T09:00:00Z","repository":{"nameWithOwner":"acme/next-week"},
             "additions":5,"deletions":1}
        ]}}}""",
    )
    command = report_command(responses.run, lambda: now)
    expected_dividers = 2

    # WHEN
    result = CliRunner().invoke(command, ["--weeks", "2", "--per-repo"])

    # THEN
    assert result.exit_code == 0
    assert result.output.index("acme/higher-net") < result.output.index("acme/lower-net")
    assert result.output.index("acme/lower-net") < result.output.index("acme/next-week")
    assert result.output.count("├") == expected_dividers


def test_weeks_must_be_positive(now: datetime) -> None:
    # GIVEN
    responses = GhResponses()
    command = report_command(responses.run, lambda: now)
    usage_error = 2

    # WHEN
    result = CliRunner().invoke(command, ["--weeks", "0"])

    # THEN
    assert result.exit_code == usage_error
    assert "x>=1" in result.output


def test_cli_reports_gh_errors(now: datetime, tmp_path: Path) -> None:
    # GIVEN
    command = report_command(partial(_run_gh, str(tmp_path / "gh")), lambda: now)

    # WHEN
    result = CliRunner().invoke(command)

    # THEN
    assert result.exit_code == 1
    assert "GitHub CLI (gh) was not found" in result.output


def test_fetch_rejects_graphql_errors(now: datetime) -> None:
    # GIVEN
    responses = GhResponses('{"errors":[{"message":"bad query"}]}')

    # WHEN
    with pytest.raises(ClickException) as error:
        fetch_pull_requests(responses.run, "octocat", now - timedelta(weeks=1), now)

    # THEN
    assert error.value.message == "GraphQL error: bad query"


def test_fetch_uses_bounded_search_and_paginates(now: datetime) -> None:
    # GIVEN
    responses = GhResponses(
        """{"data":{"search":{"issueCount":2,"pageInfo":{"hasNextPage":true,"endCursor":"next"},"nodes":[
            {"id":"PR1","mergedAt":"2026-07-10T12:00:00Z","repository":{"nameWithOwner":"acme/api"},
             "additions":3,"deletions":1}
        ]}}}""",
        """{"data":{"search":{"issueCount":2,"pageInfo":{"hasNextPage":false,"endCursor":null},"nodes":[
            {"id":"PR2","mergedAt":"2026-07-11T12:00:00Z","repository":{"nameWithOwner":"acme/api"},
             "additions":3,"deletions":1}
        ]}}}""",
    )

    # WHEN
    result = fetch_pull_requests(responses.run, "octocat", datetime(2026, 7, 7, 6, tzinfo=UTC), now)

    # THEN
    assert [item.github_id for item in result] == ["PR1", "PR2"]
    assert 'queryString=is:pr is:merged author:"octocat" merged:2026-07-07..2026-07-17' in responses.calls[0]
    assert "cursor=next" in responses.calls[1]


def test_fetch_preserves_exact_timestamp_bounds(now: datetime) -> None:
    # GIVEN
    responses = GhResponses(
        """{"data":{"search":{"issueCount":4,"pageInfo":{"hasNextPage":false,"endCursor":null},"nodes":[
            {"id":"EARLY","mergedAt":"2026-07-07T05:59:59Z","repository":{"nameWithOwner":"acme/api"},
             "additions":3,"deletions":1},
            {"id":"START","mergedAt":"2026-07-07T06:00:00Z","repository":{"nameWithOwner":"acme/api"},
             "additions":3,"deletions":1},
            {"id":"END","mergedAt":"2026-07-17T08:00:00-04:00","repository":{"nameWithOwner":"acme/api"},
             "additions":3,"deletions":1},
            {"id":"LATE","mergedAt":"2026-07-17T12:00:01Z","repository":{"nameWithOwner":"acme/api"},
             "additions":3,"deletions":1}
        ]}}}""",
    )

    # WHEN
    result = fetch_pull_requests(responses.run, "octocat", datetime(2026, 7, 7, 6, tzinfo=UTC), now)

    # THEN
    assert [item.github_id for item in result] == ["START", "END"]
    assert result[1].merged_at.isoformat() == "2026-07-17T12:00:00+00:00"


def test_capped_search_partitions_on_days_and_deduplicates(now: datetime) -> None:
    # GIVEN
    responses = GhResponses(
        '{"data":{"search":{"issueCount":1001,"pageInfo":{"hasNextPage":false,"endCursor":null},"nodes":[null]}}}',
        """{"data":{"search":{"issueCount":1,"pageInfo":{"hasNextPage":false,"endCursor":null},"nodes":[
            {"id":"SAME","mergedAt":"2026-07-10T12:00:00Z","repository":{"nameWithOwner":"acme/api"},
             "additions":3,"deletions":1}
        ]}}}""",
        """{"data":{"search":{"issueCount":1,"pageInfo":{"hasNextPage":false,"endCursor":null},"nodes":[
            {"id":"SAME","mergedAt":"2026-07-14T12:00:00Z","repository":{"nameWithOwner":"acme/api"},
             "additions":3,"deletions":1}
        ]}}}""",
    )
    expected_queries = 3

    # WHEN
    result = fetch_pull_requests(responses.run, "octocat", datetime(2026, 7, 7, tzinfo=UTC), now)

    # THEN
    assert len(result) == 1
    assert len(responses.calls) == expected_queries
    assert 'queryString=is:pr is:merged author:"octocat" merged:2026-07-07..2026-07-17' in responses.calls[0]
    assert 'queryString=is:pr is:merged author:"octocat" merged:2026-07-07..2026-07-12' in responses.calls[1]
    assert 'queryString=is:pr is:merged author:"octocat" merged:2026-07-13..2026-07-17' in responses.calls[2]


def test_fetch_rejects_single_day_over_github_cap(now: datetime) -> None:
    # GIVEN
    responses = GhResponses(
        '{"data":{"search":{"issueCount":1001,"pageInfo":{"hasNextPage":false,"endCursor":null},"nodes":[]}}}',
    )

    # WHEN
    with pytest.raises(ClickException) as error:
        fetch_pull_requests(responses.run, "octocat", datetime(2026, 7, 17, tzinfo=UTC), now)

    # THEN
    assert "single day 2026-07-17, exceeding the 1,000-result cap" in error.value.message


@pytest.mark.parametrize(
    ("response", "message"),
    [
        ('{"data":{"search":{"issueCount":1,"nodes":[]}}}', "malformed GraphQL data"),
        (
            '{"data":{"search":{"issueCount":1,"pageInfo":{"hasNextPage":false,"endCursor":null},"nodes":[null]}}}',
            "malformed pull request data",
        ),
        (
            '{"data":{"search":{"issueCount":1,"pageInfo":{"hasNextPage":true,"endCursor":null},"nodes":[]}}}',
            "malformed GraphQL pagination data",
        ),
    ],
)
def test_fetch_reports_the_malformed_part_of_a_search_response(now: datetime, response: str, message: str) -> None:
    # GIVEN
    responses = GhResponses(response)

    # WHEN
    with pytest.raises(ClickException) as error:
        fetch_pull_requests(responses.run, "octocat", now - timedelta(weeks=1), now)

    # THEN
    assert message in error.value.message


@pytest.mark.parametrize("per_repo", [False, True])
def test_narrow_output_keeps_full_monday_date(*, per_repo: bool) -> None:
    # GIVEN
    output = StringIO()
    console = Console(file=output, width=60, no_color=True)
    pull_request = PullRequest(
        github_id="PR1",
        merged_at=datetime(2026, 7, 15, 9, tzinfo=UTC),
        repository="acme/a-very-long-repository-name",
        additions=10,
        deletions=3,
    )

    # WHEN
    render_results([pull_request], [date(2026, 7, 13)], per_repo=per_repo, console=console)

    # THEN
    assert "2026-07-13" in output.getvalue()
    assert "2026-\n" not in output.getvalue()


def test_fetch_rejects_malformed_output() -> None:
    # GIVEN
    responses = GhResponses("not json")

    # WHEN
    with pytest.raises(ClickException) as error:
        fetch_authenticated_user(responses.run)

    # THEN
    assert "malformed JSON" in error.value.message


def test_help_only_describes_agreed_options(now: datetime) -> None:
    # GIVEN
    responses = GhResponses()
    command = report_command(responses.run, lambda: now)

    # WHEN
    result = CliRunner().invoke(command, ["--help"])

    # THEN
    assert result.exit_code == 0
    assert "--weeks INTEGER RANGE" in result.output
    assert "[default: 10;" in result.output
    assert "x>=1]" in result.output
    assert "--per-repo" in result.output
    assert not any(option in result.output for option in ("--group-by", "--summary", "--no-color", "--user"))


@pytest.fixture
def now() -> datetime:
    return datetime(2026, 7, 17, 12, tzinfo=UTC)


@pytest.fixture
def login_response() -> str:
    return '{"login":"octocat"}'


@pytest.fixture
def july_7_response() -> str:
    return """{"data":{"search":{"issueCount":1,"pageInfo":{"hasNextPage":false,"endCursor":null},"nodes":[
        {"id":"PR1","mergedAt":"2026-07-07T09:00:00Z","repository":{"nameWithOwner":"acme/api"},
         "additions":3,"deletions":1}
    ]}}}"""


class GhResponses:
    def __init__(self, *responses: str) -> None:
        self.responses = iter(responses)
        self.calls: list[list[str]] = []

    def run(self, arguments: list[str]) -> str:
        self.calls.append(arguments)
        return next(self.responses)
