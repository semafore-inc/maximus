"""What the model was told already is looked up once, however many steps wait for the answer."""

import pytest

from maximus_server import briefing as module
from maximus_server.briefing import Briefing
from maximus_server.hearing import Transcript
from maximus_server.messages import WordUpdate


@pytest.fixture
def compared(monkeypatch):
    """The words that were compared with each other."""
    pairs = []
    real = module.adds_nothing

    def noted(known, text, *, final):
        pairs.append((known, text))
        return real(known, text, final=final)

    monkeypatch.setattr(module, "adds_nothing", noted)
    return pairs


def say(transcript, text):
    transcript.update(WordUpdate("u1", text, False), active=True)


def told(briefing, transcript, text):
    say(transcript, text)
    briefing._told = {"u1": (text, False)}


def test_the_same_words_are_compared_once(compared):
    briefing, transcript = Briefing(), Transcript()
    told(briefing, transcript, "open the settings")
    say(transcript, "open the settings and send it")
    assert [briefing.was_told_all(transcript, ("u1",)) for _ in range(6)] == [False] * 6
    assert len(compared) == 1


def test_new_words_get_a_new_answer(compared):
    briefing, transcript = Briefing(), Transcript()
    told(briefing, transcript, "open the settings")
    say(transcript, "open the settings um")
    assert briefing.was_told_all(transcript, ("u1",))
    say(transcript, "open the settings um stop")
    assert not briefing.was_told_all(transcript, ("u1",))
    briefing._told = {"u1": ("open the settings um", False)}
    say(transcript, "open the settings um")
    assert briefing.was_told_all(transcript, ("u1",))


@pytest.mark.parametrize("over", [Briefing.forget, Briefing.forget_words, lambda b: b.forget_utterance("u1")])
def test_no_words_stay_after_they_are_forgotten(over):
    briefing, transcript = Briefing(), Transcript()
    told(briefing, transcript, "open the settings")
    say(transcript, "open the settings and send it")
    briefing.was_told_all(transcript, ("u1",))
    assert "send" in repr(vars(briefing))
    over(briefing)
    assert "send" not in repr(vars(briefing))
