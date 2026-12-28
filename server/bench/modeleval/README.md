# The same cases for every model

`python -m bench.modeleval` asks action models and checking models the same recorded questions and puts the answers
side by side. It is for the question that the review left open: would a small model trained for computer use, a small
model with a stronger one behind it, or a model that hears the person directly make Maximus faster without making it
worse?

> **No real model has been compared with it yet.** Every number in this folder's tests and in `--dry-run` comes from
> models that follow a script.

It differs from the other tests here. `bench run` and `bench.moments` play a whole session against one model, so they
measure the model and the server together, and one early mistake changes everything after it. This one needs no
simulator and no session: each question is a recorded conversation, and each model gets exactly the same ones.

## Try it

From `server/`, with the development packages installed ([how](../../README.md#work-on-it)):

```bash
.venv/bin/python -m bench.modeleval --dry-run
```

That compares two scripted models and both pairs of them, on a clock that jumps ahead. It sends nothing anywhere and
takes a few seconds. With `--out FOLDER` it also writes `report.md` and `report.json`.

The tests:

```bash
.venv/bin/python -m pytest -n 4 bench/tests -k modeleval
```

## Compare real models

1. Copy [`models.example.toml`](models.example.toml) and name the models ([what a file can say](config.py)). A model
   is made by the server's own code (`models/making.py`), from the same model files in `deploy/models/`. So anything
   that the server can talk to can be compared, and it is asked exactly as the server would ask it: thinking, the
   provider, places in pixels or thousandths, the line format as a pattern where the model server can hold it.
2. See what it would send. Without `--yes-spend`, nothing goes to a hosted model:

   ```bash
   .venv/bin/python -m bench.modeleval --models my-models.toml
   ```

   This prints, for each hosted model, how many questions and tokens it would be and, if the file gives prices, about
   how many USD. Then it stops.
3. Give the key and say yes. The key is read as the server reads it, from `MAXIMUS_MODEL_KEY` or
   `MAXIMUS_MODEL_KEY_FILE`, and is never printed or written:

   ```bash
   .venv/bin/python -m bench.modeleval --models my-models.toml --yes-spend --budget 5 --out ~/maximus-modeleval
   ```

   `--budget` is the most to spend in USD, for all models and for all runs with the same `--out`: the server's own
   counting (`spending.py`) keeps it in a file there, and refuses a question that could go over it. If the estimate
   is above the budget, nothing is sent. Use a folder outside of the repository.

`--limit 3` asks only the first three tasks and checks, to see that a model answers at all before the whole set.
A model server on this computer (`provider = "vllm"` with a `127.0.0.1` or `localhost` address) needs no switch and
no budget. One anywhere else counts as hosted.

**The pictures of the cases go to the service.** They are made up, so nothing of a person's is in them.

## What is in the cases

[`cases/v1`](cases/v1) holds 31 requests with 120 questions, and 35 checks. Everything in it is made up.

| From | What |
|---|---|
| [`bench/everyday.py`](../everyday.py), 15 tasks | Typed tasks in which a step comes more than once, or keys belong together |
| [`bench/moments/`](../moments), 11 requests | Spoken requests, word by word: the model is asked while the person still speaks, a request is taken back, a television talks beside it, the person says stop |
| Written for this set, 5 requests | "Where is the save button", "how do I make this a bar chart": only to be shown something. Each is such a request by the server's own rule (`guiding.py`) |
| [`bench/checks.py`](../checks.py), 16 pairs | Before and after a step that worked, failed, hit the neighbour, or only looks as if it had worked |
| The first step of each everyday task, 19 pairs | Once as it worked, and once when another control was hit instead |

A question is what the session would send at that moment: the rules, the pictures, the names of the controls in each
picture (the Accessibility facts), what was heard or typed so far, the earlier answers and what became of them. It
was recorded from the real session, played against the simulator's own model, which is always right. That model's
answer is the accepted one. The export ([`export.py`](export.py)) changed two things: the few bytes that a simulator
sends in place of a picture became a drawn screen ([`screens.py`](screens.py)), and each picture got the names of its
controls, in the place where the session puts them.

The rules at the start of each question are the server's own as they are now (`prompt.py`), not a copy.

[`cases/v2`](cases/v2) was recorded later on the same day, after controls got short references
([`LINE_FORMAT.md`](../../LINE_FORMAT.md#references)). It holds 33 requests with 135 questions, and the same 35 checks: the
simulator had two more requests by then. Its lists give the references, and the accepted answers use them (`click A1`).
An answer with places counts just the same. `v1` has no references, so it cannot show how short the answers get. Ask with
`--cases bench/modeleval/cases/v2`. `v1` stays the default.

**A set never changes.** The report names the set and a mark of its content (`v1`, `baec3c35fed4`), and results from different
sets cannot be compared. A picture that was changed by hand is refused. After the server's way of asking has changed
enough to matter, record a new set under a new name:

```bash
.venv/bin/python -m bench.modeleval.export --out bench/modeleval/cases/v2
```

## What the numbers mean

| Number | Meaning |
|---|---|
| First steps right | Of the tasks: the first step that the model wrote, at the first question that asks for one, was the accepted one |
| Whole tasks right | Every answer on the way held exactly the accepted steps, in order. Strict: a model that writes one step where three were clear gets the task wrong, although nothing bad happened. *Missing steps* shows that apart |
| Wrong steps | Steps on something that was not asked for |
| Duplicate steps | Steps that the model had written before, and that were not asked for again |
| Steps when only asked to show | Steps that change something, for a request only to be shown it. The server holds these back; a model should not write them |
| First piece | From sending a question until the first piece of the answer (time to first token) |
| First whole step | Until the end of the first line that is a step. This is what a person waits for |
| Tokens and USD a task | For all questions of a task. Tokens are the model server's count, or a rough guess marked `~`. USD is what the server's own client counted for a hosted model, or else tokens times the prices in the file |
| Verdicts right | Of the items of all checks: "yes" for what worked, "no" for what did not. "Unsure" is never right |
| "Yes" when it did not | The person would be told "done" wrongly. The worst mistake of a checker |

Two steps are the same if the device would do the same: the same kind, and a place within 30 thousandths of the
accepted one (`judge.py`). The name that a model gives a control is not compared.

Each question goes on from the accepted answers before it, whatever the model said. So every model gets the same
questions, and one mistake costs one question, not the rest of the task.

**What it leaves out.** Times hold the way to the model and back from wherever this runs, one question at a time, with
nothing else going on. Whatever the service remembers of earlier questions makes later ones faster and cheaper, as in
real use. The screens are simple drawings, so a model that fails here would fail on a real screen, but one that passes
here has not shown that it can read a real one: `bench run` and the exam are for that. 26 tasks are few. One task more
or less is 4 points.

## A small model first, and a stronger one behind it

```toml
[[pair]]
fast = "small"
deep = "strong"
rule = "unsure"
```

Both models answer every question anyway, so a pair asks nothing more. The report puts the pair together from their
answers: where the rule says so, the stronger model's answer counts, the person has waited for both, and both are
paid for. Its table shows the small model alone, the pair and the stronger model alone: tasks right, the time to the
first whole step, USD a task, how often the stronger one was asked, and how much of the stronger one's cost was saved.

| Rule | The stronger model is asked when |
|---|---|
| `unsure` | the small one's answer shows doubt by itself: no step and nothing that ends the request or shows something (only `wait`, `ask` or `fail`, or nothing), a line that is not in the format, an answer that was cut off, or a failure. For a check: any verdict is `unsure`. A server could apply this rule as it is |
| `wrong` | the small one's answer is not the accepted one. No server can know that. It is the most that any rule could reach with these two models |

If `unsure` reaches little and `wrong` reaches much, the small model is wrong without knowing it, and a pair needs a
better signal than the answer itself. If both reach little, the stronger model is not stronger on these cases.

The server has no such pair today. This only says whether one would be worth building.

## Models that hear

[`audio.py`](audio.py) is the place for a model that takes sound instead of a transcript. It holds the interface
(`TakesAudio.stream_heard`), a scripted double for tests (`ScriptedAudioModel`) and the steps to add a real one. No
provider is written, and the set has no sound: nobody was recorded.

A question can carry sound, one clip for each sentence up to that moment:

```json
"audio": [{"type": "audio/wav", "file": "3f2a….wav"}]
```

with the file in `pictures/` under the start of its SHA-256, as the pictures are. A model that hears gets every such
question with the words taken out and the clips beside it, and everything else as it is. Cases without sound are left
out for it and counted in the report. The voices of [`bench/speech`](../speech) are computed, so they could be the
sound of a `v2` without recording anybody.

## Which models first: a suggestion

**None of this is a result.** It follows from [CANDIDATES.md](../CANDIDATES.md) and the model files, and
[`models.example.toml`](models.example.toml) holds it.

1. **Qwen4-35B-A3B against DeepSeek-V4.1-Flash, both without thinking.** The review found that a faster action model
   helps most. Of the candidates, the makers' numbers call Qwen4 the fastest and DeepSeek the best with a live screen.
   This run says what the faster one costs in right steps on our own format, and both have a model file that was
   tried behind the hosted service.
2. **The two as a pair**, with both rules. If Qwen4 with DeepSeek behind it comes near DeepSeek alone at much less
   than its time and cost, a fast/deep split is worth building. The two rules show whether Qwen4's own doubt is a
   good enough signal.
3. **The same two as checkers** (`roles = ["check"]`). A check needs no places and little text, so a small model may
   do. The review found that a faster checker saves about a quarter of the waiting. Watch `"Yes" when it did not`.
4. **Inkling-2-Small**, which always thinks a little: what thinking costs in time to the first step.
5. **A model trained for computer use: Holo4-35B-A3B**, against Qwen4, which has the same size. It has no hosted
   service in its file, so it needs a model server of your own.
6. **Models that hear: not yet.** On 24 December 2026 the weights of MiniCPM-o 5.5 were not open, and the published
   live results of the others that take sound were far behind models that read a transcript. When one is worth
   trying, it needs a provider in `audio.py` and a set with sound.

## What a real comparison still needs

- A key for the hosted service, with a limit there that does not reset.
- A budget. The command prints the estimate before it sends anything.
- The prices of the day in the models' file, if the estimate is to be in USD. Without them, only `--budget` holds.
- A choice of models. The list above is a place to begin.
- For Holo4 or any model that no service offers: a machine with a GPU ([GPU_RUN.md](../GPU_RUN.md)).
