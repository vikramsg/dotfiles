"""Herdr: what a terminal shows, from herdr-core's saved OSC 7577 reports and its live
foreground. The Herdr app places the new pane itself."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from mux_split.apps import PaneState, Process, ReportedCommand
from mux_split.shell import ShellClient, run_json

# A program reports what it shows with OSC 7577 (Program Resume), on every switch, and
# herdr-core keeps the report in its state file. `hc get` leaves the report out, so the
# script reads the file: herdr-core's own format, not a public API, and a part that
# doesn't match fails validation rather than being guessed at.


class Identity(BaseModel):
    model_config = ConfigDict(frozen=True)

    pid: int
    start: int


class ResumeRecord(BaseModel):
    owner: Identity
    ancestors: list[Identity]
    argv: list[str]
    reported_cwd: Path

    def reported(self) -> ReportedCommand:
        return ReportedCommand(argv=tuple(self.argv), cwd=self.reported_cwd)


class ResumeWord(BaseModel):
    offset: int
    record: ResumeRecord | None = None


class TerminalResume(BaseModel):
    # The terminal's first process, usually its shell.
    root: Identity | None = None
    words: dict[str, ResumeWord] = {}

    def shown_by(self, foreground_pid: int) -> ResumeRecord | None:
        """The reported record, if the terminal's foreground job runs it: the foreground
        process is the reporting program, as OpenCode and the agy wrapper (which leads its
        job) are, or one it runs under, such as `zsh -c`, other than the terminal's shell,
        which is in the foreground again once the program has exited."""
        record = self.reported()
        if record is None:
            return None
        shell = {self.root.pid} if self.root else set()
        under = {a.pid for a in record.ancestors} - shell
        if foreground_pid == record.owner.pid or foreground_pid in under:
            return record
        return None

    def reported(self) -> ResumeRecord | None:
        """The command herdr-core would resume: among the reporting programs that run
        inside no other one, the latest report."""
        records = [(w.offset, w.record) for w in self.words.values() if w.record]
        owners = {record.owner for _, record in records}
        outermost = [
            (offset, record)
            for offset, record in records
            if not owners.intersection(record.ancestors)
        ]
        return max(outermost, key=lambda pair: pair[0], default=(0, None))[1]


class SavedTerminal(BaseModel):
    address: str
    # Absent for a terminal started before herdr-core supported OSC 7577: it has no
    # reports, so only its foreground says what it shows.
    resume: TerminalResume | None = None


class SavedTerminals(BaseModel):
    terminals: dict[str, SavedTerminal]

    def find(self, address: str) -> SavedTerminal:
        for terminal in self.terminals.values():
            if terminal.address == address:
                return terminal
        raise RuntimeError(f"herdr-core has no terminal {address}")


class HcForeground(BaseModel):
    pid: int
    name: str
    argv: list[str]
    cwd: Path | None = None

    def process(self) -> Process:
        names = {self.name, Path(self.argv[0]).name} if self.argv else {self.name}
        return Process(
            pid=self.pid,
            program=self.name,
            names=frozenset(names),
            script=self.argv[1] if len(self.argv) > 1 else None,
            cwd=self.cwd,
        )


class HcLiveTerminal(BaseModel):
    foreground: HcForeground | None = None


def terminal_state(
    shell: ShellClient, *, terminal: str, terminals_file: Path
) -> PaneState:
    """What the terminal on this machine shows, such as t3."""
    live = HcLiveTerminal.model_validate(
        run_json(shell, ["hc", "get", "--json", terminal])
    )
    if live.foreground is None:
        raise RuntimeError(f"nothing runs in Herdr terminal {terminal}")
    saved = SavedTerminals.model_validate_json(terminals_file.read_text()).find(
        terminal
    )
    record = saved.resume.shown_by(live.foreground.pid) if saved.resume else None
    return live.foreground.process().state(record.reported() if record else None)
