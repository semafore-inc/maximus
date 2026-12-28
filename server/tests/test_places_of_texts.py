"""A model that counts in pixels often writes a place in a ``type`` line. The thin loop clicks there."""

import pytest

from maximus_server.conversation import Conversation, Picture
from maximus_server.mending import mended
from maximus_server.models.places import RULE, InPixels, in_pixels
from maximus_server.models.scripted import ScriptedModel
from maximus_server.testing.virtual import run_virtual

WIDE = b"\x89PNG\r\n\x1a\n" + bytes(8) + (1280).to_bytes(4, "big") + (800).to_bytes(4, "big")
TALK = Conversation().add("system", RULE).add("user", Picture(1, "image/png", WIDE))
TEXTS = ('type {} cell "B2" "12 30"', 'type {} "12 30"')


def answered(line):
    async def main():
        model = InPixels(ScriptedModel([line]))
        return "".join([p async for p in model.stream(TALK, max_tokens=9) if isinstance(p, str)])

    return run_virtual(main())


@pytest.mark.parametrize("line", TEXTS)
def test_the_place_of_a_text_becomes_thousandths_and_its_words_stay(line):
    assert answered(line.format("640 200")) == line.format("500 250")


@pytest.mark.parametrize("line", TEXTS)
def test_the_model_sees_its_own_line_again_as_it_wrote_it(line):
    again = in_pixels(TALK.add("assistant", line.format("500 250")), 1280, 800)
    assert again.messages[-1].text == line.format("640 200")


@pytest.mark.parametrize("line", ['type cell "B2" "640 200"', 'type A1 "640 200"', 'type "640 200"'])
def test_a_text_without_a_place_stays_as_it_is(line):
    assert answered(line) == line


def test_the_old_loop_still_leaves_the_place_out():
    assert mended(answered('type 640 200 cell "B2" "x"'), None) == 'type cell "B2" "x"'
