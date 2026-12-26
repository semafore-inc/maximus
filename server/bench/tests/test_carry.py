# mypy: ignore-errors
"""Read it on one screen, write it on another. Nothing here goes over a network."""

import json

import pytest

from bench import carry
from bench.hosted import Stopped
from maximus_server.controls import Controls
from maximus_server.models.places import InPixels
from maximus_server.models.scripted import ScriptedModel
from maximus_server.prompt import ACTION_PROMPT, CHECK_PROMPT
from maximus_server.testing.virtual import run_virtual

WORKS = "\n".join([*(f"yes a{n}" for n in range(1, 60)), "yes goal"])


class Actor(ScriptedModel):
    """Waits for the end of the sentence, then follows the script. It finds nothing wrong in a check."""

    async def stream(self, conversation, *, max_tokens):
        rules, newest = conversation.messages[0].text, conversation.messages[-1].text
        if rules == CHECK_PROMPT:
            source = ScriptedModel([WORKS])
        elif "(still speaking)" in newest and "(finished)" not in newest:
            source = ScriptedModel(["wait"])
        else:
            source = super()
        async for piece in source.stream(conversation, max_tokens=max_tokens):
            yield piece


def way_through(price, phone, note=""):
    """What a good model does, one screen after another."""
    return [
        'click 320 85 tab "Orders"',
        f'{note}click 520 85 tab "People"',
        'click 720 85 tab "Form"',
        f'click 280 230 field "Price"\ntype field "Price" "{price}"\n'
        f'click 280 350 field "Phone"\ntype field "Phone" "{phone}"\ndone',
    ]


def ran(errand, way, answers):
    model = Actor(answers, first=0.3, then="done")
    return run_virtual(carry.run(errand, way, model)), model


@pytest.mark.parametrize("errand", carry.ERRANDS, ids=lambda e: e.thing)
def test_the_right_values_are_right(errand):
    found, _ = ran(errand, "all", way_through(errand.price, errand.phone))
    assert found.result.why == ""
    assert found.result.model_errors == 0
    assert 1000 < found.ms < 15_000


def test_other_values_are_wrong():
    errand = carry.ERRANDS[0]
    assert not ran(errand, "all", way_through("9.99", errand.phone))[0].result.success


def text_of(talk):
    return "\n".join(m.text for m in talk.messages)


@pytest.mark.parametrize("way", carry.WAYS)
def test_the_values_can_only_be_read_in_the_pictures(way):
    errand = carry.ERRANDS[0]
    _, model = ran(errand, way, way_through("1", "2"))
    assert errand.price not in "".join(map(text_of, model.asked))
    assert errand.phone not in "".join(map(text_of, model.asked))


def test_the_ways_differ_in_what_the_model_still_has():
    errand, note = carry.ERRANDS[0], 'remember "the lamp costs 48.35"\n'
    steps = [*way_through(errand.price, errand.phone, note)[:3], 'click 120 85 tab "Home"', "done"]
    last = {way: ran(errand, way, steps)[1].asked[4] for way in carry.WAYS}
    assert last["all"].pictures == 5
    assert last["keeps 3"].pictures <= 4
    assert last["keeps 1"].pictures <= 2
    assert all("48.35" in text_of(talk) for talk in last.values())


def test_no_answer_stands_in_the_prompt():
    for errand in carry.ERRANDS:
        for word in (errand.thing, errand.price, errand.person, errand.phone):
            assert word not in ACTION_PROMPT


def test_the_table():
    errand = carry.ERRANDS[0]
    good, _ = ran(errand, "all", way_through(errand.price, errand.phone))
    bad, _ = ran(errand, "keeps 1", way_through("0", "0"))
    lines = carry.table([good, bad]).split("\n")
    assert lines[2].startswith("| all | 1 | 1 | 0 |")
    assert lines[3].startswith("| keeps 1 | 1 | 0 | 0 |")
    assert lines[3].endswith("| - |")


class Hosted(Actor):
    """What the command needs of the client for a hosted model."""

    closed = False

    async def check(self):
        """Good."""

    def for_session(self):
        return self

    async def close(self):
        self.closed = True


def start(monkeypatch, tmp_path, enough=True):
    model = Hosted(then="done")

    def leave(self, usd, *, limit):
        if not enough:
            raise Stopped("too little")

    monkeypatch.setenv(carry.KEY, "not-a-key")
    monkeypatch.setattr(carry.Live, "leave", leave)
    monkeypatch.setattr(carry, "model_with", lambda *_: model)
    monkeypatch.setattr(carry, "ERRANDS", carry.ERRANDS[:1])
    monkeypatch.setattr(carry.asyncio, "run", run_virtual)
    return carry.main(["--way", "keeps 3", "--limit", "0.3", "--out", str(tmp_path)]), model


def test_the_command_saves_each_errand(monkeypatch, tmp_path, capsys):
    code, model = start(monkeypatch, tmp_path)
    assert (code, model.closed) == (0, True)
    assert "| keeps 3 | 1 | 0 |" in capsys.readouterr().out
    (line,) = (tmp_path / "errands.jsonl").read_text().splitlines()
    assert json.loads(line)["result"]["case"] == "desk_lamp"


def test_without_enough_money_nothing_is_asked(monkeypatch, tmp_path, capsys):
    code, model = start(monkeypatch, tmp_path, enough=False)
    assert (code, model.asked) == (2, [])
    assert "too little" in capsys.readouterr().err


def test_the_real_client_has_the_limit_of_the_folder(tmp_path):
    """It is only built here. Nothing is asked."""

    async def build():
        model = carry.model_with("not-a-key", 0.3, tmp_path)
        name = model.for_session().name
        await model.close()
        return name

    assert "inkling" in run_virtual(build())


def test_a_model_that_counts_in_pixels_reads_the_places_in_pixels():
    """The picture has 1280 by 800 pixels. Told 320 85, the model clicked beside every control."""
    errand = carry.ERRANDS[0]
    answers = [
        'click 410 68 tab "Orders"',
        'click 666 68 tab "People"',
        'click 922 68 tab "Form"',
        f'click 358 184 field "Price"\ntype field "Price" "{errand.price}"\n'
        f'click 358 280 field "Phone"\ntype field "Phone" "{errand.phone}"\ndone',
    ]
    model = Actor(answers, first=0.3, then="done")
    found = run_virtual(carry.run(errand, "all", InPixels(model)))
    listed = [p.text for m in model.asked[0].messages for p in m.parts if isinstance(p, Controls)]
    assert 'tab "Orders" at 410 68' in listed[0]
    assert (found.result.why, found.result.missed) == ("", 0)


def test_what_the_model_wrote_is_kept():
    errand = carry.ERRANDS[0]
    found, _ = ran(errand, "all", way_through(errand.price, errand.phone))
    assert 'click 320 85 tab "Orders"' in found.answers
