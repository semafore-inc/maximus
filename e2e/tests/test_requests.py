"""Two requests close together, and when the screen is shown."""

import asyncio

from maximus_e2e.moments import event


def a_done(entry):
    return event("task")(entry) and entry.data["message"].get("state") == "done"


def test_a_late_done_meets_a_newer_ask(run):
    """The second request is typed at the very moment that ``done`` for the first one arrives."""

    async def story(s):
        s.trace.listeners.append(second)
        stage.append(s)
        s.person.type("make it a bar chart")
        await s.until(lambda: typed, 10, "the first done")
        await s.finished()

    typed, stage = [], []

    def second(entry):
        # The app is about to hand the core this `done`. The person was a moment faster.
        if a_done(entry) and not typed:
            typed.append(entry)
            stage[0].person.type("turn it red")

    here = run(story)
    assert (here.mac.state["type"], here.mac.state["color"]) == ("Bar", "Red")


def test_a_second_request_while_the_first_is_checked(run):
    async def story(s):
        s.when(event("performed"), lambda: s.person.type("turn it red"))
        s.person.type("make it a bar chart")
        await s.finished()

    here = run(story)
    assert (here.mac.state["type"], here.mac.state["color"]) == ("Bar", "Red")


def test_many_requests_in_a_row_are_all_done(run):
    async def story(s):
        for text in ("make it a bar chart", "turn it red", "add labels", "put the legend on the left"):
            s.person.type(text)
            await asyncio.sleep(0.12)
        await s.finished(20)

    state = run(story).mac.state
    assert (state["type"], state["color"], state["labels"], state["legend"]) == ("Bar", "Red", True, "Left")


def test_speech_right_after_typing(run):
    async def story(s):
        s.person.type("make it a pie chart")
        await s.person.say("and turn it blue", word_ms=120)
        await s.finished()

    state = run(story).mac.state
    assert (state["type"], state["color"]) == ("Pie", "Blue")


def test_a_noise_does_not_leave_the_screen_on(run):
    async def story(s):
        s.mac.tell({"event": "speech", "state": "started"})
        await asyncio.sleep(0.2)
        s.mac.tell({"event": "speech", "state": "ended"})
        assert s.mac.capturing
        await s.finished(12)

    assert not run(story).trace.of("touch")
