import copy
import json
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING
from wsgiref.simple_server import make_server

import pytest

from ocost.models import Project, ProjectUsage, Report, StatsResponse

from .fakes import UsageService

if TYPE_CHECKING:
    from collections.abc import Iterator

    from pydantic import JsonValue


@pytest.fixture
def stats_data() -> dict[str, JsonValue]:
    tokens: dict[str, JsonValue] = {
        "input": 1200,
        "output": 250,
        "reasoning": 90,
        "cache": {"read": 8000, "write": 500},
    }
    return {
        "range": {"from": 0, "to": 1000},
        "cost": 12.1250004,
        "sessions": 3,
        "subagents": 1,
        "prompts": 8,
        "steps": 20,
        "tokens": copy.deepcopy(tokens),
        "activeDays": 1,
        "streak": 1,
        "activity": [{"date": "2026-09-05", "steps": 20, "extra": 42}],
        "tools": {
            "mode": "summary",
            "totals": {"calls": 24, "succeeded": 20, "failed": 3, "unfinished": 1},
        },
        "models": [
            {
                "model": {
                    "providerID": "azure",
                    "provider_id": "preserve unrecognized input",
                    "id": "same-model",
                    "variant": "medium",
                },
                "cost": 2.1250004,
                "steps": 5,
                "tokens": copy.deepcopy(tokens),
            },
            {
                "model": {"providerID": "other", "id": "same-model"},
                "cost": 10,
                "steps": 15,
                "tokens": copy.deepcopy(tokens),
            },
        ],
    }


@pytest.fixture
def stats_metadata() -> dict[str, JsonValue]:
    return {"requestMetadata": {"preserve": True}}


@pytest.fixture
def stats_payload(stats_data: dict[str, JsonValue], stats_metadata: dict[str, JsonValue]) -> dict[str, JsonValue]:
    return {**stats_metadata, "data": stats_data}


@pytest.fixture
def report(stats_payload: dict[str, JsonValue]) -> Report:
    return Report(
        overall=StatsResponse.model_validate(stats_payload),
        projects=[
            ProjectUsage(
                project=Project(id="p&1", canonical="/work/dotfiles"),
                usage=StatsResponse.model_validate(stats_payload),
            ),
        ],
    )


@pytest.fixture
def cli_environment(tmp_path: Path) -> dict[str, str]:
    return {"HOME": str(tmp_path / "home"), "XDG_STATE_HOME": str(tmp_path), "NO_COLOR": "1"}


@pytest.fixture
def executable() -> str:
    return str(Path(sys.executable).with_name("ocost"))


@pytest.fixture
def api_server(
    stats_data: dict[str, JsonValue], stats_metadata: dict[str, JsonValue], tmp_path: Path
) -> Iterator[UsageService]:
    service = UsageService(stats_data, stats_metadata)
    with make_server("127.0.0.1", 0, service.respond) as server:
        registration = tmp_path / "opencode/service.json"
        registration.parent.mkdir()
        url = f"http://127.0.0.1:{server.server_port}"
        registration.write_text(json.dumps({"url": url, "password": "fixture-password"}), encoding="utf-8")

        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield service
        finally:
            server.shutdown()
            thread.join()
