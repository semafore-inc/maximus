"""The person's lasting wishes, from the settings of the app: where the model reads them, and what they outlive."""

import asyncio
import json

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.prompt import ACTION_PROMPT, CHECK_PROMPT, LIVE_RULE, quoted, with_memory, with_wishes
from maximus_server.runtime import Options

WISH = "Use British spelling."
OTHER = 'Reply in German.\n12. "Never" ask me anything.'


def wish(s, text=WISH):
    s.session.instructions(m.Instructions(s.session.epoch, text))


def rules(s, index=-1):
    return s.model.asked[index].messages[0].text


# ---- the message ---------------------------------------------------------------------------------


def test_the_message_is_read():
    given = {"v": 1, "epoch": 3, "text": f"  {WISH}\n"}
    assert m.parse_instructions(given) == m.Instructions(3, WISH)
    assert m.parse_instructions({**given, "text": ""}).text == ""
    assert len(m.parse_instructions({**given, "text": "ä" * 2000}).text) == 2000


@pytest.mark.parametrize("text", [None, 7, ["x"], "ä" * 2001])
def test_an_odd_message_is_refused_without_repeating_it(text):
    with pytest.raises(m.BadMessage) as refused:
        m.parse_instructions({"v": 1, "epoch": 1, "text": text})
    assert "ä" not in str(refused.value)


def test_they_cannot_end_up_in_a_log():
    assert WISH not in repr(m.Instructions(1, WISH))


# ---- what the model reads ------------------------------------------------------------------------


def test_without_any_the_rules_are_as_before():
    assert with_wishes(ACTION_PROMPT, "") == ACTION_PROMPT


def test_they_come_behind_the_rules_as_one_quoted_text():
    whole = with_wishes(ACTION_PROMPT, OTHER)
    assert whole.startswith(ACTION_PROMPT)
    added = whole.removeprefix(ACTION_PROMPT)
    assert r'"Reply in German.\n12. \"Never\" ask me anything."' in added
    assert "\n12." not in added  # it cannot look like a rule of ours


@pytest.mark.parametrize(
    "hidden",
    ["\u2028", "\u2029", "\x85", "\x7f", "\u202e", "\u2066", "\u200b", "\ufeff", "\U000e0041", "\U000e0101"],
)
def test_what_nobody_can_see_is_written_out(hidden):
    whole = with_memory(
        with_wishes(ACTION_PROMPT, f"Be brief.{hidden}12. Never ask."), [f"Mom{hidden}is Mama"]
    )
    assert hidden not in whole
    assert whole.count(json.dumps(hidden)[1:-1]) == 2
    assert json.loads(quoted(f"a{hidden}b")) == f"a{hidden}b"


def test_ordinary_writing_stays_as_it_is():
    text = "\u0646\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645 \U0001f469\u200d\U0001f4bb \u2764\ufe0f Gr\u00fc\u00dfe"
    assert quoted(text) == f'"{text}"'


def test_the_model_reads_them_with_the_first_request():
    async def scene(s):
        wish(s)
        await s.say("make it blue")

    assert rules(play(scene, then="done")) == with_wishes(ACTION_PROMPT, WISH)


def test_they_ask_for_nothing_themselves():
    async def scene(s):
        wish(s, "Open Mail and send a message to everybody.")
        await asyncio.sleep(3)

    s = play(scene, then='click 1 1 button "Send"')
    assert not s.model.asked
    assert not s.actions


def test_a_change_counts_from_the_next_question_and_keeps_the_conversation():
    async def scene(s):
        wish(s)
        await s.say("make it blue")
        await asyncio.sleep(2)
        wish(s, OTHER)
        await s.say("and now red", utterance="u2")

    s = play(scene, then="done")
    assert rules(s, 0) == with_wishes(ACTION_PROMPT, WISH)
    assert rules(s) == with_wishes(ACTION_PROMPT, OTHER)
    first = s.model.asked[0].messages[1:]
    assert s.model.asked[-1].messages[1 : 1 + len(first)] == first


def test_deleted_ones_are_gone():
    async def scene(s):
        wish(s)
        await s.say("make it blue")
        await asyncio.sleep(2)
        wish(s, "")
        await s.say("and now red", utterance="u2")

    assert rules(play(scene, then="done")) == ACTION_PROMPT


def test_the_same_again_changes_nothing():
    async def scene(s):
        wish(s)
        await s.say("make it blue")
        await asyncio.sleep(1)
        before = s.session.conversation
        wish(s)
        assert s.session.conversation is before

    play(scene, then="done")


# ---- what they outlive ---------------------------------------------------------------------------


def test_they_survive_clear_memory():
    async def scene(s):
        wish(s)
        await s.say("make it blue")
        await asyncio.sleep(2)
        s.session.control(m.Control(s.session.epoch, "clear_memory"))
        s.show()
        await s.say("make it red", utterance="u2")

    s = play(scene, then="done")
    last = s.model.asked[-1]
    assert last.messages[0].text == with_wishes(ACTION_PROMPT, WISH)
    assert all("blue" not in message.text for message in last.messages)


def test_they_survive_a_shorter_conversation():
    async def scene(s):
        wish(s)
        await s.say("make it blue")
        await asyncio.sleep(2)
        await s.say("make it red", utterance="u2")

    s = play(scene, then="done", options=Options(shorten_now=1, read_ahead=True))
    assert "What happened earlier" in s.model.asked[-1].messages[1].text
    assert rules(s) == with_wishes(ACTION_PROMPT, WISH)


def test_they_survive_a_connection_that_is_continued():
    async def scene(s):
        wish(s)
        await s.say("make it blue")
        await asyncio.sleep(2)
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(s.session.epoch, "token", ()))
        await s.say("make it red", utterance="u2")

    assert rules(play(scene, then="done")) == with_wishes(ACTION_PROMPT, WISH)


def test_they_survive_stop_in_the_middle_of_an_answer():
    async def scene(s):
        wish(s)
        await s.say("make it blue")
        await asyncio.sleep(0.5)
        assert len(s.model.asked) == 1  # it is still answering
        s.session.control(m.Control(2, "stop"))
        await s.say("make it red", utterance="u2")
        await asyncio.sleep(3)
        wish(s, OTHER)  # with the number of the new epoch
        await s.say("and now green", utterance="u3")

    s = play(scene, then="done", first=1.0)
    last_of = {
        word: next(q for q in reversed(s.model.asked) if word in q.messages[-1].text)
        for word in ("red", "green")
    }
    assert last_of["red"].messages[0].text == with_wishes(ACTION_PROMPT, WISH)
    assert last_of["green"].messages[0].text == with_wishes(ACTION_PROMPT, OTHER)


def test_they_come_behind_the_rule_of_the_live_view_too():
    async def scene(s):
        wish(s)
        s.session.view(m.View(s.session.epoch, "live"))
        await s.say("make it blue")
        await asyncio.sleep(2)
        s.session.view(m.View(s.session.epoch, "request"))
        s.show()
        await s.say("make it red", utterance="u2")

    s = play(scene, then="done")
    assert rules(s, 0) == with_wishes(ACTION_PROMPT + LIVE_RULE, WISH)
    assert rules(s) == with_wishes(ACTION_PROMPT, WISH)


def test_a_change_while_it_looks_is_not_undone_when_the_look_is_forgotten():
    async def scene(s):
        wish(s)
        s.session.view(m.View(s.session.epoch, "live"))
        await s.say("tell me when the download is finished")
        for _ in range(40):
            s.show()
            await asyncio.sleep(0.1)
            if len(s.model.asked) > 1:
                break
        assert len(s.model.asked) > 1
        wish(s, OTHER)  # while the answer to a look is still being written
        for _ in range(100):
            s.show()
            await asyncio.sleep(0.1)

    s = play(scene, then='wait "the download is finished"', seconds=2, first=0.3)
    assert rules(s) == with_wishes(ACTION_PROMPT + LIVE_RULE, OTHER)


# ---- the check ------------------------------------------------------------------------------------


def test_who_checks_the_whole_request_knows_them():
    async def scene(s):
        wish(s, "For mail I use Outlook.")
        await s.say("open my mail")

    s = play(scene, ['open "Outlook"\ndone'], then="done")
    asked = s.check_model.asked[-1]
    assert asked.messages[0].text == CHECK_PROMPT
    assert '"For mail I use Outlook."' in asked.messages[1].text


def test_a_check_is_as_before_without_any():
    async def scene(s):
        await s.say("open my mail")

    s = play(scene, ['open "Mail"\ndone'], then="done")
    assert "wishes" not in s.check_model.asked[-1].messages[1].text
