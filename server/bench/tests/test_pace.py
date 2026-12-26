# mypy: ignore-errors
"""The speed probe against a made-up service. Nothing here goes over a network."""

import json

import httpx
import pytest

from bench import pace
from bench.hosted import Purse, Stopped
from maximus_server.conversation import Picture
from maximus_server.models.places import size_of

KEY = "a-key-nobody-may-see"


class Made:
    def __init__(self, status=200, cost=0.001):
        self.status, self.cost, self.asked = status, cost, []

    def __call__(self, request):
        if request.url.path.endswith("/models"):
            about = {
                "id": pace.MODEL,
                "architecture": {"input_modalities": ["image"]},
                "reasoning": {"mandatory": True, "supported_efforts": ["high", "minimal"]},
            }
            return httpx.Response(200, json={"data": [about]})
        if request.url.path.endswith("/endpoints"):
            price = {"prompt": "0.0000003", "completion": "0.000001"}
            return httpx.Response(
                200, json={"data": {"endpoints": [{"tag": t, "pricing": price} for t in ("p", "q")]}}
            )
        body = json.loads(request.content)
        self.asked.append(body)
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"code": self.status}})
        events = [
            {"choices": [{"delta": {"reasoning": "hm"}}]},
            {"choices": [{"delta": {"content": "click 1 2 "}}]},
            {"choices": [{"delta": {"content": 'button "A"\ndone'}}]},
            {
                "choices": [{"delta": {}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 1000,
                    "completion_tokens": 20,
                    "cost": self.cost,
                    "prompt_tokens_details": {"cached_tokens": 600},
                    "completion_tokens_details": {"reasoning_tokens": 9},
                },
            },
        ]
        return httpx.Response(
            200,
            content=": wait\n\n" + "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n",
        )


def probe(tmp_path, made, ways, limit=1.0, **more):
    purse = Purse(limit, tmp_path / "purse.json")
    service = pace.Live(KEY, purse, transport=httpx.MockTransport(made))
    kept = []
    pace.play(service, ways, kept.append, **more)
    return kept, purse


def pictures(body):
    return sum(
        p["type"] == "image_url"
        for m in body["messages"]
        for p in (m["content"] if isinstance(m["content"], list) else ())
    )


def test_every_way_plays_the_same_tasks_and_differs_in_its_pictures(tmp_path):
    made = Made()
    ways = (pace.Way("all", "p"), pace.Way("newest", "p", newest=1))
    kept, purse = probe(tmp_path, made, ways, tasks=1, steps=5)
    by = {w.name: [a for a, r in zip(made.asked, kept, strict=True) if r.way == w.name] for w in ways}
    assert [pictures(b) for b in by["all"]] == [1, 2, 3, 4, 5]
    assert [pictures(b) for b in by["newest"]] == [1, 2, 2, 2, 2]
    assert [r.target for r in kept if r.way == "all"] == [r.target for r in kept if r.way == "newest"]
    assert purse.spent == pytest.approx(0.01)


def test_what_is_kept_of_an_answer(tmp_path):
    kept, _ = probe(tmp_path, Made(), (pace.Way("all", "p"),), tasks=1, steps=1)
    one = kept[0]
    assert (one.read, one.known, one.thought, one.cost, one.step, one.error) == (1000, 600, 9, 0.001, 1, "")
    assert 0 <= one.first_ms <= one.line_ms <= one.end_ms
    assert one.hit is False
    assert one.text.endswith("done")


def test_no_question_without_room_in_the_purse(tmp_path):
    with pytest.raises(Stopped):
        probe(tmp_path, Made(), (pace.Way("all", "p"),), limit=0.0005, tasks=1, steps=1)


def test_a_refusal_is_a_result_and_the_other_ways_go_on(tmp_path):
    kept, _ = probe(tmp_path, Made(status=404), (pace.Way("all", "p"), pace.Way("b", "q")), tasks=1, steps=3)
    assert [r.error for r in kept] == ["404", "404"]  # once for each way, and then no more of it


def test_only_providers_that_keep_nothing_are_asked(tmp_path):
    made = Made()
    probe(tmp_path, made, (pace.Way("all", "p"),), tasks=1, steps=1)
    assert made.asked[0]["provider"] == {
        "only": ["p"],
        "allow_fallbacks": False,
        "require_parameters": True,
        "data_collection": "deny",
        "zdr": True,
    }
    assert made.asked[0]["reasoning"] == {"effort": "minimal"}


def test_the_tasks_ask_for_controls_that_are_on_their_screens():
    for task in pace.made_up(6, 14, "x"):
        assert len({t.name for t, _ in task}) == 14
        # A Mac's screen does not change its size in the middle of a task.
        assert len({size_of(p.data) for _, question in task for p in question if isinstance(p, Picture)}) == 1
        for target, question in task:
            assert any(isinstance(p, Picture) for p in question)
            assert target.item in target.app.view(target.state)


def test_the_model_is_told_the_names_of_the_controls_as_by_the_app(tmp_path):
    made = Made()
    kept, _ = probe(tmp_path, made, (pace.Way("newest", "p", newest=1),), tasks=1, steps=3)
    said = json.dumps([m["content"] for m in made.asked[-1]["messages"]])
    assert kept[-1].target.split("/")[-1] in said
    assert "controls in picture 3" in said
    assert "controls in picture 2" not in said


def test_the_table_has_a_line_for_each_way(tmp_path):
    kept, _ = probe(
        tmp_path, Made(), (pace.Way("all", "p"), pace.Way("newest", "p", newest=1)), tasks=1, steps=3
    )
    table = pace.table(kept)
    assert table.count("\n| all") == 1
    assert table.count("\n| newest") == 1


def test_a_way_is_read_from_the_command_line():
    assert pace.way_from("a=p") == pace.Way("a", "p")
    ordered = pace.way_from("a=p,newest=1,most=5,first=no,width=960")
    assert ordered == pace.Way("a", "p", 1, first=False, most=5, width=960)


@pytest.mark.parametrize(("used", "allowed"), [(3.0, True), (4.5, False), (5.1, False), (None, False)])
def test_a_test_never_empties_the_account_that_others_use(tmp_path, used, allowed):
    def service(request):
        assert request.url.path.endswith("/credits")
        return httpx.Response(200, json={"data": {"total_credits": 5, "total_usage": used}})

    live = pace.Live(KEY, Purse(1, tmp_path / "purse.json"), transport=httpx.MockTransport(service))
    if allowed:
        live.leave(1.0, limit=0.5)
    else:
        with pytest.raises(Stopped, match="account"):
            live.leave(1.0, limit=0.5)
