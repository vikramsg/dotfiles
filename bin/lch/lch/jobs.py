import re
import sys
from dataclasses import dataclass

from lch.config import CommandService, LchConfig, Service, ServiceOS, load_config


@dataclass(frozen=True)
class ServiceDefinition:
    job_id: str
    label: str
    service: Service


@dataclass(frozen=True)
class JobIdentity:
    job_id: str
    label: str


class UnsupportedServiceError(ValueError):
    """A configured service excludes the current OS."""


def _current_os() -> ServiceOS | None:
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("linux"):
        return "linux"
    return None


def _supports_os(service: Service, current_os: ServiceOS | None) -> bool:
    return not isinstance(service, CommandService) or service.os is None or current_os in service.os


def get_job_identity(job_id: str) -> JobIdentity:
    if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", job_id) is None:
        raise ValueError(f"Invalid job ID: {job_id}")
    return JobIdentity(job_id=job_id, label=f"{load_config().namespace}.{job_id}")


def list_service_definitions(config: LchConfig | None = None) -> list[ServiceDefinition]:
    """List configured services supported on the current OS."""
    config = config if config is not None else load_config()
    current_os = _current_os()
    return [
        ServiceDefinition(
            job_id=service_id,
            label=f"{config.namespace}.{service_id}",
            service=service,
        )
        for service_id, service in sorted(config.services.items())
        if _supports_os(service, current_os)
    ]


def get_service_definition(job_id: str) -> ServiceDefinition:
    """Look up a configured service and require support for the current OS."""
    config = load_config()
    service = config.services.get(job_id)
    if service is None:
        raise KeyError(f"Unknown job: {job_id}")
    current_os = _current_os()
    if not _supports_os(service, current_os):
        raise UnsupportedServiceError(f"{job_id} is not supported on {current_os or sys.platform}")
    return ServiceDefinition(job_id=job_id, label=f"{config.namespace}.{job_id}", service=service)
