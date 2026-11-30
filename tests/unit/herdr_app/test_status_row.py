import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest


@pytest.mark.parametrize(
    "status_bar",
    [
        {"id": "status", "type": "block", "size": {"px": 28}, "content": {"mod": "workspace-status"}},
        {
            "id": "status-row",
            "type": "row",
            "children": [
                {"id": "status", "type": "block", "content": {"mod": "workspace-status"}},
                {"id": "usage-limits", "type": "block", "content": {"mod": "usage-limits"}},
                {"id": "status-spacer", "type": "block", "content": {"mod": "spacer"}},
            ],
        },
        {"id": "status-row", "type": "row", "children": [{"id": "status", "type": "block", "content": {"mod": "usage-status"}}]},
        {"id": "status", "type": "block", "content": {"mod": "usage-status"}},
    ],
    ids=["stock", "usage-limits-split", "usage-status-row", "usage-status-block"],
)
def test_an_earlier_status_bar_becomes_status_usage_and_hint_and_nothing_else_changes(pytestconfig: pytest.Config, status_bar: dict[str, Any]) -> None:
    # GIVEN main-copy with a status bar an earlier install made, beside panes and a floating block
    status_row = pytestconfig.rootpath / "herdr-app" / "status-row.jq"
    panes = {"id": "work-body", "type": "row", "children": [{"id": "main", "type": "block", "content": {"tab": "active"}}, {"id": "panel", "type": "block", "content": {"mod": "files"}}]}
    floating = [{"id": "app-sidebar-sync", "content": {"mod": "app-sidebar", "props": {"role": "sync"}}, "edge": "bottom", "align": "start"}]
    layout = {"type": "column", "children": [panes, status_bar], "floating": floating}

    # WHEN it is migrated, and the result migrated again
    once = subprocess.run(["jq", "-f", str(status_row)], input=json.dumps(layout), capture_output=True, text=True, check=True)
    migrated = json.loads(once.stdout)
    twice = subprocess.run(["jq", "-f", str(status_row)], input=once.stdout, capture_output=True, text=True, check=True)

    # THEN the bar is Herdr's status, usage-limits and the hint, in that order; the rest is
    # as it was; and the second run keeps the bar
    bar = migrated["children"][1]
    assert [(block["id"], block["content"]["mod"], block["content"].get("props", {}).get("side")) for block in bar["children"]] == [
        ("status", "status-side", "left"),
        ("usage-limits", "usage-limits", None),
        ("status-hint", "status-side", "right"),
    ]
    assert migrated["children"][0] == panes
    assert migrated["floating"] == floating
    assert json.loads(twice.stdout) == migrated


def test_a_status_bar_already_status_usage_and_hint_keeps_its_sizes_and_props(pytestconfig: pytest.Config) -> None:
    # GIVEN main-copy whose three-block bar was resized and given props by hand
    status_row = pytestconfig.rootpath / "herdr-app" / "status-row.jq"
    layout = {
        "type": "column",
        "children": [
            {"id": "main", "type": "block", "content": {"tab": "active"}},
            {
                "id": "status-row",
                "type": "row",
                "size": {"px": 42},
                "children": [
                    {"id": "status", "type": "block", "size": {"weight": 2}, "content": {"mod": "status-side", "props": {"side": "left"}}},
                    {"id": "usage-limits", "type": "block", "min": 240, "content": {"mod": "usage-limits", "props": {"border": False}}},
                    {"id": "status-hint", "type": "block", "content": {"mod": "status-side", "props": {"side": "right"}}},
                ],
            },
        ],
    }

    # WHEN it is migrated
    result = subprocess.run(["jq", "-f", str(status_row)], input=json.dumps(layout), capture_output=True, text=True, check=True)

    # THEN the layout is the same
    assert json.loads(result.stdout) == layout


@pytest.mark.parametrize(
    "status_bars",
    [
        [
            {
                "id": "status-row",
                "type": "row",
                "children": [
                    {"id": "status", "type": "block", "content": {"mod": "workspace-status"}},
                    {"id": "usage-limits", "type": "block", "content": {"mod": "usage-limits"}},
                    {"id": "status-spacer", "type": "block", "content": {"mod": "spacer"}},
                    {"id": "clock", "type": "block", "content": {"mod": "clock"}},
                ],
            }
        ],
        [
            {
                "id": "status-row",
                "type": "row",
                "children": [
                    {"id": "status", "type": "block", "content": {"mod": "workspace-status"}},
                    {"id": "clock", "type": "block", "content": {"mod": "clock"}},
                ],
            }
        ],
        [
            {
                "id": "status-row",
                "type": "row",
                "children": [
                    {"id": "status", "type": "block", "content": {"mod": "status-side", "props": {"side": "right"}}},
                    {"id": "usage-limits", "type": "block", "content": {"mod": "usage-limits"}},
                    {"id": "status-hint", "type": "block", "content": {"mod": "status-side", "props": {"side": "left"}}},
                ],
            }
        ],
        [{"id": "status", "type": "block", "content": {"mod": "my-status"}}],
        [
            {"id": "status", "type": "block", "content": {"mod": "workspace-status"}},
            {"id": "status", "type": "block", "content": {"mod": "workspace-status"}},
        ],
    ],
    ids=["split-with-a-custom-block", "stock-status-beside-a-custom-block", "sides-swapped", "another-mod", "two-bars"],
)
def test_a_status_bar_the_installers_did_not_make_is_refused(pytestconfig: pytest.Config, status_bars: list[dict[str, Any]]) -> None:
    # GIVEN main-copy with a status bar holding someone else's block, wired otherwise, or twice
    status_row = pytestconfig.rootpath / "herdr-app" / "status-row.jq"
    layout = {"type": "column", "children": [{"id": "main", "type": "block", "content": {"tab": "active"}}, *status_bars]}

    # WHEN it is migrated
    result = subprocess.run(["jq", "-f", str(status_row)], input=json.dumps(layout), capture_output=True, text=True, check=False)

    # THEN it is refused (5: jq's status for the program's error()), and no layout comes out
    assert result.returncode == 5
    assert result.stdout == ""


def test_the_install_stops_at_a_refused_status_bar_before_fetching_or_changing_anything(pytestconfig: pytest.Config, tmp_path: Path) -> None:
    # GIVEN an app home whose main-copy status row also holds a custom block
    app_home = tmp_path / "herdr-app"
    (app_home / "mods" / "status-side").mkdir(parents=True)
    (app_home / "mods" / "status-side" / "main.js").write_text("")
    (app_home / "layouts").mkdir()
    main_copy = app_home / "layouts" / "main-copy.json"
    main_copy.write_text(
        json.dumps(
            {
                "type": "column",
                "children": [
                    {"id": "main", "type": "block", "content": {"tab": "active"}},
                    {
                        "id": "status-row",
                        "type": "row",
                        "children": [
                            {"id": "status", "type": "block", "content": {"mod": "workspace-status"}},
                            {"id": "clock", "type": "block", "content": {"mod": "clock"}},
                        ],
                    },
                ],
            },
            indent=2,
        )
    )
    before = main_copy.read_bytes()
    git_trace = tmp_path / "git-trace"

    # WHEN usage-limits is installed into it, with git tracing every command it runs
    result = subprocess.run(
        ["just", "--justfile", str(pytestconfig.rootpath / "herdr-app" / "justfile"), "usage-limits"],
        env={**os.environ, "HERDR_APP_HOME": str(app_home), "GIT_TRACE": str(git_trace)},
        capture_output=True,
        text=True,
        check=False,
    )

    # THEN the layout check refused it (jq's 5) before git ran, and the layout and mods are as they were
    assert result.returncode == 5
    assert not git_trace.exists()
    assert main_copy.read_bytes() == before
    assert [path.name for path in (app_home / "mods").iterdir()] == ["status-side"]
