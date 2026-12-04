import re
from dataclasses import dataclass

from lch.config import Service, load_config


@dataclass(frozen=True)
class ServiceDefinition:
    job_id: str
    label: str
    service: Service


@dataclass(frozen=True)
class JobIdentity:
    job_id: str
    label: str


def get_job_identity(job_id: str) -> JobIdentity:
    if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", job_id) is None:
        raise ValueError(f"Invalid job ID: {job_id}")
    return JobIdentity(job_id=job_id, label=f"{load_config().namespace}.{job_id}")


def list_service_definitions() -> list[ServiceDefinition]:
    config = load_config()
    return [
        ServiceDefinition(
            job_id=service_id,
            label=f"{config.namespace}.{service_id}",
            service=config.services[service_id],
        )
        for service_id in sorted(config.services)
    ]


def get_service_definition(job_id: str) -> ServiceDefinition:
    for service in list_service_definitions():
        if service.job_id == job_id:
            return service
    raise KeyError(f"Unknown job: {job_id}")
