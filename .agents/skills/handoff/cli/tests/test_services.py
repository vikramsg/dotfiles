"""Wire parsing and error translation from real service commands."""

import pytest
from fakes import SessionScript

from models import HandoffError
from services import OpenCode, SessionNotFoundError


def test_assistant_reply_keeps_ordered_text_parts_only(api: OpenCode, sessions: SessionScript) -> None:
    # GIVEN
    sessions.sessions["worker"]["message"] = {
        "id": "reply",
        "finish": "stop",
        "time": {"completed": 4},
        "content": [
            {"type": "thinking", "text": "internal"},
            {"type": "text", "text": "first"},
            {"type": "tool-call"},
            {"type": "text", "text": "second"},
        ],
    }

    # WHEN
    message = api.latest("worker")

    # THEN
    assert message is not None and message.completed and message.text == "first\nsecond"


def test_invalid_assistant_text_is_not_treated_as_another_part(api: OpenCode, sessions: SessionScript) -> None:
    # GIVEN
    sessions.sessions["worker"]["message"] = {"id": "bad", "time": {}, "content": [{"type": "text", "text": 5}]}

    # WHEN
    with pytest.raises(HandoffError):
        api.latest("worker")
    del sessions.sessions["worker"]["message"]

    # THEN
    assert api.latest("worker") is None


def test_opencode_remaps_only_missing_sessions(api: OpenCode, sessions: SessionScript) -> None:
    # GIVEN
    sessions.failures.add("/api/session/worker")

    # WHEN
    with pytest.raises(HandoffError) as forbidden:
        api.session("worker")
    with pytest.raises(SessionNotFoundError):
        api.session("vanished")

    # THEN
    assert "Forbidden" in str(forbidden.value)
