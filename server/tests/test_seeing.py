from maximus_server.messages import Pointer, Word
from maximus_server.seeing import Frame, Frames, PointerTrail, Reference, what_was_meant


def frame(number, at, data=b"x"):
    return Frame(number, at, 1, "image/png", data)


def test_a_picture_never_shows_its_content_when_printed():
    assert "secret" not in repr(frame(1, 0, b"secret"))


def test_frames_keep_only_a_few_and_only_in_memory():
    frames = Frames(keep=3)
    for n in range(1, 6):
        frames.add(frame(n, n * 100))
    assert frames.latest.number == 5
    assert frames.get(1) is None
    assert frames.get(3).number == 3
    assert frames.arrivals == 5


def test_a_picture_that_is_needed_is_kept():
    frames = Frames(keep=2)
    frames.add(frame(1, 100))
    frames.keep_for_check({1})
    for n in range(2, 6):
        frames.add(frame(n, n * 100))
    assert frames.get(1).number == 1
    frames.keep_for_check(set())
    frames.add(frame(6, 600))
    assert frames.get(1) is None


def test_the_picture_on_screen_at_a_moment():
    frames = Frames()
    frames.add(frame(1, 100))
    frames.add(frame(2, 200))
    assert frames.at(199).number == 1
    assert frames.at(200).number == 2
    assert frames.at(50) is None


def test_this_one_means_what_was_pointed_at_when_the_word_was_spoken():
    frames, trail = Frames(), PointerTrail()
    frames.add(frame(1, 0))
    trail.add(Pointer(1, 1000, 1, 200, 300))
    frames.add(frame(2, 1500))
    trail.add(Pointer(1, 2000, 1, 900, 900))  # the pointer moved on before the sentence ended
    words = (Word("make", 900), Word("this", 1100), Word("one", 1200), Word("blue", 2100))
    assert what_was_meant(words, frames, trail) == [Reference(1, "this", 1, 200, 300)]


def test_two_references_in_one_sentence():
    frames, trail = Frames(), PointerTrail()
    frames.add(frame(1, 0))
    trail.add(Pointer(1, 100, 1, 10, 10))
    trail.add(Pointer(1, 900, 1, 800, 800))
    words = (Word("move", 50), Word("this", 200), Word("over"), Word("there", 1000))
    assert [(r.x, r.y) for r in what_was_meant(words, frames, trail)] == [(10, 10), (800, 800)]


def test_without_times_or_pointer_nothing_is_claimed():
    frames, trail = Frames(), PointerTrail()
    assert what_was_meant((Word("this", 10),), frames, trail) == []
    trail.add(Pointer(1, 100, 1, 10, 10))
    assert what_was_meant((Word("this"),), frames, trail) == []
    assert what_was_meant((Word("this", 5000),), frames, trail) == []  # no picture then


def test_a_pointer_on_another_display_is_matched_to_that_display():
    frames, trail = Frames(), PointerTrail()
    frames.add(frame(1, 0))
    trail.add(Pointer(1, 100, 2, 10, 10))
    assert what_was_meant((Word("this", 200),), frames, trail) == []
