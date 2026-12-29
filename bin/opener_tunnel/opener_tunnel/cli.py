"""Run the browser opener tunnel as a foreground service."""

import logging
import os
import subprocess
from pathlib import Path

import click

from opener_tunnel.config import ConfigError, load_config
from opener_tunnel.server import UnixSocketServer
from opener_tunnel.supervisor import run_supervisor, stop_on_signals


def _run_command() -> None:
    """Run the socket listener and the SSH tunnel in the foreground."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        config = load_config(home=Path.home(), env=os.environ)
        logging.getLogger(__name__).info("configuration loaded")
        server = UnixSocketServer(config.socket_path, config.browser.command)
        with stop_on_signals() as stop_requested:
            exit_code = run_supervisor(server, config.ssh_argv(), stop_requested)
    except (ConfigError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        raise click.ClickException(str(exc)) from exc
    if exit_code:
        raise click.ClickException("ssh tunnel exited")


def opener_app() -> click.Group:
    """Supervise a configured browser-opener tunnel."""
    app = click.Group(name="opener-tunnel", help="Supervise a configured browser-opener tunnel.")
    app.command("run")(_run_command)
    return app


def main() -> None:
    """Run the tunnel CLI."""
    opener_app()()


if __name__ == "__main__":
    main()
