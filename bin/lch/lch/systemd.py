"""Translate LCH jobs into systemd user units."""

from __future__ import annotations

import shlex
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel

from lch.config import SERVICE_RESTART_SECONDS, CommandService
from lch.jobs import KnownJobStatus, get_job_identity, get_service_definition, list_service_definitions

if TYPE_CHECKING:
    from lch.config import LchConfig, LchSettings
    from lch.jobs import JobIdentity, ServiceDefinition


class _JobUnitPaths(BaseModel, frozen=True):
    path_unit: Path
    service_unit: Path


def _unit_directory(home: Path) -> Path:
    return home / ".config/systemd/user"


def _job_unit_paths(job: JobIdentity, home: Path) -> _JobUnitPaths:
    directory = _unit_directory(home)
    return _JobUnitPaths(path_unit=directory / f"{job.label}.path", service_unit=directory / f"{job.label}.service")


def _path_unit_text(job: JobIdentity, watch_path: Path) -> str:
    return "\n".join(
        [
            "[Unit]",
            f"Description=Watch path for {job.label}",
            "",
            "[Path]",
            f"PathModified={watch_path}",
            f"PathChanged={watch_path}",
            f"Unit={job.label}.service",
            "",
            "[Install]",
            "WantedBy=default.target",
            "",
        ]
    )


def _command_service_unit_text(service: ServiceDefinition, settings: LchSettings) -> str:
    # User units start with systemd's minimal PATH; tools install into ~/.local/bin.
    path = f"{settings.home / '.local/bin'}:/usr/local/bin:/usr/bin:/bin"
    return "\n".join(
        [
            "[Unit]",
            f"Description={service.label}",
            "",
            "[Service]",
            f"ExecStart={settings.tool_path('lch')} run {service.job_id}",
            f"Environment=PATH={path}",
            "Restart=always",
            f"RestartSec={SERVICE_RESTART_SECONDS}",
            "",
            "[Install]",
            "WantedBy=default.target",
            "",
        ]
    )


def _watcher_service_unit_text(job: JobIdentity, dispatch_command: tuple[str, ...]) -> str:
    return "\n".join(
        [
            "[Unit]",
            f"Description=Dispatch {job.label}",
            "",
            "[Service]",
            "Type=oneshot",
            f"ExecStart={shlex.join(dispatch_command)}",
            "",
        ]
    )


def _is_job_loaded(label: str, systemctl: Path) -> bool:
    return any(
        subprocess.run([systemctl, "--user", "is-active", unit], capture_output=True, check=False).returncode == 0
        for unit in (f"{label}.path", f"{label}.service")
    )


def install_job(job_id: str, config: LchConfig, settings: LchSettings) -> Path:
    """Install and start a persistent systemd unit for a configured command."""
    if settings.service_os != "linux":
        raise RuntimeError("systemd jobs can only be installed on Linux")
    service = get_service_definition(job_id, config, settings)
    if not isinstance(service.service, CommandService):
        raise TypeError(f"{job_id}: only command services can be installed on Linux")
    systemctl = settings.find_executable("systemctl")
    paths = _job_unit_paths(service, settings.home)
    paths.service_unit.parent.mkdir(parents=True, exist_ok=True)
    paths.service_unit.write_text(_command_service_unit_text(service, settings), encoding="utf-8")
    subprocess.run([systemctl, "--user", "daemon-reload"], check=True)
    subprocess.run([systemctl, "--user", "enable", paths.service_unit.name], check=True)
    # A reinstall picks up a newly installed version of the configured command.
    subprocess.run([systemctl, "--user", "restart", paths.service_unit.name], check=True)
    return paths.service_unit


def install_watcher(
    job_id: str, config: LchConfig, settings: LchSettings, *, watch_path: Path, dispatch_command: tuple[str, ...]
) -> Path:
    """Install a systemd path unit and its oneshot dispatch service."""
    if settings.service_os != "linux":
        raise RuntimeError("systemd jobs can only be installed on Linux")
    job = get_job_identity(job_id, config)
    paths = _job_unit_paths(job, settings.home)
    systemctl = settings.find_executable("systemctl")
    paths.path_unit.parent.mkdir(parents=True, exist_ok=True)
    paths.path_unit.write_text(_path_unit_text(job, settings.expand_path(watch_path).resolve()), encoding="utf-8")
    paths.service_unit.write_text(_watcher_service_unit_text(job, dispatch_command), encoding="utf-8")
    subprocess.run([systemctl, "--user", "daemon-reload"], check=True)
    subprocess.run([systemctl, "--user", "enable", "--now", paths.path_unit.name], check=True)
    return paths.path_unit


def uninstall_job(job_id: str, config: LchConfig, settings: LchSettings) -> Path:
    """Disable and remove both native unit paths when present."""
    job = get_job_identity(job_id, config)
    paths = _job_unit_paths(job, settings.home)
    systemctl = settings.find_executable("systemctl")
    for path in (paths.path_unit, paths.service_unit):
        subprocess.run([systemctl, "--user", "disable", "--now", path.name], capture_output=True, check=False)
    for path in (paths.path_unit, paths.service_unit):
        path.unlink(missing_ok=True)
    subprocess.run([systemctl, "--user", "daemon-reload"], check=True)
    return paths.path_unit


def status_job(job_id: str, config: LchConfig, settings: LchSettings) -> str:
    """Report loaded if either the path unit or service unit is active."""
    job = get_job_identity(job_id, config)
    return "loaded" if _is_job_loaded(job.label, settings.find_executable("systemctl")) else "not loaded"


def list_known_jobs(config: LchConfig, settings: LchSettings) -> list[KnownJobStatus]:
    """Merge configured services with installed path units in the LCH namespace."""
    rows: dict[str, KnownJobStatus] = {}
    services = list_service_definitions(config, settings.service_os)
    if services:
        systemctl = settings.find_executable("systemctl")
        for service in services:
            rows[service.job_id] = KnownJobStatus(
                job_id=service.job_id,
                label=service.label,
                installed=_job_unit_paths(service, settings.home).service_unit.exists(),
                loaded=_is_job_loaded(service.label, systemctl),
            )

    namespace_prefix = f"{config.namespace}."
    directory = _unit_directory(settings.home)
    for path_unit in sorted(directory.glob(f"{namespace_prefix}*.path")):
        label = path_unit.stem
        job_id = label.removeprefix(namespace_prefix)
        if job_id not in config.services:
            rows.setdefault(
                job_id,
                KnownJobStatus(
                    job_id=job_id,
                    label=label,
                    installed=True,
                    loaded=_is_job_loaded(label, settings.find_executable("systemctl")),
                ),
            )
    return [rows[job_id] for job_id in sorted(rows)]


def logs_job(job_id: str, config: LchConfig) -> tuple[str, str]:
    """Return the journal unit names for both kinds of LCH unit."""
    job = get_job_identity(job_id, config)
    return f"{job.label}.service", f"{job.label}.path"
