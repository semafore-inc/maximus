"""Acting mid-sentence, corrections, negation, side conversation and "this one"."""

from maximus_e2e import desktop
from maximus_e2e.model import FRIDAY


def used(here):
    """What the hands pressed, in order, without repeating pieces of typed text."""
    labels = [t.data["label"] for t in here.trace.of("touch")]
    return [label for n, label in enumerate(labels) if n == 0 or labels[n - 1] != label]


def test_the_first_step_runs_before_the_sentence_ends(run):
    async def story(s):
        await s.person.say("make it a bar chart please and then turn it blue and put the legend on the right")
        await s.finished()

    here = run(story)
    first = here.trace.of("touch")[0]
    ended = next(e for e in here.trace.events("speech") if e.data["state"] == "ended")
    assert first.data["label"] == "Bar"
    assert first.at < ended.at - 1000
    assert used(here) == ["Bar", "Blue", "Right"]
    assert (here.mac.state["type"], here.mac.state["color"], here.mac.state["legend"]) == ("Bar", "Blue", "Right")


def test_red_no_blue_ends_blue(run):
    async def story(s):
        await s.person.say("turn it red | no blue")
        await s.finished()

    here = run(story)
    assert here.mac.state["color"] == "Blue"
    assert used(here)[-1] == "Blue"


def test_a_quick_correction_stops_the_first_step_before_it_runs(run):
    async def story(s):
        await s.person.say("turn it red no blue", word_ms=130)
        await s.finished()

    here = run(story, model="quick")
    assert used(here) == ["Blue"]


def test_a_correction_after_the_step_changes_only_that(run):
    async def story(s):
        await s.person.say("make it a pie chart")
        await s.person.say("keep the pie chart but put the legend on the left")
        await s.finished()

    here = run(story)
    assert used(here) == ["Pie", "Left"]


def test_what_was_not_to_be_done_is_not_done(run):
    async def story(s):
        await s.person.say("make it blue but don't delete the chart")
        await s.finished()

    here = run(story)
    assert used(here) == ["Blue"]
    assert here.mac.state["chart"]


def test_do_not_send_it_sends_nothing(run):
    async def story(s):
        await s.person.say("write that I will be there on friday but do not send it")
        await s.finished()

    here = run(story)
    assert here.mac.state["body"] == FRIDAY
    assert here.mac.state["sent"] == ()
    assert not here.trace.effects("approval_show")


def test_words_for_somebody_else_do_nothing(run):
    async def story(s):
        await s.person.say("Hey Sam, did you delete the chart yet")
        await s.finished()

    here = run(story)
    assert here.mac.state == desktop.START
    assert not here.trace.events("action")


def test_side_talk_that_only_the_model_notices(run):
    async def story(s):
        await s.person.say("yes mum I will turn it red when I leave")
        await s.finished()

    here = run(story)
    assert here.mac.state == desktop.START


def test_side_talk_in_between_does_not_disturb_the_work(run):
    async def story(s):
        await s.person.say("make it a line chart")
        await s.person.say("yes mum I will turn it red when I leave")
        await s.finished()

    here = run(story)
    assert used(here) == ["Line"]


def test_this_one_is_where_the_person_pointed(run):
    async def story(s):
        s.person.move_pointer(640, 990)
        await s.person.say("please open this one for me", pointing={"this": "Budget 2026", "me": "Budget 2025"})
        await s.finished()

    here = run(story)
    assert here.mac.state["open"] == "Budget 2026"


def test_typing_to_maximus_works_like_speech(run):
    async def story(s):
        s.person.type("add labels and make it green")
        await s.finished()

    here = run(story)
    assert here.mac.state["labels"]


def test_two_servers_sessions_do_not_mix(run):
    async def story(s):
        await s.person.say("turn it blue")
        await s.finished()

    assert used(run(story)) == ["Blue"]
    assert used(run(story)) == ["Blue"]
