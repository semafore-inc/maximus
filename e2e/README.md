# End-to-end tests

The real [core](../core) and the real [server](../server) run together here, with a simulated Mac in between. Each part
has its own tests. These find what goes wrong between the parts.

Everything is made up: the desktop, the names and the words. Nothing captures a screen or a microphone, and nothing
sends real input. The server uses its fake model, so no model, GPU or key is needed.

## Run everything

You need Python 3.11 or newer and Rust.

```bash
e2e/run.sh
```

This builds the core, checks the code, runs all scenarios, runs 1,000 random ones and measures the delays. It takes about
five minutes. `SCENARIOS`, `SEED`, `WORKERS` and `PYTHON` change the defaults, see the top of [run.sh](run.sh).

The core and the server come from this checkout. To test a server that is not merged yet, name its branch:

```bash
SERVER=origin/claude/server-2ab207 e2e/run.sh
```

That puts a copy in `e2e/.build/server`. While this checkout has no `server/` of its own, the commands below use the
copy too. `MAXIMUS_SERVER=/path/to/server` names any other folder.

On GitHub, changes of the core, the server, the contract or these tests run all scenarios and 200 random ones. 10,000
random ones run every night, and by hand from the Actions page.

After the first run, each part also works alone. In `e2e/`:

```bash
.venv/bin/pytest -n 8 -k background
```

```bash
.venv/bin/python -m maximus_e2e.scenarios --count 1000 --seed 31
```

```bash
.venv/bin/python -m maximus_e2e.delays
```

## How it works

| Part | What it is |
|---|---|
| [core.py](maximus_e2e/core.py) | Loads the core through its C interface |
| [mac.py](maximus_e2e/mac.py), [hands.py](maximus_e2e/hands.py) | The simulated Mac: carries out the core's effects |
| [desktop.py](maximus_e2e/desktop.py) | Windows, buttons, a password field, a message that can be sent |
| [link.py](maximus_e2e/link.py) | The connection, through semafore-sdk's own client. It can break or stall |
| [person.py](maximus_e2e/person.py) | Talks word by word, points, types, answers, presses Stop |
| [model.py](maximus_e2e/model.py) | The server's fake model, taught to use this desktop |
| [hostile.py](maximus_e2e/hostile.py) | A server that does not follow the contract |
| [scripted.py](maximus_e2e/scripted.py), [odd_models.py](maximus_e2e/odd_models.py) | A server that answers on a sign, and models with one bad habit |
| [rules.py](maximus_e2e/rules.py), [asks.py](maximus_e2e/asks.py) | What must hold in **every** run |

The rules are a second reading of the contract, written without the core's code. They look only at what went in and what
came out. Some of them:

- No input after Stop, while offline, or for a request that is closed.
- Nothing that cannot be undone without a yes to exactly what was shown, on the very control it was shown for.
- No step after its request is settled, its task has ended, or a correction. Nothing that comes late allows one again.
- The screen goes off when the server is silent, also while noise goes on. After that, only the server, typed words or
  Resume turn it on again. An answer that the words were for somebody else does not.
- No action runs twice, and every action gets exactly one result. The result names the last picture from before the
  step's input ended.
- No picture while no request is open, or while offline.
- After a no, the same question does not come again until the person asks for something new. A cough does not count.
- The server never takes half a sentence for a whole one. The core cannot notice this, so
  [server_rules.py](maximus_e2e/server_rules.py) checks the server itself.

## When a run fails

The message names the broken rule and a file in `results/`. This prints it as a story:

```bash
.venv/bin/python -m maximus_e2e.show results/NAME.jsonl
```

A random scenario has a number. The number alone decides what happens in it:

```bash
.venv/bin/python -m maximus_e2e.scenarios --only 21000755
```

The clock is real, so a fault that depends on a few milliseconds may need several tries. Give the number more than once.
On a very busy computer, timers come late and good runs fail.

## Known faults

Each fault that is not fixed has a short scenario, marked `xfail` with the reason and the part that has to change. They
are in [test_unsure.py](tests/test_unsure.py), [test_silence.py](tests/test_silence.py) and
[test_fixed.py](tests/test_fixed.py). When one is fixed, pytest reports `XPASS`: remove the mark, and
its line in [scenarios.py](maximus_e2e/scenarios.py) if it has one. The random scenarios count runs that end in a known
fault apart from failures.

## What the delays mean

They are the time that our own code adds on one computer. **No real model time is included**, because the fake model
answers at once. A real network, speech recognition and a real mouse are not included either. While the person speaks, the
core waits 400 ms on purpose before it acts on words that may still change, so the table also shows the time without that.
