import importlib.util
import subprocess
from pathlib import Path

import pytest


@pytest.fixture
def adapter():
    path = Path(__file__).parents[1] / "adapt.py"
    spec = importlib.util.spec_from_file_location("rexdiff_adapt", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def upstream():
    # Only the two upstream edit sites are needed to check generation's file contract.
    return """local BIN = "/mise/rexdiff"
-- The rex package of rexdiff finds the cwd the same way. The shell flavor
-- gives rexdiff the login environment, such as EDITOR.
local function open_rexdiff(ctx, placement, direction, config)
  local s = must(rex.session.new_split{
    anchor_id = ctx.block_id,
  })
end
"""


def test_repeated_generation_preserves_upstream(adapter, upstream, tmp_path):
    source = tmp_path / "rexdiff_toggle.lua"
    output = tmp_path / "rexdiff_full_height_toggle.lua"
    source.write_text(upstream)
    command = ["uv", "run", "--no-project", "--script", adapter.__file__, str(source), str(output)]
    subprocess.run(command, check=True)
    first = output.read_bytes()
    subprocess.run(command, check=True)
    assert output.read_bytes() == first
    assert source.read_text() == upstream


@pytest.mark.parametrize("site", ["open_rexdiff declaration", "split anchor"])
@pytest.mark.parametrize("count", [0, 2])
def test_upstream_drift_leaves_destination_untouched(adapter, upstream, tmp_path, site, count):
    expected = {
        "open_rexdiff declaration": (
            "-- The rex package of rexdiff finds the cwd the same way. The shell flavor\n"
            "-- gives rexdiff the login environment, such as EDITOR.\n"
            "local function open_rexdiff(ctx, placement, direction, config)\n"
        ),
        "split anchor": "  local s = must(rex.session.new_split{\n    anchor_id = ctx.block_id,\n",
    }[site]
    changed = upstream.replace(expected, expected * count)
    source = tmp_path / "upstream.lua"
    output = tmp_path / "derived.lua"
    source.write_text(changed)
    output.write_text("previous valid module")
    result = subprocess.run(
        ["uv", "run", "--no-project", "--script", adapter.__file__, str(source), str(output)],
        text=True,
        capture_output=True,
    )
    assert result.returncode == 1
    assert f"expected one {site}, found {count}" in result.stderr
    assert output.read_text() == "previous valid module"
    assert source.read_text() == changed


def test_output_cannot_overwrite_upstream(adapter, upstream, tmp_path):
    source = tmp_path / "upstream.lua"
    source.write_text(upstream)
    result = subprocess.run(
        ["uv", "run", "--no-project", "--script", adapter.__file__, str(source), str(source)],
        text=True,
        capture_output=True,
    )
    assert result.returncode == 2
    assert "upstream and output must differ" in result.stderr
    assert source.read_text() == upstream
