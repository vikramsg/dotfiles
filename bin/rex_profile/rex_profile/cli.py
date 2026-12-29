"""Run the Rex profile commands from the terminal."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, NamedTuple

import typer

from rex_profile.profiles import (
    Profile,
    ProfileError,
    discover_profiles,
    open_profile,
    probe_server,
    remove_profile,
    restart_profile,
    setup_profile,
    stop_profile,
)

if TYPE_CHECKING:
    from collections.abc import Mapping


class _Settings(NamedTuple):
    root: Path
    config: Path
    command: tuple[str, ...]
    environ: Mapping[str, str]


def _load(ctx: typer.Context) -> None:
    command = shutil.which("rex")
    if command is None:
        raise ProfileError("rex is not on PATH")
    ctx.obj = _Settings(
        root=Path.home() / ".local/state/rex-profile",
        # Installed editable, so the config is relative to this file in the checkout.
        config=Path(__file__).resolve().parents[3] / "rex/init.lua",
        command=(command,),
        environ=os.environ,
    )


def _settings(ctx: typer.Context) -> _Settings:
    settings = ctx.obj
    if not isinstance(settings, _Settings):
        raise ProfileError("Rex profile settings were not loaded")
    return settings


def _setup(
    ctx: typer.Context, name: Annotated[str, typer.Argument(help="Profile name: lower-case letters, digits, - and _.")]
) -> None:
    """Create a profile and start its server, unless it is already running."""
    settings = _settings(ctx)
    profile = Profile(name=name, root=settings.root)
    status = setup_profile(profile, settings.command, settings.environ, settings.config)
    typer.echo(f"profile {name}: running on {status.endpoint}")


def _open(
    ctx: typer.Context, name: Annotated[str, typer.Argument(help="Profile name: lower-case letters, digits, - and _.")]
) -> None:
    """Open a new Rex app instance on a profile's server; a missing profile is set up and a stopped server started."""
    settings = _settings(ctx)
    profile = Profile(name=name, root=settings.root)
    open_profile(
        profile, settings.command, settings.environ, settings.config, ["/usr/bin/open"], Path("/Applications/Rex.app")
    )


def _list(ctx: typer.Context) -> None:
    """Show each profile with whether its server is running."""
    settings = _settings(ctx)
    for profile in discover_profiles(settings.root):
        try:
            state = "running" if probe_server(profile, settings.command, settings.environ) else "stopped"
        except ProfileError as error:
            state = f"error: {error}"
        typer.echo(f"{profile.name}\t{profile.endpoint}\t{state}")


def _stop(
    ctx: typer.Context, name: Annotated[str, typer.Argument(help="Profile name: lower-case letters, digits, - and _.")]
) -> None:
    """Stop a profile's server and end the programs in its sessions."""
    settings = _settings(ctx)
    stopped = stop_profile(Profile(name=name, root=settings.root), settings.command, settings.environ)
    typer.echo(f"profile {name}: {'stopped' if stopped else 'already stopped'}")


def _restart(
    ctx: typer.Context, name: Annotated[str, typer.Argument(help="Profile name: lower-case letters, digits, - and _.")]
) -> None:
    """Start an existing profile's server, stopping it first if it is running."""
    settings = _settings(ctx)
    profile = Profile(name=name, root=settings.root)
    status = restart_profile(profile, settings.command, settings.environ, settings.config)
    typer.echo(f"profile {name}: running on {status.endpoint}")


def _remove(
    ctx: typer.Context, name: Annotated[str, typer.Argument(help="Profile name: lower-case letters, digits, - and _.")]
) -> None:
    """Delete a profile and its saved sessions; its server must be stopped first."""
    settings = _settings(ctx)
    remove_profile(Profile(name=name, root=settings.root), settings.command, settings.environ)
    typer.echo(f"profile {name}: removed")


def main() -> None:
    """Run a Rex profile command and report operation failures on stderr."""
    app = typer.Typer(
        no_args_is_help=True,
        help=(
            "Rex profiles: Rex app windows whose sessions are apart from the main window's, "
            "each on a server of its own."
        ),
    )
    app.callback()(_load)
    app.command("setup")(_setup)
    app.command("open")(_open)
    app.command("list")(_list)
    app.command("stop")(_stop)
    app.command("restart")(_restart)
    app.command("remove")(_remove)
    try:
        app()
    except (ProfileError, subprocess.CalledProcessError, OSError) as error:
        sys.exit(f"rex-profile: {error}")
