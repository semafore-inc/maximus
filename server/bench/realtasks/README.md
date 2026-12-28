# Old or new server? Five real tasks

You run the same five tasks on both servers and say for each whether it is finished. A program reads the logs and
prints both next to each other. It takes about half an hour.

**What it costs:** each task ends after 3 minutes at the latest, so ten runs are at most 30 minutes of work. In the
logs of 27 December 2026, eight minutes with DeepSeek cost 0.023 USD. That makes 0.09 USD at most, or perhaps 0.30 USD
if a server also asks a model that thinks, which nobody has measured yet. Most tasks should take a minute, so expect
about a third. Pictures of your screen go to the service while a task runs, as always.

The tasks are harmless. They open Calculator, Notes, Numbers and TextEdit and search the web. Close what is private,
and have no other work open.

```bash
.build/venv/bin/python -m bench.realtasks tasks
```

shows them all: what the screen has to look like before, what you type, and what counts as finished.

## Before the first run

1. Work from the `server` folder, which makes its own Python the first time that it starts a server. All commands here need
   `export PYTHONPATH=src:.` once in each window.
2. In the app, choose "My server" under Settings > Where it runs, with the address `127.0.0.1:8765` and no token. The
   server that comes with the app keeps its own log and always uses the new loop.
3. The commands below write a log with your words and names from your screen. Keep it on this Mac, and delete it later.

## The runs

Start the server with the old loop in one window. It asks for your OpenRouter key:

```bash
MAXIMUS_LOG_TEXT=yes MAXIMUS_LOOP=old ./try-hosted.sh 2>&1 | python3 bench/realtasks/stamp.py | tee /tmp/maximus-old.log
```

Go through the tasks in a second window. It tells you what to do and asks whether each is finished:

```bash
.build/venv/bin/python -m bench.realtasks run old /tmp/maximus-old.log
```

End the server with Control+C. Then the same with the new one:

```bash
MAXIMUS_LOG_TEXT=yes ./try-hosted.sh 2>&1 | python3 bench/realtasks/stamp.py | tee /tmp/maximus-thin.log
```

```bash
.build/venv/bin/python -m bench.realtasks run thin /tmp/maximus-thin.log
```

So that the comparison is fair:

- **Type** the words, exactly as they stand there. Speech would add its own mistakes.
- Set the screen up as it says each time, also between the two servers.
- Do not help. If Maximus asks something, answer it shortly. If it wants a yes, give it.
- Stop it after 3 minutes. That is a no.
- Say yes only if all of it is true. "Almost" is a no.
- One run says little, because the model does not answer the same way each time. If the servers are close, do a second
  round, and begin it with the new one. `--only 3 5` runs only some of the tasks.

## The table

```bash
.build/venv/bin/python -m bench.realtasks compare
```

| Column | Meaning |
|---|---|
| finished | What you said. This one decides |
| the server said | How the request ended for the server. "done" next to your "no" is a false claim |
| time | From your words to the end, with the time that you took for a yes |
| of it unexplained | Seconds in which nothing happened and the log names no reason |
| answers, wasted | How often the model was asked what to do, and how often that led to nothing |
| questions | How often it asked you something |
| approvals | How often it wanted a yes for a step |
| cost | What the service said. With "about", answers without a price count as 0.00013 USD. Those of a model that thinks are only counted |

A `?` means that the log does not say it. The last lines add up one run of each task that the logs of both servers know,
so a run that is missing makes no server look faster.

The runs are kept in `~/.local/state/maximus/realtasks.jsonl`: names of tasks, times, and your yes or no. Delete the
file to begin again. For one request in detail, see [the log reader](../replay/README.md).
