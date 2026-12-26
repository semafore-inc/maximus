# mypy: ignore-errors
"""Read it on one screen, write it on another. Nothing here goes over a network."""

import pytest

from bench import carry
from maximus_server.conversation import Picture


def script(*answers):
    left, asked = list(answers), []

    def ask(talk):
        asked.append(talk)
        return {"text": left.pop(0) if left else "wait", "line_ms": 100.0, "end_ms": 200.0, "cost": 0.001}

    return ask, asked


def way_through(errand, price, phone):
    """What a good model does, one screen after another."""
    return (
        'click 300 85 tab "Orders"',
        'click 500 85 tab "People"',
        'click 700 85 tab "Form"',
        f'type field "Price" "{price}"\ntype field "Phone" "{phone}"\ndone',
    )


@pytest.mark.parametrize("errand", carry.ERRANDS, ids=lambda e: e.thing)
def test_the_right_values_are_right_and_others_are_not(errand):
    ask, asked = script(*way_through(errand, errand.price, errand.phone))
    good = carry.run(errand, ask, remembers=False, mark="m")
    assert (good.right, good.questions, good.ms) == (True, 4, 800.0)
    assert len(asked) == 4
    bad = carry.run(errand, script(*way_through(errand, "9.99", errand.phone))[0], remembers=False, mark="m")
    assert bad.right is False


def test_the_values_are_only_on_their_own_screens():
    errand = carry.ERRANDS[0]
    ask, asked = script(*way_through(errand, errand.price, errand.phone))
    carry.run(errand, ask, remembers=False, mark="m")
    said = "\n".join(m.text for m in asked[-1].messages)
    assert errand.price not in said
    assert errand.phone not in said
    assert (
        sum(isinstance(p, Picture) for m in asked[-1].messages for p in m.parts) == 4
    )  # the caller keeps all


def test_what_the_model_wants_to_remember_stays_and_is_no_step():
    errand = carry.ERRANDS[0]
    first, *rest = way_through(errand, errand.price, errand.phone)
    ask, asked = script(first, f'remember "price {errand.price}"\n{rest[0]}', *rest[1:])
    found = carry.run(errand, ask, remembers=True, mark="m")
    assert found.right
    assert "remember" in asked[0].messages[0].text
    assert f'remember "price {errand.price}"' in "\n".join(m.text for m in asked[-1].messages)


def test_it_ends_when_the_model_gives_up_or_goes_round_in_circles():
    errand = carry.ERRANDS[0]
    assert carry.run(errand, script('fail "no"')[0], remembers=False, mark="m").questions == 1
    round_and_round = carry.run(
        errand, script(*['click 300 85 tab "Orders"'] * 99)[0], remembers=False, mark="m"
    )
    assert round_and_round.questions == carry.MOST


def test_a_refused_question_is_asked_again_and_a_fault_is_told():
    errand, rests = carry.ERRANDS[0], []
    refused = {"error": "429"}

    def service(*answers):
        left = list(answers)
        return lambda talk: left.pop(0)

    good = {"text": "wait", "end_ms": 5.0}
    assert carry.patient(service(refused, refused, good), rest=rests.append)(None) == good
    assert rests == [2, 4]
    assert carry.patient(service(*[refused] * 9), rest=rests.append)(None) == refused
    found = carry.run(errand, lambda _: refused, remembers=False, mark="m")
    assert (found.error, found.right) == ("429", False)


def test_done_too_soon_goes_on_as_the_check_of_the_server_would():
    errand = carry.ERRANDS[0]
    first, *rest = way_through(errand, errand.price, errand.phone)
    ask, asked = script(first + '\ndone "Opening Orders."', *rest)
    assert carry.run(errand, ask, remembers=False, mark="m").right
    assert "check: not finished" in asked[1].messages[-1].text
