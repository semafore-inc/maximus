"""Steps that do not run: the model corrects itself, then the person is asked once, and only then it ends."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m

FIELD = 'click 400 60 field "Search or enter website name"\n'
OPEN = 'open "Safari"\n'


def ends(s, status, reason=None, target=None, picture=True, step=-1):
    """How the device answers a step."""
    name = s.actions[step]["id"]
    s.out.pop(name, None)
    s.session.result(m.Result(s.session.epoch, name, status, s.shown or None, reason, target))
    if picture:
        s.show()


async def answers(s, how, seconds=30):
    """The device answers every step with ``how(action)``: a status, or a status with more."""
    told = 0
    for _ in range(int(seconds / 0.05)):
        await asyncio.sleep(0.05)
        while told < len(s.actions):
            action, told = s.actions[told], told + 1
            if action["kind"] in m.INPUT_KINDS:
                found = how(action)
                ends(s, *((found,) if isinstance(found, str) else found), step=told - 1)


def notes(s):
    return "\n".join(message.text for message in s.model.asked[-1].messages)


def test_the_model_hears_the_real_name_and_goes_on():
    async def scene(s):
        s.obey = False
        s.type("open the news")
        await asyncio.sleep(0.3)
        ends(s, "stale", "target_changed", m.Target('Smart "Search" Field', "text field"))
        await asyncio.sleep(1)
        assert '"Smart \\"Search\\" Field"' in notes(s)
        ends(s, "done")

    s = play(scene, [FIELD, 'click 400 60 field "Smart Search Field"\n'], then="done")
    assert s.states[-1][0] == "done"


def test_steps_that_did_not_run_are_no_failed_attempts():
    """Five names in a row did not fit. Nothing was done wrong, and the sixth one is right."""
    tries = [f'click 400 60 field "Name {n}"\n' for n in range(6)]

    async def scene(s):
        s.obey = False
        s.type("open the news")
        await answers(
            s, lambda a: "done" if a["target"]["label"] == "Name 5" else ("stale", "target_changed")
        )

    s = play(scene, tries, then="done")
    assert s.states[-1][0] == "done"
    assert "asking" not in [state for state, _ in s.states]


def test_the_same_refusal_ends_in_one_clear_question():
    async def scene(s):
        s.obey = False
        s.type("open the news")
        await answers(s, lambda a: ("stale", "target_changed"))

    s = play(scene, then=FIELD)
    assert s.states[-1][0] == "asking"
    assert len(s.actions) == 2  # and the model was told to find another way
    assert s.said == ['I could not click "Search or enter website name". Shall I try something else?']


def test_nothing_but_refusals_with_ever_new_names_ends_too():
    names = iter(range(1000))

    async def scene(s):
        s.obey = False
        s.type("open the news")
        await answers(s, lambda a: ("stale", "target_changed"), seconds=60)

    s = (
        play(scene, [f'click 400 60 field "Name {n}"\n' for n in names if n < 40], seconds=1)
        if names
        else None
    )
    assert s.states[-1][0] == "asking"
    assert len(s.actions) <= 12


def test_a_person_who_uses_another_app_is_asked_and_not_interrupted_again():
    """They went to another app, so the field was gone. Opening the browser again would cover their work."""

    def device(action):
        return ("stale", "target_not_found") if action["kind"] == "type" else "done"

    round_ = OPEN + FIELD + 'type field "Search or enter website name" "news"\n'

    async def scene(s):
        s.obey = False
        s.type("open the news")
        await answers(s, device)
        s.before = [a["kind"] for a in s.actions].count("open_app")
        s.type("yes")
        await asyncio.sleep(2)

    s = play(scene, then=round_)
    assert s.before == 2
    assert s.said[0] == "You are using another app. Shall I go on in Safari?"
    assert [a["kind"] for a in s.actions].count("open_app") > 2


@pytest.mark.parametrize("answer", ["yes try the menu", "try the menu instead"])
def test_failed_steps_lead_to_a_question_then_to_a_reason(answer):
    tries = [OPEN, *(f'click {n}00 60 button "B{n}"\n' for n in range(1, 13))]

    def device(action):
        return "done" if action["kind"] == "open_app" else ("failed", "input_failed")

    async def scene(s):
        s.obey = False
        s.type("show the menu")
        await answers(s, device, seconds=12)
        assert s.states[-1][0] == "asking"
        assert s.said == ['I could not click "B6" in Safari. Shall I try something else?']
        s.type(answer)
        await answers_after(s, device)

    async def answers_after(s, how):
        s.seen = len(s.actions)
        for _ in range(200):
            await asyncio.sleep(0.05)
            for index in range(s.seen, len(s.actions)):
                found = how(s.actions[index])
                ends(s, *((found,) if isinstance(found, str) else found), step=index)
            s.seen = len(s.actions)

    s = play(scene, tries, then='click 9 9 button "B13"\n')
    assert s.states[-1][0] == "failed"
    assert s.said[-1].startswith('I asked to open "Safari", but I could not click "B1')


def test_a_long_task_with_a_wrong_name_in_the_middle():
    """Opens a site from the address bar, finds a chat, types a text and sends it. All of it is made up."""
    answers_ = [
        OPEN + "key cmd+l\n",
        'type field "Search or enter website name" "chat.example"\nkey enter\n',
        'click 100 200 field "Search or start new chat"\n',
        'type field "Search or start new chat" "Mia"\n',
        'click 100 300 row "Mia"\n',
        'click 500 900 field "Type a message"\n',
        'type field "Message to Mia" "hi"\n',
        'click 900 900 button "Send"\n',
    ]
    wrong = {"Search or start new chat", "Type a message"}

    def device(action):
        label = action.get("target", {}).get("label")
        if action["kind"] == "click" and label in wrong:
            wrong.discard(label)
            return ("stale", "target_changed", m.Target("Search", "field"))
        return "done"

    script = [*answers_[:3], answers_[2], *answers_[3:6], *answers_[5:], "done"]

    async def scene(s):
        s.obey = False
        s.type("send a message to Mia saying hi on the chat site")
        await answers(s, device)

    s = play(scene, script, then="done")
    assert s.states[-1][0] == "done"
    assert s.labels.count("Send") == 1
    assert "asking" not in [state for state, _ in s.states]


def test_a_program_that_needs_a_moment_is_not_pressed_twice():
    """ "Add row" takes 1.5 s. After 0.3 s a clock moves on, so the picture is new and shows nothing of the row."""

    async def scene(s):
        s.obey = False
        s.type("add a row")
        await asyncio.sleep(0.2)
        ends(s, "done", picture=False)
        await asyncio.sleep(0.3)
        s.show(b"clock", changed=(960, 0, 40, 20))
        await asyncio.sleep(1.2)
        s.show(b"clock and row", changed=(100, 320, 800, 40))
        s.model._then = "done"

    s = play(scene, then='click 500 300 button "Add row"\n', then_check="unsure a1\nyes goal", seconds=8)
    assert len(s.actions) == 1


def test_the_log_tells_how_steps_ended_and_nothing_private(caplog):
    caplog.set_level("INFO")

    def device(action):
        if action["kind"] == "open_app":
            return "done"
        return ("failed", "Anna's private words") if action["kind"] == "type" else ("failed", "input_failed")

    async def scene(s):
        s.obey = False
        s.type("write secretword to Anna")
        await answers(s, device, seconds=40)
        s.type("secretword again")
        s.seen = 0
        for index in range(len(s.actions) - 1, 60):
            await asyncio.sleep(0.4)
            if index < len(s.actions) and s.actions[index]["id"] in s.out:
                ends(s, *device(s.actions[index]), step=index)

    tries = [
        'open "Safari"\n',
        *(f'type field "To{n}" "secretword"\nkey cmd+{k}\n' for n, k in enumerate("bnmjklp")),
    ]
    s = play(scene, tries, then='type field "Last" "secretword"\n', seconds=60)
    text = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("maximus"))
    assert "open_app, done" in text
    assert "type, failed (other)" in text
    for private in ("secretword", "Anna", "Safari", "To1", "private"):
        assert private not in text
    assert s.said
