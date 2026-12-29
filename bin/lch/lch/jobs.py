"""Identify configured services and dispatch foreground commands."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

from pydantic import BaseModel

from lch.config import CommandService, Service

if TYPE_CHECKING:
    from lch.config import LchConfig, LchSettings, ServiceOS


class JobIdentity(BaseModel, frozen=True):
    """A job ID and its label in the configured namespace."""

    job_id: str
    label: str


class ServiceDefinition(JobIdentity):
    """A configured service paired with its installed job identity."""

    service: Service


class KnownJobStatus(JobIdentity):
    """An installed or configured job's presence on disk and in its manager."""

    installed: bool
    loaded: bool


class UnsupportedServiceError(ValueError):
    """A configured service excludes the current OS."""


def _supports_os(service: Service, current_os: ServiceOS | None) -> bool:
    return not isinstance(service, CommandService) or service.os is None or current_os in service.os


def _exec_from_path(command: list[str], environ: dict[str, str]) -> NoReturn:
    first_exec_error: OSError | None = None
    last_lookup_error: OSError = FileNotFoundError(command[0])
    for directory in os.get_exec_path(environ):
        executable = (Path(directory) / command[0]).absolute()
        try:
            os.execv(executable, command)
        except (FileNotFoundError, NotADirectoryError) as error:
            last_lookup_error = error
        except OSError as error:
            if first_exec_error is None:
                first_exec_error = error
    # Like execvp, prefer an execution error to a later missing PATH entry.
    raise first_exec_error or last_lookup_error


def get_job_identity(job_id: str, config: LchConfig) -> JobIdentity:
    """Validate a job ID before using it to name native files."""
    if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", job_id) is None:
        raise ValueError(f"Invalid job ID: {job_id}")
    return JobIdentity(job_id=job_id, label=f"{config.namespace}.{job_id}")


def list_service_definitions(config: LchConfig, current_os: ServiceOS | None) -> list[ServiceDefinition]:
    """List configured services supported on the current OS."""
    return [
        ServiceDefinition(
            job_id=service_id,
            label=f"{config.namespace}.{service_id}",
            service=service,
        )
        for service_id, service in sorted(config.services.items())
        if _supports_os(service, current_os)
    ]


def get_service_definition(job_id: str, config: LchConfig, settings: LchSettings) -> ServiceDefinition:
    """Look up a configured service and require support for the current OS."""
    service = config.services.get(job_id)
    if service is None:
        raise KeyError(f"Unknown job: {job_id}")
    current_os = settings.service_os
    if not _supports_os(service, current_os):
        raise UnsupportedServiceError(f"{job_id} is not supported on {current_os or settings.platform}")
    return ServiceDefinition(job_id=job_id, label=f"{config.namespace}.{job_id}", service=service)


def run_command_service(service: CommandService, settings: LchSettings) -> NoReturn:
    """Replace LCH so the native manager keeps the same PID and log streams."""
    command = list(service.command)
    configured_path = settings.tool_path(command[0])
    if configured_path.exists():
        executable = configured_path.absolute()
        command[0] = str(executable)
        os.execv(executable, command)
    if "/" in command[0]:
        os.execv(Path(command[0]).absolute(), command)
    _exec_from_path(command, settings.environ)
