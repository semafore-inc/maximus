"""Many made-up sessions in which an erratic model sends messages. See ``test_random_sessions`` for the rest.

``requested`` lets a message out without a question, so in none of them may it go with a step too early, too often, or
without the second answer.
"""

import asyncio
import random

import pytest
from test_random_sessions import LINES, WORDS, Erratic

from maximus_server.models import End
from maximus_server.runtime import Options
from maximus_server.testing.virtual import LATE_S, run_virtual

HI, BYE = 'message "Bob" "hi there"', 'message "Mom" "good night"'
TEXTS = [
    'type field "Message" "Hi there"',
    'type field "Message" "good night"',
    'type field "Message" "hi there\\n"',
]
ASKS = ["tell Bob hi there", "say good night to Mom", "send Bob hi there and tell Mom good night"]


class Messenger(Erratic):
    """The model names messages now and then, whether or not anybody asked for them."""

    def __init__(self, dice):
        self.permits, self.open = [], set()  # what was answered, and the sentences that may go on
        super().__init__(dice, Options(direct_messages=True))
        stream, slow = self.check_model.stream, dice.choice([0.05, 0.4, 1.2, 9])

        async def watched(talk, *, max_tokens):
            if "Which messages" not in talk.messages[0].text:
                async for piece in stream(talk, max_tokens=max_tokens):
                    yield piece
                return
            await asyncio.sleep(slow)
            answer = dice.choice([HI, BYE, f"{HI}\n{BYE}", f"{HI}\n{BYE}", "none"])
            self.permits.append(answer)
            yield answer
            yield End(True)

        self.check_model.stream = watched

    def answer(self, talk):
        usual = super().answer(talk)
        if self.dice.random() < 0.4:
            return usual
        lines = self.dice.choices(
            [HI, BYE, *TEXTS, "key enter", "key enter", *LINES], k=self.dice.randint(1, 5)
        )
        return "\n".join([*lines, usual])

    def on_event(self, topic, data):
        if message := data.get("requested"):
            self.wrong += self.objections(data, message)
        super().on_event(topic, data)

    def objections(self, step, message):
        """What speaks against letting this one out without a question."""
        answer = self.permits[-1] if self.permits else ""
        before = [a for a in self.actions if a.get("requested") == message and a["task"] == step["task"]]
        ended = {r: s.status for r, s in self.session.steps.items()}
        out = [a for a in before if ended.get(a["id"]) not in ("cancelled", "stale", "refused", "denied")]
        checks = {
            "nobody permitted it": message["text"].lower() in answer and message["to"] in answer,
            "they still speak": not self.open & set(self.session.task.utterances),
            "it had gone out": not out,
            "no step that sends": step["kind"] in ("key", "click", "type"),
            "of half a sentence": not step["from_partial"],
        }
        return [why for why, fits in checks.items() if not fits]

    def hear(self, name, text, final):
        self.open = self.open - {name} if final else self.open | {name}
        super().hear(name, text, final)


async def session(seed, *, overlap, breaks):
    dice = random.Random(seed)
    stage = Messenger(dice)
    stage.show()
    await stage.live(overlap=overlap, breaks=breaks, stops=True)
    await asyncio.sleep(900)
    wrong = [*stage.wrong, *stage.runtime.failures, *["left open"] * stage.left_open()]
    stage.runtime.close()
    return wrong, sum("requested" in a for a in stage.actions)


@pytest.mark.parametrize(("overlap", "breaks"), [(0, False), (0.5, False), (0.4, True)])
def test_what_must_hold_for_every_message(monkeypatch, overlap, breaks):
    monkeypatch.setattr("test_random_sessions.WORDS", [*WORDS, *ASKS * 8])
    runs = {
        seed: run_virtual(session(seed, overlap=overlap, breaks=breaks), start=LATE_S) for seed in range(200)
    }
    assert {seed: wrong for seed, (wrong, _) in runs.items() if wrong} == {}
    assert sum(out for _, out in runs.values()) > 4, "too few went out to show anything"
