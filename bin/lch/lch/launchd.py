"""Translate LCH jobs into native LaunchAgents and browse system launchd jobs."""

from __future__ import annotations

import os
import plistlib
import signal
import subprocess
import time
from contextlib import suppress
from math import ceil
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from xml.parsers.expat import ExpatError

from pydantic import BaseModel

from lch.config import SERVICE_RESTART_SECONDS
from lch.jobs import KnownJobStatus, get_job_identity, get_service_definition, list_service_definitions

if TYPE_CHECKING:
    from types import FrameType

    from lch.config import LchConfig, LchSettings
    from lch.jobs import JobIdentity, ServiceDefinition


class JobPaths(BaseModel, frozen=True):
    """Installed plist and the log streams managed by LCH."""

    plist_path: Path
    stdout_log_path: Path
    stderr_log_path: Path


class DiscoveredLaunchdJob(BaseModel, frozen=True):
    """A plist discovered in a launchd directory, with its loaded status."""

    label: str
    kind: Literal["agent", "daemon"]
    loaded: bool
    source: str
    plist_path: Path


class PaginatedLaunchdJobs(BaseModel, frozen=True):
    """The requested slice of discovered jobs, including the full dataset size."""

    page: int
    page_size: int
    total_items: int
    total_pages: int
    items: list[DiscoveredLaunchdJob]


class _StopRequest:
    def __init__(self) -> None:
        self.requested = False

    def request(self, _signum: int, _frame: FrameType | None) -> None:
        # A signal can interrupt the main thread while it holds a lock.
        self.requested = True


def _job_paths(job: JobIdentity, home: Path) -> JobPaths:
    return JobPaths(
        plist_path=launchagents_directory(home) / f"{job.label}.plist",
        stdout_log_path=logs_directory(home) / f"{job.label}.out.log",
        stderr_log_path=logs_directory(home) / f"{job.label}.err.log",
    )


def _plist_string(path: Path, key: str) -> str | None:
    payload: object = plistlib.loads(path.read_bytes())
    value = payload.get(key) if isinstance(payload, dict) else None
    return value if isinstance(value, str) and value else None


def _service_plist(service: ServiceDefinition, paths: JobPaths, settings: LchSettings) -> dict[str, object]:
    path = f"{settings.home / '.local/bin'}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    return {
        "Label": service.label,
        "ProgramArguments": [str(settings.tool_path("lch")), "run", service.job_id],
        "StandardOutPath": str(paths.stdout_log_path),
        "StandardErrorPath": str(paths.stderr_log_path),
        "EnvironmentVariables": {"PATH": path},
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": SERVICE_RESTART_SECONDS,
    }


def _watcher_plist(
    job: JobIdentity, paths: JobPaths, watch_path: Path, dispatch_command: tuple[str, ...]
) -> dict[str, object]:
    return {
        "Label": job.label,
        "ProgramArguments": list(dispatch_command),
        "WatchPaths": [str(watch_path)],
        "StandardOutPath": str(paths.stdout_log_path),
        "StandardErrorPath": str(paths.stderr_log_path),
        "RunAtLoad": True,
    }


def _write_and_load_plist(paths: JobPaths, payload: dict[str, object], launchctl: Path) -> Path:
    paths.plist_path.parent.mkdir(parents=True, exist_ok=True)
    paths.stdout_log_path.parent.mkdir(parents=True, exist_ok=True)
    paths.plist_path.write_bytes(plistlib.dumps(payload))

    subprocess.run([launchctl, "unload", paths.plist_path], capture_output=True, check=False)
    subprocess.run([launchctl, "load", paths.plist_path], check=True)
    return paths.plist_path


def _is_job_loaded(label: str, launchctl: Path) -> bool:
    result = subprocess.run([launchctl, "list", label], capture_output=True, check=False)
    return result.returncode == 0


def _application_executable(application_path: Path) -> Path:
    info_path = application_path / "Contents/Info.plist"
    if not application_path.is_dir() or not info_path.is_file():
        raise RuntimeError(f"Invalid macOS application bundle: {application_path}")
    try:
        executable = _plist_string(info_path, "CFBundleExecutable")
    except (OSError, ExpatError, plistlib.InvalidFileException) as error:
        raise RuntimeError(f"Invalid macOS application Info.plist: {info_path}") from error
    if executable is None:
        raise RuntimeError(f"Missing CFBundleExecutable in {info_path}")
    executable_path = application_path / "Contents/MacOS" / executable
    if not executable_path.is_file():
        raise RuntimeError(f"Missing macOS application executable: {executable_path}")
    return executable_path


def _application_pids(executable_path: Path) -> set[int]:
    result = subprocess.run(
        ["/bin/ps", "-ww", "-U", str(os.getuid()), "-o", "pid=,comm="],
        capture_output=True,
        text=True,
        check=True,
    )
    pids: set[int] = set()
    for line in result.stdout.splitlines():
        match line.split(maxsplit=1):
            case [pid, command] if pid.isdigit() and command.rstrip() == str(executable_path):
                pids.add(int(pid))
    return pids


def format_display_path(path: Path, home: Path) -> str:
    """Show a path relative to home when it resolves inside home."""
    resolved_path = path.resolve()
    try:
        relative_path = resolved_path.relative_to(home.resolve())
    except ValueError:
        return str(resolved_path)
    return f"~/{relative_path.as_posix()}" if relative_path.parts else "~"


def launchagents_directory(home: Path) -> Path:
    """Locate the user's LaunchAgents."""
    return home / "Library/LaunchAgents"


def logs_directory(home: Path) -> Path:
    """Locate the user's LCH log directory."""
    return home / "Library/Logs"


def standard_launchd_roots(home: Path) -> list[Path]:
    """Return the user, machine and system directories searched for launchd plists."""
    return [
        launchagents_directory(home),
        Path("/Library/LaunchAgents"),
        Path("/System/Library/LaunchAgents"),
        Path("/Library/LaunchDaemons"),
        Path("/System/Library/LaunchDaemons"),
    ]


def discover_launchd_jobs(search_roots: list[Path], settings: LchSettings) -> list[DiscoveredLaunchdJob]:
    """Read job labels and query loaded status, skipping unreadable or unlabeled plists."""
    jobs: list[DiscoveredLaunchdJob] = []
    launchctl = None
    for root in search_roots:
        for plist_path in sorted(root.glob("*.plist")):
            label = None
            with suppress(OSError, ExpatError, plistlib.InvalidFileException):
                label = _plist_string(plist_path, "Label")
            if label is None:
                continue
            if launchctl is None:
                launchctl = settings.find_executable("launchctl")
            jobs.append(
                DiscoveredLaunchdJob(
                    label=label,
                    kind="daemon" if "LaunchDaemons" in root.parts else "agent",
                    loaded=_is_job_loaded(label, launchctl),
                    source=format_display_path(root, settings.home),
                    plist_path=plist_path,
                )
            )
    return sorted(jobs, key=lambda job: (job.label, str(job.plist_path)))


def paginate_launchd_jobs(jobs: list[DiscoveredLaunchdJob], *, page: int, page_size: int) -> PaginatedLaunchdJobs:
    """Select a one-indexed page; a page past the end contains no jobs."""
    if page < 1:
        raise ValueError("page must be >= 1")
    if page_size < 1:
        raise ValueError("page_size must be >= 1")
    total_items = len(jobs)
    start = (page - 1) * page_size
    return PaginatedLaunchdJobs(
        page=page,
        page_size=page_size,
        total_items=total_items,
        total_pages=max(1, ceil(total_items / page_size)),
        items=jobs[start : start + page_size],
    )


def install_job(job_id: str, config: LchConfig, settings: LchSettings) -> Path:
    """Install a persistent LaunchAgent that delegates to `lch run`."""
    service = get_service_definition(job_id, config, settings)
    paths = _job_paths(service, settings.home)
    return _write_and_load_plist(paths, _service_plist(service, paths, settings), settings.find_executable("launchctl"))


def install_watcher(
    job_id: str, config: LchConfig, settings: LchSettings, *, watch_path: Path, dispatch_command: tuple[str, ...]
) -> Path:
    """Install a LaunchAgent that stores the watched path and command directly."""
    job = get_job_identity(job_id, config)
    paths = _job_paths(job, settings.home)
    payload = _watcher_plist(job, paths, settings.expand_path(watch_path).resolve(), dispatch_command)
    return _write_and_load_plist(paths, payload, settings.find_executable("launchctl"))


def uninstall_job(job_id: str, config: LchConfig, settings: LchSettings) -> Path:
    """Unload the job and remove its installed plist if present."""
    paths = _job_paths(get_job_identity(job_id, config), settings.home)
    if paths.plist_path.exists():
        launchctl = settings.find_executable("launchctl")
        subprocess.run([launchctl, "unload", paths.plist_path], capture_output=True, check=False)
        paths.plist_path.unlink()
    return paths.plist_path


def status_job(job_id: str, config: LchConfig, settings: LchSettings) -> str:
    """Report whether launchd has loaded the job."""
    job = get_job_identity(job_id, config)
    return "loaded" if _is_job_loaded(job.label, settings.find_executable("launchctl")) else "not loaded"


def list_known_jobs(config: LchConfig, settings: LchSettings) -> list[KnownJobStatus]:
    """Merge configured services with installed watchers in the LCH namespace."""
    rows: dict[str, KnownJobStatus] = {}
    services = list_service_definitions(config, settings.service_os)
    if services:
        launchctl = settings.find_executable("launchctl")
        for service in services:
            rows[service.job_id] = KnownJobStatus(
                job_id=service.job_id,
                label=service.label,
                installed=_job_paths(service, settings.home).plist_path.exists(),
                loaded=_is_job_loaded(service.label, launchctl),
            )

    namespace_prefix = f"{config.namespace}."
    for job in discover_launchd_jobs([launchagents_directory(settings.home)], settings):
        if not job.label.startswith(namespace_prefix):
            continue
        job_id = job.label.removeprefix(namespace_prefix)
        if job_id not in config.services:
            rows.setdefault(job_id, KnownJobStatus(job_id=job_id, label=job.label, installed=True, loaded=job.loaded))
    return [rows[job_id] for job_id in sorted(rows)]


def logs_job(job_id: str, config: LchConfig, settings: LchSettings) -> JobPaths:
    """Locate the job's native plist and stdout and stderr logs."""
    return _job_paths(get_job_identity(job_id, config), settings.home)


def stop_application(executable_path: Path, *, timeout: float = 5) -> None:
    """Terminate current-user processes running this exact bundle executable."""
    pids = _application_pids(executable_path)
    if not pids:
        return
    for pid in pids:
        with suppress(PermissionError, ProcessLookupError):
            os.kill(pid, signal.SIGTERM)

    deadline = time.monotonic() + timeout
    while _application_pids(executable_path):
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Application did not stop: {executable_path}")
        time.sleep(0.1)


def run_macos_application(
    application_path: Path, job: JobIdentity, settings: LchSettings, *, open_executable: Path
) -> None:
    """Open a signed bundle through LaunchServices and wait until it exits or LCH stops."""
    if settings.service_os != "macos":
        raise RuntimeError("macOS application services can only run on macOS")
    paths = _job_paths(job, settings.home)
    executable_path = _application_executable(application_path)
    stop_application(executable_path)
    paths.stdout_log_path.parent.mkdir(parents=True, exist_ok=True)
    paths.stdout_log_path.touch(exist_ok=True)
    paths.stderr_log_path.touch(exist_ok=True)
    stopping = _StopRequest()
    previous_term = signal.signal(signal.SIGTERM, stopping.request)
    previous_interrupt = signal.signal(signal.SIGINT, stopping.request)
    command = [
        open_executable,
        "-W",
        "-g",
        "--stdout",
        paths.stdout_log_path,
        "--stderr",
        paths.stderr_log_path,
        application_path,
    ]
    try:
        with subprocess.Popen(command) as process:
            while not stopping.requested and process.poll() is None:
                time.sleep(0.1)
            if stopping.requested:
                try:
                    stop_application(executable_path)
                finally:
                    if process.poll() is None:
                        process.terminate()
            return_code = process.wait()
            if return_code and not stopping.requested:
                raise subprocess.CalledProcessError(return_code, command)
    finally:
        signal.signal(signal.SIGTERM, previous_term)
        signal.signal(signal.SIGINT, previous_interrupt)
