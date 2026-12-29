from http import HTTPStatus
from json import dumps
from typing import TYPE_CHECKING, NamedTuple
from urllib.parse import parse_qs

if TYPE_CHECKING:
    from collections.abc import Iterable
    from wsgiref.types import StartResponse, WSGIEnvironment

    from pydantic import JsonValue


class Request(NamedTuple):
    path: str
    query: dict[str, list[str]]
    authorization: str | None


class UsageService:
    def __init__(self, data: dict[str, JsonValue], metadata: dict[str, JsonValue]) -> None:
        self.data = data
        self.metadata = metadata
        self.requests: list[Request] = []
        self.projects: list[dict[str, JsonValue]] = [{"id": "p&1", "canonical": "/work/dotfiles", "sandboxes": []}]
        self.project_data: dict[str, dict[str, JsonValue]] = {}
        self.project_status = HTTPStatus.OK

    def respond(
        self,
        environ: WSGIEnvironment,
        start_response: StartResponse,
    ) -> Iterable[bytes]:
        path = str(environ["PATH_INFO"])
        query = parse_qs(str(environ["QUERY_STRING"]))
        authorization = environ.get("HTTP_AUTHORIZATION")
        self.requests.append(Request(path, query, authorization if isinstance(authorization, str) else None))

        status = self.project_status if "project" in query else HTTPStatus.OK
        start_response(f"{status.value} {status.phrase}", [("Content-Type", "application/json")])
        if status != HTTPStatus.OK:
            return [b'{"error":"do not echo response bodies"}']
        if path == "/api/project":
            return [dumps(self.projects).encode()]
        project = query.get("project", [""])[0]
        data = {
            **self.project_data.get(project, self.data),
            "range": {"from": int(query["from"][0]), "to": int(query["to"][0])},
        }
        return [dumps({**self.metadata, "data": data}).encode()]
