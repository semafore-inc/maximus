"""Small pages on this computer only: one with a link for a task, and one that times every click."""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from typing import Any

HOST = "127.0.0.1"
WEB = Path(__file__).parent / "web"
#: Address, file, type. Nothing else is served.
FILES: Mapping[str, tuple[str, str]] = {
    "/start": ("start.html", "text/html"),
    "/opening-hours": ("opening-hours.html", "text/html"),
    "/reaction": ("reaction.html", "text/html"),
    "/showing.js": ("showing.js", "text/javascript"),
    "/reaction.js": ("reaction.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
PAGES = frozenset(address for address, (_, kind) in FILES.items() if kind == "text/html")
MOST_BYTES = 200_000
FRESH_S = 3.0  #: A page that can be seen says so every second.
_RULES = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'"
)
_TAB = re.compile(r"[0-9a-f-]{8,40}")

Now = Callable[[], float]


class Showing:
    """Which pages can be seen right now, by what they say themselves."""

    def __init__(self, now: Now = time.monotonic) -> None:
        self._now = now
        self._lock = Lock()
        self._seen: Mapping[str, tuple[str, float]] = {}

    def say(self, tab: str, page: str, visible: bool) -> None:
        with self._lock:
            others = {name: seen for name, seen in self._seen.items() if name != tab}
            self._seen = {**others, tab: (page, self._now())} if visible else others

    def pages(self) -> list[str]:
        with self._lock:
            return sorted(page for page, at in self._seen.values() if self._now() - at <= FRESH_S)


def _handler(showing: Showing, results: Path, about: Mapping[str, str]) -> type[BaseHTTPRequestHandler]:
    lock = Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            """Says nothing."""

        def do_GET(self) -> None:
            address = self.path.partition("?")[0]
            if not self._from_here():
                self._answer(403)
            elif address == "/shown":
                self._answer(200, json.dumps(showing.pages()).encode(), "application/json")
            elif address in FILES:
                name, kind = FILES[address]
                self._answer(200, (WEB / name).read_bytes(), kind)
            else:
                self._answer(404)

        def do_POST(self) -> None:
            body = self._body() if self._from_here() else None
            if body is None:
                self._answer(400)
            elif self.path == "/showing" and _is_showing(body):
                showing.say(body["tab"], body["page"], body["visible"])
                self._answer(204)
            elif self.path == "/result" and is_result(body):
                line = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), **about, **body}
                with lock, results.open("a", encoding="utf-8") as file:
                    file.write(json.dumps(line, ensure_ascii=False) + "\n")
                self._answer(204)
            else:
                self._answer(400)

        def _from_here(self) -> bool:
            """No other web site may reach this through the person's browser."""
            here = f"{HOST}:{self.connection.getsockname()[1]}"
            return (
                self.headers.get("Host") == here
                and self.headers.get("Origin", f"http://{here}") == f"http://{here}"
            )

        def _body(self) -> dict[str, Any] | None:
            size = self.headers.get("Content-Length", "")
            if (
                self.headers.get("Content-Type") != "application/json"
                or not size.isdigit()
                or int(size) > MOST_BYTES
            ):
                return None
            try:
                found = json.loads(self.rfile.read(int(size)))
            except ValueError:
                return None
            return found if isinstance(found, dict) else None

        def _answer(self, code: int, body: bytes = b"", kind: str = "text/plain") -> None:
            self.send_response(code)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Security-Policy", _RULES)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    return Handler


def _is_showing(body: Mapping[str, Any]) -> bool:
    tab, page = body.get("tab"), body.get("page")
    return (
        set(body) == {"tab", "page", "visible"}
        and isinstance(tab, str)
        and _TAB.fullmatch(tab) is not None
        and isinstance(page, str)
        and page in PAGES
        and isinstance(body["visible"], bool)
    )


def is_result(body: Mapping[str, Any]) -> bool:
    """A result of the reaction page: a kind, some counts, and times in whole milliseconds."""
    times = body.get("times_ms")
    counts = [body.get(name) for name in ("hits", "misses", "early", "seconds")]
    return (
        set(body) == {"kind", "times_ms", "hits", "misses", "early", "seconds"}
        and body["kind"] in ("green", "jump", "glide", "sentence")
        and isinstance(times, list)
        and len(times) <= 5000
        and all(isinstance(t, int) and not isinstance(t, bool) for t in times)
        and all(isinstance(c, int | float) and not isinstance(c, bool) and c >= 0 for c in counts)
    )


def server(
    port: int, results: Path, about: Mapping[str, str], showing: Showing | None = None
) -> ThreadingHTTPServer:
    """Listens on this computer only."""
    results.parent.mkdir(parents=True, exist_ok=True)
    return ThreadingHTTPServer((HOST, port), _handler(showing or Showing(), results, about))


def shown(port: int) -> tuple[str, ...] | None:
    """The test pages that can be seen. ``None`` if this server does not run."""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/shown", timeout=2) as answer:
            return tuple(json.loads(answer.read()))
    except (OSError, urllib.error.URLError, ValueError):
        return None
