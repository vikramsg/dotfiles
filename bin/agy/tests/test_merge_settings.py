import copy
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import merge_settings
import pytest


@pytest.fixture
def statusline_script() -> Path:
    return Path(__file__).resolve().parents[3] / "agy" / "statusline.sh"


@pytest.fixture
def statusline_env() -> dict[str, str]:
    """The test process environment without AGY_OSC7577_STATE; publishing tests add it."""
    return {key: value for key, value in os.environ.items() if key != "AGY_OSC7577_STATE"}


@pytest.fixture
def full_payload() -> dict:
    """A payload with every part of the row, shaped like agy 1.5.29's; layout tests add terminal_width."""
    return {
        "cycle_mode": "auto",
        "model": {"id": "Gemini 4 Neon (High)", "display_name": "Gemini 4 Neon (High)", "effort": "high"},
        "quota": {
            "3p-5h": {"remaining_fraction": 1},
            "3p-weekly": {"remaining_fraction": 0.703424, "reset_in_seconds": 188980},
            "gemini-5h": {"remaining_fraction": 0.511244, "reset_in_seconds": 11730},
            "gemini-weekly": {"remaining_fraction": 0.40801594, "reset_in_seconds": 185293},
        },
    }


def write_json(path: Path, data: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def test_creates_target_with_owner_only_permissions(tmp_path: Path) -> None:
    source = write_json(
        tmp_path / "source.json",
        {"statusLine": {"type": "command", "command": "~/.gemini/antigravity-cli/statusline.sh", "enabled": True}},
    )
    target = tmp_path / "nested" / "settings.json"

    assert merge_settings.main(["--source", str(source), "--target", str(target)]) == 0
    assert json.loads(target.read_text(encoding="utf-8")) == json.loads(source.read_text(encoding="utf-8"))
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_merges_managed_keys_and_preserves_host_local_keys(tmp_path: Path) -> None:
    source = write_json(
        tmp_path / "source.json",
        {
            "$schema": "https://antigravity.google/schemas/v1/settings.json",
            "statusLine": {
                "type": "command",
                "command": "~/.gemini/antigravity-cli/statusline.sh",
                "enabled": True,
            },
        },
    )
    target = write_json(
        tmp_path / "settings.json",
        {
            "statusLine": {
                "type": "",
                "command": "",
                "enabled": True,
                "padding": 1,
            },
            "trustedWorkspaces": ["/Users/example/work"],
            "model": "Gemini 4 Neon (High)",
        },
    )

    assert merge_settings.main(["--source", str(source), "--target", str(target)]) == 0

    result = json.loads(target.read_text(encoding="utf-8"))
    assert result == {
        "$schema": "https://antigravity.google/schemas/v1/settings.json",
        "statusLine": {
            "type": "command",
            "command": "~/.gemini/antigravity-cli/statusline.sh",
            "enabled": True,
            "padding": 1,
        },
        "trustedWorkspaces": ["/Users/example/work"],
        "model": "Gemini 4 Neon (High)",
    }
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_running_again_leaves_target_unchanged(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = write_json(tmp_path / "source.json", {"notifications": True})
    target = tmp_path / "settings.json"

    assert merge_settings.main(["--source", str(source), "--target", str(target)]) == 0
    first_stat = target.stat()
    capsys.readouterr()

    assert merge_settings.main(["--source", str(source), "--target", str(target)]) == 0
    second_stat = target.stat()

    assert second_stat.st_ino == first_stat.st_ino
    assert second_stat.st_mtime_ns == first_stat.st_mtime_ns
    assert "already up to date" in capsys.readouterr().out


def test_tightens_loose_permissions_even_when_contents_match(tmp_path: Path) -> None:
    source = write_json(tmp_path / "source.json", {"notifications": True})
    target = write_json(tmp_path / "settings.json", {"notifications": True})
    os.chmod(target, 0o644)

    assert merge_settings.main(["--source", str(source), "--target", str(target)]) == 0
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_rejects_symlink_target_without_modifying_linked_file(tmp_path: Path) -> None:
    source = write_json(tmp_path / "source.json", {"notifications": True})
    real_file = write_json(tmp_path / "real.json", {"trustedWorkspaces": ["/tmp/repo"]})
    target = tmp_path / "settings.json"
    target.symlink_to(real_file)

    assert merge_settings.main(["--source", str(source), "--target", str(target)]) == 1
    assert target.is_symlink()
    assert json.loads(real_file.read_text(encoding="utf-8")) == {"trustedWorkspaces": ["/tmp/repo"]}


@pytest.mark.parametrize("bad_content", ["{not valid json", "[]"])
def test_rejects_invalid_target_without_overwriting(tmp_path: Path, bad_content: str) -> None:
    source = write_json(tmp_path / "source.json", {"notifications": True})
    target = tmp_path / "settings.json"
    target.write_text(bad_content, encoding="utf-8")

    assert merge_settings.main(["--source", str(source), "--target", str(target)]) == 1
    assert target.read_text(encoding="utf-8") == bad_content
    assert list(tmp_path.glob(".settings.*.tmp")) == []


def merge_cli(source: Path, target: Path, home: Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "HOME": str(home)}
    return subprocess.run(
        [sys.executable, str(Path(merge_settings.__file__)), "--source", str(source), "--target", str(target)],
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )


@pytest.mark.parametrize("home", [Path("/Users/vikramsingh"), Path("/home/vikram_orbio_earth")])
def test_creates_target_with_expanded_permissions(tmp_path: Path, home: Path) -> None:
    source = write_json(
        tmp_path / "source.json",
        {"permissions": {"allow": ["read_file(~/.config)", "write_file(~/.herdr/worktrees)", "command(git)"]}},
    )
    original = source.read_bytes()
    target = tmp_path / "nested" / "settings.json"

    result = merge_cli(source, target, home)

    assert result.returncode == 0, result.stderr
    assert json.loads(target.read_text()) == {
        "permissions": {
            "allow": [f"read_file({home}/.config)", f"write_file({home}/.herdr/worktrees)", "command(git)"]
        }
    }
    assert source.read_bytes() == original
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


@pytest.mark.parametrize("category", ["allow", "deny", "ask"])
def test_expands_managed_paths_in_each_permission_category(category: str) -> None:
    assert merge_settings.merge_permissions(
        {}, {category: ["read_file(~/.config)", "write_file(~/output)"]}, Path("/home/test")
    ) == {category: ["read_file(/home/test/.config)", "write_file(/home/test/output)"]}


@pytest.mark.parametrize(
    "rule",
    [
        "read_file(/absolute/path)",
        "write_file(/absolute/path)",
        "read_file(*)",
        "write_file(*)",
        "read_file(relative/path)",
        "read_file(~)",
        "write_file(~otheruser/path)",
        "read_file(path/~/file)",
        "read_file($HOME/.config)",
        "command(~/bin/git)",
        "unsandboxed(*)",
        "unsandboxed(~/bin/git)",
        "read_url(~/host)",
        "execute_url(~/host)",
        "mcp(~/tool)",
        "read_file(~/.config",
        "write_file ~/.config)",
        "read_file (~/.config)",
        "prefix read_file(~/.config)",
        "read_file(~/.config) trailing",
        "read_file(~/.config)\n",
        "",
    ],
)
def test_path_expansion_leaves_other_rules_verbatim(rule: str) -> None:
    assert merge_settings.expand_path_rule(rule, Path("/home/test")) == rule


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        ("read_file(~/folder with spaces)", "read_file(/home/test/folder with spaces)"),
        ("write_file(~/folder (copy))", "write_file(/home/test/folder (copy))"),
        ("read_file(~/)", "read_file(/home/test/)"),
        ("write_file(~//output)", "write_file(/home/test//output)"),
    ],
)
def test_path_expansion_preserves_literal_path_characters(rule: str, expected: str) -> None:
    assert merge_settings.expand_path_rule(rule, Path("/home/test")) == expected


@pytest.mark.parametrize("category", ["allow", "deny", "ask"])
def test_permission_union_deduplicates_after_expansion_without_mutation(category: str) -> None:
    base = {category: ["command(local)", "read_file(/home/test/.config)", "command(local)"]}
    managed = {category: ["read_file(~/.config)", "command(git)", "command(git)", "command(local)"]}
    original_base, original_managed = copy.deepcopy(base), copy.deepcopy(managed)

    result = merge_settings.merge_permissions(base, managed, Path("/home/test"))

    assert result == {category: ["command(local)", "read_file(/home/test/.config)", "command(git)"]}
    assert merge_settings.merge_permissions(result, managed, Path("/home/test")) == result
    assert base == original_base
    assert managed == original_managed


@pytest.mark.parametrize("managed", [{}, {"allow": [], "deny": [], "ask": []}])
def test_permission_union_preserves_host_only_categories_and_empty_overrides(managed: dict) -> None:
    base = {
        "allow": ["command(local)", "command(local)"],
        "deny": ["command(sudo)", "command(sudo)"],
        "ask": ["command(rm)", "command(rm)"],
    }
    assert merge_settings.merge_permissions(base, managed, Path("/home/test")) == {
        "allow": ["command(local)"], "deny": ["command(sudo)"], "ask": ["command(rm)"]
    }
    assert merge_settings.merge_permissions({}, {}, Path("/home/test")) == {}


def test_permission_union_preserves_conflicting_local_rules() -> None:
    assert merge_settings.merge_permissions(
        {"deny": ["command(git)"], "ask": ["command(gh)"]},
        {"allow": ["command(git)", "command(gh)"]},
        Path("/home/test"),
    ) == {"deny": ["command(git)"], "ask": ["command(gh)"], "allow": ["command(git)", "command(gh)"]}


def test_permission_union_keeps_local_spelling_and_malformed_strings() -> None:
    assert merge_settings.merge_permissions(
        {"allow": ["read_file(~/.config)", "not a rule", "not a rule"]},
        {"allow": ["read_file(~/.config)", "read_file(~/.config", "not a rule"]},
        Path("/home/test"),
    ) == {
        "allow": ["read_file(~/.config)", "not a rule", "read_file(/home/test/.config)", "read_file(~/.config"]
    }


def test_merge_settings_keeps_generic_merge_behavior(tmp_path: Path) -> None:
    base = {
        "trustedWorkspaces": ["/local"],
        "statusLine": {"command": "~/statusline.sh", "padding": 1},
        "custom": {"permissions": {"allow": ["command(local)"]}},
        "permissions": {"future": {"local": True}, "allow": ["command(local)"]},
    }
    managed = {
        "trustedWorkspaces": ["/managed"],
        "statusLine": {"enabled": True},
        "custom": {"permissions": {"allow": ["command(managed)"]}},
        "permissions": {"future": {"managed": True}, "allow": ["command(managed)"]},
    }
    source = write_json(tmp_path / "source.json", managed)
    target = write_json(tmp_path / "settings.json", base)
    original_base, original_managed = copy.deepcopy(base), copy.deepcopy(managed)

    assert merge_settings.merge_settings(source, target, Path("/home/test"))
    assert json.loads(target.read_text()) == {
        "trustedWorkspaces": ["/managed"],
        "statusLine": {"command": "~/statusline.sh", "padding": 1, "enabled": True},
        "custom": {"permissions": {"allow": ["command(managed)"]}},
        "permissions": {"future": {"local": True, "managed": True}, "allow": ["command(local)", "command(managed)"]},
    }
    merge_settings.deep_merge(base, managed)
    assert base == original_base
    assert managed == original_managed


@pytest.mark.parametrize("permissions", [None, [], "opaque", {"allow": None}, {"allow": ["command(local)"] * 2}])
def test_source_without_permissions_leaves_local_permissions_untouched(tmp_path: Path, permissions: object) -> None:
    source = write_json(tmp_path / "source.json", {"notifications": True})
    target = write_json(tmp_path / "settings.json", {"permissions": permissions})

    assert merge_settings.merge_settings(source, target, Path("/home/test"))
    assert json.loads(target.read_text()) == {"permissions": permissions, "notifications": True}
    assert not merge_settings.merge_settings(source, target, Path("/home/test"))


@pytest.mark.parametrize("current", [{}, {"permissions": {}}, {"permissions": {"deny": ["command(sudo)"]}}])
def test_absent_permission_keys_are_empty_not_errors(tmp_path: Path, current: dict) -> None:
    source = write_json(tmp_path / "source.json", {"permissions": {"allow": ["command(git)"]}})
    target = write_json(tmp_path / "settings.json", current)

    assert merge_settings.merge_settings(source, target, Path("/home/test"))
    assert json.loads(target.read_text())["permissions"] == {
        **current.get("permissions", {}), "allow": ["command(git)"]
    }


@pytest.mark.parametrize("origin", ["managed", "host-local"])
@pytest.mark.parametrize(
    "permissions",
    [None, [], "invalid"]
    + [{category: value} for category in ("allow", "deny", "ask") for value in (None, {}, "command(git)", [1], [None])],
)
def test_rejects_invalid_permission_shapes_before_writing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], origin: str, permissions: object
) -> None:
    source = write_json(
        tmp_path / "source.json",
        {"permissions": permissions if origin == "managed" else {"allow": ["command(git)"]}},
    )
    target = write_json(
        tmp_path / "settings.json",
        {"permissions": permissions if origin == "host-local" else {}, "trustedWorkspaces": ["/local"]},
    )
    original = target.read_bytes()
    original_stat = target.stat()

    assert merge_settings.main(["--source", str(source), "--target", str(target)]) == 1
    assert f"{origin} permissions" in capsys.readouterr().err
    assert target.read_bytes() == original
    assert target.stat().st_mode == original_stat.st_mode
    assert target.stat().st_ino == original_stat.st_ino
    assert list(tmp_path.glob(".settings.*.tmp")) == []
    if origin == "managed":
        missing_target = tmp_path / "missing" / "settings.json"
        assert merge_settings.main(["--source", str(source), "--target", str(missing_target)]) == 1
        assert not missing_target.parent.exists()


@pytest.mark.parametrize("home", [Path("/Users/vikramsingh"), Path("/home/vikram_orbio_earth")])
def test_repository_permissions_install_and_repeat_without_clobbering_local_state(tmp_path: Path, home: Path) -> None:
    source = Path(__file__).resolve().parents[3] / "agy" / "settings.json"
    original = source.read_bytes()
    current = {
        "trustedWorkspaces": ["/local/work"],
        "permissions": {
            "allow": ["command(local)", f"read_file({home}/.config)", "command(local)"],
            "deny": ["command(local-denied)", "command(local-denied)"],
            "ask": ["command(git push)"],
        },
    }
    target = write_json(tmp_path / "settings.json", current)

    first = merge_cli(source, target, home)

    assert first.returncode == 0, first.stderr
    result = json.loads(target.read_text())
    assert result["permissions"] == {
        "allow": [
            "command(local)",
            f"read_file({home}/.config)",
            f"write_file({home}/.herdr/worktrees)",
            f"read_file({home}/.local)",
            "command(*)",
            "unsandboxed(*)",
        ],
        "deny": [
            "command(local-denied)",
            "command(rm -rf)",
            "command(sudo)",
            "unsandboxed(rm -rf)",
            "unsandboxed(sudo)",
        ],
        "ask": current["permissions"]["ask"],
    }
    assert result["trustedWorkspaces"] == current["trustedWorkspaces"]
    assert result["statusLine"]["command"] == "~/.gemini/antigravity-cli/statusline.sh"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    first_stat = target.stat()

    second = merge_cli(source, target, home)

    assert second.returncode == 0, second.stderr
    assert "already up to date" in second.stdout
    assert target.stat().st_ino == first_stat.st_ino
    assert target.stat().st_mtime_ns == first_stat.st_mtime_ns
    assert source.read_bytes() == original


@pytest.mark.parametrize(
    ("model_name", "expected"),
    [
        ("Gemini 4 Neon (High)", "Gemini 4 Neon (High) · ▄ 46%(2d) · 5h ▆ 70%(4h5m)"),
        ("Claude Sonnet 5.5", "Claude Sonnet 5.5 · ▂ 25%(2h) · 5h ▄ 42%(1h30m)"),
        ("GPT-6", "GPT-6 · ▂ 25%(2h) · 5h ▄ 42%(1h30m)"),
    ],
)
def test_statusline_selects_active_model_family_buckets(
    statusline_script: Path, statusline_env: dict[str, str], model_name: str, expected: str
) -> None:
    payload = {
        "model": {"display_name": model_name},
        "quota": {
            "gemini-weekly": {"remaining_fraction": 0.46, "reset_in_seconds": 180000},
            "gemini-5h": {"remaining_fraction": 0.70, "reset_in_seconds": 14700},
            "3p-weekly": {"remaining_fraction": 0.25, "reset_in_seconds": 7200},
            "3p-5h": {"remaining_fraction": 0.42, "reset_in_seconds": 5400},
        },
    }

    result = subprocess.run([str(statusline_script)], input=json.dumps(payload), text=True, capture_output=True, env=statusline_env)

    assert result.returncode == 0, result.stderr
    assert re.sub(r"\x1b\[[0-9;]*m", "", result.stdout) == expected + "\n"


def test_statusline_falls_back_to_first_weekly_and_5h_buckets(statusline_script: Path, statusline_env: dict[str, str]) -> None:
    payload = {
        "model": {"display_name": "Unknown Model"},
        "quota": {
            "other-weekly": {"remaining_fraction": 0.2, "reset_in_seconds": 3000},
            "other-5h": {"remaining_fraction": 0.63},
        },
    }

    result = subprocess.run([str(statusline_script)], input=json.dumps(payload), text=True, capture_output=True, env=statusline_env)

    assert result.returncode == 0, result.stderr
    assert re.sub(r"\x1b\[[0-9;]*m", "", result.stdout) == "Unknown Model · ▂ 20%(50m) · 5h ▆ 63%\n"


def test_statusline_falls_back_to_model_id(statusline_script: Path, statusline_env: dict[str, str]) -> None:
    payload = {"model": {"display_name": "", "id": "gemini-4-neon"}}

    result = subprocess.run([str(statusline_script)], input=json.dumps(payload), text=True, capture_output=True, env=statusline_env)

    assert result.returncode == 0, result.stderr
    assert re.sub(r"\x1b\[[0-9;]*m", "", result.stdout) == "gemini-4-neon\n"


def test_statusline_prints_model_name_without_escape_expansion(statusline_script: Path, statusline_env: dict[str, str]) -> None:
    payload = {"model": {"display_name": r"Model \n \033[31m %s"}}

    result = subprocess.run([str(statusline_script)], input=json.dumps(payload), text=True, capture_output=True, env=statusline_env)

    assert result.returncode == 0, result.stderr
    assert re.sub(r"\x1b\[[0-9;]*m", "", result.stdout) == "Model \\n \\033[31m %s\n"


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ({"display_name": "Gemini 4 Neon (High)", "effort": "high"}, "Gemini 4 Neon · high"),
        ({"display_name": "Claude Sonnet 5.5 (high)", "effort": "High"}, "Claude Sonnet 5.5 · High"),
        ({"display_name": "Gemini 4 Neon", "effort": "high"}, "Gemini 4 Neon · high"),
        ({"display_name": "Gemini 4 Neon (High)", "effort": "low"}, "Gemini 4 Neon (High) · low"),
        ({"display_name": "Gemini 4 Neon (High)"}, "Gemini 4 Neon (High)"),
        ({"display_name": "Gemini 4 Neon (High)", "effort": ""}, "Gemini 4 Neon (High)"),
    ],
)
def test_statusline_shows_effort_once(
    statusline_script: Path, statusline_env: dict[str, str], model: dict[str, str], expected: str
) -> None:
    result = subprocess.run([str(statusline_script)], input=json.dumps({"model": model}), text=True, capture_output=True, env=statusline_env)

    assert result.returncode == 0, result.stderr
    assert re.sub(r"\x1b\[[0-9;]*m", "", result.stdout) == expected + "\n"


@pytest.mark.parametrize(
    ("percent", "glyph"),
    [(0, "▁"), (12, "▁"), (13, "▂"), (41, "▄"), (50, "▄"), (51, "▅"), (70, "▆"), (87, "▇"), (99, "█"), (100, "█")],
)
def test_statusline_meter_glyph_tracks_remaining_percentage(
    statusline_script: Path, statusline_env: dict[str, str], percent: int, glyph: str
) -> None:
    payload = {"quota": {"gemini-weekly": {"remaining_fraction": percent / 100}}}

    result = subprocess.run([str(statusline_script)], input=json.dumps(payload), text=True, capture_output=True, env=statusline_env)

    assert result.returncode == 0, result.stderr
    assert re.sub(r"\x1b\[[0-9;]*m", "", result.stdout) == f"{glyph} {percent}%\n"


@pytest.mark.parametrize(
    ("bucket", "expected"),
    [
        ({"remaining_fraction": 0.46, "reset_in_seconds": 2 * 86400 + 100}, "M · ▄ 46%(2d)"),
        ({"remaining_fraction": 0.46, "reset_in_seconds": 5 * 3600 + 5}, "M · ▄ 46%(5h)"),
        ({"remaining_fraction": 0.46, "reset_in_seconds": 45 * 60}, "M · ▄ 46%(45m)"),
        ({"remaining_fraction": 0.46, "reset_in_seconds": 30}, "M · ▄ 46%(<1m)"),
        ({"remaining_fraction": 1.0, "reset_in_seconds": 86400}, "M · █ 100%"),
        ({"remaining_fraction": 0.46}, "M · ▄ 46%"),
        ({"remaining_fraction": 0.46, "reset_in_seconds": 0}, "M · ▄ 46%"),
    ],
)
def test_statusline_formats_weekly_reset(
    statusline_script: Path, statusline_env: dict[str, str], bucket: dict[str, float], expected: str
) -> None:
    payload = {"model": {"display_name": "M"}, "quota": {"gemini-weekly": bucket}}

    result = subprocess.run([str(statusline_script)], input=json.dumps(payload), text=True, capture_output=True, env=statusline_env)

    assert result.returncode == 0, result.stderr
    assert re.sub(r"\x1b\[[0-9;]*m", "", result.stdout) == expected + "\n"


@pytest.mark.parametrize(
    ("bucket", "expected"),
    [
        ({"remaining_fraction": 0.7, "reset_in_seconds": 14700}, "5h ▆ 70%(4h5m)"),
        ({"remaining_fraction": 0.7, "reset_in_seconds": 14400}, "5h ▆ 70%(4h)"),
        ({"remaining_fraction": 0.7, "reset_in_seconds": 2700}, "5h ▆ 70%(45m)"),
        ({"remaining_fraction": 0.7, "reset_in_seconds": 30}, "5h ▆ 70%(<1m)"),
        ({"remaining_fraction": 1.0, "reset_in_seconds": 14700}, "5h █ 100%"),
        ({"remaining_fraction": 0.7}, "5h ▆ 70%"),
    ],
)
def test_statusline_formats_5h_reset(
    statusline_script: Path, statusline_env: dict[str, str], bucket: dict[str, float], expected: str
) -> None:
    result = subprocess.run([str(statusline_script)], input=json.dumps({"quota": {"gemini-5h": bucket}}), text=True, capture_output=True, env=statusline_env)

    assert result.returncode == 0, result.stderr
    assert re.sub(r"\x1b\[[0-9;]*m", "", result.stdout) == expected + "\n"


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"model": {"display_name": "M"}}, "M"),
        ({"cycle_mode": "plan"}, "plan"),
        ({"cycle_mode": "auto", "model": {"display_name": "M"}}, "auto · M"),
        ({"cycle_mode": None, "model": {"display_name": "M"}}, "M"),
        ({"cycle_mode": "", "model": {"display_name": "M"}}, "M"),
        ({"quota": {"gemini-weekly": {"remaining_fraction": 0.46, "reset_in_seconds": 180000}}}, "▄ 46%(2d)"),
        ({"quota": {"gemini-5h": {"remaining_fraction": 0.7}}}, "5h ▆ 70%"),
        ({"model": {"display_name": "M"}, "quota": {"gemini-5h": {"remaining_fraction": 0.7}}}, "M · 5h ▆ 70%"),
        (
            {"quota": {"gemini-weekly": {"remaining_fraction": 0.46}, "gemini-5h": {"remaining_fraction": 0.7}}},
            "▄ 46% · 5h ▆ 70%",
        ),
    ],
)
def test_statusline_joins_present_sections_only(
    statusline_script: Path, statusline_env: dict[str, str], payload: dict, expected: str
) -> None:
    result = subprocess.run([str(statusline_script)], input=json.dumps(payload), text=True, capture_output=True, env=statusline_env)

    assert result.returncode == 0, result.stderr
    assert re.sub(r"\x1b\[[0-9;]*m", "", result.stdout) == expected + "\n"


# Widths around each drop boundary of full_payload: 74 fits the hint, 57 every right part, 50 all
# but effort, 43 the model and meters, 27 the meters alone.
@pytest.mark.parametrize("width", [200, 74, 73, 57, 56, 50, 49, 43, 42, 27])
def test_statusline_fills_terminal_width_flush_right(
    statusline_script: Path, statusline_env: dict[str, str], full_payload: dict, width: int
) -> None:
    result = subprocess.run([str(statusline_script)], input=json.dumps(full_payload | {"terminal_width": width}), text=True, capture_output=True, env=statusline_env)

    assert result.returncode == 0, result.stderr
    line = re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)
    assert line.endswith("▄ 41%(2d) · 5h ▅ 51%(3h15m)\n")
    assert len(line) - 1 == width


@pytest.mark.parametrize(
    ("width", "expected"),
    [
        (80, "? for shortcuts" + " " * 8 + "auto · Gemini 4 Neon · high · ▄ 41%(2d) · 5h ▅ 51%(3h15m)"),
        (74, "? for shortcuts  auto · Gemini 4 Neon · high · ▄ 41%(2d) · 5h ▅ 51%(3h15m)"),
        (73, " " * 16 + "auto · Gemini 4 Neon · high · ▄ 41%(2d) · 5h ▅ 51%(3h15m)"),
        (56, " " * 6 + "auto · Gemini 4 Neon · ▄ 41%(2d) · 5h ▅ 51%(3h15m)"),
        (49, " " * 6 + "Gemini 4 Neon · ▄ 41%(2d) · 5h ▅ 51%(3h15m)"),
        (42, " " * 15 + "▄ 41%(2d) · 5h ▅ 51%(3h15m)"),
        (26, "▄ 41%(2d) · 5h ▅ 51%(3h15m)"),
        (0, "▄ 41%(2d) · 5h ▅ 51%(3h15m)"),
    ],
)
def test_statusline_drops_hint_effort_mode_model_in_turn_when_narrow(
    statusline_script: Path, statusline_env: dict[str, str], full_payload: dict, width: int, expected: str
) -> None:
    result = subprocess.run([str(statusline_script)], input=json.dumps(full_payload | {"terminal_width": width}), text=True, capture_output=True, env=statusline_env)

    assert result.returncode == 0, result.stderr
    assert re.sub(r"\x1b\[[0-9;]*m", "", result.stdout) == expected + "\n"


@pytest.mark.parametrize("width", [None, "100"])
def test_statusline_without_numeric_width_prints_right_parts_unpadded(
    statusline_script: Path, statusline_env: dict[str, str], full_payload: dict, width: object
) -> None:
    result = subprocess.run([str(statusline_script)], input=json.dumps(full_payload | {"terminal_width": width}), text=True, capture_output=True, env=statusline_env)

    assert result.returncode == 0, result.stderr
    assert re.sub(r"\x1b\[[0-9;]*m", "", result.stdout) == "auto · Gemini 4 Neon · high · ▄ 41%(2d) · 5h ▅ 51%(3h15m)\n"


@pytest.mark.parametrize(
    "payload",
    [
        "not-json",
        "{}",
        "[]",
        json.dumps({"terminal_width": 100, "cycle_mode": None}),
        json.dumps({"terminal_width": 10, "cycle_mode": "auto", "model": {"display_name": "Claude Sonnet 5.5", "effort": "high"}}),
        json.dumps({"quota": {"gemini-5h": {"remaining_fraction": "0.5"}, "gemini-weekly": {"reset_in_seconds": 60}}}),
    ],
)
def test_statusline_prints_nothing_without_sections(statusline_script: Path, statusline_env: dict[str, str], payload: str) -> None:
    result = subprocess.run([str(statusline_script)], input=payload, text=True, capture_output=True, env=statusline_env)

    assert result.returncode == 0, result.stderr
    assert result.stdout == ""


def test_statusline_publishes_only_resume_fields_atomically_with_private_permissions(
    tmp_path: Path, statusline_script: Path, statusline_env: dict[str, str]
) -> None:
    target = tmp_path / "state.json"
    target.write_text("initial", encoding="utf-8")
    previous_inode = target.stat().st_ino
    env = statusline_env | {"AGY_OSC7577_STATE": str(target)}
    for conversation_id in ["first", "second", ""]:
        payload = {"conversation_id": conversation_id, "cwd": "/work", "email": "private", "quota": {"gemini-5h": {"remaining_fraction": 0.89, "reset_in_seconds": 16260}}}
        result = subprocess.run([str(statusline_script)], input=json.dumps(payload), text=True, capture_output=True, env=env)
        assert result.returncode == 0, result.stderr
        assert "89%" in result.stdout
        assert json.loads(target.read_text(encoding="utf-8")) == {"conversation_id": conversation_id, "cwd": "/work"}
        assert stat.S_IMODE(target.stat().st_mode) == 0o600
        assert target.stat().st_ino != previous_inode
        previous_inode = target.stat().st_ino
        assert list(tmp_path.iterdir()) == [target]


def test_statusline_unset_state_path_skips_publication_processes(
    tmp_path: Path, statusline_script: Path, statusline_env: dict[str, str]
) -> None:
    for command in ["mktemp", "mv", "rm", "cat"]:
        sentinel = tmp_path / command
        sentinel.write_text('#!/bin/sh\nprintf "%s\\n" "$0" >> "$OSC7577_PROCESS_LOG"\nexit 99\n', encoding="utf-8")
        sentinel.chmod(0o755)
    env = statusline_env | {"PATH": str(tmp_path) + ":" + statusline_env["PATH"], "OSC7577_PROCESS_LOG": str(tmp_path / "called")}
    result = subprocess.run([str(statusline_script)], input=json.dumps({"conversation_id": "c", "cwd": "/work", "quota": {"gemini-5h": {"remaining_fraction": 0.89, "reset_in_seconds": 16260}}}), text=True, capture_output=True, env=env)
    assert result.returncode == 0, result.stderr
    assert "89%" in result.stdout
    assert len(list(tmp_path.iterdir())) == 4


@pytest.mark.parametrize("payload", ["not-json", "{}", '{"conversation_id":1,"cwd":"/work"}'])
def test_statusline_bad_publication_payload_preserves_state(
    tmp_path: Path, statusline_script: Path, statusline_env: dict[str, str], payload: str
) -> None:
    target = tmp_path / "state.json"
    target.write_text("previous", encoding="utf-8")
    result = subprocess.run([str(statusline_script)], input=payload, text=True, capture_output=True, env=statusline_env | {"AGY_OSC7577_STATE": str(target)})
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert target.read_text(encoding="utf-8") == "previous"
    assert list(tmp_path.iterdir()) == [target]


def test_statusline_publication_failure_does_not_break_rendering(
    tmp_path: Path, statusline_script: Path, statusline_env: dict[str, str]
) -> None:
    env = statusline_env | {"AGY_OSC7577_STATE": str(tmp_path / "missing" / "state.json")}
    result = subprocess.run([str(statusline_script)], input=json.dumps({"conversation_id": "c", "cwd": "/work", "quota": {"gemini-5h": {"remaining_fraction": 0.89, "reset_in_seconds": 16260}}}), text=True, capture_output=True, env=env)
    assert result.returncode == 0, result.stderr
    assert "89%" in result.stdout
    assert "4h31m" in result.stdout
    assert list(tmp_path.iterdir()) == []
