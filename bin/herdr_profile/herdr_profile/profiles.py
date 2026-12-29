"""Set up Herdr app windows that share configuration and keep their own state.

A profile has its own app home and herdr-core session, here and on each machine.
Removing the home leaves the profile's sessions and terminals running.
"""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field, JsonValue, TypeAdapter, ValidationError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping


class ProfileError(Exception):
    """A profile operation could not be completed."""


class _Machine(BaseModel, frozen=True, strict=True):
    """A machine registered with a local herdr-core session."""

    name: str
    target: str
    via: bool  # Reached with a command rather than ssh.
    session: str | None  # None reaches the machine's default session.


class _MachineList(BaseModel):
    machines: list[_Machine]


class Profile(BaseModel, frozen=True):
    """A named Herdr app home with a herdr-core session of the same name."""

    name: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    config_root: Path

    @property
    def home(self) -> Path:
        """Locate the profile's home beside the main app home."""
        return self.config_root / f"herdr-app-{self.name}"


class ProfileSources(BaseModel, frozen=True):
    """The repository's linked config and the main window's copied files."""

    repo_config: Path
    main_home: Path


def _executable(name: str, env: Mapping[str, str]) -> Path:
    command = shutil.which(name, path=env.get("PATH", os.defpath))
    if command is None:
        raise ProfileError(f"{name} is not on PATH")
    return Path(command).absolute()


def _link_config(source: Path, link: Path) -> None:
    if link.exists() and not link.is_symlink():
        raise ProfileError(f"{link} exists and is not a link; move it first")
    link.unlink(missing_ok=True)
    link.symlink_to(source)


def _link_repo_entries(repo_folder: Path, sources: list[Path], folder: Path) -> None:
    """Link current entries and remove stale links into repo_folder, including broken links."""
    for source in sources:
        _link_config(source, folder / source.name)
    names = {source.name for source in sources}
    for entry in folder.iterdir():
        if entry.is_symlink() and entry.name not in names and entry.readlink().parent == repo_folder:
            entry.unlink()


def _shipped_mods(main_home: Path) -> set[str]:
    installed = main_home / "installed.json"
    try:
        entries = TypeAdapter(dict[str, JsonValue] | list[str]).validate_json(installed.read_bytes(), strict=True)
    except ValidationError as error:
        raise ProfileError(f"Invalid installed mod list in {installed}: {error}") from error
    return set(entries)


def _sync_profile_mods(home: Path, sources: ProfileSources, env: Mapping[str, str]) -> None:
    # A deleted mod's folder can remain because Herdr writes gitignored files into linked mods.
    mods = sources.repo_config / "mods"
    _link_repo_entries(mods, sorted(path for path in mods.iterdir() if (path / "mod.json").is_file()), home / "mods")

    # Third-party mods are copied: a linked mod loses its icons. In the main home they are the
    # mods that are neither our links nor Herdr's shipped mods.
    shipped = _shipped_mods(sources.main_home)
    for mod in sorted((sources.main_home / "mods").iterdir()):
        if mod.is_symlink() or not mod.is_dir() or mod.name in shipped:
            continue
        subprocess.run(
            [_executable("rsync", env), "-a", "--delete", f"{mod}/", f"{home / 'mods' / mod.name}/"],
            env=env,
            check=True,
        )
    # Drop copies of deleted mods and any other folder put in the profile's mods by hand.
    for mod in sorted((home / "mods").iterdir()):
        if mod.is_symlink() or not mod.is_dir() or mod.name in shipped:
            continue
        if not (sources.main_home / "mods" / mod.name).exists():
            shutil.rmtree(mod)


def _refresh_keys(source: Path, link: Path) -> None:
    """Advance the target mtime so every window linking to it reloads keys.json."""
    stat = source.stat()
    # time_ns() is microsecond-grained on macOS: + 1 makes refreshes within one tick still advance it.
    os.utime(source, ns=(stat.st_atime_ns, max(time.time_ns(), stat.st_mtime_ns + 1)))
    _link_config(source, link)


def _hide_sidebar(node: JsonValue) -> None:
    if isinstance(node, dict):
        if node.get("id") == "app-sidebar":
            node["content"] = {"mod": "app-sidebar"}
            node["hidden"] = True
        for child in node.values():
            _hide_sidebar(child)
    elif isinstance(node, list):
        for child in node:
            _hide_sidebar(child)


def _sync_profile_files(profile: Profile, sources: ProfileSources, env: Mapping[str, str]) -> None:
    main_layout = sources.main_home / "layouts/main-modded.json"
    if not main_layout.is_file():
        raise ProfileError(f"{main_layout} is missing; run `just herdr-app` first")
    home = profile.home
    for folder in ("mods", "themes", "layouts"):
        (home / folder).mkdir(parents=True, exist_ok=True)

    _link_config(sources.repo_config / "settings.json", home / "settings.json")
    themes = sources.repo_config / "themes"
    _link_repo_entries(themes, sorted(themes.glob("*.json")), home / "themes")
    # Herdr drops the keys of mods missing from mods/ when it loads keys.json, so mods go first.
    _sync_profile_mods(home, sources, env)
    _refresh_keys(sources.repo_config / "keys.json", home / "keys.json")

    copy_profile_layout(main_layout, home / "layouts/main-modded.json")
    # Seed a new profile's mod state without overwriting the window's own state on refresh.
    shared = home / "shared.json"
    if not shared.exists():
        shared.write_text('{"layout": "main-modded", "frame.welcomed": "skipped"}\n', encoding="utf-8")


def _session_env(env: Mapping[str, str], session: str | None) -> dict[str, str]:
    result = dict(env)
    result.pop("HC_SESSION", None)
    if session is not None:
        result["HC_SESSION"] = session
    return result


def _list_machines(core: Path, env: Mapping[str, str]) -> list[_Machine]:
    result = subprocess.run([core, "machine", "ls", "--json"], env=env, stdout=subprocess.PIPE, text=True, check=True)
    try:
        return _MachineList.model_validate_json(result.stdout).machines
    except ValidationError as error:
        raise ProfileError(f"Invalid herdr-core machine list: {error}") from error


def _sync_profile_machines(
    profile: Profile,
    env: Mapping[str, str],
    on_machine_added: Callable[[str], None] | None,
) -> None:
    """Register the main session's ssh machines with the profile's session on each machine."""
    core = _executable("herdr-core", env)
    profile_env = _session_env(env, profile.name)
    registered = {machine.name: machine for machine in _list_machines(core, profile_env)}
    for machine in _list_machines(core, _session_env(env, None)):
        if machine.via:
            continue
        current = registered.get(machine.name)
        if current is not None:
            if current.session == profile.name:
                continue
            # Removing an entry forgets it locally without stopping its remote session.
            subprocess.run(
                [core, "machine", "rm", machine.name], env=profile_env, stdout=subprocess.DEVNULL, check=True
            )
        subprocess.run(
            [core, "machine", "add", machine.target, "--name", machine.name, "--session", profile.name],
            env=profile_env,
            stdout=subprocess.DEVNULL,
            check=True,
        )
        if on_machine_added is not None:
            on_machine_added(machine.name)


def copy_profile_layout(source: Path, destination: Path) -> None:
    """Copy the layout, hiding sidebar blocks and discarding their terminal addresses."""
    try:
        layout = TypeAdapter(JsonValue).validate_json(source.read_bytes(), strict=True)
    except ValidationError as error:
        raise ProfileError(f"Invalid layout in {source}: {error}") from error
    _hide_sidebar(layout)
    partial = destination.with_name(destination.name + ".tmp")
    partial.write_text(json.dumps(layout, indent=2) + "\n", encoding="utf-8")
    partial.replace(destination)


def setup_profile(
    profile: Profile,
    sources: ProfileSources,
    env: Mapping[str, str],
    *,
    local: bool = False,
    on_machine_added: Callable[[str], None] | None = None,
) -> None:
    """Refresh the profile's files and, unless local, its ssh machine registrations."""
    _sync_profile_files(profile, sources, env)
    if not local:
        _sync_profile_machines(profile, env, on_machine_added)


def discover_profiles(config_root: Path) -> list[Profile]:
    """Find profile homes, leaving out files and directories named like backups."""
    profiles = []
    for home in sorted(config_root.glob("herdr-app-*")):
        if not home.is_dir():
            continue
        name = home.name.removeprefix("herdr-app-")
        try:
            profiles.append(Profile(name=name, config_root=config_root))
        except ValidationError:
            continue
    return profiles


def open_profile(
    profile: Profile,
    sources: ProfileSources,
    env: Mapping[str, str],
    *,
    on_machine_added: Callable[[str], None] | None = None,
) -> None:
    """Open or focus the profile's window, setting up a missing home with machines first."""
    if not profile.home.exists():
        setup_profile(profile, sources, env, on_machine_added=on_machine_added)
    subprocess.run(
        [
            _executable("open", env),
            "-n",
            "-a",
            "/Applications/Herdr.app",
            "--env",
            f"HERDR_APP_HOME={profile.home}",
            "--env",
            f"HC_SESSION={profile.name}",
        ],
        env=env,
        check=True,
    )


def remove_profile(profile: Profile) -> None:
    """Delete the profile's home and leave its herdr-core sessions running."""
    if profile.home.exists():
        shutil.rmtree(profile.home)
