#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Host-side inference relay for one sandboxed OpenCode run.

Usage: relay.py PORT TOKEN_FILE LOG_FILE MODEL MARKERS_FILE [--offline]

Environment (host only, never passed to the sandbox):
  EVAL_AZURE_API_KEY   the Azure OpenAI key; sent only to the endpoint below
  EVAL_AZURE_BASE_URL  https://<resource>.openai.azure.com/openai/v1 (or a
                       *.cognitive.microsoft.com / *.services.ai.azure.com host)

Listens on 127.0.0.1:PORT and forwards only `POST /openai/v1/responses` for MODEL
to that one endpoint. The sandbox authenticates with the random per-run token in
TOKEN_FILE; the relay drops every client header and sends the key as `api-key`.
Requests with hosted (non-function) tools or that reference stored responses are
refused, `service_tier` is dropped so the default tier applies, and the relay
serves at most MAX_REQUESTS requests. `--offline` refuses every request after
those checks instead of forwarding it; preflight uses it, so it needs no key or
endpoint and makes no outside connection.

Logs one JSON line per request: path, model, effort, tool names, which MARKERS
strings the body contains, status, duration and usage. It never logs headers,
bodies or the key.
"""

import http.client
import json
import os
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

TRUSTED_HOST_SUFFIXES = (".openai.azure.com", ".cognitive.microsoft.com", ".services.ai.azure.com")
ALLOWED_PATH = "/openai/v1/responses"
MAX_BODY = 64 * 1024 * 1024
MAX_REQUESTS = 400  # per relay, i.e. per run
# Only client-side function tools; hosted tools (web search, file search, code
# interpreter, MCP, ...) run on the provider and could reach outside the sandbox.
ALLOWED_TOOL_TYPES = {"function"}
# Fields that pull in state stored on the provider instead of sent in the request.
STORED_RESPONSE_FIELDS = ("previous_response_id", "conversation", "prompt", "background")
request_count = 0

port = int(sys.argv[1])
token = open(sys.argv[2]).read().strip()
log_path = sys.argv[3]
model = sys.argv[4]
# JSON list of ASCII marker strings. Each request logs, in that order, whether its
# body contains each one: evidence of which guidance reached the model, without
# logging any content.
markers = [m.encode() for m in json.load(open(sys.argv[5]))]
offline = sys.argv[6:] == ["--offline"]
key = os.environ.pop("EVAL_AZURE_API_KEY", "")
upstream_host = None
if not offline:
    base = urlsplit(os.environ.get("EVAL_AZURE_BASE_URL", ""))
    if base.scheme != "https" or not (base.hostname or "").endswith(TRUSTED_HOST_SUFFIXES) or base.port not in (None, 443):
        sys.exit("relay: EVAL_AZURE_BASE_URL must be https://<resource>.openai.azure.com/openai/v1 or another Azure host")
    if base.path.rstrip("/") != "/openai/v1" or base.query or base.username or base.password:
        sys.exit("relay: EVAL_AZURE_BASE_URL must end in /openai/v1, with no query or credentials")
    if not key:
        sys.exit("relay: EVAL_AZURE_API_KEY is not set")
    upstream_host = base.hostname
log_lock = threading.Lock()
ssl_ctx = ssl.create_default_context()


def log(entry):
    entry["ts"] = time.time()
    with log_lock, open(log_path, "a") as f:
        f.write(json.dumps(entry) + "\n")


def extract_usage(tail: bytes):
    """Return the usage object of the last `response.completed` SSE event, if any."""
    for line in reversed(tail.decode("utf-8", "replace").splitlines()):
        if line.startswith("data:") and '"response.completed"' in line:
            try:
                return json.loads(line[5:]).get("response", {}).get("usage")
            except ValueError:
                return None
    return None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # silence default stderr access log
        pass

    def deny(self, status, reason):
        log({"path": urlsplit(self.path).path, "method": self.command, "status": status, "denied": reason})
        body = json.dumps({"error": reason}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.deny(405, "method not allowed")

    def do_POST(self):
        start = time.time()
        url = urlsplit(self.path)
        if url.path != ALLOWED_PATH:
            return self.deny(404, "path not allowed")
        if self.headers.get("api-key") != token:
            return self.deny(401, "bad token")
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= MAX_BODY:
            return self.deny(400, "bad length")
        body = self.rfile.read(length)
        try:
            req = json.loads(body)
        except ValueError:
            return self.deny(400, "bad json")
        if req.get("model") != model:
            return self.deny(403, f"model not allowed: {str(req.get('model'))[:80]}")
        stored = [k for k in STORED_RESPONSE_FIELDS if req.get(k)]
        if stored:
            return self.deny(403, f"stored responses not allowed: {stored}")
        tool_types = sorted({t.get("type") for t in req.get("tools") or []})
        if any(t not in ALLOWED_TOOL_TYPES for t in tool_types):
            return self.deny(403, f"hosted tools not allowed: {tool_types}")
        global request_count
        with log_lock:
            request_count += 1
            over_cap = request_count > MAX_REQUESTS
        if over_cap:
            return self.deny(429, "request cap reached")
        if offline:
            return self.deny(503, "offline relay: nothing is forwarded")
        # Default service tier: the experiment does not need priority processing.
        dropped_tier = req.pop("service_tier", None)
        body = json.dumps(req).encode()
        effort = (req.get("reasoning") or {}).get("effort")
        conn = http.client.HTTPSConnection(upstream_host, 443, context=ssl_ctx, timeout=900)
        target = ALLOWED_PATH + (f"?{url.query}" if url.query else "")
        conn.request(
            "POST",
            target,
            body=body,
            headers={
                "Content-Type": "application/json",
                "Accept": self.headers.get("Accept", "*/*"),
                "api-key": key,
            },
        )
        resp = conn.getresponse()
        self.send_response(resp.status)
        for name in ("Content-Type", "x-request-id", "apim-request-id"):
            if resp.getheader(name):
                self.send_header(name, resp.getheader(name))
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        tail = b""
        total = 0
        while chunk := resp.read1(65536):
            total += len(chunk)
            tail = (tail + chunk)[-262144:]
            self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
            self.wfile.flush()
        self.wfile.write(b"0\r\n\r\n")
        conn.close()
        usage = extract_usage(tail)
        if usage is None and resp.status == 200 and tail.lstrip().startswith(b"{"):
            try:
                usage = json.loads(tail).get("usage")
            except ValueError:
                pass
        log(
            {
                "path": url.path,
                "method": "POST",
                "model": req.get("model"),
                "effort": effort,
                "body_keys": sorted(req.keys()),
                "tool_types": tool_types,
                "tool_count": len(req.get("tools") or []),
                "tool_names": sorted(t.get("name") or "" for t in req.get("tools") or []),
                "markers": [m in body for m in markers],
                "store": req.get("store"),
                "dropped_service_tier": dropped_tier,
                "status": resp.status,
                "bytes": total,
                "seconds": round(time.time() - start, 3),
                "usage": usage,
                "error_excerpt": None if resp.status < 400 else tail[:300].decode("utf-8", "replace"),
            }
        )


ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
