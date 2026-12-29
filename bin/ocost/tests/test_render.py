import json
from io import StringIO
from typing import TYPE_CHECKING

import pytest
from rich.console import Console

from ocost.models import Cache, ModelRef, ModelUsage, Project, ProjectUsage, Report, StatsResponse, Tokens
from ocost.render import render_report
from ocost.window import Window

from .payloads import ProjectRows

if TYPE_CHECKING:
    from pydantic import JsonValue


def test_render_contains_sorted_costs_and_literal_model_identities(report: Report, window: Window) -> None:
    # GIVEN
    report.projects[0].usage.data.models[0].model.id = "[red]literal[/red]"
    output = StringIO()

    # WHEN
    Console(file=output, width=160).print(render_report(report, window, width=160, verbose=True))

    # THEN
    text = output.getvalue()
    assert text.index("other / same-model (default)") < text.index("azure / [red]literal[/red] (medium)")
    for value in ["$12.125000", "$10.000000", "$2.125000", "0.01M", "0.00M"]:
        assert value in text
    assert "M = million tokens (rounded to 2 decimals)" not in text
    for heading in ["Roots", "Subs", "Prompts"]:
        assert heading in text


def test_projects_sorted_and_same_directory_records_not_merged(report: Report, window: Window) -> None:
    # GIVEN
    first_project = report.projects[0]
    first_project.project.id = "sameprefix-one"
    usage = first_project.usage.model_copy(deep=True)
    usage.data.cost = 99
    report.projects.append(
        ProjectUsage(project=Project(id="sameprefix-two", canonical=first_project.project.canonical), usage=usage)
    )
    output = StringIO()

    # WHEN
    Console(file=output, width=160).print(render_report(report, window, width=160))
    data = ProjectRows.model_validate_json(report.to_json())

    # THEN
    text = output.getvalue()
    assert text.index("[sameprefix-two]") < text.index("[sameprefix-one]")
    assert "project costs do not reconcile" in text
    assert [row.project.id for row in data.projects] == ["sameprefix-two", "sameprefix-one"]


def test_zero_cost_usage_stays_visible(report: Report, window: Window) -> None:
    # GIVEN
    report.projects[0].usage.data.cost = 0
    for model in report.projects[0].usage.data.models:
        model.cost = 0
    output = StringIO()

    # WHEN
    Console(file=output, width=160).print(render_report(report, window, width=160, verbose=True))

    # THEN
    assert "same-model" in output.getvalue()
    assert "$0.000000" in output.getvalue()
    assert "0.01M" in output.getvalue()


@pytest.mark.parametrize("width", [80, 160])
def test_tokens_use_millions_without_changing_costs_counts_or_json(report: Report, window: Window, width: int) -> None:
    # GIVEN
    tokens = report.projects[0].usage.data.tokens
    tokens.input = 467662
    tokens.output = 5903
    tokens.reasoning = 7693
    tokens.cache.read = 1669628
    tokens.cache.write = 0
    original = report.to_json()
    output = StringIO()

    # WHEN
    Console(file=output, width=width, no_color=True).print(render_report(report, window, width=width, verbose=True))

    # THEN
    text = output.getvalue()
    for value in ["0.47M", "0.01M", "1.67M", "0.00M", "$12.125000", "20 assistant steps"]:
        assert value in text
    assert "M = million tokens (rounded to 2 decimals)" not in text
    assert "467,662" not in text
    assert report.to_json() == original


def test_empty_window_has_explicit_empty_state(stats_data: dict[str, JsonValue]) -> None:
    # GIVEN
    stats_data.update(cost=0, sessions=0, subagents=0, prompts=0, steps=0, models=[])
    stats_data["tokens"] = {"input": 0, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}}
    report = Report(overall=StatsResponse.model_validate({"data": stats_data}), projects=[])
    window = Window(start_ms=0, end_ms=1000, label="Today")
    output = StringIO()

    # WHEN
    Console(file=output).print(render_report(report, window, width=80))

    # THEN
    assert "No project usage in this window." in output.getvalue()
    assert "$0.000000" in output.getvalue()


def test_compact_report_prioritizes_project_and_model_costs(report: Report, window: Window) -> None:
    # GIVEN
    max_lines = 30
    output = StringIO()

    # WHEN
    Console(file=output, width=160, no_color=True).print(render_report(report, window, width=160))

    # THEN
    text = output.getvalue()

    assert text.index("By project") < text.index("By model")
    assert "Total tokens" not in text
    assert "M = million tokens (rounded to 2 decimals)" not in text
    assert len(text.splitlines()) <= max_lines


def test_compact_model_table_shows_five_highest_cost_variants_with_tokens(
    report_with_six_model_variants: Report, window: Window
) -> None:
    # GIVEN
    output = StringIO()

    # WHEN
    Console(file=output, width=80, no_color=True).print(render_report(report_with_six_model_variants, window, width=80))

    # THEN
    text = output.getvalue()
    rows = [line.split()[-4:] for line in text.splitlines() if "provider / same-model" in line and "$" in line]
    assert rows == [
        ["(variant-6)", "$6.000000", "26", "15"],
        ["(variant-5)", "$5.000000", "25", "1,015"],
        ["(variant-4)", "$4.000000", "24", "2,015"],
        ["(variant-3)", "$3.000000", "23", "3,015"],
        ["(variant-2)", "$2.000000", "22", "4,015"],
    ]
    assert "… 1 more — use --verbose" in text


def test_verbose_model_tables_show_all_variants_with_tokens_in_cost_order(
    report_with_six_model_variants: Report, window: Window
) -> None:
    # GIVEN
    output = StringIO()

    # WHEN
    Console(file=output, width=80, no_color=True).print(
        render_report(report_with_six_model_variants, window, width=80, verbose=True)
    )

    # THEN
    text = output.getvalue()
    rows = [line.split()[-4:] for line in text.splitlines() if "provider / same-model" in line and "$" in line]
    overall_rows = [
        ["(variant-6)", "$6.000000", "26", "15"],
        ["(variant-5)", "$5.000000", "25", "1,015"],
        ["(variant-4)", "$4.000000", "24", "2,015"],
        ["(variant-3)", "$3.000000", "23", "3,015"],
        ["(variant-2)", "$2.000000", "22", "4,015"],
        ["(variant-1)", "$1.000000", "21", "5,015"],
    ]
    project_rows = [
        ["(variant-6)", "$3.000000", "6", "6"],
        ["(variant-5)", "$2.500000", "5", "506"],
        ["(variant-4)", "$2.000000", "4", "1,006"],
        ["(variant-3)", "$1.500000", "3", "1,506"],
        ["(variant-2)", "$1.000000", "2", "2,006"],
        ["(variant-1)", "$0.500000", "1", "2,506"],
    ]
    assert rows == overall_rows + project_rows


def test_json_keeps_optional_absence_and_unknown_fields(report: Report, stats_payload: dict[str, JsonValue]) -> None:
    # GIVEN
    expected = {
        **stats_payload,
        "projects": [{"project": {"id": "p&1", "canonical": "/work/dotfiles"}, "usage": stats_payload}],
    }

    # WHEN
    output = report.to_json()

    # THEN
    assert json.loads(output) == expected


def test_json_keeps_deeply_nested_project_metadata(stats_payload: dict[str, JsonValue]) -> None:
    # GIVEN
    metadata: dict[str, JsonValue] = {"value": "kept"}
    # The report adds nesting around a project after serializing its usage.
    for _ in range(251):
        metadata = {"child": metadata}
    project = {"id": "p1", "canonical": "/work/dotfiles"}
    project_payload = {**stats_payload, "requestMetadata": metadata}
    overall = StatsResponse.model_validate(stats_payload)
    usage = StatsResponse.model_validate(project_payload)
    report = Report(
        overall=overall,
        projects=[ProjectUsage(project=Project.model_validate(project), usage=usage)],
    )

    # WHEN
    output = report.to_json()

    # THEN
    assert json.loads(output) == {**stats_payload, "projects": [{"project": project, "usage": project_payload}]}


@pytest.fixture
def window() -> Window:
    return Window(start_ms=0, end_ms=1000, label="All time")


@pytest.fixture
def report_with_six_model_variants(report: Report) -> Report:
    models = [
        ModelUsage(
            model=ModelRef(providerID="provider", id="same-model", variant=f"variant-{cost}"),
            cost=cost,
            steps=20 + cost,
            tokens=Tokens(input=(6 - cost) * 1000 + 1, output=2, reasoning=3, cache=Cache(read=4, write=5)),
        )
        for cost in range(1, 7)
    ]
    report.overall.data.models = models
    report.projects[0].usage.data.models = [
        ModelUsage(
            model=model.model,
            cost=model.cost / 2,
            steps=model.steps - 20,
            tokens=Tokens(input=model.tokens.input // 2, output=1, reasoning=1, cache=Cache(read=2, write=2)),
        )
        for model in models
    ]
    return report
