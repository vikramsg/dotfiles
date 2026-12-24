import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import typer

from rex_profile import profiles
from rex_profile.profiles import Profile, ProfileError, Rex

app = typer.Typer(
    no_args_is_help=True,
    help="Rex profiles: Rex app windows whose sessions are apart from the main window's, each on a server of its own.",
)

Name = Annotated[str, typer.Argument(help="Profile name: lower-case letters, digits, - and _.")]


@dataclass(frozen=True)
class Setup:
    """What every command reads from this machine, read once before the command runs."""

    root: Path
    config: Path
    rex: Rex


@app.callback()
def load(ctx: typer.Context) -> None:
    command = shutil.which("rex")
    if command is None:
        raise ProfileError("rex is not on PATH")
    ctx.obj = Setup(
        root=Path.home() / ".local/state/rex-profile",
        # Installed editable (bin/rex_profile/justfile), so this file stays in the repository.
        config=Path(__file__).resolve().parents[3] / "rex/init.lua",
        rex=Rex([command], os.environ),
    )


@app.command()
def setup(ctx: typer.Context, name: Name) -> None:
    """Create a profile and start its server, unless it is already running."""
    status = profiles.setup_profile(Profile(name, ctx.obj.root), ctx.obj.rex, ctx.obj.config)
    print(f"profile {name}: running on {status.endpoint}")


@app.command("open")
def open_(ctx: typer.Context, name: Name) -> None:
    """Open a new Rex app instance on a profile's server; a missing profile is set up and a stopped server started."""
    profile = Profile(name, ctx.obj.root)
    profiles.open_profile(profile, ctx.obj.rex, ctx.obj.config, ["/usr/bin/open"], Path("/Applications/Rex.app"))


@app.command("list")
def list_(ctx: typer.Context) -> None:
    """Show each profile with whether its server is running."""
    for profile in profiles.discover_profiles(ctx.obj.root):
        try:
            state = "running" if ctx.obj.rex.probe(profile) else "stopped"
        except ProfileError as error:
            state = f"error: {error}"
        print(f"{profile.name}\t{profile.endpoint}\t{state}")


@app.command()
def stop(ctx: typer.Context, name: Name) -> None:
    """Stop a profile's server and end the programs in its sessions."""
    stopped = profiles.stop_profile(Profile(name, ctx.obj.root), ctx.obj.rex)
    print(f"profile {name}: {'stopped' if stopped else 'already stopped'}")


@app.command()
def restart(ctx: typer.Context, name: Name) -> None:
    """Start an existing profile's server, stopping it first if it is running."""
    status = profiles.restart_profile(Profile(name, ctx.obj.root), ctx.obj.rex, ctx.obj.config)
    print(f"profile {name}: running on {status.endpoint}")


@app.command()
def remove(ctx: typer.Context, name: Name) -> None:
    """Delete a profile and its saved sessions; its server must be stopped first."""
    profiles.remove_profile(Profile(name, ctx.obj.root), ctx.obj.rex)
    print(f"profile {name}: removed")


def main() -> None:
    try:
        app()
    except (ProfileError, subprocess.CalledProcessError, OSError) as error:
        sys.exit(f"rex-profile: {error}")
