"""``deploy/revisions.py``: a person asks their own server which revisions it runs. Here the server is a local one."""

import importlib.util
import json
from pathlib import Path

import pytest
from test_end_to_end import serve

from maximus_server import __version__, newer, revisions

SERVER = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("asking_revisions", SERVER / "deploy/revisions.py")
asking = importlib.util.module_from_spec(spec)
spec.loader.exec_module(asking)

OLDER = {"semafore": "0.1.1", "rate": 1, "bytes": 262144, "areas": False}
NEWER = {"semafore": "0.2.0", "rate": 4, "bytes": 1048576, "areas": True}
TOLD = {
    "server": "0.1.0",
    "revision": "def305f1c2ab",
    "model": {"name": "holo4", "provider": "models.example.com"},
    "check": False,
    "speech": "nemo: parakeet",
}


def test_it_prints_what_a_running_server_says(capsys):
    server, _ = serve([])
    with server as url:
        assert asking.main([url, "--my-own-server"], env={}) == 0
    out = capsys.readouterr().out
    found = newer.runtime()
    assert f"server           {__version__} ({revisions.own_revision() or 'revision unknown'})" in out
    assert f"semafore         {found.semafore}: pictures {found.rate} a second" in out
    assert "action model     scripted at not said" in out
    assert "checking model   scripted at not said" in out
    assert "speech           none" in out


def test_it_can_print_what_the_server_said_as_it_came(capsys):
    server, _ = serve([])
    with server as url:
        assert asking.main([url, "--my-own-server", "--json"], env={}) == 0
    said = json.loads(capsys.readouterr().out)
    assert said["revisions"]["server"] == __version__
    assert said["runtime"] == newer.runtime().told()
    assert "resume" not in said, "that one is like a password"


def test_it_asks_nobody_without_the_word_that_the_server_is_ones_own(capsys):
    def never(*_):
        raise AssertionError("asked a server")

    assert asking.main(["wss://maximus.example.com"], env={}, ask=never) == 2
    assert "--my-own-server" in capsys.readouterr().err


def test_the_token_is_never_an_argument_and_never_sent_in_the_clear(capsys):
    def never(*_):
        raise AssertionError("asked a server")

    assert (
        asking.main(
            ["ws://maximus.example.com", "--my-own-server"], env={"MAXIMUS_TOKEN": "t0ken"}, ask=never
        )
        == 2
    )
    assert "t0ken" not in "".join(capsys.readouterr())
    with pytest.raises(SystemExit):
        asking.main(["wss://maximus.example.com", "--my-own-server", "--token", "t0ken"], env={}, ask=never)


@pytest.mark.parametrize(
    ("given", "asked"),
    [
        ("maximus.example.com", "wss://maximus.example.com/agent"),
        ("https://maximus.example.com", "wss://maximus.example.com/agent"),
        ("wss://maximus.example.com/agent", "wss://maximus.example.com/agent"),
        ("ws://127.0.0.1:8765", "ws://127.0.0.1:8765/agent"),
        ("ws://127.0.0.1:8765/other", "ws://127.0.0.1:8765/other"),
    ],
)
def test_an_address_is_completed_like_the_app_does(given, asked):
    assert asking.address(given) == asked


@pytest.mark.parametrize("wrong", ["wss://user:secret@maximus.example.com", "ftp://maximus.example.com", ""])
def test_an_address_with_a_secret_or_of_another_kind_is_refused(wrong):
    with pytest.raises(ValueError, match="address"):
        asking.address(wrong)


def test_a_server_that_does_not_answer_is_said_in_one_line(capsys):
    async def refuses(*_):
        raise ConnectionRefusedError("no")

    assert asking.main(["wss://maximus.example.com", "--my-own-server"], env={}, ask=refuses) == 1
    assert capsys.readouterr().err.count("\n") == 1


# -- the words


def test_an_older_runtime_is_said_in_plain_words():
    lines = revisions.report({"revisions": TOLD, "runtime": OLDER, "rate": 1})
    assert "semafore         0.1.1: pictures 1 a second, of at most 256 KiB, always whole" in lines
    [note] = [line for line in lines if line.startswith("!")]
    assert note == (
        "! This server uses semafore 0.1.1, which takes 1 picture a second, always whole. "
        f"Semafore {newer.NEWER} takes 4 a second, and only what changed."
    )
    assert not [
        line for line in revisions.report({"revisions": TOLD, "runtime": NEWER}) if line.startswith("!")
    ]


def test_a_server_that_says_nothing_is_older_than_this():
    lines = revisions.report({"v": 1, "runtime": OLDER})
    assert (
        "! This server does not say which revisions it runs, so it is older than the commit that added them."
        in lines
    )
    lines = revisions.report({"v": 1})
    assert "! This server does not say which semafore it runs, so it is an older one." in lines


def test_who_gets_the_pictures_is_part_of_it():
    assert "pictures go to   models.example.com" in revisions.report(
        {"revisions": TOLD, "hosted": "models.example.com"}
    )
    assert "pictures go to   nowhere else" in revisions.report({"revisions": TOLD, "hosted": False})


def test_what_a_server_says_is_shown_as_text_and_nothing_else():
    odd = {"server": ["x"], "revision": "a\x1b[31mb\nc", "model": "holo4", "check": 3, "speech": {"a": 1}}
    lines = revisions.report({"revisions": odd, "runtime": {"semafore": 2, "rate": "many"}})
    assert all("\n" not in line and "\x1b" not in line for line in lines)
    assert "action model     not said" in lines


@pytest.mark.parametrize(
    ("revision", "commit", "said"),
    [
        ("def305f1c2ab", "def305f1c2ab99887766", "the same commit as def305f1c2ab99887766"),
        (
            "def305f1c2ab+changes",
            "def305f1c2ab99887766",
            "def305f1c2ab99887766, with changes that are in no commit",
        ),
        ("7a543c0aaaaa", "def305f1c2ab99887766", "another commit than def305f1c2ab99887766"),
        (None, "def305f1c2ab99887766", "unknown, so it cannot be compared with def305f1c2ab99887766"),
        ("", "def305f1c2ab99887766", "unknown, so it cannot be compared with def305f1c2ab99887766"),
        ("+changes", "def305f1c2ab99887766", "unknown, so it cannot be compared with def305f1c2ab99887766"),
        ("d", "def305f1c2ab99887766", "unknown, so it cannot be compared with def305f1c2ab99887766"),
        ("DEF305F1C2AB", "def305f1c2ab99887766", "the same commit as def305f1c2ab99887766"),
    ],
)
def test_the_revision_is_compared_with_a_commit(revision, commit, said):
    assert revisions.compared(revision, commit).endswith(said)
