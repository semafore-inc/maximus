"""The small local server: what it serves, what it takes, and that no other web site can use it."""

import json
import shutil
import socket
import subprocess
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

from bench.mac import page
from bench.mac.tasks import BY_NAME, PORT

TAB = "0f8fad5b-d9cb-469f-a165-70867728950e"
RESULT = {"kind": "green", "times_ms": [412, 398], "hits": 2, "misses": 0, "early": 1, "seconds": 7.4}


class Clock:
    now = 100.0


@pytest.fixture
def port(tmp_path: Path) -> Iterator[int]:
    with page.server(
        0, tmp_path / "x" / "reaction.jsonl", {"build": "aaa"}, page.Showing(lambda: Clock.now)
    ) as serving:
        threading.Thread(target=serving.serve_forever, args=(0.02,), daemon=True).start()
        yield serving.server_address[1]
        serving.shutdown()


def ask(port: int, path: str, body: object = None, **headers: str) -> tuple[int, str]:
    data = None if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data)
    for name, value in {
        "Content-Type": "application/json",
        **{k.replace("_", "-"): v for k, v in headers.items()},
    }.items():
        request.add_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:  # noqa: S310
            return answer.status, answer.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, ""


def test_only_the_named_files_are_served(port: int) -> None:
    for address in page.FILES:
        assert ask(port, address)[0] == 200
    assert ask(port, "/reaction?kind=jump")[0] == 200
    for address in ("/", "/web/start.html", "/../page.py", "/%2e%2e/page.py"):
        assert ask(port, address)[0] == 404


def test_the_first_page_has_one_link_and_it_leads_to_the_page_of_the_task(port: int) -> None:
    text = ask(port, "/start")[1]
    assert text.count("<a ") == 1
    assert '<a href="/opening-hours">' in text
    assert f"127.0.0.1:{PORT}/start" in BY_NAME["follow-link"].words


def test_a_page_counts_while_it_says_that_it_can_be_seen(port: int) -> None:
    def say(name: str, visible: bool, tab: str = TAB) -> None:
        assert ask(port, "/showing", {"tab": tab, "page": name, "visible": visible})[0] == 204

    say("/start", True)
    assert page.shown(port) == ("/start",)
    say("/start", False)
    say("/opening-hours", True, TAB[::-1].replace("e", "f"))
    assert page.shown(port) == ("/opening-hours",)
    Clock.now += page.FRESH_S + 1  # the browser was closed without a word
    assert page.shown(port) == ()


def test_a_result_becomes_one_line(port: int, tmp_path: Path) -> None:
    assert ask(port, "/result", RESULT)[0] == 204
    (said,) = (tmp_path / "x" / "reaction.jsonl").read_text().splitlines()
    assert {key: value for key, value in json.loads(said).items() if key != "at"} == {
        "build": "aaa",
        **RESULT,
    }


@pytest.mark.parametrize(
    "body",
    [
        [], b"{", {**RESULT, "kind": "x"}, {**RESULT, "times_ms": [1.5]}, {**RESULT, "times_ms": [True]}, {**RESULT, "hits": -1},
        {**RESULT, "note": "x"}, {**RESULT, "times_ms": [1] * 5001}, {"tab": TAB, "page": "/start", "visible": True},
    ],
)  # fmt: skip
def test_anything_else_is_refused(port: int, tmp_path: Path, body: object) -> None:
    assert ask(port, "/result", body)[0] == 400
    assert not (tmp_path / "x" / "reaction.jsonl").exists()


@pytest.mark.parametrize(
    "body",
    [
        {"tab": "x", "page": "/start", "visible": True},
        {"tab": TAB, "page": "/etc", "visible": True},
        {"tab": TAB},
    ],
)
def test_a_page_that_is_not_ours_is_not_shown(port: int, body: object) -> None:
    assert ask(port, "/showing", body)[0] == 400
    assert page.shown(port) == ()


def test_another_web_site_gets_nothing(port: int) -> None:
    assert ask(port, "/result", RESULT, Origin="https://example.com")[0] == 400
    assert ask(port, "/result", RESULT, Content_Type="text/plain")[0] == 400
    assert ask(port, "/shown", Host="example.com")[0] == 403


def test_no_server_means_not_read() -> None:
    with page.server(0, Path("/dev/null"), {}) as free:
        port = free.server_address[1]
    assert page.shown(port) is None


def test_too_much_is_not_even_read(port: int, tmp_path: Path) -> None:
    head = f"POST /result HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Type: application/json\r\n"
    with socket.create_connection(("127.0.0.1", port), timeout=5) as line:
        line.sendall(f"{head}Content-Length: {page.MOST_BYTES + 1}\r\n\r\n".encode())
        assert b" 400 " in line.recv(100)
    assert not (tmp_path / "x" / "reaction.jsonl").exists()


NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_reaction_page_takes_the_right_times() -> None:
    """The page itself, with a made-up browser. The tests are in JavaScript."""
    assert NODE is not None
    script = Path(__file__).parent / "reaction.test.js"
    done = subprocess.run([NODE, "--test", str(script)], capture_output=True, text=True, timeout=60)  # noqa: S603
    assert done.returncode == 0, done.stdout
