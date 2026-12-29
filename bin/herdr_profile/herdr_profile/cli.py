"""Expose Herdr app profile management as a Typer CLI."""

import os
import sys
from functools import partial
from pathlib import Path
from subprocess import CalledProcessError
from typing import Annotated

import typer
from pydantic import BaseModel, ValidationError

from herdr_profile.profiles import (
    Profile,
    ProfileError,
    ProfileSources,
    discover_profiles,
    open_profile,
    remove_profile,
    setup_profile,
)


class CommandInputs(BaseModel, frozen=True):
    """Paths and environment passed to the CLI through its Typer context."""

    config_root: Path
    repo_config: Path
    env: dict[str, str]

    @property
    def sources(self) -> ProfileSources:
        """Find the files shared with profiles in the repository and main home."""
        return ProfileSources(repo_config=self.repo_config, main_home=self.config_root / "herdr-app")


def _profile(name: str, config_root: Path) -> Profile:
    try:
        return Profile(name=name, config_root=config_root)
    except ValidationError as error:
        raise typer.BadParameter("use letters, digits, - and _", param_hint="NAME") from error


def _echo_machine(profile: Profile, machine: str) -> None:
    typer.echo(f"profile {profile.name}: {machine} reached in its {profile.name} session")


def _setup(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="Profile name, also its herdr-core session here and on the VM.")],
    *,
    local: Annotated[bool, typer.Option("--local", help="Leave out the main window's machines on this run.")] = False,
) -> None:
    """Set up or refresh a profile's home from the main window's setup."""
    inputs = CommandInputs.model_validate(ctx.obj)
    profile = _profile(name, inputs.config_root)
    setup_profile(profile, inputs.sources, inputs.env, local=local, on_machine_added=partial(_echo_machine, profile))
    typer.echo(f"profile {name}: set up")


def _open(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="Profile name, also its herdr-core session here and on the VM.")],
) -> None:
    """Open a profile's window or bring it forward, setting up a missing profile with machines first."""
    inputs = CommandInputs.model_validate(ctx.obj)
    profile = _profile(name, inputs.config_root)
    open_profile(profile, inputs.sources, inputs.env, on_machine_added=partial(_echo_machine, profile))


def _list(ctx: typer.Context) -> None:
    """Show the profiles that refresh sets up again."""
    inputs = CommandInputs.model_validate(ctx.obj)
    for profile in discover_profiles(inputs.config_root):
        typer.echo(profile.name)


def _refresh(ctx: typer.Context) -> None:
    """Set up every profile again, with machines, after the main window's setup changed."""
    inputs = CommandInputs.model_validate(ctx.obj)
    for profile in discover_profiles(inputs.config_root):
        setup_profile(profile, inputs.sources, inputs.env, on_machine_added=partial(_echo_machine, profile))
        typer.echo(f"profile {profile.name}: set up")


def _remove(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="Profile name, also its herdr-core session here and on the VM.")],
) -> None:
    """Delete a profile's home; close its window first. Its terminals keep running in its herdr-core session."""
    inputs = CommandInputs.model_validate(ctx.obj)
    profile = _profile(name, inputs.config_root)
    remove_profile(profile)
    typer.echo(f"profile {name}: removed")


def profile_app() -> typer.Typer:
    """Create the CLI, whose commands take CommandInputs through its context."""
    app = typer.Typer(
        no_args_is_help=True,
        help="Herdr app profiles: windows whose spaces, tabs and terminals are apart from the main window's.",
    )
    app.command("setup")(_setup)
    app.command("open")(_open)
    app.command("list")(_list)
    app.command("refresh")(_refresh)
    app.command("remove")(_remove)
    return app


def main() -> None:
    """Run the CLI against the user's configuration and this checkout."""
    inputs = CommandInputs(
        config_root=Path.home() / ".config",
        # The editable install keeps __file__ in the repository.
        repo_config=Path(__file__).resolve().parents[3] / "herdr-app",
        env=dict(os.environ),
    )
    try:
        profile_app()(obj=inputs)
    except (ProfileError, CalledProcessError) as error:
        sys.exit(f"herdr-profile: {error}")
