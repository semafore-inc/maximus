"""Somebody talks to another person while a request is under way. The model reads it piece by piece."""

import asyncio
import json
import re

import pytest
from stage import m, play

WRITE = 'click 500 900 field "Message"\ntype field "Message" "I will be there on Friday"'
RED = 'click 100 100 button "Red"'
SIDE = ["yes", "mum", "I", "will", "turn", "it", "red", "when", "I", "leave"]
_HEARD = re.compile(r'^(heard more|heard instead|heard|typed)(?: \(.*?\))?: (".*")$')


def understood(call):
    """What the person wants, for a model that forgets what it has ignored, and puts "more" behind the rest."""
    said = []
    for one in call.messages[1:]:
        if one.role == "assistant":
            said = said[:-1] if one.text.strip() == "ignore" else said
            continue
        for part in one.parts:
            found = _HEARD.match(part) if isinstance(part, str) else None
            if found is None:
                continue
            words = json.loads(found[2])
            if found[1] == "heard more" and said:
                said[-1] += " " + words
            elif found[1] == "heard instead" and said:
                said[-1] = words
            else:
                said.append(words)
    return said


def answer(call):
    said = understood(call)
    if said and said[-1].startswith("yes mum"):
        return "ignore"
    wrote = any("Friday" in one.text for one in call.messages if one.role == "assistant")
    if "red" in " ".join(said):
        return RED
    return "done" if wrote else WRITE


def overheard(per_word, first):
    async def speak(s):
        for n in range(1, len(SIDE) + 1):
            await asyncio.sleep(per_word)
            s.session.heard(m.WordUpdate("u1", " ".join(SIDE[:n]), False))
        await asyncio.sleep(0.3)
        s.session.heard(m.WordUpdate("u1", " ".join(SIDE), True))

    async def scene(s):
        s.obey, n, talk = False, 0, None
        s.type("tell her I will be there on friday")
        for _ in range(200):
            await asyncio.sleep(0.05)
            for step in s.actions[n:]:
                n += 1
                if step["kind"] == "type":
                    talk = asyncio.create_task(speak(s))
                    await asyncio.sleep(3)  # it types for so long
                s.finish(step["id"])
        await talk

    return play(scene, then=answer, first=first, seconds=2)


@pytest.mark.parametrize("per_word", [0.08, 0.15, 0.25, 0.4])
@pytest.mark.parametrize("first", [0.05, 0.18, 0.4, 0.9])
def test_the_rest_of_side_talk_never_becomes_a_part_of_the_request(per_word, first):
    s = overheard(per_word, first)
    assert "Red" not in s.labels
    assert [a["kind"] for a in s.actions] == ["click", "type"]
    assert s.states[-1][0] in ("done", "ignored")


def test_a_sentence_that_went_on_is_told_from_its_start():
    s = overheard(0.15, 0.18)
    told = [part for call in s.model.asked for part in call.messages[-1].parts if isinstance(part, str)]
    at = next(n for n, part in enumerate(told) if part.startswith("not ignored yet"))
    assert told[at + 1].startswith('heard (still speaking): "yes mum')
