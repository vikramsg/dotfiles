import json
import os
import time
from typing import TYPE_CHECKING

import pytest
from typer.testing import CliRunner

from herdr_profile.cli import CommandInputs, profile_app
from herdr_profile.profiles import (
    Profile,
    ProfileError,
    ProfileSources,
    copy_profile_layout,
    discover_profiles,
    remove_profile,
    setup_profile,
)

if TYPE_CHECKING:
    from pathlib import Path

    from pydantic import JsonValue


def test_local_setup_links_repo_config_and_copies_only_third_party_mods(
    sources: ProfileSources, work: Profile, env: dict[str, str]
) -> None:
    # GIVEN
    copied = work.home / "mods/gitview"

    # WHEN
    setup_profile(work, sources, env, local=True)

    # THEN
    assert (work.home / "settings.json").resolve() == sources.repo_config / "settings.json"
    assert (work.home / "themes/dark.json").resolve() == sources.repo_config / "themes/dark.json"
    assert (work.home / "mods/own").resolve() == sources.repo_config / "mods/own"
    assert not copied.is_symlink()
    assert (copied / "icons/branch.svg").read_text(encoding="utf-8") == "<svg/>"
    assert not (work.home / "mods/shipped").exists()


def test_setup_skips_repo_mod_folders_without_a_manifest(
    sources: ProfileSources, work: Profile, env: dict[str, str]
) -> None:
    # GIVEN
    leftover = sources.repo_config / "mods/leftover"
    leftover.mkdir()
    (leftover / "herdr.d.ts").write_text("", encoding="utf-8")

    # WHEN
    setup_profile(work, sources, env, local=True)

    # THEN
    assert not (work.home / "mods/leftover").exists(follow_symlinks=False)


def test_setup_again_removes_links_to_repo_mods_and_themes_that_are_gone(
    sources: ProfileSources, work: Profile, tmp_path: Path, env: dict[str, str]
) -> None:
    # GIVEN
    (sources.repo_config / "mods/kept").mkdir()
    (sources.repo_config / "mods/kept/mod.json").write_text("{}", encoding="utf-8")
    (sources.repo_config / "mods/deleted").mkdir()
    (sources.repo_config / "mods/deleted/mod.json").write_text("{}", encoding="utf-8")
    setup_profile(work, sources, env, local=True)
    (tmp_path / "elsewhere").mkdir()
    (work.home / "mods/external").symlink_to(tmp_path / "elsewhere")
    # A deleted mod's gitignored files can keep its folder behind.
    (sources.repo_config / "mods/own/mod.json").unlink()
    (sources.repo_config / "mods/deleted/mod.json").unlink()
    (sources.repo_config / "mods/deleted").rmdir()
    (sources.repo_config / "themes/dark.json").unlink()

    # WHEN
    setup_profile(work, sources, env, local=True)

    # THEN
    mods = {entry.name for entry in (work.home / "mods").iterdir()}
    assert mods == {"kept", "gitview", "external"}
    assert (work.home / "mods/kept").resolve() == sources.repo_config / "mods/kept"
    assert not (work.home / "mods/gitview").is_symlink()
    assert list((work.home / "themes").iterdir()) == []


def test_setup_again_mirrors_changed_and_deleted_mod_files(
    sources: ProfileSources, work: Profile, env: dict[str, str]
) -> None:
    # GIVEN
    setup_profile(work, sources, env, local=True)
    mod = sources.main_home / "mods/gitview"
    (mod / "icons/branch.svg").unlink()
    (mod / "init.lua").write_text("v2", encoding="utf-8")

    # WHEN
    setup_profile(work, sources, env, local=True)

    # THEN
    assert not (work.home / "mods/gitview/icons/branch.svg").exists()
    assert (work.home / "mods/gitview/init.lua").read_text(encoding="utf-8") == "v2"


def test_setup_again_removes_copied_mods_gone_from_the_main_home(
    sources: ProfileSources, work: Profile, env: dict[str, str]
) -> None:
    # GIVEN
    (sources.main_home / "mods/old").mkdir()
    (sources.main_home / "mods/old/mod.json").write_text("{}", encoding="utf-8")
    setup_profile(work, sources, env, local=True)
    assert (work.home / "mods/old/mod.json").exists()
    (sources.main_home / "mods/old/mod.json").unlink()
    (sources.main_home / "mods/old").rmdir()

    # WHEN
    setup_profile(work, sources, env, local=True)

    # THEN
    assert not (work.home / "mods/old").exists()
    assert (work.home / "mods/gitview/icons/branch.svg").exists()


def test_setup_again_keeps_shipped_mods_and_links_in_the_profile(
    sources: ProfileSources, work: Profile, tmp_path: Path, env: dict[str, str]
) -> None:
    # GIVEN
    setup_profile(work, sources, env, local=True)
    # The app writes its shipped mods into the profile's own home.
    (work.home / "mods/shipped").mkdir()
    (tmp_path / "elsewhere").mkdir()
    (work.home / "mods/linked").symlink_to(tmp_path / "elsewhere")

    # WHEN
    setup_profile(work, sources, env, local=True)

    # THEN
    assert (work.home / "mods/shipped").is_dir()
    assert (work.home / "mods/linked").is_symlink()
    assert (work.home / "mods/own").resolve() == sources.repo_config / "mods/own"


def test_setup_keeps_the_profiles_own_state(sources: ProfileSources, work: Profile, env: dict[str, str]) -> None:
    # GIVEN
    setup_profile(work, sources, env, local=True)
    (work.home / "shared.json").write_text('{"layout": "main"}', encoding="utf-8")
    (work.home / "window.json").write_text('{"x": 10}', encoding="utf-8")

    # WHEN
    setup_profile(work, sources, env, local=True)

    # THEN
    assert (work.home / "shared.json").read_text(encoding="utf-8") == '{"layout": "main"}'
    assert (work.home / "window.json").read_text(encoding="utf-8") == '{"x": 10}'


def test_new_profile_starts_on_main_modded_without_the_welcome(
    sources: ProfileSources, work: Profile, env: dict[str, str]
) -> None:
    # GIVEN
    shared = work.home / "shared.json"

    # WHEN
    setup_profile(work, sources, env, local=True)

    # THEN
    assert json.loads(shared.read_bytes()) == {"layout": "main-modded", "frame.welcomed": "skipped"}


def test_setup_advances_the_keys_target_mtime_without_changing_it(
    sources: ProfileSources, work: Profile, env: dict[str, str]
) -> None:
    # GIVEN
    keys = sources.repo_config / "keys.json"
    keys.write_text('{"bindings": []}', encoding="utf-8")
    original_mtime = 1_000_000_000
    os.utime(keys, ns=(0, original_mtime))

    # WHEN
    setup_profile(work, sources, env, local=True)

    # THEN
    assert keys.stat().st_mtime_ns > original_mtime
    assert keys.read_text(encoding="utf-8") == '{"bindings": []}'
    assert (work.home / "keys.json").resolve() == keys


def test_each_setup_advances_the_keys_mtime_again(sources: ProfileSources, work: Profile, env: dict[str, str]) -> None:
    # GIVEN
    # A previous refresh within the same clock tick, or a skewed clock, can leave a future mtime.
    keys = sources.repo_config / "keys.json"
    ahead = time.time_ns() + 60_000_000_000
    os.utime(keys, ns=(ahead, ahead))

    # WHEN
    setup_profile(work, sources, env, local=True)
    first = keys.stat().st_mtime_ns
    setup_profile(work, sources, env, local=True)

    # THEN
    assert ahead < first < keys.stat().st_mtime_ns


def test_keys_link_is_made_after_the_mods_are_in_place(
    sources: ProfileSources, work: Profile, env: dict[str, str]
) -> None:
    # GIVEN
    keys = sources.repo_config / "keys.json"

    # WHEN
    setup_profile(work, sources, env, local=True)

    # THEN
    keys_link = (work.home / "keys.json").lstat().st_mtime_ns
    keys_target = keys.stat().st_mtime_ns
    # rsync runs between linking mods/own and keys.json, so their times differ even on a coarse clock.
    assert keys_link > (work.home / "mods/own").lstat().st_mtime_ns
    # The mods folder's mtime is when the copied gitview mod was created in it.
    assert keys_link >= (work.home / "mods").stat().st_mtime_ns
    assert keys_target >= (work.home / "mods").stat().st_mtime_ns


def test_setup_refuses_to_replace_a_file_with_a_link(
    sources: ProfileSources, work: Profile, env: dict[str, str]
) -> None:
    # GIVEN
    work.home.mkdir(parents=True)
    (work.home / "settings.json").write_text('{"mine": true}', encoding="utf-8")

    # WHEN
    with pytest.raises(ProfileError):
        setup_profile(work, sources, env, local=True)

    # THEN
    assert (work.home / "settings.json").read_text(encoding="utf-8") == '{"mine": true}'


def test_layout_copy_drops_the_sidebar_terminal_and_keeps_the_rest(
    tmp_path: Path, layout: dict[str, JsonValue]
) -> None:
    # GIVEN
    source = tmp_path / "main-modded.json"
    source.write_text(json.dumps(layout), encoding="utf-8")
    destination = tmp_path / "copy.json"

    # WHEN
    copy_profile_layout(source, destination)

    # THEN
    sidebar, files = json.loads(destination.read_bytes())["children"]
    assert sidebar == {"id": "app-sidebar", "content": {"mod": "app-sidebar"}, "hidden": True}
    assert files == {"id": "files", "content": {"mod": "filetree"}}
    assert json.loads(source.read_bytes()) == layout


def test_discover_profiles_leaves_out_homes_not_named_like_a_profile(tmp_path: Path) -> None:
    # GIVEN
    config = tmp_path / "config"
    for folder in ("herdr-app", "herdr-app-work", "herdr-app-agent_test", "herdr-app-old.bak"):
        (config / folder).mkdir(parents=True)
    (config / "herdr-app-notes").write_text("", encoding="utf-8")

    # WHEN
    profiles = discover_profiles(config)

    # THEN
    assert [profile.name for profile in profiles] == ["agent_test", "work"]


def test_remove_deletes_only_that_profiles_home(sources: ProfileSources, work: Profile, env: dict[str, str]) -> None:
    # GIVEN
    other = Profile(name="other", config_root=work.config_root)
    setup_profile(work, sources, env, local=True)
    setup_profile(other, sources, env, local=True)

    # WHEN
    remove_profile(work)

    # THEN
    assert not work.home.exists()
    assert other.home.is_dir()
    assert (sources.repo_config / "settings.json").is_file()
    assert (sources.main_home / "mods/gitview/icons/branch.svg").is_file()


@pytest.mark.parametrize(
    "args",
    [["remove", "../herdr-app"], ["setup", "a b", "--local"], ["setup", "work", "--remote"]],
)
def test_cli_rejects_invalid_arguments(tmp_path: Path, args: list[str], env: dict[str, str]) -> None:
    # GIVEN
    config_root = tmp_path / ".config"
    main_home = config_root / "herdr-app"
    main_home.mkdir(parents=True)
    inputs = CommandInputs(config_root=config_root, repo_config=tmp_path / "repo/herdr-app", env=env)
    usage_error = 2

    # WHEN
    result = CliRunner().invoke(profile_app(), args, obj=inputs)

    # THEN
    assert result.exit_code == usage_error
    assert main_home.is_dir()
    assert sorted(p.name for p in config_root.iterdir()) == ["herdr-app"]


@pytest.fixture
def layout() -> dict[str, JsonValue]:
    return {
        "id": "root",
        "children": [
            {"id": "app-sidebar", "content": {"mod": "app-sidebar", "terminal": "t7"}},
            {"id": "files", "content": {"mod": "filetree"}},
        ],
    }


@pytest.fixture
def sources(tmp_path: Path, layout: dict[str, JsonValue]) -> ProfileSources:
    repo = tmp_path / "repo/herdr-app"
    (repo / "themes").mkdir(parents=True)
    (repo / "mods/own").mkdir(parents=True)
    (repo / "mods/own/mod.json").write_text("{}", encoding="utf-8")
    (repo / "settings.json").write_text("{}", encoding="utf-8")
    (repo / "keys.json").write_text("{}", encoding="utf-8")
    (repo / "themes/dark.json").write_text("{}", encoding="utf-8")

    main = tmp_path / "config/herdr-app"
    (main / "layouts").mkdir(parents=True)
    (main / "layouts/main-modded.json").write_text(json.dumps(layout), encoding="utf-8")
    (main / "installed.json").write_text(json.dumps({"shipped": {}}), encoding="utf-8")
    (main / "mods/shipped").mkdir(parents=True)
    (main / "mods/gitview/icons").mkdir(parents=True)
    (main / "mods/gitview/icons/branch.svg").write_text("<svg/>", encoding="utf-8")
    (main / "mods/own").symlink_to(repo / "mods/own")
    return ProfileSources(repo_config=repo, main_home=main)


@pytest.fixture
def work(tmp_path: Path) -> Profile:
    return Profile(name="work", config_root=tmp_path / "config")


@pytest.fixture
def env() -> dict[str, str]:
    return {"PATH": os.defpath}
