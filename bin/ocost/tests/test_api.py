import json
from http import HTTPStatus
from typing import TYPE_CHECKING

import httpx2
import pytest
from pydantic import SecretStr

from ocost.api import API, APIError, Connection
from ocost.window import Window

if TYPE_CHECKING:
    from pathlib import Path

    from pydantic import JsonValue


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (HTTPStatus.UNAUTHORIZED, "authentication"),
        (HTTPStatus.FORBIDDEN, "authentication"),
        (HTTPStatus.NOT_FOUND, "404"),
        (HTTPStatus.INTERNAL_SERVER_ERROR, "500"),
    ],
)
def test_http_failures_are_safe(status: HTTPStatus, message: str) -> None:
    # GIVEN
    secret = SecretStr("private-password")
    connection = Connection(url="http://127.0.0.1:1234", password=secret)
    response = _Response(httpx2.Response(status, text="sensitive response"))

    # WHEN
    with (
        connection.client(transport=httpx2.MockTransport(response.respond)) as client,
        pytest.raises(APIError, match=message) as error,
    ):
        API(client).stats(Window(start_ms=0, end_ms=1000, label="Test"))

    # THEN
    assert len(response.requests) == 1
    assert secret.get_secret_value() not in str(error.value)
    assert "sensitive response" not in str(error.value)


def test_redirect_is_not_followed() -> None:
    # GIVEN
    secret = SecretStr("private-password")
    connection = Connection(url="http://127.0.0.1:1234", password=secret)
    response = _Response(
        httpx2.Response(HTTPStatus.FOUND, text="sensitive response", headers={"Location": "http://example.com/"})
    )

    # WHEN
    with (
        connection.client(transport=httpx2.MockTransport(response.respond)) as client,
        pytest.raises(APIError, match="302") as error,
    ):
        API(client).stats(Window(start_ms=0, end_ms=1000, label="Test"))

    # THEN
    assert len(response.requests) == 1
    assert secret.get_secret_value() not in str(error.value)
    assert "sensitive response" not in str(error.value)


@pytest.mark.parametrize(
    ("failure", "message"), [(httpx2.ConnectError, "Cannot reach OpenCode"), (httpx2.ReadTimeout, "request timed out")]
)
def test_transport_failure_is_actionable_without_exposing_exception(
    failure: type[httpx2.RequestError], message: str
) -> None:
    # GIVEN
    transport = httpx2.MockTransport(_TransportFailure(failure).respond)

    # WHEN
    with (
        httpx2.Client(transport=transport, base_url="http://127.0.0.1:1234") as client,
        pytest.raises(APIError, match=message) as error,
    ):
        API(client).stats(Window(start_ms=0, end_ms=1000, label="Test"))

    # THEN
    assert "secret network diagnostics" not in str(error.value)


@pytest.mark.parametrize("body", [b"null", b"{}", b"not json", b'{"data": {"cost": 0}}'])
def test_invalid_statistics_are_not_treated_as_empty(body: bytes) -> None:
    # GIVEN
    response = _Response(httpx2.Response(HTTPStatus.OK, content=body))

    # WHEN
    with (
        httpx2.Client(transport=httpx2.MockTransport(response.respond), base_url="http://127.0.0.1:1234") as client,
        pytest.raises(APIError) as error,
    ):
        API(client).stats(Window(start_ms=0, end_ms=1000, label="Test"))

    # THEN
    assert "Invalid OpenCode usage" in str(error.value)


@pytest.mark.parametrize("cost", ["12", True, float("nan"), float("inf")])
def test_non_numeric_or_non_finite_cost_is_rejected(stats_data: dict[str, JsonValue], cost: JsonValue) -> None:
    # GIVEN
    stats_data["cost"] = cost
    response = _Response(httpx2.Response(HTTPStatus.OK, content=json.dumps({"data": stats_data})))

    # WHEN
    with (
        httpx2.Client(transport=httpx2.MockTransport(response.respond), base_url="http://127.0.0.1:1234") as client,
        pytest.raises(APIError) as error,
    ):
        API(client).stats(Window(start_ms=0, end_ms=1000, label="Test"))

    # THEN
    assert "Invalid OpenCode usage" in str(error.value)


@pytest.mark.parametrize("metadata", [{}, {"mode": 1}, {"mode": None}])
def test_tools_mode_is_required_and_must_be_a_string(
    stats_data: dict[str, JsonValue], metadata: dict[str, JsonValue]
) -> None:
    # GIVEN
    stats_data["tools"] = {
        **metadata,
        "totals": {"calls": 0, "succeeded": 0, "failed": 0, "unfinished": 0},
    }
    response = _Response(httpx2.Response(HTTPStatus.OK, json={"data": stats_data}))

    # WHEN
    with (
        httpx2.Client(transport=httpx2.MockTransport(response.respond), base_url="http://127.0.0.1:1234") as client,
        pytest.raises(APIError) as error,
    ):
        API(client).stats(Window(start_ms=0, end_ms=1000, label="Test"))

    # THEN
    assert "Invalid OpenCode usage" in str(error.value)


def test_wrong_response_window_is_rejected(stats_payload: dict[str, JsonValue]) -> None:
    # GIVEN
    response = _Response(httpx2.Response(HTTPStatus.OK, json=stats_payload))

    # WHEN
    with (
        httpx2.Client(transport=httpx2.MockTransport(response.respond), base_url="http://127.0.0.1:1234") as client,
        pytest.raises(APIError) as error,
    ):
        API(client).stats(Window(start_ms=500, end_ms=1000, label="Test"))

    # THEN
    assert "different time range" in str(error.value)


@pytest.mark.parametrize(
    ("projects", "message"),
    [
        (None, "Invalid OpenCode project response"),
        ({}, "Invalid OpenCode project response"),
        ([{}], "Invalid OpenCode project response"),
        ([{"id": "one", "canonical": "/repo"}] * 2, "duplicate project IDs"),
    ],
)
def test_invalid_project_discovery_cannot_omit_or_double_count(projects: JsonValue, message: str) -> None:
    # GIVEN
    response = _Response(httpx2.Response(HTTPStatus.OK, content=json.dumps(projects)))

    # WHEN
    with (
        httpx2.Client(transport=httpx2.MockTransport(response.respond), base_url="http://127.0.0.1:1234") as client,
        pytest.raises(APIError) as error,
    ):
        API(client).projects()

    # THEN
    assert message in str(error.value)


@pytest.mark.parametrize("url", ["http://example.com:80", "http://127.0.0.1:1234/?password=secret", "not a URL"])
def test_invalid_registration_never_discloses_credentials(tmp_path: Path, url: str) -> None:
    # GIVEN
    path = tmp_path / "opencode/service.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"url": url, "password": "private-password"}), encoding="utf-8")

    # WHEN
    with pytest.raises(APIError) as error:
        Connection.discover(path)

    # THEN
    assert "private-password" not in str(error.value)
    assert url not in str(error.value)


def test_registration_determines_request_destination(tmp_path: Path) -> None:
    # GIVEN
    path = tmp_path / "registration/service.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"url": "http://127.0.0.1:3456", "password": "fixture-password"}), encoding="utf-8")
    response = _Response(httpx2.Response(HTTPStatus.OK, json=[]))

    # WHEN
    with Connection.discover(path).client(transport=httpx2.MockTransport(response.respond)) as client:
        API(client).projects()

    # THEN
    assert str(response.requests[0].url) == "http://127.0.0.1:3456/api/project"


class _Response:
    def __init__(self, response: httpx2.Response) -> None:
        self.response = response
        self.requests: list[httpx2.Request] = []

    def respond(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self.response


class _TransportFailure:
    def __init__(self, failure: type[httpx2.RequestError]) -> None:
        self.failure = failure

    def respond(self, request: httpx2.Request) -> httpx2.Response:
        raise self.failure("secret network diagnostics", request=request)
