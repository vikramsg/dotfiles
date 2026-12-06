import json
import os
import stat
import subprocess
from pathlib import Path

import merge_settings
import pytest


def statusline_script() -> Path:
    return Path(__file__).resolve().parents[3] / "agy" / "statusline.sh"


def statusline_env(target: Path | None = None) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key != "AGY_OSC7577_STATE"}
    if target is not None:
        env["AGY_OSC7577_STATE"] = str(target)
    return env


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


@pytest.mark.parametrize("width", [60, 100, 140])
def test_statusline_renders_across_terminal_widths(width: int) -> None:
    script = statusline_script()
    payload = json.dumps(
        {
            "agent_state": "working",
            "context_window": {"used_percentage": 23.4},
            "vcs": {"branch": "feat/agy-config", "dirty": True},
            "subagents": [{"name": "a", "role": "r", "status": "running"}],
            "model": {"display_name": "Gemini 4 Neon (High)"},
            "quota": {
                "gemini-5h": {"remaining_fraction": 0.89, "reset_in_seconds": 16260},
                "gemini-weekly": {"remaining_fraction": 0.97, "reset_in_seconds": 560580},
            },
            "terminal_width": width,
        }
    )

    result = subprocess.run([str(script)], input=payload, text=True, capture_output=True, check=False, env=statusline_env())

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() != ""


@pytest.mark.parametrize(
    ("model_name", "expected_pct", "expected_reset", "other_pct"),
    [
        ("Gemini 4 Neon (High)", "89%", "4h31m", "42%"),
        ("Claude Sonnet 5.5", "42%", "1h30m", "89%"),
    ],
)
def test_statusline_selects_active_model_5h_quota_bucket(
    model_name: str, expected_pct: str, expected_reset: str, other_pct: str
) -> None:
    script = statusline_script()
    payload = json.dumps(
        {
            "agent_state": "idle",
            "context_window": {"used_percentage": 15.0},
            "model": {"display_name": model_name},
            "quota": {
                "gemini-5h": {"remaining_fraction": 0.89, "reset_in_seconds": 16260},
                "3p-5h": {"remaining_fraction": 0.42, "reset_in_seconds": 5400},
                "gemini-weekly": {"remaining_fraction": 0.97, "reset_in_seconds": 560580},
            },
            "terminal_width": 100,
        }
    )

    result = subprocess.run([str(script)], input=payload, text=True, capture_output=True, check=False, env=statusline_env())

    assert result.returncode == 0, result.stderr
    assert expected_pct in result.stdout
    assert expected_reset in result.stdout
    assert other_pct not in result.stdout
    assert "97%" not in result.stdout


def test_statusline_handles_missing_quota_cleanly() -> None:
    script = statusline_script()
    payload = json.dumps(
        {
            "agent_state": "idle",
            "context_window": {"used_percentage": 10.0},
            "model": {"display_name": "Gemini 4 Neon (High)"},
            "terminal_width": 100,
        }
    )

    result = subprocess.run([str(script)], input=payload, text=True, capture_output=True, check=False, env=statusline_env())

    assert result.returncode == 0, result.stderr
    assert "none" not in result.stdout
    assert "10.0%" in result.stdout


def test_statusline_degrades_gracefully_on_invalid_json() -> None:
    script = statusline_script()

    result = subprocess.run([str(script)], input="not-json", text=True, capture_output=True, check=False, env=statusline_env())

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() != ""


def test_statusline_publishes_only_resume_fields_atomically_with_private_permissions(tmp_path: Path) -> None:
    target = tmp_path / "state.json"
    target.write_text("initial", encoding="utf-8")
    previous_inode = target.stat().st_ino
    env = statusline_env(target)
    for conversation_id in ["first", "second", ""]:
        payload = {"conversation_id": conversation_id, "cwd": "/work", "email": "private", "terminal_width": 100}
        result = subprocess.run([str(statusline_script())], input=json.dumps(payload), text=True, capture_output=True, env=env)
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip()
        assert json.loads(target.read_text(encoding="utf-8")) == {"conversation_id": conversation_id, "cwd": "/work"}
        assert stat.S_IMODE(target.stat().st_mode) == 0o600
        assert target.stat().st_ino != previous_inode
        previous_inode = target.stat().st_ino
        assert list(tmp_path.iterdir()) == [target]


def test_statusline_unset_state_path_skips_publication_processes(tmp_path: Path) -> None:
    for command in ["mktemp", "mv", "rm", "cat"]:
        sentinel = tmp_path / command
        sentinel.write_text('#!/bin/sh\nprintf "%s\\n" "$0" >> "$OSC7577_PROCESS_LOG"\nexit 99\n', encoding="utf-8")
        sentinel.chmod(0o755)
    env = statusline_env()
    env["PATH"] = str(tmp_path) + ":" + env["PATH"]
    env["OSC7577_PROCESS_LOG"] = str(tmp_path / "called")
    result = subprocess.run(
        [str(statusline_script())], input='{"conversation_id":"c","cwd":"/work"}', text=True, capture_output=True, env=env
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip()
    assert len(list(tmp_path.iterdir())) == 4


@pytest.mark.parametrize("payload", ["not-json", "{}", '{"conversation_id":1,"cwd":"/work"}'])
def test_statusline_bad_publication_payload_preserves_state_and_rendering(tmp_path: Path, payload: str) -> None:
    target = tmp_path / "state.json"
    target.write_text("previous", encoding="utf-8")
    env = statusline_env(target)
    result = subprocess.run([str(statusline_script())], input=payload, text=True, capture_output=True, env=env)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip()
    assert target.read_text(encoding="utf-8") == "previous"
    assert list(tmp_path.iterdir()) == [target]


def test_statusline_publication_failure_does_not_break_rendering(tmp_path: Path) -> None:
    env = statusline_env(tmp_path / "missing" / "state.json")
    result = subprocess.run(
        [str(statusline_script())], input='{"conversation_id":"c","cwd":"/work"}', text=True, capture_output=True, env=env
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip()
    assert list(tmp_path.iterdir()) == []
