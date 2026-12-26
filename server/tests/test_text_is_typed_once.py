"""The person says one more thing while a long text is typed. The picture then shows a part of that text.

The model completes what it sees, also after another step in the same answer. The rest is on its way already.
"""

import asyncio

import pytest
from stage import m, play

TEXT = "The meeting moves to Friday and I bring the plans with me."
RED = 'click 100 100 button "Red"'


def body(call):
    pictures = [p.data for one in call.messages for p in one.parts if hasattr(p, "data")]
    text, _, color = pictures[-1].decode().partition("|")
    return text, color


def answer(call):
    """Knows only the newest picture, and does first what was said last."""
    text, color = body(call)
    said = "".join(p for one in call.messages for p in one.parts if isinstance(p, str))
    lines = [RED] if "red" in said and not color else []
    if text != TEXT and TEXT.startswith(text):
        lines += [f'type field "Message" "{TEXT[len(text) :]}"']
    return "\n".join(lines) or "done"


def typing(per_word, begins, first, *, then=answer, words="and turn it red please"):
    shown = {"text": "", "color": ""}

    async def speak(s):
        await asyncio.sleep(begins)
        said = words.split()
        for n in range(1, len(said) + 1):
            await asyncio.sleep(per_word)
            s.session.heard(m.WordUpdate("u1", " ".join(said[:n]), n == len(said)))

    async def scene(s):
        def show():
            s.show(f"{shown['text']}|{shown['color']}".encode(), changed=(100, 700, 600, 80))

        s.obey, n, talk = False, 0, None
        show()
        s.type("tell her that the meeting moves")
        for _ in range(300):
            await asyncio.sleep(0.05)
            for step in s.actions[n:]:
                n += 1
                if step["kind"] == "type":
                    talk = talk or asyncio.create_task(speak(s))
                    for at in range(0, len(step["text"]), 15):
                        await asyncio.sleep(0.8)
                        shown["text"] += step["text"][at : at + 15]
                        show()
                elif step["kind"] == "click":
                    shown["color"] = "red"
                s.finish(step["id"], picture=False)
                await asyncio.sleep(0.05)
                show()

    return shown, play(scene, then=then, first=first, seconds=1)


@pytest.mark.parametrize("first", [0.18, 0.4, 0.9])
@pytest.mark.parametrize("begins", [0.0, 0.3, 1.2, 2.0])
@pytest.mark.parametrize("per_word", [0.08, 0.15, 0.26])
def test_the_rest_of_a_text_under_way_is_not_typed_once_more(per_word, begins, first):
    shown, s = typing(per_word, begins, first)
    assert shown == {"text": TEXT, "color": "red"}
    assert s.states[-1][0] == "done"


def test_the_same_ending_is_typed_once_more_if_the_model_still_wants_it():
    """It is only held until the model has seen the whole text."""

    def again(call):
        text, color = body(call)
        said = "".join(p for one in call.messages for p in one.parts if isinstance(p, str))
        if not text:
            return f'type field "Message" "{TEXT}"'
        lines = [RED] if "red" in said and not color else []
        ending = "with me."
        return "\n".join([*lines, f'type field "Message" "{ending}"'] if text.count(ending) < 2 else ["done"])

    shown, _ = typing(0.08, 0.3, 0.18, then=again)
    assert shown == {"text": TEXT + "with me.", "color": "red"}
