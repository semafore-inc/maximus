"""The look at a new key before it is stored. Nothing of it may be seen, and nothing is asked that costs money."""

import asyncio
import io
import socket
import threading

import pytest

import check_key
from maximus_server.testing.service import KEY, MadeUpService


@pytest.fixture
def look(monkeypatch, capsys):
    """Runs the program with a made-up service on this computer, and returns its result and all that it said."""

    def run(service, *words, key=KEY):
        ready, over = threading.Event(), threading.Event()
        found = []

        async def serve():
            async with service.running() as url:
                found.append(url)
                ready.set()
                await asyncio.to_thread(over.wait, 30)

        thread = threading.Thread(target=lambda: asyncio.run(serve()))
        thread.start()
        try:
            assert ready.wait(10)
            monkeypatch.setattr(check_key, "URL", found[0])
            monkeypatch.setattr("sys.stdin", io.StringIO(f"{key}\n"))
            code = check_key.main([*words])
        finally:
            over.set()
            thread.join()
        said = capsys.readouterr()
        assert service.asked == []
        assert key not in said.out + said.err
        return code, said.out + said.err

    return run


def test_a_key_and_an_account_with_enough_are_good(look):
    service = MadeUpService()
    service.left, service.account = 3, (10, 2.5)
    code, said = look(service, "--usd-per-day", "2")
    assert code == 0
    assert "The key has 3.00 USD left" in said
    assert "The account has 7.50 USD left" in said
    assert "Good" in said


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"left": 1.5}, "The key has 1.50 USD left. That is less than the 2.00 USD"),
        ({"account": (5.0, 6.0)}, "The account has 0.00 USD left. That is less than the 2.00 USD"),
        ({"limit": None}, "no credit limit that never resets"),
        ({"limit_reset": "daily"}, "no credit limit that never resets"),
        ({"says_spent": False}, "did not say"),
    ],
)
def test_what_is_not_enough_is_said(look, change, why):
    service = MadeUpService()
    for name, value in change.items():
        setattr(service, name, value)
    code, said = look(service, "--usd-per-day", "2")
    assert code == 1
    assert why in said
    assert "Good" not in said


@pytest.mark.parametrize("change", [{"limit": None}, {"limit_reset": "daily"}])
def test_a_key_without_a_limit_is_good_only_for_whoever_wants_that(look, change):
    service = MadeUpService()
    for name, value in change.items():
        setattr(service, name, value)
    service.left, service.account = 3, (10, 2.5)
    code, said = look(service, "--usd-per-day", "2", "--key-without-limit")
    assert code == 0
    assert "no credit limit that never resets" in said
    assert "The account has 7.50 USD left" in said
    service.account = (5.0, 4.0)  # the account still has to have enough
    assert look(service, "--usd-per-day", "2", "--key-without-limit")[0] == 1


@pytest.mark.parametrize("status", [401, 403])
def test_an_account_that_the_key_may_not_see_has_to_be_looked_at_by_a_person(look, status):
    class Hides(MadeUpService):
        async def reply(self, method, path, key, body):
            found = await super().reply(method, path, key, body)
            return type(found)(status, {}, found.chunks) if path.endswith("/credits") else found

    service = Hides()
    code, said = look(service, "--usd-per-day", "2")
    assert code == 0
    assert "does not tell this key what the account has left" in said
    assert "Good" not in said


def test_a_wrong_key_a_bad_one_and_a_service_that_is_away(look):
    assert "does not accept the key" in look(MadeUpService(key="another"))[1]
    away = MadeUpService()
    away.up = False
    assert "answered 503" in look(away)[1]
    for bad in ("two words", "kéy"):
        code, said = look(MadeUpService(), key=bad)
        assert code == 1
        assert "does not look like a key" in said


def test_nothing_that_answers(monkeypatch, capsys):
    monkeypatch.setattr(check_key, "URL", "http://127.0.0.1:9/api/v1")
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{KEY}\n"))
    assert check_key.main([]) == 1
    assert "could not be reached" in capsys.readouterr().err


@pytest.mark.parametrize("answer", [b"no words of the web\r\n\r\n", b"HTTP/1.1 200 OK\r\ncontent-length: 9\r\n\r\n{"])
def test_an_answer_that_is_none_is_told_without_a_word_of_the_key(monkeypatch, capsys, answer):
    with socket.create_server(("127.0.0.1", 0)) as server:

        def once():
            with server.accept()[0] as connection:
                connection.recv(10_000)
                connection.sendall(answer)

        thread = threading.Thread(target=once)
        thread.start()
        monkeypatch.setattr(check_key, "URL", f"http://127.0.0.1:{server.getsockname()[1]}")
        monkeypatch.setattr("sys.stdin", io.StringIO(f"{KEY}\n"))
        assert check_key.main([]) == 1
        thread.join()
    said = capsys.readouterr()
    assert said.err.startswith("The service ")
    assert KEY not in said.out + said.err


@pytest.mark.parametrize("amount", [None, True, "5", float("inf"), float("nan"), 10**400])
def test_an_amount_that_makes_no_sense_is_unknown(amount):
    assert check_key._amount(amount) is None


def test_the_key_goes_to_nobody_else(look):
    """An answer that points elsewhere is not followed, because the key would go there too."""

    class Elsewhere(MadeUpService):
        async def reply(self, method, path, key, body):
            found = await super().reply(method, path, key, body)
            if path.endswith("/key"):
                return type(found)(302, {"location": "/api/v1/credits"}, found.chunks)
            return found

    service = Elsewhere()
    code, said = look(service)
    assert (code, service.looked) == (1, ["/key"])
    assert "answered 302" in said


@pytest.mark.parametrize("wrong", ["0", "nan", "1001"])
def test_a_limit_that_makes_no_sense_is_refused(wrong):
    with pytest.raises(SystemExit) as stopped:
        check_key.main(["--usd-per-day", wrong])
    assert stopped.value.code == 2
