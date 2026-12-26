"""A key that is wanted once more waits for the proof that the last one worked, and not for one more question.

It goes out only if the check proves that with a picture that the model had when it wrote the key again.
"""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.way_out import WayOut
from maximus_server.work import Worker

UNDO = "key cmd+z"


def undone(
    count, *, answer=UNDO, check="yes a1\nyes a2\nyes a3\nyes a4\nyes goal", say=None, checks_for=0.05
):
    """The model presses a key once per answer. The screen shows each one after 0.1 s."""

    def script(call):
        seen = [p.data for one in call.messages for p in one.parts if hasattr(p, "data")]
        return "done" if seen and int(seen[-1].split()[0]) >= count else answer

    async def scene(s):
        s.obey, done, tasks = False, 0, []
        s.check_model._first = checks_for
        s.show(b"0 ")
        await s.say("undo until the title is back", gap=0.1)
        for _ in range(160):
            await asyncio.sleep(0.05)
            for step in s.actions[done:]:
                done += 1
                s.finish(step["id"], picture=False)
                await asyncio.sleep(0.1)
                s.show(b"%d " % done, changed=(100, 100, 400, 400))
                if say and done == 1:
                    after, happens = say
                    asyncio.get_running_loop().call_later(
                        after, lambda happens=happens: tasks.append(asyncio.ensure_future(happens(s)))
                    )

    return play(scene, then=script, first=0.4, then_check=check, seconds=1)


def test_it_goes_out_without_one_more_question():
    s = undone(4)
    assert len(s.actions) == 4
    assert len(s.model.asked) == 5  # one for each key, and one that says "done"
    assert not any("not sent again" in s.heard_by_model(n) for n in range(5))


def test_without_a_proof_the_model_is_asked_again():
    s = undone(2, check="")
    assert any("not sent again: key cmd+z" in s.heard_by_model(n) for n in range(len(s.model.asked)))


def sent_before(s, seen):
    """How many keys had gone out when the model was asked with something for the first time."""
    first = next(at for at, talk in zip(s.model.at, s.model.asked, strict=True) if seen(talk))
    return sum(topic == m.ACTION and at < first for at, topic, _ in s.events)


@pytest.mark.parametrize("final", [True, False])
@pytest.mark.parametrize("after", [0.2, 0.45, 0.7, 0.9, 1.2])
def test_new_words_come_first(after, final):
    """Also between the answer of the model and a check that takes a second, and in the middle of a sentence."""

    async def more(s):
        await s.say("and then look at the title", utterance="u2", gap=0.1, final=final)

    s = undone(4, say=(after, more), checks_for=1.0)
    assert sent_before(s, lambda talk: "look at the title" in talk.messages[-1].text) == 1


@pytest.mark.parametrize("after", [0.45, 0.7, 0.9, 1.2])
def test_a_picture_that_the_model_has_not_seen_comes_first(after):
    """Something changed much while the check ran, such as a dialog that opened."""

    async def dialog(s):
        s.show(b"1 dialog", changed=(0, 0, 1000, 1000))

    def seen(talk):
        return any(b"dialog" in p.data for p in talk.messages[-1].parts if hasattr(p, "data"))

    assert sent_before(undone(4, say=(after, dialog), checks_for=1.0), seen) == 1


def test_a_key_that_may_send_something_is_never_kept():
    s = undone(3, answer="key enter")
    assert any("not sent again: key enter" in s.heard_by_model(n) for n in range(len(s.model.asked)))


def test_a_key_that_may_not_go_out_leads_to_a_new_question(monkeypatch):
    """Otherwise the request would stand still: nothing is under way, and nobody is asked."""
    allows, send_kept, turned_down, sending = WayOut.allows, Worker._send_kept, [], []

    def send(self, step_id, saw):
        sending.append(step_id)
        send_kept(self, step_id, saw)
        sending.clear()

    def not_at_first(self, action):
        if sending and set(turned_down) <= set(sending):
            turned_down.append(sending[0])
            return False
        return allows(self, action)

    monkeypatch.setattr(Worker, "_send_kept", send)
    monkeypatch.setattr(WayOut, "allows", not_at_first)
    s = undone(3)
    assert turned_down
    assert len(s.actions) == 3
    assert s.states[-1][0] == "done"
