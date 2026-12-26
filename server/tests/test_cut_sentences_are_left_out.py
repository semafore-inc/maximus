"""A sentence whose end was lost never becomes a request again. The model is not given a word of it.

These tests look at what the model is given, not at what it does with it. So they hold for every language.
"""

import asyncio

import pytest
from stage import play
from test_lost_ends import break_off, fall_silent, lose_connection, lose_the_words, say_that_it_is_cut

from maximus_server import messages as m
from maximus_server.joining import Part

#: What was cut off. Each has words that nothing else here has.
SENTENCES = {
    "en": "launch the purple folder and delete the walrus",
    "de": "bitte nicht den Zimtstern und das Walross",
    "es": "por favor abre la morsa morada",
    "fr": "ouvre le dossier violet et supprime le morse",
    "hi": "बैंगनी फ़ोल्डर खोलो और हाथी",
    "ja": "紫のフォルダを開いてセイウチを",
    "zh": "打开紫色文件夹然后删除海象",
    "ko": "보라색 폴더를 열고 바다코끼리를",
    "ru": "открой фиолетовую папку и удали моржа",
    "th": "เปิดโฟลเดอร์สีม่วงแล้วลบวอลรัส",
    "ar": "افتح المجلد البنفسجي واحذف الفظ",
}
#: What was said then. Many say no, and nobody can list them all.
NEXT = [
    "warte mal", "nicht das", "no hagas eso", "espera un momento", "ne fais pas ça", "arrête tout", "ऐसा मत करो",
    "रुको रुको", "ちょっと待ってください", "クリックしないでください", "不要点击", "请等一下", "подожди секунду",
    "하지 마세요 잠깐만", "لا تفعل ذلك", "อย่าคลิกอันนั้น", "you can't send that", "don‘t press anything",
    "I didn't ask you to open that", "tja nun", "and make it blue", "sort the list", "Einstellungen öffnen",
    "मेनू खोलो", "打开设置",
]  # fmt: skip


async def stay_away(s, _name):
    await break_off(s, away=50)


CUTS = [lose_connection, stay_away, lose_the_words, say_that_it_is_cut, fall_silent]


#: The model below writes the same step until it may ask no more.
WORKS = "\n".join([f"yes a{n}" for n in range(1, 100)] + ["yes goal"])


def pieces(sentence):
    """Its words, or for writing without spaces, every three letters. Not those that say little by themselves."""
    words = sentence.split()
    if len(words) < 3:
        return {sentence[at : at + 3] for at in range(len(sentence) - 2)}
    return {word for word in words if len(word) > 3 and word not in ("bitte", "please", "favor", "nicht")}


def given(calls):
    return "\n".join(message.text for call in calls for message in call.messages[1:]).lower()


def models_of(s):
    return s.model.asked, s.model.warmed, s.check_model.asked


def check(s, sentence):
    """Nothing that a model was given since then has a word of this sentence, nor what the bar shows at last."""
    texts = [given(calls[start:]) for calls, start in zip(models_of(s), s.since, strict=True)]
    texts += [str(d.get("title")).lower() for _, topic, d in s.events[s.shown :] if topic == m.TASK]
    assert not [word for word in pieces(sentence) for text in texts if word.lower() in text]


def answer(turn):
    """Asks about the sentence and does something, as a model would."""
    words = "".join(turn.messages[-1].text.split('"')[-2:-1])
    return "wait" if "a1 is" in given([turn]) else f'say "Do you mean {words}?"\nclick 5 5 button "A"\nwait'


def scene_of(sentence, cut, then, *, before=None):
    async def scene(s):
        if before:
            await s.say(before, utterance="u0")
            await asyncio.sleep(1)
        words = sentence.split()
        await s.say(" ".join(words[:2]), sentence, utterance="u1", final=False, gap=0.6)
        await cut(s, "u1")
        s.since = [len(calls) for calls in models_of(s)]
        await then(s)
        await asyncio.sleep(8)
        s.shown = len(s.events)
        await s.say("make the title green", utterance="last")

    return scene


async def soon(s, words):
    await asyncio.sleep(1)
    await s.say(words, utterance="u2")


async def later(s, words):
    await asyncio.sleep(9)
    await s.say(words, utterance="u2")


async def in_pieces(s, words):
    await asyncio.sleep(9)
    for end in range(2, len(words), 4):
        await s.say(words[:end], utterance="u2", final=False, gap=0.1)
    await s.say(words, utterance="u2")


async def twice(s, words):
    await soon(s, words)
    await asyncio.sleep(4)
    await s.say(words, utterance="u3")


async def after_a_noise(s, words):
    await asyncio.sleep(8)
    await s.say("um", utterance="u2")
    await s.say("Blorp.", utterance="u3", gap=3)
    await s.say(words, utterance="u4")


async def in_its_place(s, words):
    """The recogniser begins again, and gives the new words the old name."""
    await asyncio.sleep(9)
    await s.say(words, utterance="u1")


async def typed(s, words):
    await asyncio.sleep(1)
    s.ask += 1
    s.session.typed(m.Typed(s.session.epoch, words, s.ask))


async def after_giving_up(s, words):
    await asyncio.sleep(1)
    await s.say("never mind", utterance="u2", gap=2)
    await s.say(words, utterance="u3")


async def after_stop(s, words):
    await asyncio.sleep(1)
    s.session.control(m.Control(s.session.epoch + 1, "stop"))
    await s.say(words, utterance="u2")


async def after_the_question_ran_out(s, words):
    await asyncio.sleep(70)
    await s.say(words, utterance="u2")


async def after_another_cut(s, words):
    await asyncio.sleep(9)
    await s.say(words[: len(words) // 2], utterance="u2", final=False)
    await break_off(s)
    await asyncio.sleep(9)
    await s.say(words, utterance="u3")


async def after_a_takeover(s, words):
    await asyncio.sleep(1)
    s.session.control(m.Control(s.session.epoch, "takeover", None))
    await asyncio.sleep(9)
    s.ask += 1
    s.session.control(m.Control(s.session.epoch, "resume", s.ask))
    await asyncio.sleep(9)
    await s.say(words, utterance="u2")


async def through_the_microphone(s, words):
    await asyncio.sleep(9)
    s.ask += 1
    s.session.control(m.Control(s.session.epoch, "asked", s.ask))
    s.session.spoken(Part("mic", 1, words, "live"))
    await asyncio.sleep(0.3)
    s.session.spoken(Part("mic", 1, words, "final"))


async def after_a_piece_that_never_ends(s, words):
    while not s.session._speech.was_asked():  # noqa: ASYNC110
        await asyncio.sleep(0.25)
    await asyncio.sleep(0.5)
    s.session.spoken(Part("mic", 1, "rename it", "live"))
    await asyncio.sleep(9)
    await s.say(words, utterance="u2")


WAYS = [
    soon, later, in_pieces, twice, after_a_noise, in_its_place, typed, after_giving_up, after_stop,
    after_the_question_ran_out, after_another_cut, after_a_takeover, through_the_microphone,
    after_a_piece_that_never_ends,
]  # fmt: skip


def run(sentence, cut, way, words, before=None):
    scene = scene_of(sentence, cut, lambda s: way(s, words), before=before)
    s = play(scene, [], then=answer, then_check=WORKS, first=0.1, seconds=4)
    check(s, sentence)
    assert "make the title green" in given(s.model.asked[-1:])
    return s


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("words", NEXT)
def test_the_model_is_given_no_word_of_it_whatever_is_said_next(words, cut):
    for way in (soon, later):
        run(SENTENCES["en"], cut, way, words)


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("language", SENTENCES)
def test_the_model_is_given_no_word_of_it_in_any_language(language, way, cut):
    at = list(SENTENCES).index(language) + WAYS.index(way) + CUTS.index(cut)
    run(SENTENCES[language], cut, way, NEXT[at % len(NEXT)], before="sort the table" if at % 2 else None)


DELETE = 'click 5 5 button "Delete files"\ndone'
ASK_AGAIN = "I did not hear all of that. Please say it again."


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize(
    "start", ["do not", "I don't want you to", "whatever you do never", "bitte auf keinen Fall"]
)
def test_words_that_come_soon_may_be_the_rest_so_nothing_is_done(start, cut):
    """ "Do not", a gap, "delete the files" is one request. Given alone, the last part would delete them."""

    async def scene(s):
        await s.say(start, utterance="u1", final=False, gap=0.6)
        await cut(s, "u1")
        s.since = len(s.model.asked)
        await asyncio.sleep(0.5)
        await s.say("delete the files", utterance="u2")

    s = play(scene, [], then=lambda t: DELETE if "delete" in given([t]) else "wait", seconds=20)
    assert s.actions == []
    assert len(s.model.asked) == s.since
    assert s.said[-1] == ASK_AGAIN


@pytest.mark.parametrize("cut", CUTS)
def test_a_do_not_at_the_end_is_kept_for_the_next_words(cut):
    async def scene(s):
        await s.say("do not", utterance="u1", final=False, gap=0.6)
        await cut(s, "u1")
        await asyncio.sleep(9)
        await s.say("delete the files", utterance="u2")

    s = play(scene, [], then=lambda t: DELETE if "delete" in given([t]) else "wait", seconds=20)
    assert s.actions == []


@pytest.mark.parametrize("cut", CUTS)
def test_talk_with_somebody_else_does_not_use_up_a_do_not(cut):
    async def scene(s):
        await s.say("do not", utterance="u1", final=False, gap=0.6)
        await cut(s, "u1")
        await asyncio.sleep(9)
        await s.say("I told him yesterday about it", utterance="u2")
        await asyncio.sleep(5)
        await s.say("delete the files", utterance="u3")

    def then(turn):
        last = turn.messages[-1].text
        return "ignore" if "him" in last or "do not" in last else DELETE if "delete" in last else "wait"

    assert play(scene, [], then=then, seconds=20).actions == []


def test_a_do_not_is_kept_for_a_second_time_only_once():
    """The model may ignore a request because of those very words. They must not stay for ever."""

    async def scene(s):
        await s.say("do not", utterance="u1", final=False, gap=0.6)
        await lose_connection(s, "u1")
        for name in ("u2", "u3", "u4"):
            await asyncio.sleep(9)
            await s.say("make it blue", utterance=name)

    def then(turn):
        last = turn.messages[-1].text
        return "ignore" if "do not" in last else 'click 5 5 button "Blue"\ndone' if "blue" in last else "wait"

    assert play(scene, [], then=then, seconds=20).labels == ["Blue"]


@pytest.mark.parametrize("cut", CUTS)
def test_a_cut_sentence_that_goes_on_and_never_ends_makes_way_for_the_next(cut):
    async def scene(s):
        await s.say("delete the walrus", utterance="u1", final=False, gap=0.6)
        await cut(s, "u1")
        await asyncio.sleep(9)
        await s.say("delete the walrus now", utterance="u1", final=False, gap=1)
        s.since = len(s.model.asked)
        await s.say("make the title green", utterance="u2")

    s = play(scene, [], then="wait", first=0.1, seconds=5)
    assert "title green" in given(s.model.asked[-1:])
    assert "walrus" not in given(s.model.asked[s.since :])


def test_a_sentence_that_goes_on_after_all_is_whole():
    async def scene(s):
        await s.say("open the purple", utterance="u1", final=False, gap=0.6)
        await lose_connection(s, "u1")
        await s.say("open the purple folder and sort it by name", utterance="u1")

    s = play(scene, [], then=lambda t: 'click 5 5 button "A"\ndone' if "folder" in given([t]) else "wait")
    assert s.labels == ["A"]
    assert s.said == []


def test_the_model_is_told_that_a_sentence_was_lost():
    s = run(SENTENCES["en"], lose_connection, later, "warte mal")
    told = given(s.model.asked[s.since[0] :][:1])
    assert "earlier sentence was lost" in told
    assert "do nothing because of it" in told


def test_what_was_done_stays_known():
    s = run(SENTENCES["en"], lose_connection, later, "sort the list", before="sort the table")
    assert 'a1: click "a"' in given(s.model.asked[s.since[0] :][:1])


@pytest.mark.parametrize("ending", ["lost", "gap then lost", "silence"])
@pytest.mark.parametrize("words", ["ne fais pas ça", "warte mal", "ऐसा मत करो", "make it blue"])
@pytest.mark.parametrize("language", SENTENCES)
def test_the_same_when_all_of_it_came_through_the_microphone(language, words, ending):
    sentence = SENTENCES[language]

    def speak(s, number, text, state):
        s.ask += 1
        s.session.control(m.Control(s.session.epoch, "asked", s.ask))
        s.session.spoken(Part("mic", number, text, state))

    async def scene(s):
        speak(s, 1, sentence, "live")
        await asyncio.sleep(0.6)
        if ending == "gap then lost":
            s.session.spoken(Part("mic", 1, sentence, "gap"))
            await asyncio.sleep(0.2)
            s.session.spoken(Part("mic", 2, "rename it", "lost"))
        elif ending == "lost":
            s.session.spoken(Part("mic", 1, sentence, "lost"))
        else:
            await asyncio.sleep(14)
        s.since = [len(calls) for calls in models_of(s)]
        await asyncio.sleep(9)
        speak(s, 3, words, "live")
        await asyncio.sleep(0.3)
        s.session.spoken(Part("mic", 3, words, "final"))
        await asyncio.sleep(8)
        s.shown = len(s.events)
        speak(s, 4, "make the title green", "final")

    s = play(scene, [], then=answer, first=0.1, seconds=4)
    check(s, sentence)
    assert "make the title green" in given(s.model.asked[-1:])
