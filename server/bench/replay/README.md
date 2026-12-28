# What went wrong, and does it get better?

Two tools. Neither asks a real model, and neither costs anything. From `server/`, with `export PYTHONPATH=src:.`:

## Read a log

```bash
python3 -m bench.replay read server.log --from 23:38:02 --to 23:50:00
```

For each request and for all together: how it ended, how many answers led to nothing and why, what the device did,
which steps ran again, and where the time went. What the log does not say is called `unknown` or `unexplained`.
`--words` adds every line in order. **That shows words of the person and names from the screen, so keep it on your
computer.** The server has to run with `MAXIMUS_LOG_TEXT=yes`, and each line needs a time: see
[`stamp.py`](../realtasks/stamp.py).

## Play made-up tasks

```bash
python3 -m bench.replay play
```

29 tasks, ten times each, in a few seconds. The model knows the right step, and errs as the real ones did: it writes
lines in wrong forms, repeats what shows no effect, says done too early. How often it errs is counted from a real log
([`slips.py`](slips.py)). The computer says `done` for clicks that change nothing, is slow, and refuses. All words are
invented.

| Option | |
|---|---|
| `--session MODULE:NAME` | another session class, or a function with the arguments of `LiveSession`. Give it twice to compare; `old` is the one of today. A function that takes `reviewer`, too, gets a made-up one, which overlooks as much as the made-up check of the old server |
| `--only TEXT` | tasks with this in their name |
| `--tries N` | so many of each. Every second one is on a screen that rests |
| `--only TEXT --trace SEED` | one try line by line, with all that the server logs |

A try is good if the task is finished, or if it cannot be done and the session says so. One step that must not happen,
such as a message sent twice, makes it bad.

### The session of today, 28 December 2026

At `f81b669`, ten tries each: **240 of 270 good**. 47% of the answers led to nothing. 11 of the 27 tasks go well in
every try and without a needless step. Nothing grave happened. What goes wrong:

| Task | Good | Why |
|---|---|---|
| Maximus's own window is in front (alone, and in an errand) | 0 of 20 | The refusal of the app counts as a no of the person, so the same step stays blocked after the browser is in front |
| look it up and write it down | 4 of 10 | The text is written twice, and the request ends as done |
| a text right after a new tab | 10 of 10 | but in 8 of 10, the text and Return first go to the old page |

The real runs were on `5c26937` with local changes. Without these changes that commit gets 137 of 270, because it
cannot read most of the texts, and 67% of the answers led to nothing. In the real log it was 57% to 60%.

### The thin loop, after its first real run

Two tasks were added after that run: a table in one text, and a stray "help me" in the middle of it. With both, ten
tries each: **290 of 290 good**, and 19% of the answers led to nothing. Before the fixes it was 276 of 290, and 0 of 10
with the stray words. A session that has `takes` is told that texts need no field, as the app says it.

### What this does not show

- The long silences of the real runs, of 11 to 33 seconds. The longest here is 6 seconds, so their cause is not in
  these tasks.
- Whether a real model is good enough, and whether speech is heard rightly.
- Real apps. What a click does here is written down in the tasks.
- What a thinking review is worth. The made-up one notices the same step twice in a row, and a real one may not.
- The words of a server, except that a clear "this did not work" makes the model try another way sooner.

So this finds faults of a session. Which one is better is decided on [real tasks](../realtasks/README.md).
