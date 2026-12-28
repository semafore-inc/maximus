"""Which revisions run: the server says it in ``maximus.ready`` and in one line of its log, without a secret."""

import asyncio
import logging
import subprocess
from pathlib import Path

import pytest
from test_end_to_end import device, serve

from maximus_server import __version__, newer, revisions
from maximus_server import messages as m
from maximus_server.__main__ import agent_from
from maximus_server.revisions import Revisions, Served
from maximus_server.settings import Hosted, Settings

SERVER = Path(__file__).parents[1]
OLDER = newer.Runtime("0.1.1", 1, 256 * 1024, areas=False, live_speech=False)
KEY = "sk-never-shown-1234567890"


def whole(**changed):
    fields = {
        "server": "0.1.0",
        "revision": "def305f1c2ab",
        "runtime": OLDER,
        "model": Served("holo4", "models.example.com"),
        "check": Served("small-check", "this computer"),
        "speech": "nemo: parakeet",
    }
    return Revisions(**{**fields, **changed})


# -- the revision of the server itself


def test_a_build_names_its_revision_in_the_environment(tmp_path):
    assert revisions.own_revision({"MAXIMUS_REVISION": " def305f1c2ab \n"}, tmp_path) == "def305f1c2ab"


def test_a_build_can_leave_its_revision_in_a_file_of_the_package(tmp_path):
    (tmp_path / "REVISION").write_text("7a543c0\n")
    assert revisions.own_revision({}, tmp_path) == "7a543c0"
    assert revisions.own_revision({"MAXIMUS_REVISION": "aac1707"}, tmp_path) == "aac1707", (
        "the environment first"
    )


@pytest.mark.parametrize("wrong", ["", "   ", "a b", "x" * 65, "https://user:secret@example.com", "abc\ndef"])
def test_something_that_is_no_revision_is_not_passed_on(wrong, tmp_path):
    assert revisions.own_revision({"MAXIMUS_REVISION": wrong}, tmp_path) is None


def test_a_checkout_names_the_commit_that_it_is_at():
    def git(*words):
        done = subprocess.run(["git", "-C", str(SERVER), *words], capture_output=True, text=True, check=False)  # noqa: S607
        return done.stdout.strip() if done.returncode == 0 else None

    head = git("rev-parse", "HEAD")
    if head is None:
        pytest.skip("this copy of the source is not a git checkout")
    found = revisions.own_revision({})
    assert found is not None
    commit, _, changed = found.partition("+")
    assert head.startswith(commit)
    assert len(commit) == 12
    assert changed in ("", "changes")
    assert (changed == "changes") == bool(git("status", "--porcelain", "--", str(SERVER / "src")))


def test_a_folder_that_git_does_not_know_names_none(tmp_path):
    (tmp_path / "__init__.py").write_text("")
    assert revisions.own_revision({}, tmp_path) is None


# -- who serves a model


@pytest.mark.parametrize(
    ("url", "provider"),
    [
        ("https://user:secret@models.example.com:8443/v1?key=secret", "models.example.com"),
        ("http://127.0.0.1:8000/v1", "this computer"),
        ("http://localhost:8000/v1", "this computer"),
        ("not an address", "not said"),
    ],
)
def test_the_provider_of_a_model_is_only_the_name_of_its_host(url, provider):
    assert revisions.served("holo4", url) == Served("holo4", provider)


def test_a_hosted_model_names_its_service_and_who_is_asked_there():
    assert revisions.served("inkling", "https://openrouter.ai/api/v1", service="openrouter") == Served(
        "inkling", "openrouter"
    )
    asked = revisions.served("inkling", "", service="openrouter", providers=("one", "two"))
    assert asked == Served("inkling", "openrouter (one, then two)")


# -- what is told


def test_ready_names_the_revisions():
    told = whole().told()
    assert told == {
        "server": "0.1.0",
        "revision": "def305f1c2ab",
        "model": {"name": "holo4", "provider": "models.example.com"},
        "check": {"name": "small-check", "provider": "this computer"},
        "speech": "nemo: parakeet",
    }
    ready = m.ready_message(3, "token", False, voice=False, rate=1, revisions=told)
    assert ready["revisions"] == told
    assert "revisions" not in m.ready_message(3, "token", False, voice=False, rate=1)


def test_what_is_not_there_is_said_to_be_missing_and_what_is_unknown_is_left_out():
    told = whole(revision=None, check=None, speech=None).told()
    assert "revision" not in told
    assert told["check"] is False
    assert told["speech"] is False


def test_one_line_says_all_of_it():
    line = whole().line()
    assert "\n" not in line
    assert line == (
        "revisions: server 0.1.0 (def305f1c2ab); semafore 0.1.1, pictures 1 a second, of at most 256 KiB, "
        "always whole; action model holo4 at models.example.com; checking model small-check at this computer; "
        "speech nemo: parakeet"
    )
    bare = whole(revision=None, check=None, speech=None).line()
    assert "server 0.1.0 (revision unknown)" in bare
    assert "no checking model" in bare
    assert "no speech recogniser" in bare


def test_a_device_is_told_the_revisions():
    server, _ = serve([])

    async def scene(url):
        async with device(url) as d:
            return (await d.until(m.READY))[0]

    with server as url:
        ready = asyncio.run(scene(url))
    told = ready["revisions"]
    assert told["server"] == __version__
    assert told.get("revision") == revisions.own_revision()
    assert told["model"] == {"name": "scripted", "provider": "not said"}
    assert told["check"] == {"name": "scripted", "provider": "not said"}
    assert told["speech"] is False
    assert ready["runtime"] == newer.runtime().told(), "still there, for an app that knows only this"


def test_the_log_says_the_revisions_once_at_the_start(caplog):
    caplog.set_level(logging.INFO, "maximus")
    serve([])
    [line] = [r.getMessage() for r in caplog.records if r.getMessage().startswith("revisions: ")]
    found = newer.runtime()
    assert f"server {__version__} (" in line
    assert f"semafore {found.semafore}, pictures {found.rate} a second" in line
    assert "action model scripted" in line
    assert "checking model scripted" in line


def test_no_key_and_no_address_gets_into_what_is_told(caplog):
    caplog.set_level(logging.INFO, "maximus")
    settings = Settings(
        model="holo4",
        model_url=f"https://operator:{KEY}@models.example.com:8443/v1?key={KEY}",
        model_key=KEY,
        check_model="small-check",
        check_model_url=f"http://operator:{KEY}@127.0.0.1:8001/v1",
        check_model_key=KEY,
    )
    agent = agent_from(settings)
    told = agent.revisions.told()
    assert told["model"] == {"name": "holo4", "provider": "models.example.com"}
    assert told["check"] == {"name": "small-check", "provider": "this computer"}
    said = f"{told} {agent.revisions.line()} " + " ".join(r.getMessage() for r in caplog.records)
    for secret in (KEY, "operator", "8443", "/v1"):
        assert secret not in said


def test_a_hosted_model_is_told_with_its_service(tmp_path):
    hosted = Hosted(
        "openrouter",
        model="makers/inkling-2-small",
        provider="one,two",
        thinking="low",
        spent_file=tmp_path / "spent",
    )
    settings = Settings(
        model="makers/inkling-2-small", model_url="https://openrouter.ai/api/v1", model_key=KEY, hosted=hosted
    )
    told = agent_from(settings).revisions.told()
    assert told["model"] == {"name": "makers/inkling-2-small", "provider": "openrouter (one, then two)"}
    assert KEY not in str(told)
