import pytest

from maximus_hosting import heads
from maximus_hosting.frames import Frames, close_frame

KEY = b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
SOCKET = b"Host: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n" + KEY


def test_only_what_a_socket_needs_goes_on():
    raw = (
        b"GET /agent?x=1 HTTP/1.1\r\n" + SOCKET + b"Authorization: Bearer secret\r\nCookie: a=b\r\n"
        b"X-Semafore-Session: somebody-else\r\nX-Semaphore-Resident-Session: somebody-else\r\n"
        b"X-Semaphore-Resident-Attachment: 2\r\nOrigin: https://evil.example\r\n\r\n"
    )
    sent = heads.passed_on(heads.parse(raw), "/agent", "mine-123").decode()
    assert sent.startswith("GET /agent HTTP/1.1\r\n")
    assert "sec-websocket-key: dGhlIHNhbXBsZSBub25jZQ==" in sent
    assert "x-semaphore-resident-session: mine-123" in sent
    for hidden in ("secret", "somebody-else", "Cookie", "cookie", "evil", "x=1", "x-semafore", "attachment"):
        assert hidden not in sent


@pytest.mark.parametrize(
    "raw",
    [
        b"GET /agent HTTP/1.0\r\n\r\n",
        b"GET http://x/agent HTTP/1.1\r\n\r\n",
        b"GET /agent\r\n\r\n",
        b"GET /agent HTTP/1.1\r\nA: b\r\n folded: c\r\n\r\n",
        b"GET /agent HTTP/1.1\r\nA : b\r\n\r\n",
        b"GET /agent HTTP/1.1\r\nno colon\r\n\r\n",
        b"GET /agent HTTP/1.1\r\nA: b\nX-Semafore-Session: c\r\n\r\n",
    ],
)
def test_unusual_requests_are_refused(raw):
    with pytest.raises(ValueError):  # noqa: PT011
        heads.parse(raw)


@pytest.mark.parametrize(
    ("line", "bearer"),
    [
        (b"Authorization: Bearer abc", "abc"),
        (b"authorization: bearer abc", "abc"),
        (b"Authorization: Basic abc", None),
        (b"Authorization: Bearer ", None),
        (b"Authorization: Bearer a\r\nAuthorization: Bearer b", None),
    ],
)
def test_the_credential(line, bearer):
    assert heads.parse(b"GET / HTTP/1.1\r\n" + line + b"\r\n\r\n").bearer == bearer


def test_a_request_with_a_body_opens_no_socket():
    raw = b"GET /agent HTTP/1.1\r\n" + SOCKET
    assert heads.parse(raw + b"\r\n").opens_a_socket
    assert not heads.parse(raw.replace(KEY, b"") + b"\r\n").opens_a_socket
    assert not heads.parse(raw + b"Content-Length: 4\r\n\r\n").opens_a_socket
    assert not heads.parse(raw + b"Transfer-Encoding: chunked\r\n\r\n").opens_a_socket


def frame(size):
    if size < 126:
        return bytes((0x81, size)) + b"x" * size
    if size < 65536:
        return b"\x81\x7e" + size.to_bytes(2, "big") + b"x" * size
    return b"\x81\x7f" + size.to_bytes(8, "big") + b"x" * size


@pytest.mark.parametrize("cut", [1, 2, 3, 7, 1000, 1 << 20])
def test_the_end_of_a_message_is_found_however_the_bytes_arrive(cut):
    data = b"".join(frame(size) for size in (0, 5, 125, 126, 70_000, 3))
    ends = Frames()
    for at in range(0, len(data), cut):
        ends.follow(data[at : at + cut])
    assert ends.between

    ends = Frames()
    ends.follow(data[:4])  # the empty one, and the head of the second
    assert not ends.between
    assert ends.follow(data[4:], to_the_end_of_one=True) == 5
    assert ends.between


def test_a_masked_frame_of_the_server_is_refused():
    with pytest.raises(ValueError, match="masked"):
        Frames().follow(b"\x81\x85")


def test_the_close_frame():
    assert close_frame(1001, "server_restarting") == b"\x88\x13\x03\xe9server_restarting"
    assert len(close_frame(1001, "x" * 500)) == 127
