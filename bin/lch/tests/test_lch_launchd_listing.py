import os
import plistlib
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner

from lch.cli import lch_app
from lch.launchd import DiscoveredLaunchdJob, discover_launchd_jobs, paginate_launchd_jobs

if TYPE_CHECKING:
    from pathlib import Path

    from .fakes import NativeCommands


def test_discover_launchd_jobs_reads_labels_and_skips_invalid_plists(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("darwin")
    agent_dir = settings.home / "Library/LaunchAgents"
    daemon_dir = settings.home / "Library/LaunchDaemons"
    agent_dir.mkdir(parents=True)
    daemon_dir.mkdir()
    (agent_dir / "good.agent.plist").write_bytes(plistlib.dumps({"Label": "com.example.agent"}))
    (daemon_dir / "good.daemon.plist").write_bytes(plistlib.dumps({"Label": "com.example.daemon"}))
    (agent_dir / "missing-label.plist").write_bytes(plistlib.dumps({"ProgramArguments": ["true"]}))
    (agent_dir / "broken.plist").write_text("not a plist", encoding="utf-8")
    (agent_dir / "broken-xml.plist").write_text(
        "<?xml version='1.0'?><plist><string>&</string></plist>", encoding="utf-8"
    )
    native_commands.mark_loaded("com.example.agent")

    # WHEN
    jobs = discover_launchd_jobs([agent_dir, daemon_dir], settings)

    # THEN
    assert [(job.label, job.kind, job.loaded) for job in jobs] == [
        ("com.example.agent", "agent", True),
        ("com.example.daemon", "daemon", False),
    ]


def test_paginate_launchd_jobs_slices_results_and_tracks_metadata(tmp_path: Path) -> None:
    # GIVEN
    count = 5
    page_number = page_size = 2
    total_pages = 3
    jobs = [
        DiscoveredLaunchdJob(
            label=f"job-{index}",
            kind="agent",
            loaded=False,
            source="~/Library/LaunchAgents",
            plist_path=tmp_path / f"job-{index}.plist",
        )
        for index in range(count)
    ]

    # WHEN
    page = paginate_launchd_jobs(jobs, page=page_number, page_size=page_size)

    # THEN
    assert page.page == page_number
    assert page.page_size == page_size
    assert page.total_items == count
    assert page.total_pages == total_pages
    assert [job.label for job in page.items] == ["job-2", "job-3"]


def test_launchd_page_renders_requested_page(native_commands: NativeCommands, launch_agents: Path) -> None:
    # GIVEN
    settings = native_commands.settings("darwin")
    for index in range(1, 4):
        label = f"0.example.agent{index}"
        (launch_agents / f"{label}.plist").write_bytes(plistlib.dumps({"Label": label}))

    # WHEN
    result = CliRunner().invoke(lch_app(), ["launchd", "page", "--page", "2", "--page-size", "2"], obj=settings)

    # THEN
    assert result.exit_code == 0, result.output
    assert result.output.startswith("PAGE 2/")
    assert "0.example.agent3" in result.output
    assert "0.example.agent1" not in result.output


def test_launchd_list_uses_pager_when_stdout_is_a_tty(native_commands: NativeCommands, launch_agents: Path) -> None:
    # GIVEN
    (launch_agents / "com.example.agent1.plist").write_bytes(plistlib.dumps({"Label": "com.example.agent1"}))
    pager = native_commands.directory / "pager"
    env = {
        "HOME": str(native_commands.home),
        "PATH": str(native_commands.directory),
        "PAGER": str(pager),
        "TERM": "xterm",
    }
    master, slave = os.openpty()

    # WHEN
    try:
        result = subprocess.run(
            [sys.executable, "-m", "lch.cli", "launchd", "list"],
            stdin=slave,
            stdout=slave,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
            timeout=30,
            env=env,
        )
    finally:
        os.close(slave)
        os.close(master)

    # THEN
    assert result.returncode == 0, result.stderr
    assert "com.example.agent1" in pager.with_suffix(".output").read_text(encoding="utf-8")


def test_launchd_list_prints_normally_when_stdout_is_not_a_tty(
    native_commands: NativeCommands, launch_agents: Path
) -> None:
    # GIVEN
    settings = native_commands.settings("darwin")
    (launch_agents / "com.example.agent1.plist").write_bytes(plistlib.dumps({"Label": "com.example.agent1"}))

    # WHEN
    result = CliRunner().invoke(lch_app(), ["launchd", "list"], obj=settings)

    # THEN
    assert result.exit_code == 0, result.output
    assert result.output.startswith("TOTAL ")
    assert "com.example.agent1" in result.output


@pytest.fixture
def launch_agents(native_commands: NativeCommands) -> Path:
    directory = native_commands.home / "Library/LaunchAgents"
    directory.mkdir(parents=True)
    return directory
