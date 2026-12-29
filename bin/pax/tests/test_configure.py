from typing import TYPE_CHECKING

import pytest
from pydantic_ai_pax.config.builtins import DEFAULT_PLUGINS
from pydantic_ai_pax.config.settings_store import SettingsStore

import configure

if TYPE_CHECKING:
    from pathlib import Path

MODEL = "openai-codex:gpt-6.2-sol"


def test_disables_builtins_and_leaves_others_alone(store: SettingsStore) -> None:
    # GIVEN
    args = ["--disable", "herdr", "notifications"]

    # WHEN
    result = configure.main(args, store_path=store.path)

    # THEN
    assert result == 0
    assert {plugin.id: plugin.enabled for plugin in store.plugins()} == {"herdr": False, "notifications": False}


def test_keeps_settings_saved_for_the_plugin(store: SettingsStore) -> None:
    # GIVEN
    shipped = next(plugin for plugin in DEFAULT_PLUGINS if plugin.id == "notifications")
    store.save_plugin(shipped.model_copy(update={"settings": {"sound": False}}))

    # WHEN
    result = configure.main(["--disable", "notifications"], store_path=store.path)

    # THEN
    assert result == 0
    (plugin,) = store.plugins()
    assert plugin.id == "notifications"
    assert not plugin.enabled
    assert plugin.settings == {"sound": False}


def test_running_again_changes_nothing(store: SettingsStore, capsys: pytest.CaptureFixture[str]) -> None:
    # GIVEN
    args = ["--disable", "herdr", "--effort", MODEL, "high"]
    assert configure.main(args, store_path=store.path) == 0
    before = (store.plugins(), store.model_settings(MODEL))
    capsys.readouterr()

    # WHEN
    result = configure.main(args, store_path=store.path)

    # THEN
    assert result == 0
    assert (store.plugins(), store.model_settings(MODEL)) == before
    out = capsys.readouterr().out
    assert "already disabled" in out
    assert "effort already high" in out


def test_sets_effort_and_keeps_other_model_settings(store: SettingsStore) -> None:
    # GIVEN
    store.save_model_settings(MODEL, {"openai_reasoning_effort": "medium", "max_tokens": 4000})

    # WHEN
    result = configure.main(["--effort", MODEL, "high"], store_path=store.path)

    # THEN
    assert result == 0
    assert store.model_settings(MODEL) == {"openai_reasoning_effort": "high", "max_tokens": 4000}


@pytest.mark.parametrize(
    "args",
    [
        ["--disable", "herdr", "no-such-plugin"],
        ["--disable", "herdr", "--effort", MODEL, "extreme"],
    ],
)
def test_bad_input_fails_without_opening_the_store(tmp_path: Path, args: list[str]) -> None:
    # GIVEN
    store_path = tmp_path / "config.db"

    # WHEN
    result = configure.main(args, store_path=store_path)

    # THEN
    assert result == 1
    assert not store_path.exists()


@pytest.fixture
def store(tmp_path: Path) -> SettingsStore:
    return SettingsStore(tmp_path / "config.db")
