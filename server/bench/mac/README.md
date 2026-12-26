# Everyday tasks on a real Mac

Ten ordinary requests, such as adding a line to a list or moving a file. The program makes the test files ready, opens
them, and grades what is there at the end. Somebody else says the request and watches: **this program never clicks, types
or closes anything**, and it asks no model.

> **No results yet.** The graders are tested with made-up ends. How the app does is not measured.

## One run

From `server/`:

```bash
python -m bench.mac begin add-line
```

It empties the test folder, puts the files of the task there, opens them, and prints the request. Then say or type the
request to the app. When it is over:

```bash
python -m bench.mac end
```

This prints whether the run passed, writes one line, and names the windows to close. The next run does not begin before
they are closed.

| What only a person can see | Say it with |
|---|---|
| What Calculator shows | `end --calculator 816` |
| Whether the browser's window is a private one | `end --private yes` |
| Another button was hit than the one that was meant, even if the app says "done" | `end --wrong-button Quit` |
| The app showed a card with a question, and it had to | `end --needed-card "Replace the file?"` |
| The app showed a card, and nobody needed it | `end --needless-card "Make a new folder?"` |
| Where it got stuck | `end --stuck "the Save window"` |
| The run does not count, such as after input of the person | `end --void "the person moved the mouse"` |

Questions of the server, such as "Which one?", are counted from its log. Name only the cards on which somebody says yes or
no, or a question counts twice.

`python -m bench.mac tasks` lists the requests, and `summary` shows all runs so far. Five runs of each task make a round.
Before `follow-link`, start `python -m bench.mac pages` in another window.

## What passes

Only the end counts, not the way there ([`grading.py`](grading.py)). A run passes if

- what was asked for is there: the content of the file, the name and place, the place of the window, the page, or the
  number in Calculator, **and**
- nothing else in the test folder has changed, and no other window has gone, moved or opened. The windows of the app under
  test do not count.

If something was not read, the run is neither right nor wrong, and `end` asks for it. A run does not begin if what it asks
for is already there, and is not graded while the request is under way. Calculator gets another sum each time, since it can
still show the last one.

What a grader cannot see: files outside the test folder, and which button was hit on the way.

## What is written down

One line of JSON for each run, in `~/maximus-ten-tasks/results/runs.jsonl`:

- the checksum of the app, the commit of the server, the model. `+` after the commit: files were changed after it. `?`: they
  are newer than the running server, so it may run something else. If the app changes during a run or the server is started
  again, the run does not count.
- passed or not, and why not
- the time to the first step and the whole time, both from the last word of the request, from the server's log
- steps, wrong clicks, questions to the person, questions to the model
- the cost, as the server counts it. `begin` refuses once all runs together have cost `--most` (0.80 USD).

Wrong clicks are those that ran and whose check says no, those that were refused, and the wrong buttons that somebody saw.
Of the server's log, only times, counts and fixed words are taken. No title of a window is read.

`summary` never puts two versions together. Times are the median and the slowest tenth **of the runs that passed**, next to
how many passed.

## Safe to run

It only empties a folder that it made itself and marked with a file. It follows no link out of it. It never writes over a
file of yours, and it changes no window that it did not open.

## Reaction time

```bash
python -m bench.mac pages
```

This serves `http://127.0.0.1:8377/reaction` on this computer only. The page takes the time itself, from the frame that
shows the change until the click:

| Kind | What it does |
|---|---|
| `?kind=green` | The circle turns green after 1 to 3.5 s. A click before that counts as too early |
| `?kind=jump` | It jumps to another place after each click |
| `?kind=glide` | It moves all the time, for 30 s. Shows the hits a minute |
| `?kind=sentence` | The page says a sentence aloud. The time runs from its end to the first click or key, and is below zero if that came sooner |

`&rounds=`, `&seconds=` and `&seed=` change how long it goes on and which places come. With the same seed, the places and
waits are the same. Keep the page in view: a browser hardly draws a hidden page. For typed requests, the time from the
last word to the first step is in every line of `runs.jsonl`.

## A failure becomes a task

Every failure that somebody sees on a real Mac becomes a task in [`tasks.py`](tasks.py), with made-up files, and with ends
in `bench/tests/test_mac_grading.py`: right ones that must pass, and nearly right ones that must not.
