"""What the words alone tell about the parts of a sentence. In doubt, they tell nothing."""

import pytest

from maximus_server.clear import has_gone_on
from maximus_server.parts import (
    has_new_part,
    is_condition,
    may_change_a_look,
    only_grew,
    only_thanks,
    part_about,
    points_ahead,
    whole_way,
)


@pytest.mark.parametrize(
    ("label", "said", "part"),
    [
        ("Dark", "turn on dark mode then open", "turn on dark mode"),
        ("Larger", "Make the text larger, and then open the settings", "make the text larger"),
        ("Zoom In", "zoom in then go home", "zoom in"),
        ("Bold", "make this bold and also open", "make this bold"),
        ("Larger", "open the settings then make the text larger and click the", "open the settings then make the text larger"),
        ("Dark", "turn on dark mode then make the dark mode icon blue and go to", "turn on dark mode then make the dark mode icon blue"),
    ],
)  # fmt: skip
def test_the_part_ends_at_the_next_and_or_then(label, said, part):
    assert part_about(label, said) == part


@pytest.mark.parametrize(
    ("label", "said"),
    [
        ("Dark", "turn on dark mode"),  # nothing says that it is over
        ("Dark", "open the settings and turn on dark"),
        ("Wi-Fi", "turn on dark mode then open"),  # the name was not said
        ("In", "zoom in then open the notes"),  # a word like "in" proves nothing
        ("", "turn on dark mode then open"),
        ("Dunkel", "mach es dunkel und dann öffne"),  # no other language is known here
        ("Dark", "turn on dark mode and turn it off again"),
        ("Dark", "turn on dark mode and that only at night"),
        ("Dark", "turn on dark mode then open the notes if it is late"),
        ("Dark", "when I say so turn on dark mode then open"),
        ("Larger", "make the text larger and the same once more"),
        ("Dark", "turn on dark mode and then no wait"),
        ("Dark", "turn on dark mode and then stop"),
        ("Dark", "turn on dark mode and show me first"),
        ("Zoom In", "zoom in then go back"),
        ("Notifications", "turn off the notifications and sounds"),
        ("Dark", "turn on dark mode and I said"),
        ("Read", "turn off the read and write"),
        ("Dark", "turn on dark mode and show me the"),
        ("Dark", "turn on dark mode and open notes in Slack"),
    ],
)
def test_in_doubt_there_is_no_such_part(label, said):
    """What follows may speak of the same thing, or say when to do it."""
    assert part_about(label, said) is None


@pytest.mark.parametrize(
    ("after", "order"),
    [
        ("and open the notes", True),
        ("and then please go to the notes", True),
        ("then scroll down and open the release notes please", True),
        ("and show the notes", True),
        ("and show me the notes", False),  # perhaps before it is done
        ("and show me a preview", False),
        ("and write access", False),  # "the read and write access"
        ("and click settings", False),
        ("and launch folder", False),
        ("and open notes tonight", False),
        ("and open", False),  # nobody knows what
        ("and", False),
        ("and open notes disregard the switch", False),
        ("and open notes disregard switch", False),
        ("and open notes strike that", False),
        ("and open notes provided it's night", False),
        ("and open the big blue folder", False),  # too long to be sure
        ("and open the notes in the preview", False),
        ("and replace", False),
        ("and sounds and open the notes", False),
        ("and öffne die Notizen", False),
    ],
)
def test_only_plain_orders_may_follow_once_the_sentence_is_finished(after, order):
    assert (part_about("Dark", f"turn on dark mode {after}", over=True) is not None) is order


def test_the_part_needs_two_words_after_it_like_a_step_that_was_named_again():
    known = {"u1": "turn on dark mode then"}
    assert not has_gone_on({"u1": part_about("Dark", known["u1"])}, known)
    known = {"u1": "turn on dark mode then open"}
    assert has_gone_on({"u1": part_about("Dark", known["u1"])}, known)


@pytest.mark.parametrize(
    "text", ["open it if you can", "once it is there", "do it when I say", "wenn es geht"]
)
def test_a_condition_is_seen(text):
    assert is_condition(text) is (text != "wenn es geht")


def test_a_sentence_only_grew_if_all_that_was_known_is_still_there():
    assert only_grew("turn on", "Turn on, dark")
    assert not only_grew("turn on", "turn on")
    assert not only_grew("turn on", "turn off dark")
    assert not only_grew("", "turn on")


@pytest.mark.parametrize(
    ("known", "now", "kind", "thanks"),
    [
        ("press save", "press save please", "click", True),
        ("press save", "press save, thank you.", "click", True),
        ("press save", "press save thanks Maximus", "key", True),
        ("press save", "press save", "click", False),
        ("press save", "press save you", "click", False),
        ("press save", "press save as", "click", False),
        ("press save", "press save please not", "click", False),
        ("press save", "press safe please", "click", False),  # heard as another word since
        ("type yes", "type yes please", "type", False),  # it may belong to the text
        ("", "please", "click", False),
    ],
)
def test_a_please_at_the_end_changes_no_step(known, now, kind, thanks):
    assert only_thanks(known, now, kind) is thanks


@pytest.mark.parametrize(
    ("words", "may"),
    [
        ("and show me the keyboard page", False),
        ("then tell me what it says", False),
        ("the settings", False),
        ("but show me first", True),
        ("and show me before you go", True),
        ("no wait", True),
        ("show me stop", True),
        ("ask me", True),
    ],
)
def test_show_me_is_no_reason_to_hold_a_step_that_changes_nothing(words, may):
    assert may_change_a_look(words) is may


@pytest.mark.parametrize(
    ("known", "now", "label", "whole"),
    [
        ("open the settings", "open the settings and turn on dark mode", "Settings", True),
        ("open the settings and", "open the settings and turn on dark mode", None, True),
        ("open the settings and", "open the settings and show me the keyboard page", "Settings", True),
        ("open the read", "open the read and write folder", "Read", False),
        ("open the point", "open the point and click settings", "Point", False),
        ("open the park and", "open the park and launch folder", None, False),
        ("please go to the notes then", "please go to the notes then add a line", "Notes", True),
        ("open the settings then show the keyboard", "open the settings then show the keyboard and go home", "Keyboard", True),
        ("open the settings and go to the notes", "open the settings and go to the notes archive", "Notes", False),
        ("open the settings", "open the settings and turn on dark mode", "Dark", False),  # not known yet
        ("open the settings", "open the settings and turn on dark mode", "", False),
        ("open the settings", "open the settings and turn on dark mode if it is late", None, False),
        ("open the black", "open the black and white folder", "Black", False),
        ("open downloads and", "open downloads and or better documents", "Downloads", False),
        ("open the downloads", "open the downloads folder and sort it", "Downloads", False),  # its part went on
        ("open the downloads", "open the downloads folder", None, False),
        ("tick milk and", "tick milk and open bread", "Milk", False),  # no way to somewhere
        ("I looked at this and", "I looked at this and think it is long", None, False),
        ("open the notes and", "open the votes and wait", None, False),
        ("open the notes and", "open the notes and", None, False),
    ],
)  # fmt: skip
def test_a_whole_part_that_leads_somewhere(known, now, label, whole):
    assert whole_way(known, now, label) is whole


@pytest.mark.parametrize(
    ("text", "ahead"),
    [("make this", True), ("close that", True), ("tick these", True), ("open it", False), ("make this bigger", False)],
)  # fmt: skip
def test_this_mostly_points_at_the_next_word(text, ahead):
    assert points_ahead(text) is ahead


@pytest.mark.parametrize(
    ("known", "now", "new"),
    [
        ("", "open the settings and", True),
        ("", "open the settings then", True),
        ("open the", "open the settings and", True),
        ("open the settings", "open the settings and", False),  # it was asked about that already
        ("", "open and", False),
        ("", "open the settings", False),
        ("", "delete the file and", False),  # that is only asked about once all is said
        ("", "do not open the settings and", False),
        ("", "make the text larger and", False),  # one more word, and the first answer is enough
        ("", "make the text larger and open", True),
    ],
)
def test_a_part_that_the_model_was_not_asked_about(known, now, new):
    assert has_new_part(known, now) is new
