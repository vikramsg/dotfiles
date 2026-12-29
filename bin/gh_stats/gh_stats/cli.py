"""Report merged pull request statistics from the authenticated GitHub CLI."""

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from pathlib import Path
from shutil import which
from subprocess import CalledProcessError, run
from typing import TYPE_CHECKING

import click
from pydantic import BaseModel, Field, JsonValue, TypeAdapter, ValidationError
from rich.box import ROUNDED
from rich.console import Console
from rich.table import Table
from rich.text import Text

if TYPE_CHECKING:
    from collections.abc import Callable

type GhRunner = Callable[[list[str]], str]


class _AuthenticatedUser(BaseModel):
    login: str


class _GraphQLError(BaseModel):
    message: JsonValue


class _Repository(BaseModel):
    name: str = Field(alias="nameWithOwner")


class _PullRequestNode(BaseModel):
    github_id: str = Field(alias="id")
    merged_at: str = Field(alias="mergedAt")
    repository: _Repository
    additions: int
    deletions: int


class PullRequest(BaseModel, frozen=True):
    """A merged pull request with its timestamp in UTC."""

    github_id: str
    merged_at: datetime
    repository: str
    additions: int
    deletions: int

    @classmethod
    def from_node(cls, raw_node: JsonValue) -> PullRequest:
        """Read a merged pull request from a GitHub GraphQL search node."""
        try:
            node = _PullRequestNode.model_validate(raw_node, strict=True)
            merged_at = datetime.fromisoformat(node.merged_at)
        except ValueError as error:
            raise click.ClickException("gh returned malformed pull request data.") from error
        if merged_at.tzinfo is None:
            raise click.ClickException("gh returned malformed pull request data.")
        return cls(
            github_id=node.github_id,
            merged_at=merged_at.astimezone(UTC),
            repository=node.repository.name,
            additions=node.additions,
            deletions=node.deletions,
        )


class _PageInfo(BaseModel):
    has_next_page: bool = Field(alias="hasNextPage")
    end_cursor: str | None = Field(alias="endCursor")

    def next_cursor(self) -> str | None:
        if not self.has_next_page:
            return None
        if self.end_cursor in (None, ""):
            raise click.ClickException("gh returned malformed GraphQL pagination data.")
        return self.end_cursor


class _SearchPage(BaseModel):
    issue_count: int = Field(alias="issueCount")
    nodes: list[JsonValue]
    page_info: _PageInfo = Field(alias="pageInfo")

    def pull_requests(self) -> list[PullRequest]:
        return [PullRequest.from_node(node) for node in self.nodes]


class _SearchData(BaseModel):
    search: _SearchPage


class _SearchResponse(BaseModel):
    data: _SearchData


class WeekGroup(BaseModel, frozen=True):
    """Identify a UTC week, optionally narrowed to one repository."""

    monday: date
    repository: str | None = None


class Aggregate(BaseModel):
    """Count merged pull requests, changed lines, and distinct repositories."""

    prs: int = 0
    additions: int = 0
    deletions: int = 0
    repositories: set[str] = Field(default_factory=set)

    @property
    def net(self) -> int:
        """Return the net change in lines."""
        return self.additions - self.deletions

    def add(self, pull_request: PullRequest) -> None:
        """Count one merged pull request in the group."""
        self.prs += 1
        self.additions += pull_request.additions
        self.deletions += pull_request.deletions
        self.repositories.add(pull_request.repository)


def _run_gh(executable: str | None, arguments: list[str]) -> str:
    missing_gh = "GitHub CLI (gh) was not found; install it and authenticate first."
    if executable is None:
        raise click.ClickException(missing_gh)
    try:
        return run(
            [executable, *arguments],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    except FileNotFoundError as error:
        raise click.ClickException(missing_gh) from error
    except CalledProcessError as error:
        detail = (error.stderr or error.stdout or "unknown error").strip()
        raise click.ClickException(f"gh command failed: {detail}") from error


def _read_gh_json(run_gh: GhRunner, arguments: list[str]) -> JsonValue:
    output = run_gh(arguments)
    try:
        return TypeAdapter[JsonValue](JsonValue).validate_json(output)
    except ValidationError as error:
        raise click.ClickException("gh returned malformed JSON.") from error


def _graphql_search_page(
    run_gh: GhRunner, user: str, start_day: date, end_day: date, cursor: str | None = None
) -> _SearchPage:
    query = """
query($queryString: String!, $cursor: String) {
  search(query: $queryString, type: ISSUE, first: 100, after: $cursor) {
    issueCount
    pageInfo { hasNextPage endCursor }
    nodes {
      ... on PullRequest {
        id
        additions
        deletions
        mergedAt
        repository { nameWithOwner }
      }
    }
  }
}
"""
    escaped_user = user.replace("\\", "\\\\").replace('"', '\\"')
    search_query = f'is:pr is:merged author:"{escaped_user}" merged:{start_day.isoformat()}..{end_day.isoformat()}'
    arguments = ["api", "graphql", "-f", f"query={query}", "-f", f"queryString={search_query}"]
    if cursor is not None:
        arguments.extend(["-f", f"cursor={cursor}"])
    payload = _read_gh_json(run_gh, arguments)
    if isinstance(payload, dict) and bool(errors := payload.get("errors")):
        try:
            graphql_errors = TypeAdapter(list[_GraphQLError]).validate_python(errors, strict=True)
        except ValidationError:
            messages = "unknown error"
        else:
            messages = "; ".join(str(error.message) for error in graphql_errors)
        raise click.ClickException(f"GraphQL error: {messages}")
    try:
        return _SearchResponse.model_validate(payload, strict=True).data.search
    except ValidationError as error:
        raise click.ClickException("gh returned malformed GraphQL data.") from error


def _fetch_date_range(run_gh: GhRunner, user: str, start_day: date, end_day: date) -> list[PullRequest]:
    page = _graphql_search_page(run_gh, user, start_day, end_day)
    search_result_cap = 1000
    if page.issue_count > search_result_cap:
        if start_day == end_day:
            raise click.ClickException(
                f"GitHub search matched {page.issue_count:,} pull requests on single day "
                f"{start_day.isoformat()}, exceeding the {search_result_cap:,}-result cap."
            )
        midpoint = start_day + timedelta(days=(end_day - start_day).days // 2)
        return _fetch_date_range(run_gh, user, start_day, midpoint) + _fetch_date_range(
            run_gh, user, midpoint + timedelta(days=1), end_day
        )

    pull_requests = page.pull_requests()
    while (cursor := page.page_info.next_cursor()) is not None:
        page = _graphql_search_page(run_gh, user, start_day, end_day, cursor)
        pull_requests.extend(page.pull_requests())
    return pull_requests


def _week_start(value: datetime) -> date:
    utc_value = value.astimezone(UTC)
    return (utc_value - timedelta(days=utc_value.weekday())).date()


def _number(value: int, style: str = "") -> Text:
    return Text(f"{value:,}", style=style, justify="right")


def _net(value: int) -> Text:
    style = "green" if value > 0 else "red" if value < 0 else "dim"
    prefix = "+" if value > 0 else ""
    return Text(f"{prefix}{value:,}", style=style, justify="right")


def _ordered_rows(
    pull_requests: list[PullRequest], bucket_starts: list[date], *, per_repo: bool
) -> list[tuple[WeekGroup, Aggregate]]:
    groups = aggregate_pull_requests(pull_requests, per_repo=per_repo)
    if not per_repo:
        for monday in bucket_starts:
            groups.setdefault(WeekGroup(monday=monday), Aggregate())
    return sorted(
        groups.items(),
        key=lambda item: (item[0].monday, -item[1].net, (item[0].repository or "").casefold()),
    )


def _report_table(weeks: int, *, per_repo: bool) -> Table:
    repository_title = " by Repository" if per_repo else ""
    table = Table(
        title=f"Merged Pull Requests{repository_title} - Last {weeks} Weeks",
        title_style="bold",
        header_style="bold cyan",
        border_style="bright_black",
        box=ROUNDED,
    )
    table.add_column("Week Start", width=10, min_width=10, max_width=10, no_wrap=True)
    if per_repo:
        table.add_column("Repository", overflow="fold")
    for column in ("PRs", "Added", "Deleted", "Net"):
        table.add_column(column, justify="right")
    if not per_repo:
        table.add_column("Repos", justify="right")
    return table


def _add_table_row(table: Table, key: WeekGroup, aggregate: Aggregate) -> None:
    cells = [Text(key.monday.isoformat(), style="cyan")]
    if key.repository is not None:
        cells.append(Text(key.repository, style="magenta"))
    cells.extend(
        [
            _number(aggregate.prs, "bold" if aggregate.prs else "dim"),
            _number(aggregate.additions, "green" if aggregate.additions else "dim"),
            _number(aggregate.deletions, "red" if aggregate.deletions else "dim"),
            _net(aggregate.net),
        ],
    )
    if key.repository is None:
        cells.append(_number(len(aggregate.repositories)))
    table.add_row(*cells, style="dim" if aggregate.prs == 0 else None)


def _report(run_gh: GhRunner, clock: Callable[[], datetime], weeks: int, *, per_repo: bool) -> None:
    user = fetch_authenticated_user(run_gh)
    end = clock()
    first_monday = _week_start(end) - timedelta(weeks=weeks - 1)
    start = datetime.combine(first_monday, time.min, tzinfo=UTC)
    pull_requests = fetch_pull_requests(run_gh, user, start, end)
    render_results(
        pull_requests,
        week_bucket_starts(start, weeks),
        console=Console(),
        per_repo=per_repo,
    )


def fetch_authenticated_user(run_gh: GhRunner) -> str:
    """Read the login of the authenticated GitHub CLI user."""
    payload = _read_gh_json(run_gh, ["api", "user"])
    try:
        return _AuthenticatedUser.model_validate(payload, strict=True).login
    except ValidationError as error:
        raise click.ClickException("gh returned malformed user data.") from error


def fetch_pull_requests(run_gh: GhRunner, user: str, start: datetime, end: datetime) -> list[PullRequest]:
    """Fetch unique pull requests merged within the inclusive timestamp range."""
    if start.tzinfo is None or end.tzinfo is None or start > end:
        raise click.ClickException("Invalid UTC report range.")
    start_utc = start.astimezone(UTC)
    end_utc = end.astimezone(UTC)
    candidates = _fetch_date_range(run_gh, user, start_utc.date(), end_utc.date())
    pull_requests: dict[str, PullRequest] = {}
    for pull_request in candidates:
        if start_utc <= pull_request.merged_at <= end_utc:
            pull_requests.setdefault(pull_request.github_id, pull_request)
    return list(pull_requests.values())


def week_bucket_starts(start: datetime, weeks: int) -> list[date]:
    """List consecutive weeks starting on the given date."""
    return [start.date() + timedelta(weeks=offset) for offset in range(weeks)]


def aggregate_pull_requests(pull_requests: list[PullRequest], *, per_repo: bool) -> dict[WeekGroup, Aggregate]:
    """Group pull requests by UTC week, with separate repositories on request."""
    groups: defaultdict[WeekGroup, Aggregate] = defaultdict(Aggregate)
    for pull_request in pull_requests:
        key = WeekGroup(
            monday=_week_start(pull_request.merged_at), repository=pull_request.repository if per_repo else None
        )
        groups[key].add(pull_request)
    return dict(groups)


def render_results(
    pull_requests: list[PullRequest],
    bucket_starts: list[date],
    *,
    console: Console,
    per_repo: bool,
) -> None:
    """Print weekly rows, including inactive weeks in the all-repositories view."""
    table = _report_table(len(bucket_starts), per_repo=per_repo)
    previous_week: date | None = None
    for key, aggregate in _ordered_rows(pull_requests, bucket_starts, per_repo=per_repo):
        if per_repo and previous_week is not None and key.monday != previous_week:
            table.add_section()
        previous_week = key.monday
        _add_table_row(table, key, aggregate)
    console.print(table)


def report_command(run_gh: GhRunner, clock: Callable[[], datetime]) -> click.Command:
    """Create the report command with its GitHub CLI runner and clock."""
    return click.Command(
        "gh-stats",
        callback=partial(_report, run_gh, clock),
        context_settings={"help_option_names": ["-h", "--help"]},
        help="Show merged pull request statistics using the authenticated GitHub CLI.",
        params=[
            click.Option(
                ["--weeks"],
                type=click.IntRange(min=1),
                default=10,
                show_default=True,
                help="Number of trailing weeks to include.",
            ),
            click.Option(
                ["--per-repo"],
                is_flag=True,
                help="Show weekly rows for each repository with merged pull requests.",
            ),
        ],
    )


def main() -> None:
    """Run the report with the GitHub CLI on the command path."""
    executable = which("gh")
    gh_path = str(Path(executable).absolute()) if executable is not None else None
    report_command(partial(_run_gh, gh_path), partial(datetime.now, UTC))()


if __name__ == "__main__":
    main()
