"""The token and the key can come over the input, so that no other program finds them in the environment."""

import io

import pytest

from maximus_server import __main__ as start
from maximus_server.settings import BadSettings, Door

TOKEN = "a-made-up-token-of-some-length"


def says(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(text))


def test_the_token_comes_first_and_then_the_key(monkeypatch):
    says(monkeypatch, f"{TOKEN}\nmade-up-key\n")
    assert Door.from_env(start._with_token({})).token == TOKEN
    assert start._with_key({})["MAXIMUS_MODEL_KEY"] == "made-up-key"


@pytest.mark.parametrize("text", ["", "\n", "  \n"])
def test_without_a_token_it_does_not_start_open_to_everybody(monkeypatch, capsys, text):
    says(monkeypatch, text)
    with pytest.raises(BadSettings, match="no token"):
        start._with_token({})
    says(monkeypatch, text)
    assert start.main(["--demo", "--ask-for-token"]) == 2
    assert "no token came" in capsys.readouterr().err


def test_a_token_that_is_too_short_is_refused_and_not_shown(monkeypatch, capsys):
    says(monkeypatch, "short-one\n")
    assert start.main(["--demo", "--ask-for-token"]) == 2
    assert "short-one" not in capsys.readouterr().err
