"""Made-up sessions in which no step may run more often than the task needs it, whatever is said meanwhile.

The model is right but goes only by its newest picture, so it writes a step again as long as it does not see it.
Everything else is drawn: how long it thinks, when a step shows and where, a clock, what changes besides, and what
somebody says.
"""

import asyncio
import random

import pytest
from stage import Stage

from maximus_server.testing.virtual import run_virtual

STEPS = {
    'click 500 900 button "Send"': (450, 850, 100, 100),
    'click 100 100 tab "View"': (0, 0, 1000, 1000),
    'click 300 500 button "Open"': (250, 400, 400, 600),
    'click 700 300 button "Add row"': (100, 280, 700, 60),
    "key enter": (100, 600, 300, 60),
    "key cmd+z": (400, 400, 60, 60),
}
CLOCK = (960, 0, 30, 10)
#: What the core calls serious. All others may run once more if the model sees something new and wants it.
SERIOUS = {"Send", "enter"}
#: What may change right after a step without being its effect: the button, a bar, the whole window, something else.
EARLY = [None, None, (450, 860, 100, 80), (0, 860, 1000, 80), (0, 0, 1000, 1000), (700, 100, 200, 200)]
#: Nothing here takes back, stops or limits what was asked for.
SAID = ["um", "uh", "hm", "well", "quickly", "please", "and then look at the weather", "it is late today"]


class Picky(Stage):
    """A stage with a plan. Each picture says which of its steps have shown so far."""

    def __init__(self, dice):
        self.dice, self.known = dice, dice.random() < 0.6  # whether the device says what part is new
        self.plan = [dice.choice(list(STEPS)) for _ in range(dice.randint(1, 4))]
        if dice.random() < 0.3:
            self.plan = [*self.plan, *[self.plan[-1]] * dice.randint(1, 2)]
        self.did, self.seen = {}, []
        self.slow = dice.choice([0.05, 0.2, 0.4, 0.8, 1.6, 4])
        self.at_once = dice.choice([1, 1, 2, 3])
        more = random.Random(dice.random())
        self.early = more.choice(EARLY)
        self.says = more.random() < 0.6  # whether the core says which steps are serious
        super().__init__(then=self.answer, then_check=self.judge, first=self.slow)

    def showed(self, call):
        pictures = [part.data for one in call.messages for part in one.parts if hasattr(part, "data")]
        return pictures[-1].decode().split()[0] if pictures else "-"

    def answer(self, call):
        shown = self.showed(call)
        left = [line for n, line in enumerate(self.plan) if str(n) not in shown]
        lines = list(dict.fromkeys(left[: self.at_once]))
        return "\n".join(lines) or "done"

    def judge(self, call):
        shown, lines = self.showed(call), call.messages[-1].text.splitlines()
        steps = {step.short: self.did[name] for name, step in self.session.steps.items() if name in self.did}
        answers = []
        for label in (line[4:] for line in lines if line.startswith("___ ")):
            if label == "goal":
                answers.append(f"{'yes' if len(shown) > len(self.plan) else 'no'} goal")
            else:
                sees = str(steps.get(label, "?")) in shown and self.dice.random() < 0.7
                answers.append(f"{'yes' if sees else 'unsure'} {label}")
        return "\n".join(answers)

    def look(self, place):
        data = f"-{''.join(sorted(self.seen))} {self.dice.random()}".encode()
        self.show(data, changed=place if self.known else None)

    def on_event(self, topic, data):
        super().on_event(topic, data)
        if data.get("kind") in ("click", "key"):
            asyncio.get_running_loop().call_later(self.dice.choice([0.03, 0.1, 0.4]), self.does, data)

    def does(self, data):
        if data["id"] not in self.out:
            return
        wanted = [
            n for n, line in enumerate(self.plan) if named(line) == went(data) and n not in self.did.values()
        ]
        number = wanted[0] if wanted else -1  # a step that nobody wants any more shows nothing new
        self.did = {**self.did, data["id"]: number}
        self.finish(data["id"], picture=False, serious=went(data) in SERIOUS if self.says else None)
        if self.early is not None:
            asyncio.get_running_loop().call_later(0.1, self.look, self.early)
        if wanted:
            shows = self.dice.choice([0.1, 0.3, 0.5, 0.9, 1.5, 2.4])
            asyncio.get_running_loop().call_later(shows, self.effect, number, STEPS[self.plan[number]])

    def effect(self, number, place):
        self.seen = [*self.seen, str(number)]
        self.look(place)

    async def ticks(self, every):
        while True:
            await asyncio.sleep(every)
            self.look(CLOCK)

    async def chatter(self):
        """Something is said right after a step now and then, or at any other time."""
        for number in range(self.dice.randint(0, 6)):
            before = len(self.did)
            for _ in range(self.dice.choice([0, 0, 40, 200])):
                if len(self.did) > before:
                    break
                await asyncio.sleep(0.02)
            await asyncio.sleep(self.dice.choice([0, 0.05, 0.3, 1]))
            await self.say(
                self.dice.choice(SAID), utterance=f"more{number}", final=self.dice.random() < 0.8, gap=0
            )


def named(line):
    return line.split('"')[1] if '"' in line else line.split()[1]


def went(action):
    return action["target"]["label"] if action["kind"] == "click" else "+".join(action["keys"])


async def session(seed):
    dice = random.Random(seed)
    stage = Picky(dice)
    stage.obey = False
    stage.look(None)
    clock = asyncio.create_task(stage.ticks(dice.choice([0.3, 1]))) if dice.random() < 0.6 else None
    await stage.say("do what I need", gap=0.1)
    await stage.chatter()
    await asyncio.sleep(60)
    if clock is not None:
        clock.cancel()
    await asyncio.sleep(5)
    stage.runtime.close()
    ran = [went(a) for a in stage.actions if a["id"] in stage.did]
    plan = [named(line) for line in stage.plan]
    counts = SERIOUS if stage.says else set(ran)
    asks = any(plan.count(one) > 1 for one in SERIOUS)  # nobody is there to say yes to the second one
    twice = any(ran.count(one) > plan.count(one) for one in counts)
    return [f"{ran} for {plan}"] * twice + stage.runtime.failures, ran == plan or asks


@pytest.mark.parametrize("part", range(4))
def test_no_step_runs_more_often_than_it_is_wanted(part):
    ended = {seed: run_virtual(session(seed)) for seed in range(part * 250, part * 250 + 250)}
    assert {seed: wrong for seed, (wrong, _) in ended.items() if wrong} == {}
    assert sum(whole for _, whole in ended.values()) > 175  # and the work gets done
