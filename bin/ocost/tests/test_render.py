import copy
from io import StringIO

import pytest
from rich.console import Console

from ocost.models import Cache, ModelRef, ModelUsage, Project, ProjectUsage, Report, StatsResponse, Tokens
from ocost.render import render_report
from ocost.window import Window


def test_render_contains_sorted_costs_and_literal_model_identities(report):
    # GIVEN two models whose ID is shared but provider/variant differ
    report.projects[0].usage.data.models[0].model.id = "[red]literal[/red]"
    output = StringIO()
    # WHEN rendering the report (content checks only, not a visual snapshot)
    Console(file=output, width=160).print(render_report(report, Window(0, 1000, "All time"), width=160, verbose=True))
    text = output.getvalue()
    # THEN cost order and literal identities are retained with readable values
    assert text.index("other / same-model (default)") < text.index("azure / [red]literal[/red] (medium)")
    for value in ["$12.125000", "$10.000000", "$2.125000", "0.01M", "0.00M"]:
        assert value in text
    assert "M = million tokens (rounded to 2 decimals)" not in text
    assert "Roots" in text and "Subs" in text and "Prompts" in text


def test_projects_sorted_and_same_directory_records_not_merged(report, stats_payload):
    # GIVEN two IDs sharing the same directory and prefix
    report.projects[0].project.id = "sameprefix-one"
    payload = copy.deepcopy(stats_payload)
    payload["data"]["cost"] = 99
    report.projects.append(
        ProjectUsage(Project(id="sameprefix-two", canonical="/work/dotfiles"), StatsResponse.model_validate(payload))
    )
    output = StringIO()
    # WHEN reporting both
    Console(file=output, width=160).print(render_report(report, Window(0, 1000, "All time"), width=160))
    text = output.getvalue()
    # THEN both are identifiable and the higher-cost project appears first
    assert text.index("[sameprefix-two]") < text.index("[sameprefix-one]")
    assert "project costs do not reconcile" in text
    assert len(report.json_data()["projects"]) == 2


def test_zero_cost_usage_stays_visible(report):
    # GIVEN recorded tokens/steps without a configured cost
    report.projects[0].usage.data.cost = 0
    for model in report.projects[0].usage.data.models:
        model.cost = 0
    output = StringIO()
    # WHEN displaying usage
    Console(file=output, width=160).print(render_report(report, Window(0, 1000, "All time"), width=160, verbose=True))
    # THEN it remains visible despite having no cost
    assert "same-model" in output.getvalue()
    assert "$0.000000" in output.getvalue()
    assert "0.01M" in output.getvalue()


@pytest.mark.parametrize("width", [80, 160])
def test_tokens_use_millions_without_changing_costs_counts_or_json(report, width):
    # GIVEN usage with distinct token categories and exact API values
    tokens = report.projects[0].usage.data.tokens
    tokens.input = 467662
    tokens.output = 5903
    tokens.reasoning = 7693
    tokens.cache.read = 1669628
    tokens.cache.write = 0
    original = copy.deepcopy(report.json_data())
    output = StringIO()
    # WHEN rendering either layout without color
    Console(file=output, width=width, no_color=True).print(
        render_report(report, Window(0, 1000, "All time"), width=width, verbose=True)
    )
    # THEN token units are explicit, while dollars, step counts and JSON retain their meaning
    text = output.getvalue()
    for value in ["0.47M", "0.01M", "1.67M", "0.00M", "$12.125000", "20 assistant steps"]:
        assert value in text
    assert "M = million tokens (rounded to 2 decimals)" not in text
    assert "467,662" not in text
    assert report.json_data() == original


def test_empty_window_has_explicit_empty_state(stats_payload):
    # GIVEN no usage in the selected window
    data = stats_payload["data"]
    for field in ["cost", "sessions", "subagents", "prompts", "steps"]:
        data[field] = 0
    data["tokens"] = {"input": 0, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}}
    data["models"] = []
    report = Report(StatsResponse.model_validate(stats_payload), [])
    output = StringIO()
    # WHEN rendering the report
    Console(file=output).print(render_report(report, Window(0, 1000, "Today"), width=80))
    # THEN empty usage is clear, not confused with an error
    assert "No project usage in this window." in output.getvalue()
    assert "$0.000000" in output.getvalue()


def test_compact_report_prioritizes_project_and_model_costs(report):
    output = StringIO()
    Console(file=output, width=160, no_color=True).print(render_report(report, Window(0, 1000, "All time"), width=160))
    text = output.getvalue()

    assert text.index("By project") < text.index("By model")
    assert "Total tokens" not in text
    assert "M = million tokens (rounded to 2 decimals)" not in text
    assert len(text.splitlines()) <= 30


@pytest.fixture
def report_with_six_model_variants(report):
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


def test_compact_model_table_shows_five_highest_cost_variants_with_tokens(report_with_six_model_variants):
    output = StringIO()
    Console(file=output, width=80, no_color=True).print(
        render_report(report_with_six_model_variants, Window(0, 1000, "All time"), width=80)
    )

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


def test_verbose_model_tables_show_all_variants_with_tokens_in_cost_order(report_with_six_model_variants):
    output = StringIO()
    Console(file=output, width=80, no_color=True).print(
        render_report(report_with_six_model_variants, Window(0, 1000, "All time"), width=80, verbose=True)
    )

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


def test_json_keeps_optional_absence_and_unknown_fields(report, stats_payload):
    # GIVEN API fields unused by the renderer and an omitted variant
    # WHEN serializing for machines
    data = report.json_data()
    # THEN no defaults are injected and no unknown fields disappear
    assert {key: value for key, value in data.items() if key != "projects"} == stats_payload
    assert data["projects"][0]["usage"] == stats_payload


def test_json_keeps_deeply_nested_project_metadata(stats_payload):
    # GIVEN
    metadata = {"value": "kept"}
    # The report adds nesting around a project after serializing its usage.
    for _ in range(251):
        metadata = {"child": metadata}
    overall = StatsResponse.model_validate(stats_payload)
    usage = StatsResponse.model_validate({**stats_payload, "requestMetadata": metadata})
    report = Report(overall, [ProjectUsage(Project(id="p1", canonical="/work/dotfiles"), usage)])

    # WHEN
    data = report.json_data()

    # THEN
    assert data["projects"][0]["usage"]["requestMetadata"] == metadata
