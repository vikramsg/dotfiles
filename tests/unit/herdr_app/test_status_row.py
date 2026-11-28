import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

HERDR_APP = Path(__file__).parents[3] / "herdr-app"
STATUS_ROW = HERDR_APP / "status-row.jq"

NEW_ROW = {
    "id": "status-row",
    "type": "row",
    "size": {"px": 28},
    "resizable": False,
    "children": [
        {"id": "status", "type": "block", "size": {"weight": 1}, "content": {"mod": "status-side", "props": {"side": "left"}}},
        {"id": "usage-limits", "type": "block", "size": {"weight": 1}, "min": 130, "content": {"mod": "usage-limits"}},
        {"id": "status-hint", "type": "block", "size": {"weight": 1}, "content": {"mod": "status-side", "props": {"side": "right"}}},
    ],
}
# gitview's clone of Herdr's main layout.
STOCK = {"id": "status", "type": "block", "size": {"px": 28}, "content": {"mod": "workspace-status"}}
# What usage-limits' install made before #455, and what the live app was restored to.
OLD_SPLIT = {
    "id": "status-row",
    "type": "row",
    "size": {"px": 28},
    "resizable": False,
    "children": [
        {"id": "status", "type": "block", "size": {"weight": 1}, "content": {"mod": "workspace-status"}},
        {"id": "usage-limits", "type": "block", "size": {"weight": 1}, "min": 130, "content": {"mod": "usage-limits"}},
        {"id": "status-spacer", "type": "block", "size": {"weight": 1}, "content": {"mod": "spacer"}},
    ],
}
# #455 over the old split, and over the stock layout.
USAGE_STATUS_ROW = {**OLD_SPLIT, "children": [{"id": "status", "type": "block", "size": {"weight": 1}, "content": {"mod": "usage-status"}}]}
USAGE_STATUS_BARE = {**STOCK, "content": {"mod": "usage-status"}}
CLOCK = {"id": "clock", "type": "block", "size": {"px": 80}, "content": {"mod": "clock"}}


def layout(status_bar: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "column",
        "children": [
            {"id": "work-body", "type": "row", "children": [{"id": "main", "type": "block", "content": {"tab": "active"}}, {"id": "panel", "type": "block", "content": {"mod": "files"}}]},
            status_bar,
        ],
        "floating": [{"id": "app-sidebar-sync", "content": {"mod": "app-sidebar", "props": {"role": "sync"}}, "edge": "bottom", "align": "start"}],
    }


def migrate(value: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["jq", "-f", str(STATUS_ROW)], input=json.dumps(value), capture_output=True, text=True, check=False)


@pytest.mark.parametrize("status_bar", [STOCK, OLD_SPLIT, USAGE_STATUS_ROW, USAGE_STATUS_BARE, NEW_ROW], ids=["stock", "old-split", "455-row", "455-bare", "new"])
def test_a_known_status_bar_becomes_the_three_blocks_and_nothing_else_changes(status_bar: dict[str, Any]) -> None:
    # GIVEN a main-copy whose status bar one of the installers made
    # WHEN it is migrated, and migrated again
    once = migrate(layout(status_bar))
    assert once.returncode == 0, once.stderr
    twice = migrate(json.loads(once.stdout))
    # THEN only the status bar is replaced, and a second run changes nothing
    assert json.loads(once.stdout) == layout(NEW_ROW)
    assert json.loads(twice.stdout) == layout(NEW_ROW)


@pytest.mark.parametrize(
    "value",
    [
        layout({**OLD_SPLIT, "children": [*OLD_SPLIT["children"], CLOCK]}),
        layout({**OLD_SPLIT, "children": [OLD_SPLIT["children"][0], CLOCK]}),
        layout({**STOCK, "content": {"mod": "my-status"}}),
        {**layout(STOCK), "children": [*layout(STOCK)["children"], OLD_SPLIT]},
    ],
    ids=["extra-child", "status-beside-custom-child", "custom-mod", "two-bars"],
)
def test_a_status_bar_the_installers_did_not_make_is_refused(value: dict[str, Any]) -> None:
    # GIVEN a status row with someone else's blocks, a bar of another mod, or two bars
    # WHEN it is migrated
    result = migrate(value)
    # THEN it fails instead of dropping a block, even a status block inside the row
    assert result.returncode != 0
    assert "left unchanged" in result.stderr


def test_the_install_leaves_a_layout_it_refuses_untouched(tmp_path: Path) -> None:
    # GIVEN an app home whose main-copy status row also holds a custom block
    (tmp_path / "mods/status-side").mkdir(parents=True)
    (tmp_path / "mods/status-side/main.js").write_text("")
    (tmp_path / "layouts").mkdir()
    main_copy = tmp_path / "layouts/main-copy.json"
    main_copy.write_text(json.dumps(layout({**OLD_SPLIT, "children": [*OLD_SPLIT["children"], CLOCK]}), indent=2))
    before = main_copy.read_bytes()
    # WHEN usage-limits is installed into it
    result = subprocess.run(
        ["just", "--justfile", str(HERDR_APP / "justfile"), "usage-limits"],
        env={**os.environ, "HERDR_APP_HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    # THEN it stops before fetching or installing anything, and the layout keeps its custom block
    assert result.returncode != 0
    assert main_copy.read_bytes() == before
    assert sorted(path.name for path in (tmp_path / "mods").iterdir()) == ["status-side"]
