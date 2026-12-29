"""Stand in for `rex` when invoked by the profile tests.

Run as `python cli.py --autostart=false [ -S <endpoint> ] server <operation> ...`.
Append each call to $FAKE_REX_LOG and each spawned server PID to $FAKE_REX_PIDS for test cleanup.
Create a socket, status reply, and runtime record under $REX_RUNTIME_DIR on `start`, then remove them on `stop`.
$FAKE_REX_START_PID replaces the PID printed by `start`.
"""

import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote, unquote

from pydantic import BaseModel

if TYPE_CHECKING:
    from collections.abc import Mapping
    from types import FrameType


class _Reply(BaseModel):
    endpoint: str
    pid: int


def _terminate(_signum: int, _frame: FrameType | None) -> None:
    raise SystemExit


def _listen(sock: Path) -> None:
    signal.signal(signal.SIGTERM, _terminate)
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            server.bind(str(sock))
            server.listen()
            sys.stdout.write("ready\n")
            sys.stdout.flush()
            while True:
                time.sleep(60)
    finally:
        sock.with_name(f"{sock.name}.status").unlink()
        (sock.parent / "servers/fake/runtime.json").unlink()
        sock.unlink()


def _start(sock: Path, pids_path: Path, reported_pid: int | None) -> int:
    status = sock.with_name(f"{sock.name}.status")
    if status.exists():
        pid = _Reply.model_validate_json(status.read_bytes()).pid
        sys.stdout.write(json.dumps({"started": False, "pid": pid if reported_pid is None else reported_pid}) + "\n")
        return 0
    # Rex clears a dead server's socket before it listens.
    sock.unlink(missing_ok=True)
    # Give the detached child a private pipe to report when it is listening.
    child = subprocess.Popen(
        [sys.executable, __file__, "listen", str(sock)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    with pids_path.open("a", encoding="utf-8") as pids:
        pids.write(f"{child.pid}\n")
    assert child.stdout is not None
    with child.stdout as readiness:
        if readiness.readline() != b"ready\n":
            child.wait()
            sys.stderr.write(f"fake rex: did not start listening on {sock}\n")
            return 2
    reply = _Reply(endpoint=f"unix://{quote(str(sock))}", pid=child.pid).model_dump_json()
    status.write_text(reply, encoding="utf-8")
    record = sock.parent / "servers/fake/runtime.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(reply, encoding="utf-8")
    sys.stdout.write(json.dumps({"started": True, "pid": child.pid if reported_pid is None else reported_pid}) + "\n")
    return 0


def _stop(endpoint: str, runtime_dir: Path) -> int:
    record = _Reply.model_validate_json((runtime_dir / "servers/fake/runtime.json").read_bytes())
    if record.endpoint != endpoint:
        sys.stderr.write(f"fake rex: runtime record does not match {endpoint}\n")
        return 1
    os.kill(record.pid, signal.SIGTERM)
    sock = Path(unquote(endpoint.removeprefix("unix://")))
    while sock.exists():
        time.sleep(0.01)
    return 0


def _status(endpoint: str) -> int:
    status = Path(unquote(endpoint.removeprefix("unix://")) + ".status")
    if not status.exists():
        sys.stderr.write("context deadline exceeded\n")
        return 1
    sys.stdout.write(status.read_text(encoding="utf-8") + "\n")
    return 0


def main(args: list[str], environ: Mapping[str, str], log_path: Path, pids_path: Path, reported_pid: int | None) -> int:
    env = {key: value for key, value in environ.items() if key.startswith("REX_")}
    with log_path.open("a", encoding="utf-8") as log:
        log.write(json.dumps({"args": args, "env": env}) + "\n")
    if "start" in args:
        return _start(Path(env["REX_RUNTIME_DIR"]) / "server.sock", pids_path, reported_pid)
    if "stop" in args:
        return _stop(args[args.index("-S") + 1], Path(env["REX_RUNTIME_DIR"]))
    if "status" in args:
        return _status(args[args.index("-S") + 1])
    sys.stderr.write(f"fake rex: unexpected {args}\n")
    return 2


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["listen"]:
        _listen(Path(args[1]))
    else:
        pid = os.environ.get("FAKE_REX_START_PID")
        sys.exit(
            main(
                args,
                os.environ,
                Path(os.environ["FAKE_REX_LOG"]),
                Path(os.environ["FAKE_REX_PIDS"]),
                None if pid is None else int(pid),
            )
        )
