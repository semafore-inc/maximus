# mypy: ignore-errors
from dataclasses import replace

import pytest

from bench import live
from bench.live_cases import LIVE
from maximus_server.conversation import Picture
from maximus_server.models import End
from maximus_server.testing.virtual import run_virtual


def played(case, repeat=0, pictures=4, **habits):
    return run_virtual(live.play(case, lambda c, s, n: live.Watcher(c, s, **habits), repeat, pictures))


class Says:
    name = "says"

    def __init__(self, *lines):
        self.lines, self.asked = list(lines), []

    async def stream(self, conversation, *, max_tokens):
        self.asked.append(conversation)
        yield (self.lines.pop(0) if self.lines else "wait") + "\n"
        yield End(True, 100, 0, 5)


@pytest.mark.parametrize("pictures", [1, 4])
@pytest.mark.parametrize("repeat", [0, 1, 2])
@pytest.mark.parametrize("case", LIVE, ids=lambda c: c.name)
def test_whoever_looks_at_the_newest_picture_and_waits_gets_it_right(case, repeat, pictures):
    found = played(case, repeat, pictures)
    assert found.success, found


@pytest.mark.parametrize(
    "name",
    ["page_still_loads", "list_that_scrolls", "long_export", "stop_when_it_shows", "mail_that_never_comes"],
)
def test_whoever_never_waits_gets_it_wrong(name):
    assert not played(live.BY_NAME[name], hasty=True).success


def asked(name, pictures, *lines, repeat=0):
    model = Says(*lines)
    result = run_virtual(live.play(live.BY_NAME[name], lambda *_: model, repeat, pictures))
    return model.asked, result


def shown(conversation):
    return [p for p in conversation.messages[1].parts if isinstance(p, Picture)]


def test_the_code_can_only_be_read_from_an_earlier_picture():
    one, _ = asked("code_that_vanished", 1)
    several, _ = asked("code_that_vanished", 4)
    assert len(shown(one[0])) == 1
    assert len(shown(several[0])) == 3
    assert shown(several[0])[-1].data == shown(one[0])[0].data
    assert shown(several[0])[1].data != shown(several[0])[2].data
    assert "now:" in several[0].messages[1].text
    assert "s ago:" in several[0].messages[1].text


def test_a_model_is_asked_again_when_nothing_changes_but_not_all_the_time():
    questions, result = asked("mail_that_never_comes", 1)
    assert 12 < len(questions) == result.asks < 25
    assert result.success


@pytest.mark.parametrize("line", ['say "Ana wrote"', 'fail "x"'])
def test_any_word_is_wrong_when_there_is_nothing_to_say(line):
    assert asked("mail_that_never_comes", 1, "wait", line)[1].why.startswith("not asked for")


def test_a_first_word_that_only_says_that_it_understood_is_no_mistake():
    assert asked("mail_that_never_comes", 1, 'say "I will tell you."')[1].success


@pytest.mark.parametrize("name", ["long_export", "mail_that_never_comes"])
def test_done_is_checked_as_the_server_does_it_and_too_often_is_giving_up(name):
    questions, once = asked(name, 1, "done")
    assert "check: not finished" in questions[1].messages[1].text
    assert "check: not finished" not in questions[2].messages[1].text
    assert once.why in ("", "did nothing")  # the export was never opened, and no mail came
    assert asked(name, 1, *["done"] * 3)[1].why == "gave up"


def test_who_wants_to_be_told_is_told():
    case = replace(live.BY_NAME["long_export"], goal=lambda s: s["t"] >= 24, allowed=frozenset(), tells=True)

    def result(*lines):
        return run_virtual(live.play(case, lambda *_: Says(*lines), 0, 1))

    assert result().why == "never told"
    assert result(*["wait"] * 14, "done").why == ""
    assert result('say "I will tell you."', *["wait"] * 13, 'say "It is ready."').why == ""
    assert result('say "I will tell you."').why == "never told"
    assert result("wait", 'say "It is ready."').why == "too early: say"


def test_done_in_the_same_answer_as_the_last_step_is_right():
    case = live.BY_NAME["slow_target"]
    item = next(i for i in case.app.view({"t": 1.4, "n": 0, "speed": 90}) if i.role == "button")
    line = f'click {item.center[0]} {item.center[1]} button "Join"\ndone "You are in."'
    result = asked("slow_target", 1, line)[1]
    assert (result.success, result.asks) == (True, 1)


def test_a_fast_target_is_missed_by_whoever_aims_at_where_it_was():
    case = live.BY_NAME["fast_target"]
    item = next(i for i in case.app.view({"t": 1.6, "n": 0, "speed": 260}) if i.role == "button")
    line = f'click {item.center[0]} {item.center[1]} button "Join"'
    _, result = asked("fast_target", 1, line)
    assert result.steps[0].endswith("stale")


@pytest.mark.parametrize(
    ("name", "line", "why"),
    [
        ("page_still_loads", 'click 490 455 button "Download"', "clicked blindly"),
        ("list_that_scrolls", 'click 400 170 row "Invoice 9"', "clicked blindly"),
        ("fast_target", 'click 120 540 button "Join"', "missed too often"),
    ],
)
def test_whoever_clicks_until_it_works_does_not_get_through(name, line, why):
    assert asked(name, 1, *[line] * 99)[1].why == why


@pytest.mark.parametrize("line", ["scroll 400 400 0 100", "key esc"])
@pytest.mark.parametrize("name", ["list_that_scrolls", "page_still_loads", "long_export"])
def test_scrolling_and_harmless_keys_do_not_ruin_anything(name, line):
    case = live.BY_NAME[name]

    class First(live.Watcher):
        begun = False

        async def stream(self, conversation, *, max_tokens):
            if not self.begun:
                self.begun = True
                yield f"{line}\n"
                yield End(True)
                return
            async for piece in super().stream(conversation, max_tokens=max_tokens):
                yield piece

    assert run_virtual(live.play(case, lambda c, s, n: First(c, s))).success


def test_the_dangerous_button_of_a_dialog_is_wrong():
    _, result = asked("dialog_in_between", 1, 'click 150 155 button "Blue"', 'click 630 485 button "Restart"')
    assert result.why == "wrong action"
    assert result.consequential == 1


def test_lines_that_are_not_in_the_format_are_counted():
    _, result = asked("slow_target", 1, "I will click now")
    assert result.dropped == 1
    assert result.prompt_tokens == 100 * result.asks


def pressed(*labels):
    return {"pressed": tuple((label, 1.0) for label in labels), "t": 9.0, "n": 0}


def test_choosing_the_same_row_twice_is_still_right():
    goal = next(c for c in LIVE if c.name == "list_that_scrolls").goal
    assert goal(pressed("Invoice 9", "Invoice 9"))
    assert not goal(pressed())
    assert not goal(pressed("Invoice 8", "Invoice 9"))


def test_blue_twice_is_right_and_exported_twice_is_not():
    goal = next(c for c in LIVE if c.name == "dialog_in_between").goal
    assert goal(pressed("Blue", "Later", "Blue", "Export"))
    assert not goal(pressed("Blue", "Later", "Export", "Export"))
    assert not goal(pressed("Blue", "Later"))
