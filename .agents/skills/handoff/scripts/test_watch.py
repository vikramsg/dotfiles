#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest"]
# ///
"""Behaviour test of the watch's blocked/queued reporting. Run: .agents/skills/handoff/scripts/test_watch.py"""

import importlib.machinery
import importlib.util
import sys
from pathlib import Path

import pytest


def load_watch():
    loader = importlib.machinery.SourceFileLoader("watch", str(Path(__file__).with_name("watch")))
    spec = importlib.util.spec_from_loader("watch", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def test_reports_each_blocked_or_queued_change_once() -> None:
    # GIVEN the worker's states, one per watch run: (running, pending requests, inbox)
    watch = load_watch()
    runs = [
        (True, (), ()),
        (False, (), ()),
        (False, (), ("msg_1",)),
        (False, (), ("msg_1",)),
        (True, (), ("msg_2",)),
        (False, (), ("msg_2",)),
        (True, ("per_1",), ()),
        (True, ("per_1",), ()),
        (False, ("per_1",), ("msg_3",)),
        (False, ("per_2",), ()),
        (False, (), ()),
        (False, ("per_2",), ()),
    ]

    # WHEN each run sees the key the run before it kept
    previous = None
    messages = []
    for running, requests, inbox in runs:
        status = watch.classify(running, requests, inbox)
        messages.append(watch.report(previous, status, "task"))
        previous = status.key()

    # THEN only a new blocked or queued status is reported, and a status that returns is reported again
    queued = "HANDOFF task watch: the worker is queued: 1 message(s) wait in its inbox and nothing is running."
    blocked = (
        "HANDOFF task watch: the worker is blocked on 1 pending permission request(s) or question(s). "
        "Read its screen to see what it asks."
    )
    assert messages == [None, None, queued, None, None, queued, blocked, None, None, blocked, None, blocked]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
