"""The review page with verdict buttons, served on this machine while `hand` runs.

A button press is a person's verdict, written by verdicts.record exactly as the
`judge` command writes it (with via "page"). Nothing here judges anything.

It listens on 127.0.0.1 only, on a port the system picks, under a random path
that only the page it opened knows. A verdict is accepted only when all of
these hold, so another web page open in some browser on this machine cannot
write one (it could reach 127.0.0.1, but not with a matching Origin, and a JSON
body from another origin needs a preflight this server never answers):

- the path carries the token;
- Host is this server's own address (a rebound DNS name is refused);
- Origin is this server's own origin;
- Content-Type is application/json, and the body is small.

The server stops when the Chrome window `hand` opened is closed.
"""

from __future__ import annotations

import json
import secrets
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from collect.browser_feeds import review, verdicts
from collect.browser_feeds.config import Config, Platform
from collect.browser_feeds.state import StateError

MAX_BODY = 4096
MAX_NOTE = 500


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - the base's name
        pass  # the verdicts file is the record; no request log

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, obj: dict[str, Any]) -> None:
        self._send(status, json.dumps(obj).encode("utf-8"), "application/json")

    def _host_ok(self) -> bool:
        return self.headers.get("Host") == self.server.netloc

    def do_GET(self) -> None:  # noqa: N802 - http.server's name
        if not self._host_ok() or self.path != f"/{self.server.token}/":
            self._send(404, b"not found", "text/plain")
            return
        page = self.server.page(judge=True)
        self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")

    def do_POST(self) -> None:  # noqa: N802 - http.server's name
        s = self.server
        if not self._host_ok() or self.path != f"/{s.token}/verdict":
            self._send(404, b"not found", "text/plain")
            return
        if self.headers.get("Origin") != f"http://{s.netloc}":
            self._json(403, {"error": "this page's own origin only"})
            return
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            self._json(415, {"error": "JSON only"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= MAX_BODY:
            self._json(413, {"error": f"body must be 1 to {MAX_BODY} bytes"})
            return
        try:
            data = json.loads(self.rfile.read(length))
            position, verdict, note = data["position"], data["verdict"], data.get("note")
            if not isinstance(position, int) or isinstance(position, bool):
                raise StateError("position must be a whole number")
            if note is not None and (not isinstance(note, str) or len(note) > MAX_NOTE):
                raise StateError(f"a note is text of at most {MAX_NOTE} characters")
            s.judge(position, verdict, (note.strip() or None) if note else None)
        except (StateError, KeyError, ValueError) as e:
            self._json(400, {"error": str(e)})
            return
        self._json(200, {"position": position, "verdict": None if verdict == "clear" else verdict})


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, cfg: Config, plat: Platform, root: Path, session: dict[str, Any]):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.cfg, self.plat, self.root, self.session = cfg, plat, root, session
        self.token = secrets.token_urlsafe(18)
        self.netloc = f"127.0.0.1:{self.server_address[1]}"
        self.lock = threading.Lock()

    def page(self, *, judge: bool) -> str:
        rv = review.build(self.cfg, self.plat, self.root, self.session)
        return review.render(rv, judge_token=self.token if judge else None)

    def judge(self, position: int, verdict: str, note: str | None) -> None:
        with self.lock:  # one append at a time; verdicts are one file
            verdicts.record(
                self.root, self.plat.key, self.session, [position], verdict, note, via="page"
            )
            # The file on disk follows, so it is current whenever the window closes.
            review.write(
                self.root, self.session, review.build(self.cfg, self.plat, self.root, self.session)
            )


@contextmanager
def serve(cfg: Config, plat: Platform, root: Path, session: dict[str, Any]) -> Iterator[str]:
    """Serve the page while the block runs; yields its address."""
    srv = _Server(cfg, plat, root, session)
    t = threading.Thread(target=srv.serve_forever, name="judge-page", daemon=True)
    t.start()
    try:
        yield f"http://{srv.netloc}/{srv.token}/"
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=5)
