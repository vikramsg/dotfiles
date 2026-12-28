"""Run a pinned review range beside the worker and keep its session for follow-ups."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from apps import ReviewPane
from models import FrozenModel, HandoffError, WorkerHandle, atomic_write
from services import Commands, OpenCode, SessionNotFoundError


@dataclass(frozen=True)
class ReviewRequest:
    base: str
    head: str
    checks: list[list[str]]

    @classmethod
    def parse(cls, value: str, checks: list[list[str]]) -> ReviewRequest:
        """Accept two distinct full SHAs and nonblank command/result pairs."""
        match = re.fullmatch(r"([0-9a-f]{40})\.\.([0-9a-f]{40})", value)
        if match is None or match[1] == match[2]:
            raise HandoffError("--range requires two distinct full 40-character commit SHAs")
        if any(not all(part.strip() for part in pair) for pair in checks):
            raise HandoffError("--verification requires a non-blank command and result")
        return cls(match[1], match[2], checks)

    @property
    def range(self) -> str:
        """The exact range supplied by the coordinator."""
        return f"{self.base}..{self.head}"

    def verify(self, commands: Commands, tree: Path) -> None:
        """Require commits in this checkout and an ancestor base."""
        for sha in (self.base, self.head):
            result = commands.capture(["git", "cat-file", "-t", sha], cwd=tree)
            if result.returncode or result.stdout.strip() != "commit":
                raise HandoffError(f"{sha} is not a commit in {tree}")
        if commands.run(["git", "merge-base", self.base, self.head], cwd=tree) != self.base:
            raise HandoffError(f"{self.base} is not an ancestor of {self.head}")


class ReviewSession[S: FrozenModel](FrozenModel):
    session_id: str
    split: S


@dataclass(frozen=True)
class Reviewer[S: FrozenModel]:
    pane: ReviewPane[S]
    schema: type[ReviewSession[S]]
    path: Path
    api: OpenCode
    commands: Commands

    def _attach(self, tree: Path, session: str, replacing: S | None) -> None:
        split = self.pane.split_pane(tree, ["opencode-native", "--session", session], replacing=replacing)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(self.path, self.schema(session_id=session, split=split).model_dump_json())
        except OSError:
            self.pane.close_split(split)
            raise

    def _interrupt(self, session: str) -> None:
        try:
            for message in self.api.inbox(session):
                self.api.cancel(session, message)
            self.api.interrupt(session)
            self.api.wait_idle(session)
        except SessionNotFoundError:
            pass

    def _load(self) -> ReviewSession[S] | None:
        try:
            return self.schema.model_validate_json(self.path.read_bytes())
        except FileNotFoundError:
            return None
        except ValidationError as error:
            raise HandoffError.from_validation(f"review session {self.path}", error) from error

    def _report(
        self,
        session: str,
        worker: WorkerHandle,
        request: ReviewRequest,
        fallback: Path | None,
        pause: Callable[[float], None],
    ) -> dict[str, str]:
        file = next(
            (path for path in (worker.worktree / "REVIEW.md", fallback) if path is not None and path.is_file()), None
        )
        guidance = f"Read `{file}` and base your review on it.\n\n" if file else ""
        checks = "\n".join(f"- `{command}` → {result}" for command, result in request.checks) or "- None"
        previous = self.api.latest(session)
        message = self.api.steer(
            session,
            f"Review `{request.range}` in {worker.worktree} (run git there).\n\n"
            f"{guidance}Verifications already run (do not repeat):\n{checks}",
        )
        while True:
            self.api.wait_idle(session)
            if message not in self.api.inbox(session):
                break
            pause(1)
        outcome = self.api.session(session).outcome
        if outcome != "succeeded":
            raise HandoffError(f"reviewer session {session} ended with outcome {outcome or 'unknown'}")
        report = self.api.latest(session)
        if (
            not report
            or (previous and previous.id == report.id)
            or not report.completed
            or (report.finish != "stop" or not report.text.strip())
        ):
            raise HandoffError(f"reviewer session {session} ended without a final text reply")
        return {"branch": worker.branch, "range": request.range, "report": report.text}

    def run(
        self,
        worker: WorkerHandle,
        request: ReviewRequest,
        fallback: Path | None,
        pause: Callable[[float], None],
        *,
        resume: bool,
    ) -> dict[str, str]:
        """Start or resume the reviewer, reattaching only when necessary."""
        if not resume:
            self.pane.require_live_anchor()
            self.commands.executable("opencode-native")
            previous = self._load()
            if previous:
                self._interrupt(previous.session_id)
            session = self.api.create(
                {"title": f"Review {worker.branch}", "location": {"directory": str(worker.worktree)}}
            )
            self._attach(worker.worktree, session, previous.split if previous else None)
        else:
            previous = self._load()
            if previous is None:
                raise HandoffError(f"no saved reviewer for {worker.branch}; run review without --continue")
            session = previous.session_id
            self.api.session(session)
            if not self.pane.split_is_live(previous.split):
                self.pane.require_live_anchor()
                self.commands.executable("opencode-native")
                self._attach(worker.worktree, session, previous.split)
        return self._report(session, worker, request, fallback, pause)

    def stop(self, *, close: bool) -> None:
        """Interrupt the reviewer, optionally closing its split."""
        if saved := self._load():
            self._interrupt(saved.session_id)
            if close:
                self.pane.close_split(saved.split)
                self.path.unlink()

    def close(self) -> None:
        """Close the stopped reviewer's split after removal is verified."""
        if saved := self._load():
            self.pane.close_split(saved.split)
            self.path.unlink()
