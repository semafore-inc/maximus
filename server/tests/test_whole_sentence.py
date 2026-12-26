"""A sentence reaches the model in pieces. At its end the model reads all of it once.

"Archive this", and then "message", was taken for the order to write a message.
"""

import pytest
from stage import play

ARCHIVE = 'click 250 80 button "Archive"\n'
WHOLE = 'All of that sentence: "archive this message"'


def told(s):
    return [talk.messages[-1].text for talk in s.model.asked]


def test_the_last_piece_comes_with_the_whole_sentence():
    async def scene(s):
        await s.say("archive this", "archive this message", gap=0.6)

    s = play(scene, [ARCHIVE + "done", "done"], then="done")
    last = next(text for text in told(s) if "(finished)" in text)
    assert WHOLE in last
    assert last.index("(finished)") < last.index(WHOLE)


def test_an_end_without_a_new_word_comes_with_it_too():
    async def scene(s):
        await s.say("archive this", "archive this message", "archive this message", gap=0.6)

    s = play(scene, [ARCHIVE + "done", "wait", "done"], then="done")
    assert any("heard (finished): nothing more" in text and WHOLE in text for text in told(s))


def test_it_is_said_once_and_not_while_the_person_speaks():
    async def scene(s):
        await s.say("archive this", "archive this message", "archive this message please", gap=0.6)

    s = play(scene, [ARCHIVE + "done", "wait", "done"], then="done")
    assert sum(text.count("All of that sentence") for text in told(s)) == 1
    assert not any("still speaking" in text and "All of that sentence" in text for text in told(s))


@pytest.mark.parametrize("pieces", [("archive this message",), ("archive those", "archive this message")])
def test_who_has_just_read_all_of_it_does_not_read_it_twice(pieces):
    async def scene(s):
        await s.say(*pieces, gap=0.6)

    s = play(scene, [ARCHIVE + "done"], then="done")
    assert not any("All of that sentence" in text for text in told(s))
