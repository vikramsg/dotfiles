"""OpenCode session-tree requests and the last-send idle watermark."""

from functools import partial
from typing import TYPE_CHECKING, Any

import pytest

from handoff.models import HandoffError
from handoff.runtime import Env, json_matches
from handoff.workers import RequestReply, answer, diagnose, send, stop, wait
from tests.fakes import complete, run_peer, unexpected_pause

if TYPE_CHECKING:
    from pathlib import Path


def test_wait_ignores_old_idle_and_returns_the_fresh_reply(env: Env, tmp_path: Path) -> None:
    # GIVEN
    worker: dict[str, Any] = {"id": "worker", "time": {}}
    complete(worker, "old report")
    run = partial(run_peer, {"sessions": {"worker": worker}})
    path = tmp_path / "last-send.json"
    sent = send(run, env, "worker", "brief", path)
    with pytest.raises(HandoffError):
        send(run, env, "worker", "overlap", path)
    pause = CompleteOnPause(worker)

    # WHEN
    result = wait(run, env, "worker", sent, pause, partial(json_matches, path, sent))

    # THEN
    assert result == {"message_id": sent.message_id, "kind": "completed", "report": "fresh report"}


def test_wait_returns_reply_when_message_completion_is_later_than_idle(env: Env, tmp_path: Path) -> None:
    # GIVEN
    worker: dict[str, Any] = {"id": "worker", "time": {"idle": 100}}
    run = partial(run_peer, {"sessions": {"worker": worker}})
    path = tmp_path / "last-send.json"
    sent = send(run, env, "worker", "brief", path)
    complete(worker, "fresh report")
    worker["message"][0]["time"]["completed"] = worker["time"]["idle"] + 1

    # WHEN
    result = wait(run, env, "worker", sent, unexpected_pause, partial(json_matches, path, sent))

    # THEN
    assert result == {"message_id": sent.message_id, "kind": "completed", "report": "fresh report"}


def test_diagnose_and_answer_find_nested_request(env: Env, tmp_path: Path) -> None:
    # GIVEN
    sessions = {
        "worker": {"id": "worker", "time": {}},
        "child": {"id": "child", "time": {}, "parentID": "worker"},
        "nested": {"id": "nested", "time": {}, "parentID": "child", "form": [{"id": "a/b", "title": "Which?"}]},
        "stranger": {"id": "stranger", "permission": [{"id": "stranger"}]},
    }
    state: dict[str, Any] = {"sessions": sessions}
    run = partial(run_peer, state)
    path = tmp_path / "last-send.json"
    sent = send(run, env, "worker", "brief", path)

    # WHEN
    blocked = wait(run, env, "worker", sent, unexpected_pause, partial(json_matches, path, sent))
    snapshot = diagnose(run, env, "worker")
    with pytest.raises(HandoffError):
        answer(run, env, "worker", RequestReply(request_id="stranger", action="once", message=None, text=""))
    reply = answer(
        run, env, "worker", RequestReply(request_id="a/b", action="submit", message=None, text='{"choice":"A"}')
    )

    # THEN
    assert blocked["kind"] == snapshot["status"] == "blocked"
    assert snapshot["subagents"] == [
        {
            "session_id": "nested",
            "title": "",
            "status": "blocked",
            "permissions": [],
            "forms": [{"id": "a/b", "title": "Which?"}],
        },
        {"session_id": "child", "title": "", "status": "idle", "permissions": [], "forms": []},
    ]
    assert reply["session_id"] == "nested"
    assert state["reply"] == ("a%2Fb", {"answer": {"choice": "A"}})


def test_stop_cancels_queued_work_and_interrupts_children_first(env: Env, tmp_path: Path) -> None:
    # GIVEN
    worker: dict[str, Any] = {"id": "worker", "time": {}}
    state: dict[str, Any] = {
        "sessions": {"worker": worker, "child": {"id": "child", "parentID": "worker", "time": {}}},
        "active": ["child"],
    }
    run = partial(run_peer, state)
    send(run, env, "worker", "brief", tmp_path / "last-send.json")

    # WHEN
    stopped = stop(run, env, "worker")

    # THEN
    assert stopped
    assert worker["inbox"] == []
    assert state["active"] == []
    assert state["interrupted"] == ["child", "worker"]


class CompleteOnPause:
    """Deliver a new reply only after the first observation."""

    def __init__(self, worker: dict[str, Any]) -> None:
        self.worker = worker

    def __call__(self, seconds: float) -> None:
        assert seconds > 0
        complete(self.worker, "fresh report")
