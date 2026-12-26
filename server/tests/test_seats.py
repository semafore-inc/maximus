"""How many sessions one address can have, and what happens to the old session of a device that comes back."""

import asyncio
import contextlib

import pytest
from semafore.client import connect_agent
from test_door import SOCKET, ask, open_door

from maximus_server import door
from maximus_server import messages as m
from maximus_server.settings import BadSettings, Door

ME, YOU = "192.0.2.1", "192.0.2.2"
HELLO = {"v": 1, "epoch": 1}


async def join(port, address=ME, **hello):
    """Opens a session, says hello, and gives back what the server said to it, or ``None`` if it hung up."""
    guest = await connect_agent(
        f"ws://127.0.0.1:{port}/agent",
        required=("text.control", "app.events"),
        headers={"X-Forwarded-For": address},
    )
    guest.send_json({**HELLO, **hello}, track=m.HELLO_TRACK)
    ready = None
    with contextlib.suppress(Exception):
        async with asyncio.timeout(3):
            async for event in guest:
                if event["type"] == "app.event" and event["payload"]["topic"] == m.READY:
                    ready = event["payload"]["data"]
                    break
    return guest, ready


async def over(guest):
    """Whether the server has ended this session."""
    with contextlib.suppress(Exception):
        async with asyncio.timeout(1):
            async for _ in guest:
                pass
            return True
    return False


async def knock(port, address=ME):
    """The first line of the answer to one more connection."""
    return await ask(
        port, f"GET /agent HTTP/1.1\r\nHost: x\r\n{SOCKET}\r\nX-Forwarded-For: {address}\r\n\r\n"
    )


def entry(most=50, each=2, behind=True):
    return Door(most_sessions=most, most_each=each, behind_proxy=behind)


def scene_with(settings, scene):
    async def run():
        async with open_door(settings) as port:
            return await scene(port)

    return asyncio.run(run())


def test_one_address_cannot_take_every_session():
    async def scene(port):
        mine = [await join(port), await join(port), await join(port)]
        other = await join(port, YOU)
        found = [ready is not None for _, ready in (*mine, other)]
        for guest, _ in (*mine, other):
            guest.close()
        return found

    assert scene_with(entry(), scene) == [True, True, False, True]


@pytest.mark.parametrize(("most", "each"), [(50, 1), (1, 1)])
def test_a_device_that_comes_back_takes_the_place_of_its_own_old_session(most, each):
    """Its old connection may stay open for minutes, if the network went away without a word."""

    async def scene(port):
        old, ready = await join(port)
        new, again = await join(port, resume=ready["resume"])
        ended = await over(old)
        third, refused = await join(port)
        still = not await over(new)
        for guest in (old, new, third):
            guest.close()
        return again["resumed"], ended, refused, still

    assert scene_with(entry(most, each), scene) == (True, True, None, True)


def test_that_also_holds_if_there_is_room_and_the_address_is_a_new_one():
    async def scene(port):
        old, ready = await join(port)
        new, again = await join(port, YOU, resume=ready["resume"])
        ended = await over(old)
        first, second = await join(port), await join(port)
        for guest in (old, new, first[0], second[0]):
            guest.close()
        return again["resumed"], ended, first[1] is not None, second[1] is not None

    assert scene_with(entry(), scene) == (True, True, True, True)


def test_a_wrong_name_for_the_old_session_takes_nobodys_place():
    async def scene(port):
        old, _ = await join(port)
        _, refused = await join(port, resume="somebody-elses")
        still = not await over(old)
        old.close()
        return refused, still

    assert scene_with(entry(each=1), scene) == (None, True)


def test_only_one_connection_at_a_time_may_show_that_it_comes_back(monkeypatch):
    monkeypatch.setattr(door, "TRIAL_SECONDS", 0.5)

    async def scene(port):
        old, _ = await join(port)
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(f"GET /agent HTTP/1.1\r\nHost: x\r\n{SOCKET}\r\nX-Forwarded-For: {ME}\r\n\r\n".encode())
        opened = (await reader.readline()).split()[1]
        second = await knock(port)
        async with asyncio.timeout(3):
            await reader.read()  # until the server hangs up, because no hello came
        writer.close()
        old.close()
        return opened, second

    assert scene_with(entry(each=1), scene) == (b"101", "503 Service Unavailable")


def test_without_a_place_nothing_is_done_before_the_hello():
    """Otherwise, whoever has one session could use the model from many more, a few seconds from each."""

    async def scene(port):
        old, _ = await join(port)
        new = await connect_agent(
            f"ws://127.0.0.1:{port}/agent",
            required=("text.control", "app.events"),
            headers={"X-Forwarded-For": ME},
        )
        new.send_json({"v": 1, "epoch": 1, "event": "asked", "ask": 1}, track=m.CONTROL_TRACK)
        new.send_json({"v": 1, "epoch": 1, "ask": 1, "text": "open the settings"}, track=m.TYPED_TRACK)
        topics = []
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(2):
                async for event in new:
                    topics += [event["payload"]["topic"]] if event["type"] == "app.event" else []
        old.close()
        new.close()
        return topics

    assert scene_with(entry(each=1), scene) == []


def test_somebody_who_has_no_session_is_told_at_once_that_it_is_full():
    async def scene(port):
        first, _ = await join(port)
        answer = await knock(port, YOU)
        first.close()
        return answer

    assert scene_with(entry(most=1, each=1), scene) == "503 Service Unavailable"


def test_the_header_of_a_proxy_counts_only_if_the_operator_says_so(caplog):
    async def scene(port):
        guests = [await join(port, address) for address in (ME, YOU, "192.0.2.3")]
        for guest, _ in guests:
            guest.close()
        return [ready is not None for _, ready in guests]

    assert scene_with(entry(behind=False), scene) == [True, True, False]
    assert "MAXIMUS_BEHIND_PROXY" in caplog.text
    assert ME not in caplog.text


@pytest.mark.parametrize(
    ("header", "same"),
    [
        ("203.0.113.9, 192.0.2.1", True),  # what the device wrote itself comes first
        ("192.0.2.1, 203.0.113.9", False),
        ("::ffff:192.0.2.1", True),
        ("nonsense", False),
    ],
)
def test_the_last_address_counts_because_the_proxy_wrote_it(header, same):
    async def scene(port):
        first, _ = await join(port)
        second, ready = await join(port, header)
        first.close()
        second.close()
        return ready is None

    assert scene_with(entry(each=1), scene) is same


def test_a_whole_ipv6_network_counts_as_one_address():
    async def scene(port):
        first, _ = await join(port, "2001:db8:1:2::1")
        same, refused = await join(port, "2001:db8:1:2:ffff::9")
        other, ready = await join(port, "2001:db8:1:3::1")
        for guest in (first, same, other):
            guest.close()
        return refused, ready is not None

    assert scene_with(entry(each=1), scene) == (None, True)


def test_the_settings():
    assert (Door.from_env({}).most_each, Door.from_env({}).behind_proxy) == (10, False)
    found = Door.from_env({"MAXIMUS_MOST_SESSIONS_PER_ADDRESS": "3", "MAXIMUS_BEHIND_PROXY": "yes"})
    assert (found.most_each, found.behind_proxy) == (3, True)
    for wrong in ({"MAXIMUS_MOST_SESSIONS_PER_ADDRESS": "0"}, {"MAXIMUS_BEHIND_PROXY": "maybe"}):
        with pytest.raises(BadSettings):
            Door.from_env(wrong)
