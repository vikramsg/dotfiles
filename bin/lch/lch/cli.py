"""Run LCH against the configured native job manager."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import click

from lch.config import ApplicationService, CommandService, LchSettings, load_config
from lch.jobs import UnsupportedServiceError, get_service_definition, run_command_service
from lch.launchd import (
    discover_launchd_jobs,
    format_display_path,
    launchagents_directory,
    logs_directory,
    paginate_launchd_jobs,
    run_macos_application,
    standard_launchd_roots,
)
from lch.launchd import install_job as install_job_launchd
from lch.launchd import install_watcher as install_watcher_launchd
from lch.launchd import list_known_jobs as list_known_jobs_launchd
from lch.launchd import logs_job as logs_job_launchd
from lch.launchd import status_job as status_job_launchd
from lch.launchd import uninstall_job as uninstall_job_launchd
from lch.systemd import install_job as install_job_systemd
from lch.systemd import install_watcher as install_watcher_systemd
from lch.systemd import list_known_jobs as list_known_jobs_systemd
from lch.systemd import logs_job as logs_job_systemd
from lch.systemd import status_job as status_job_systemd
from lch.systemd import uninstall_job as uninstall_job_systemd

if TYPE_CHECKING:
    from lch.launchd import DiscoveredLaunchdJob


def _list(settings: LchSettings) -> None:
    """List known LCH jobs and their local status."""
    config = load_config(settings)
    list_jobs = list_known_jobs_systemd if settings.service_os == "linux" else list_known_jobs_launchd
    click.echo("JOB  INSTALLED  LOADED  LABEL")
    for job in list_jobs(config, settings):
        installed = "yes" if job.installed else "no"
        loaded = "yes" if job.loaded else "no"
        click.echo(f"{job.job_id}  {installed}  {loaded}  {job.label}")


def _config(settings: LchSettings) -> None:
    """Show the effective LCH configuration and paths."""
    home = settings.home
    lines = [
        f"CONFIG_FILE  {settings.config_file}",
        f"NAMESPACE  {load_config(settings).namespace}",
        f"LCH_BIN  {format_display_path(settings.tool_path('lch'), home)}",
        f"LAUNCHAGENTS_DIR  {format_display_path(launchagents_directory(home), home)}",
        f"LOGS_DIR  {format_display_path(logs_directory(home), home)}",
        "",
        "DISCOVERY_ROOTS",
        *(format_display_path(path, home) for path in standard_launchd_roots(home)),
        "",
        "FORMAT",
        'namespace = "com.vikramsg.dotfiles"',
        "",
        "[services.example]",
        'command = ["example", "run"]',
        "",
        "[services.example-app.application]",
        'type = "macos"',
        'path = "~/Applications/Example.app"',
    ]
    click.echo("\n".join(lines))


def _render_launchd_jobs(heading: str, jobs: list[DiscoveredLaunchdJob]) -> str:
    lines = [heading, "", "LABEL  TYPE  LOADED  SOURCE"]
    for job in jobs:
        loaded = "yes" if job.loaded else "no"
        lines.append(f"{job.label}  {job.kind}  {loaded}  {job.source}")
    return "\n".join(lines)


def _launchd_list(settings: LchSettings) -> None:
    """List launchd jobs with an interactive pager when possible."""
    jobs = discover_launchd_jobs(standard_launchd_roots(settings.home), settings)
    output = _render_launchd_jobs(f"TOTAL {len(jobs)}", jobs)
    if click.get_text_stream("stdout").isatty():
        click.echo_via_pager(output)
    else:
        click.echo(output)


def _launchd_page(settings: LchSettings, page: int, page_size: int) -> None:
    """Render one page of discovered launchd jobs."""
    jobs = discover_launchd_jobs(standard_launchd_roots(settings.home), settings)
    result = paginate_launchd_jobs(jobs, page=page, page_size=page_size)
    heading = f"PAGE {result.page}/{result.total_pages}  TOTAL {result.total_items}  PAGE_SIZE {result.page_size}"
    click.echo(_render_launchd_jobs(heading, result.items))


def _install(settings: LchSettings, job_id: str) -> None:
    """Install a configured service."""
    install_job = install_job_systemd if settings.service_os == "linux" else install_job_launchd
    try:
        path = install_job(job_id, load_config(settings), settings)
    except UnsupportedServiceError as error:
        raise click.ClickException(str(error)) from error
    click.echo(str(path))


def _install_watcher(settings: LchSettings, job_id: str, watch_path: Path, dispatch_command: tuple[str, ...]) -> None:
    """Install a watcher with an explicit path and dispatch command."""
    install_watcher = install_watcher_systemd if settings.service_os == "linux" else install_watcher_launchd
    path = install_watcher(
        job_id, load_config(settings), settings, watch_path=watch_path, dispatch_command=dispatch_command
    )
    click.echo(str(path))


def _uninstall(settings: LchSettings, job_id: str) -> None:
    """Uninstall a native job."""
    uninstall = uninstall_job_systemd if settings.service_os == "linux" else uninstall_job_launchd
    click.echo(str(uninstall(job_id, load_config(settings), settings)))


def _status(settings: LchSettings, job_id: str) -> None:
    """Show whether the native job is loaded."""
    status = status_job_systemd if settings.service_os == "linux" else status_job_launchd
    click.echo(status(job_id, load_config(settings), settings))


def _read_launchd_logs(
    log_paths: list[tuple[str, Path]], settings: LchSettings, *, line_count: int, follow_logs: bool
) -> None:
    if follow_logs:
        tail = settings.find_executable("tail")
        subprocess.run([tail, "-n", str(line_count), "-F", *(path for _name, path in log_paths)], check=True)
        return

    for name, log_path in log_paths:
        click.echo()
        click.echo(f"== {name}: {format_display_path(log_path, settings.home)} ==")
        click.echo()
        if not log_path.exists():
            click.echo("log file does not exist yet")
            continue
        tail = settings.find_executable("tail")
        result = subprocess.run([tail, "-n", str(line_count), log_path], capture_output=True, text=True, check=False)
        if result.stdout:
            click.echo(result.stdout.rstrip("\n"))
        if result.stderr:
            click.echo(result.stderr.rstrip("\n"), err=True)
        if result.returncode != 0:
            raise click.ClickException(f"failed to read {log_path}")


def _logs(
    settings: LchSettings,
    job_id: str,
    *,
    paths: bool,
    follow_logs: bool,
    line_count: int,
    stream: Literal["all", "stdout", "stderr"],
) -> None:
    """Show logs for a job."""
    if line_count < 1:
        raise click.ClickException("--lines must be >= 1")

    config = load_config(settings)
    if settings.service_os == "linux":
        units = logs_job_systemd(job_id, config)
        if paths:
            for unit in units:
                click.echo(f"journalctl --user -u {unit}")
            return
        command = [str(settings.find_executable("journalctl")), "--user", "-n", str(line_count)]
        if follow_logs:
            command.append("-f")
        for unit in units:
            command.extend(["-u", unit])
        subprocess.run(command, check=True)
        return

    job_paths = logs_job_launchd(job_id, config, settings)
    selected_paths = [
        (name, path)
        for name, path in (("stdout", job_paths.stdout_log_path), ("stderr", job_paths.stderr_log_path))
        if stream in ("all", name)
    ]
    if paths:
        for _name, log_path in selected_paths:
            click.echo(str(log_path))
    else:
        _read_launchd_logs(selected_paths, settings, line_count=line_count, follow_logs=follow_logs)


def _run(settings: LchSettings, job_id: str) -> None:
    """Run a configured job dispatch target."""
    try:
        definition = get_service_definition(job_id, load_config(settings), settings)
    except UnsupportedServiceError as error:
        raise click.ClickException(str(error)) from error

    match definition.service:
        case CommandService() as service:
            run_command_service(service, settings)
        case ApplicationService(application=application):
            if application.type == "linux":
                raise RuntimeError("Linux application services are not implemented")
            run_macos_application(application.path, definition, settings, open_executable=Path("/usr/bin/open"))


def lch_app() -> click.Group:
    """Create the CLI; commands read LchSettings from the Click context."""
    pass_settings = click.make_pass_decorator(LchSettings)
    app = click.Group(name="lch", help="Thin launchd orchestrator.")
    launchd = click.Group(name="launchd", help="Browse machine-wide launchd jobs.")
    launchd.command("list")(pass_settings(_launchd_list))
    launchd.command(
        "page",
        params=[
            click.Option(["--page"], type=int, default=1, show_default=True),
            click.Option(["--page-size"], type=int, default=25, show_default=True),
        ],
    )(pass_settings(_launchd_page))
    app.add_command(launchd)
    app.command("list")(pass_settings(_list))
    app.command("config")(pass_settings(_config))
    for name, callback in (("install", _install), ("uninstall", _uninstall), ("status", _status), ("run", _run)):
        app.command(name, params=[click.Argument(["job_id"])])(pass_settings(callback))
    app.command(
        "install-watcher",
        params=[
            click.Argument(["job_id"]),
            click.Argument(["watch_path"], type=click.Path(path_type=Path)),
            click.Argument(["dispatch_command"], nargs=-1, required=True),
        ],
    )(pass_settings(_install_watcher))
    app.command(
        "logs",
        params=[
            click.Argument(["job_id"]),
            click.Option(
                ["--paths"], is_flag=True, help="Print log paths or journalctl commands instead of log contents."
            ),
            click.Option(["--follow", "follow_logs"], is_flag=True, help="Follow logs after printing recent entries."),
            click.Option(
                ["--lines", "line_count"],
                type=int,
                default=20,
                show_default=True,
                help="Number of recent log lines to show.",
            ),
            click.Option(
                ["--stream"],
                type=click.Choice(["all", "stdout", "stderr"]),
                default="all",
                show_default=True,
                help="Which launchd log stream to show on macOS.",
            ),
        ],
    )(pass_settings(_logs))
    return app


def main() -> None:
    """Run a command using the calling user's home, platform and environment."""
    settings = LchSettings(home=Path.home(), platform=sys.platform, environ=dict(os.environ))
    lch_app()(obj=settings)


if __name__ == "__main__":
    main()
