"""Whether a "no" reaches a verb: surely, perhaps, or not. Where only the model can tell, it decides."""

import asyncio

import pytest
from stage import play

from maximus_server.lines import parse_line
from maximus_server.refusals import Said, is_refused, may_be_refused, negated_verbs, still_refused

REFUSED = [
    # "Don't X and Y" refuses both, unless something says that Y is wanted.
    ("don't close it and delete it", "Delete"),
    ("don't save and close", "Close"),
    ("don't go ahead and delete it", "Delete"),
    ("don't open it and delete it", "Delete"),
    ("don't go in there and just delete it", "Delete"),
    ("don't read it and then delete it", "Delete"),
    ("don't sign it and send it", "Send"),
    ("don't fill it in and submit it", "Submit"),
    ("don't continue and pay", "Pay"),
    ("do not under any circumstances go ahead and delete it", "Delete"),
    ("never go ahead and send it", "Send"),
    ("I don't want you to go ahead and send it", "Send"),
    ("don't let it sleep and install the update", "Install"),
    # These name something. They do not ask for anything.
    ("don't touch the waiting list or delete it", "Delete"),
    ("don't touch the missing files or delete them", "Delete"),
    ("don't open the skipped messages or delete them", "Delete"),
    ("never click the stop button and delete the recording", "Delete"),
    ("don't hit stop or delete", "Delete"),
    ("don't stop sharing or delete anything", "Delete"),
    ("that email is not to be sent", "Send"),
    ("the message is not to be deleted", "Delete"),
    ("this text is not to be sent", "Send"),
    ("I ask that the mail is not to be sent", "Send"),
    ("tell Bob the file is not to be deleted", "Delete"),
    ("save nothing and close it", "Save"),
    ("I'd rather send it than save it", "Save"),
    ("don't touch that stop deleting things", "Delete"),
    ("don't forget I don't want it deleted", "Delete"),
    ("by no means delete it", "Delete"),
    ("delete nothing", "Delete"),
    ("I'd rather you kept it than deleted it", "Delete"),
    ("refrain from any deletion", "Delete"),
    ("on no account send it", "Send"),
    ("in no case delete it", "Delete"),
    ("send none of them", "Send"),
    ("send it to nobody", "Send"),
    ("delete no files", "Delete"),
    ("keep it rather than deleting it", "Delete"),
    ("archive it instead of deleting it", "Delete"),
    ("avoid any deletion", "Delete"),
    ("no deletions please", "Delete"),
    ("nothing should be deleted", "Delete"),
    ("make sure nothing gets deleted", "Delete"),
    ("nobody should send it", "Send"),
    ("I would sooner keep it than delete it", "Delete"),
    ("don't save or close it", "Close"),
    ("don't you dare delete it", "Delete"),
    ("don't go and delete it", "Delete"),
    ("don't under any circumstances, delete it", "Delete"),
    ("don't try to delete it", "Delete"),
    ("don't let it send", "Send"),
    ("don't save, close, or delete it", "Close"),
    ("I'd prefer it if you didn't delete it", "Delete"),
    ("don't, um, delete it", "Delete"),
    ("not a single file may be deleted", "Delete"),
    ("at no point submit it", "Submit"),
    ("without deleting it", "Delete"),
    ("no payment", "Pay"),
    ("neither save nor close it", "Close"),
    ("don't ever send that", "Send"),
    ("stop sending it", "Send"),
    ("don't even think about deleting it", "Delete"),
    ("no more deletions", "Delete"),
]
UNSURE = [
    ("don't avoid deleting it", "Delete"),
    ("under no circumstances forget to send it", "Send"),
    ("no saving, just close it", "Close"),
    ("don't save, just close it", "Close"),
    ("stop asking and close it", "Close"),
    ("make sure you don't forget to send it", "Send"),
    ("don't delay sending it", "Send"),
    ("don't save, just close", "Close"),
    ("don't change anything and send it", "Send"),
    ("don't make it pretty just send it", "Send"),
    ("don't print it and send it instead", "Send"),
    ("without a signature please send it", "Send"),
    ("I have nothing to add send it", "Send"),
    ("don't quit without saving", "Save"),
    ("make sure nobody sees it and delete it", "Delete"),
    ("tell Bob not to send the invoice", "Send"),
    ("wait before you send it add a subject then send it", "Send"),
    ("don't ask me again and delete it", "Delete"),
    ("change nothing, send it", "Send"),
    ("don't skip saving it", "Save"),
    ("don't fail to submit it", "Submit"),
    ("don't put off paying it", "Pay"),
    ("don't leave without saving", "Save"),
    ("don't let me forget to send it", "Send"),
]
WANTED = [
    ("no order was placed, order it", "Order"),
    ("save nothing and close it", "Close"),
    ("I'd rather send it than save it", "Send"),
    ("don't be shy and send it", "Send"),
    ("no need to check, send it", "Send"),
    ("don't hold back, delete it all", "Delete"),
    ("never mind the typo and send it", "Send"),
    ("don't open it, delete it", "Delete"),
    ("I can't wait, buy it", "Buy"),
    ("delete nothing but the last line", "Delete"),
    ("archive it, don't keep it, delete it", "Delete"),
    ("send it, no problem", "Send"),
    ("close it no matter what", "Close"),
    ("there is no payment yet, pay it", "Pay"),
    ("keep it rather than archiving it and send it", "Send"),
]


def step(label):
    return f'click 5 5 button "{label}"'


def reach(words, label):
    action, refused = parse_line(step(label)).action, still_refused([Said(words)])
    return is_refused(action, refused), bool(may_be_refused(action, refused))


@pytest.mark.parametrize(("words", "label"), REFUSED)
def test_a_plain_no_refuses_the_step(words, label):
    assert reach(words, label) == (True, False)


@pytest.mark.parametrize(("words", "label"), UNSURE)
def test_a_step_that_may_be_wanted_is_only_in_doubt(words, label):
    assert reach(words, label) == (False, True)


@pytest.mark.parametrize(("words", "label"), WANTED)
def test_a_step_that_is_asked_for_is_free(words, label):
    assert reach(words, label) == (False, False)


@pytest.mark.parametrize("words", ["shut this window", "close it", "please shut it"])
def test_asking_for_it_ends_the_doubt(words):
    assert reach(f"don't save, just close it. {words}", "Close") == (False, False)


def test_a_doubt_does_not_soften_an_earlier_no():
    assert reach("don't close it. don't save, just close it", "Close") == (True, False)


def test_what_is_certain_stays_certain():
    assert negated_verbs("don't save, just close it") >= {"save", "?close"}


# ---- In a session


def labels(words, answers, **kwargs):
    async def scene(s):
        await s.say(words)

    return play(scene, answers, seconds=20, **kwargs)


def test_the_model_decides_after_it_read_the_words_again():
    s = labels("don't save, just close it", [], then=step("Close") + "\ndone")
    assert s.labels == ["Close"]
    asked = [str(vars(message)) for message in s.model.asked[1].messages]
    assert "The person may have said not to" in asked[-1]


def test_a_step_in_doubt_is_not_sent_if_the_model_drops_it():
    s = labels("don't save, just close", [step("Close") + "\ndone"], then='ask "Shall I close it?"')
    assert s.labels == []


def test_writing_it_twice_in_one_answer_is_no_decision():
    twice = f"{step('Close')}\n{step('Close')}\ndone"
    s = labels("don't save, just close it", [twice], then='ask "Shall I close it?"')
    assert s.labels == []


def test_the_decision_counts_only_in_the_next_answer():
    """Later on, the step may come from a careless answer again."""
    answers = [step("Close"), step("Next"), step("Close") + '\nask "This one?"']
    s = labels("don't save, just close it", answers)
    assert s.labels == ["Next"]


def test_what_was_surely_refused_is_never_the_models_to_decide():
    s = labels("don't save, just close it", [], then=step("Save") + "\ndone")
    assert s.labels == []


def test_new_words_have_to_be_weighed_again():
    async def scene(s):
        await s.say("don't save, just close it")
        await asyncio.sleep(5)
        await s.say("hmm the other window I guess", utterance="u2")

    first = [step("Close") + '\nask "This one?"', step("Close") + '\nask "This one?"']
    s = play(scene, first, then="mode do\n" + step("Close") + '\nask "So?"', seconds=20)
    held = s.session.counters["held_doubtful"]
    assert held == 2


def test_the_next_request_to_close_is_not_blocked():
    async def scene(s):
        await s.say("don't save, just close it")
        await asyncio.sleep(3)
        await s.say("shut this window", utterance="u2")

    s = play(scene, [step("Next") + "\ndone"], then=step("Close") + "\ndone", seconds=20)
    assert s.labels == ["Next", "Close"]
