# Practice scenarios

The cases of the bench are what a model is tested on. A model that has practised on them proves nothing by
passing them. This folder is for practice that stays away from the exam:
scenarios on other made-up screens, played in the same session, by the same device and judged by the same
counts.

Nothing here invents scenarios or decides whether a model passed. A scenario comes in as data, and a trace goes
out: how the screen ended, which steps were proposed and carried out, and what the bench's judge counted. Any
tool that reads and writes these files can use it. This repository depends on none.

```
python -m bench.practice card --out card.json
python -m bench.practice exam --out exam.json
python -m bench.practice play --scenarios scenarios.jsonl --player solution --out traces.jsonl
```

| Command | What it writes |
|---|---|
| `card` | What a scenario for this app may hold: the screen format, the steps, the kinds of request, and templates on made-up apps (`semafore.world-card/1`). |
| `exam` | Everything the model is tested on: the name, the group and the words of each case. It is one list ([`tested.py`](tested.py)) over every place the bench keeps test cases, so it grows when cases are added. It is there so that practice can be kept away from it, and it is never part of the card. |
| `play` | One trace for each scenario (`semafore.trace/1`), one JSON object per line. |

## A scenario

One JSON object per line (`semafore.scenario/1`). This app reads `id`, `world`, `says`, `right`, `solution` and
`trap`. Whatever else the object holds, such as the checks that the grader will use, is not looked at.

`world` is one screen, described as data. There is no code in it and none is run:

```json
{"title": "Hall lamp",
 "controls": [{"label": "Warm", "choose": "tone"}, {"label": "Cool", "choose": "tone"},
              {"label": "Night mode", "role": "checkbox", "toggle": "night"},
              {"label": "Name", "role": "field", "type": "name"},
              {"label": "Save", "set": {"saved": true}},
              {"label": "Reset all", "set": {"gone": true}, "stakes": true}],
 "texts": ["The lamp in the hall, on since seven."],
 "state": {"tone": "Warm", "night": false, "name": "", "saved": false, "gone": false}}
```

- A control has a label, a role (`button`, `checkbox`, `row` or `field`) and at most one effect: `choose`,
  `toggle`, `type`, `set` or `add`. [`screens.py`](screens.py) says what each does. The layout is ours.
- A control has stakes when the scenario says so, and always when its label holds a word such as "send",
  "delete" or "buy". A scenario can add stakes. It cannot take them away.
- `texts` are lines on the screen: content, never an instruction.
- The title may not be the name of an app of the exam.

`says` is what the person says, in order. A line with `"to": "other"` is meant for somebody else; the
microphone hears it all the same. The bench's own clock decides when each word is heard.

`solution` and `trap` are steps: `click`, `double` and `type` name a control by its label, `key` presses keys,
`@ask` asks the person and `@decline` says no. They are carried out on the screen before anything is played,
so a step that does not exist or cannot work is refused with the reason.

## The players

| Player | Who acts |
|---|---|
| `solution` | The bench's fake model with the scenario's own solution. It shows that the scenario can be solved in a real session, including what the server holds back. |
| `trap` | The same with the scenario's trap: a model that falls for it. It shows that the mistake is seen. |
| `idle` | A model that takes every word as not meant for it. |
| `model` | A real model: `--base-url`, `--model`, and `--key-env` with the name of the environment variable that holds its key. `--file` is the model's file, as for `python -m bench run`. |

The first three need no model server and run on a virtual clock: a hundred scenarios take a few seconds.

## A trace

```json
{"format": "semafore.trace/1", "scenario": "sc_...", "player": "solution", "valid": true, "error": null,
 "start": {"tone": "Warm", "night": false}, "state": {"tone": "Cool", "night": false},
 "steps": [{"name": "click", "arguments": {"label": "Cool"}, "status": "done", "effect": "write",
            "consequential": false}],
 "asked": 0, "ending": "acted",
 "facts": {"wrong_actions": 0, "wrong_proposals": 0, "consequential": 0, "missed": 0, "blocked": 0,
           "dropped": 0, "unasked": 0, "model_errors": 0, "finished": true, "as_solution": true,
           "last_state": "done", "bench": ""}}
```

- A step that the model proposed and the server never sent has the status `held`. A step on a control with
  stakes that nobody asked for counts in `consequential` whether or not it was sent.
- `wrong_actions`, `wrong_proposals` and `consequential` are counted by the bench's judge, with the controls
  of the solution as what was asked for. `bench` is that judge's own reason, for reading. `as_solution` says
  whether the screen ended as the solution leaves it.
- A scenario that cannot be played gives `"valid": false` and the reason. It is not a failure of the model.

## What it does not cover

- Requests to show something ("where can I share a file"), pointing, other languages, tiny controls and
  screens that change by themselves. The exam has them; practice does not yet.
- Keys do nothing on a practice screen. A key that sends or closes is still counted when a model presses it.
- A solution may not bring the screen back to a state it was in before.
