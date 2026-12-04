import importlib.machinery
import importlib.util
from pathlib import Path
from types import ModuleType

SCRIPT_PATH = Path(__file__).parents[3] / ".agents" / "skills" / "handoff" / "scripts" / "watch"


def load_watch() -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("handoff_watch", str(SCRIPT_PATH))
    spec = importlib.util.spec_from_loader("handoff_watch", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def test_reports_each_blocked_or_queued_change_once() -> None:
    # GIVEN the states seen by consecutive watch runs: (running, pending requests, inbox)
    watch = load_watch()
    worker_permission = watch.Request("ses_worker", "per_1")
    worker_question = watch.Request("ses_worker", "frm_2")
    reviewer_permission = watch.Request("ses_reviewer", "per_3")
    runs = [
        (True, (), ()),
        (False, (), ()),
        (False, (), ("msg_1",)),
        (False, (), ("msg_1",)),
        (True, (), ("msg_2",)),
        (False, (), ("msg_2",)),
        (True, (worker_permission,), ()),
        (True, (worker_permission,), ()),
        (False, (worker_permission,), ("msg_3",)),
        (False, (worker_question,), ()),
        (False, (), ()),
        (False, (reviewer_permission,), ()),
    ]

    # WHEN each run sees the key the run before it kept
    previous = None
    messages = []
    for running, requests, inbox in runs:
        previous, message = watch.next_report(previous, watch.classify(running, requests, inbox), "task")
        messages.append(message)

    # THEN only a new blocked or queued status is reported, and each names the sessions that wait
    queued = "HANDOFF task watch: the worker is queued: 1 message(s) wait in its inbox and nothing is running."

    def blocked(session: str) -> str:
        return (
            "HANDOFF task watch: the worker is blocked on 1 pending permission request(s) or question(s), "
            f"in session(s) {session}. `opencode api get /api/session/<session>/permission` and `/form` show what "
            "each asks."
        )

    assert messages == [
        None,
        None,
        queued,
        None,
        None,
        queued,
        blocked("ses_worker"),
        None,
        None,
        blocked("ses_worker"),
        None,
        blocked("ses_reviewer"),
    ]
