"""A stand-in for `rex`, run by the tests as `python fake_rex.py ...`.

Each call appends its arguments and REX_* environment to $FAKE_REX_LOG as one JSON line, and each server it starts
appends its PID to $FAKE_REX_PIDS, so the tests can end them.

- `server start`: listens on $REX_RUNTIME_DIR/server.sock from a child process, writes that server's status reply
  to `<socket>.status` and its runtime record to `$REX_RUNTIME_DIR/servers/fake/runtime.json`, as Rex does, and
  prints the start reply. A socket that already has a status is reported as not started.
  $FAKE_REX_START_PID replaces the PID it prints.
- `-S unix://<socket> server status`: prints `<socket>.status`, or fails as an unanswered call when there is none.
"""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote, unquote

LISTENER = """
import socket, sys, time
server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
server.bind(sys.argv[1])
server.listen()
while True:
    time.sleep(60)
"""


def main(args: list[str]) -> int:
    env = {key: value for key, value in os.environ.items() if key.startswith("REX_")}
    with open(os.environ["FAKE_REX_LOG"], "a") as log:
        log.write(json.dumps({"args": args, "env": env}) + "\n")
    if "start" in args:
        return start(Path(os.environ["REX_RUNTIME_DIR"]) / "server.sock")
    if "status" in args:
        endpoint = args[args.index("-S") + 1]
        status = Path(unquote(endpoint.removeprefix("unix://")) + ".status")
        if not status.exists():
            print("context deadline exceeded", file=sys.stderr)
            return 1
        print(status.read_text())
        return 0
    print(f"fake rex: unexpected {args}", file=sys.stderr)
    return 2


def start(sock: Path) -> int:
    status = sock.with_name(sock.name + ".status")
    if status.exists():
        pid = json.loads(status.read_text())["pid"]
        print(json.dumps({"started": False, "pid": int(os.environ.get("FAKE_REX_START_PID", pid))}))
        return 0
    # Rex clears a dead server's socket before it listens.
    sock.unlink(missing_ok=True)
    # Detached from this call's output, as Rex's server is, so the caller's pipes close when this exits.
    child = subprocess.Popen(
        [sys.executable, "-c", LISTENER, str(sock)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    with open(os.environ["FAKE_REX_PIDS"], "a") as pids:
        pids.write(f"{child.pid}\n")
    while not sock.exists():
        time.sleep(0.01)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
        probe.connect(str(sock))
    reply = json.dumps({"endpoint": f"unix://{quote(str(sock))}", "pid": child.pid})
    status.write_text(reply)
    record = sock.parent / "servers/fake/runtime.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(reply)
    print(json.dumps({"started": True, "pid": int(os.environ.get("FAKE_REX_START_PID", child.pid))}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
