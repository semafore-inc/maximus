"""What this work has to do with sharp views, and a mode line that is followed by a "please"."""

import asyncio

from stage import play

from maximus_server.conversation import Conversation, Picture
from maximus_server.detail import Sharp
from maximus_server.pieces import whole_in
from maximus_server.trimming import pictures_in


def test_a_sharp_view_never_stands_for_the_whole_picture():
    whole = Picture(3, "image/png", b"whole")
    talk = Conversation().add("user", whole, "a sharper view", Sharp(3, "image/jpeg", b"part"))
    assert pictures_in(talk) == {3: whole}
    assert whole_in(talk) == 3
    assert whole_in(Conversation().add("user", Sharp(4, "image/jpeg", b"part"))) is None


def says_after_the_step(more):
    async def scene(s):
        await s.say("a little less contrast", final=False)
        await asyncio.sleep(0.5)
        await s.say(f"a little less contrast {more}")

    return play(scene, ['mode do\nclick 861 130 button "Contrast -"', "done"], then="done")


def test_a_please_does_not_take_back_the_mode_that_the_model_gave():
    s = says_after_the_step("please")
    assert [a["kind"] for a in s.actions] == ["click"]
    assert not s.session.counters["blocked_mode_unsaid"]


def test_other_words_do():
    assert says_after_the_step("or where is that").actions == []
