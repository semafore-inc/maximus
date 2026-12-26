# The run on a rented GPU

**This was the first comparison.** Since then, a vision model needs good results from a hosted service before
`bench model` measures it. Add `--quality FOLDER`, or `--unproven` to go without, after the minutes of `run.sh`. For the
speed alone, add `--feed` too. See [README.md](README.md#the-gate).

> **Not done yet.** It costs money, so somebody has to decide to start it. What it costs is not written here, because
> prices change. All times are estimates until the first run.

One machine measures all models, one after another. The test runs on the machine itself, so the network is not in the
numbers.

## The machine

| | Needed | Why |
|---|---|---|
| GPU | One NVIDIA H200 (141 GB) | Agent-Venus has 73 GB of weights and no smaller version from its makers. All vision models must run on the same GPU to be compared. An RTX PRO 6000 (96 GB) is the cheaper way, with less room for many people at once |
| Not | L40S, or anything with less than 96 GB | Too small for Agent-Venus. Qwen4 in FP8 gave nonsense for pictures on an L20, a close relative ([#75118](https://github.com/vllm-project/vllm/issues/75118)) |
| Main memory | 128 GB | Up to 41 GB for a word table, plus room to load |
| Disk | 500 GB | About 240 GB of weights, the image, and room to unpack |
| Image | The one in [`candidates.toml`](candidates.toml) | Pinned by its hash |

## What ends the machine

| | Limit | When | What it needs to work |
|---|---|---|---|
| 1 | **The guard** in this repository. It also ends the machine when no result was saved and nothing was downloaded for 30 minutes | 3 h 20 min after its start | The machine is deleted when its first program ends |
| 2 | **The first program of the machine**, a timer | 3 h 45 min | The same |
| 3 | **The provider's own time limit**, on Runpod `stopAt` | 3 h 55 min | The provider keeps it. It stops the machine, and somebody still has to delete it |
| 4 | **You, or a timer on your own computer**, with the provider's delete command | 4 h | Your computer is awake and has a connection |

**They are not all independent.** The guard and the timer both rely on the machine being deleted when its first program
ends. If that does not happen, both fail together, and only 3 and 4 are left. If 3 fails as well, only 4 is left, so do not
leave it out.

**When prepaid money runs out, the provider stops the machine at once and everything on its disk is lost**, whatever
these limits say. Work out how many hours the balance lasts, and copy the results all the time.

Read these back after the start, and delete the machine at once if one of them is not as it was asked for:

- `stopAt` is empty or later than you asked for.
- `restarts` is anything but `NEVER` with `terminateOnExit`.
- `entrypoint` or `cmd` is empty. Then the timer does not run.
- `locked` is true. A locked machine is not stopped.
- SSH does not answer ten minutes after the machine is running.

## Before renting the large machine

On your own computer, from `server/`:

1. Rehearse. This must end with "The rehearsal went well".

   ```bash
   .venv/bin/python -m bench rehearse
   ```

2. Make the voices. This downloads about 0.4 GB and needs [uv](https://docs.astral.sh/uv/), but no GPU. The program checks
   the length, the level, the pauses and the end of each file. **It cannot hear whether a word is right**, and it misses most voices that lose only their last sounds.

   ```bash
   .venv/bin/python -m bench voices --engine kokoro --voices bench/results/voices
   ```

3. Commit and push everything. The results say which commit they were measured with. **Do not change the test during the
   run:** a results file that was begun with another version is refused.

4. **Try the limits on the cheapest machines**, each for a few minutes: one that only `stopAt` ends, one that the timer
   ends, and one whose first program is ended from inside, as the guard does it.

5. **Try the whole set-up on a cheap GPU with 48 GB**, with the same image and 100 GB of disk. This shows in less than an
   hour whether the commands work that nobody has run yet:

   ```bash
   MODELS="holo-3.1-4b nemotron-3.5-asr voxtral-mini-realtime" \
     bash -l bench/machine/run.sh bench/results/trial bench/results/voices 50 --quick
   ```

   Its numbers do not count. A results file from another GPU is refused, so use another folder for the real run.

## On the machine

1. Start it. [`machine/runpod.json`](machine/runpod.json) is a request for Runpod's API, version 2. Fill in `stopAt`,
   and `PUBLIC_KEY` with a key made for this run. The account needs no key of its own. In an account of an organisation,
   the provider removes this key, so there the account has to know it. Ask for `minCudaVersion` 13.2 first, and for 13.0
   if there is no such machine.

2. Get this repository with `git clone`, at the commit that was frozen, so that the results can name it. A copied folder
   may have no history. Then copy the voices to it.

3. Start everything with one command, from `server/`. It starts the guard first, installs what is missing, and downloads
   and measures the models in two halves:

   ```bash
   tmux new-session -d -s run 'bash -l bench/machine/run.sh bench/results/run1 bench/results/voices 200'
   ```

   **If anything stops, give the same command again.** It goes on where it was. The guard keeps its first time.

   200 is right if this happens within 15 minutes after you asked for the machine. Otherwise give the minutes that are
   left until `stopAt`, less 20. The guard has to come first, because it leaves time to copy.

4. On your own computer, copy the results once a minute from now on. The machine's disk is gone when the machine is.
   `run.log` says `MEASURED` or `NOT MEASURED` after each model. Check then that its file has arrived:

   ```bash
   while sleep 60; do rsync -az --exclude weights MACHINE:maximus/server/bench/results/run1/ run1/; done
   ```

5. Look at the results at any time, also on your own computer. `run.log` says what is going on:

   ```bash
   .venv/bin/python -m bench decide run1
   ```

6. **Delete the machine** in the provider's list, and look there that it is gone.

## How long it takes

| After | Done |
|---|---|
| 5 to 10 minutes | The image is there, and SSH answers |
| 15 minutes | Packages are installed, and the first half of the models is downloaded |
| 1 hour | Holo-3.1-4B and Holo4 are measured |
| 1 hour 30 minutes | Nemotron 3.5 and Voxtral are measured. **This is a useful answer** |
| 1 hour 45 minutes | The second half is downloaded |
| 3 hours | Agent-Venus, Qwen4 and the English Nemotron are measured |

For each vision model:

| Step | Time |
|---|---|
| Start the server | 5 to 15 minutes. One maker's recipe measured 8 |
| Find out how to ask: places from 0 to 1000 or in pixels | 1 minute |
| 45 cases | 1 to 2 minutes |
| 1, 4, 8 and 2 people at once, with reuse | 6 minutes |
| "Did it work?", and pointing at the other controls | 2 minutes |
| The cases on the two other screens | 3 minutes |
| 1, 4, 8 and 2 people at once, without reuse, and larger pictures | 5 minutes |

The steps that matter most come first. A model gets 40 minutes at most after its server is ready. A recogniser takes
about 7 minutes.

**It stops early** if a model hits fewer than half of the controls or does not keep to the format, because the rest would
say nothing. Such a model is not started again. If you want to try it again, move its results file away. If the server is
gone or gives five errors in a row, those errors are not counted against the model, and the questions are asked again the
next time.

## When something goes wrong

| What happens | What to do |
|---|---|
| No machine is free, or it does not start in 10 minutes | Delete it and ask again. Do not wait on it |
| `prepare.sh` fails | Read `run.log`. If it is not solved in 10 minutes, delete the machine and solve it without one |
| Holo-3.1-4B does not start, though it did in the trial | Something is wrong with the machine. Take another one |
| One of the others does not start | Leave it. The run goes on by itself. Read its log on your own computer |
| Nemotron 3.5 starts slowly the first time | Wait up to 10 minutes. It prepares its programs for this GPU |
| Less than half was reused | Let it finish. The success still counts, the times do not |
| The time runs short | Leave out in this order: the English Nemotron (only for comparison), Qwen4 (the same size as Agent-Venus, and made for general use), Agent-Venus |

**What each hour is worth.** After the first half there is a small and a large vision model, both made for computer use,
and two recognisers. If one of each keeps all limits, Maximus can be built with them, and the second half only answers
whether something is better still. After less than that, there is a choice of a recogniser or a vision model, not of both.
A model that was not measured to the end never wins, but its tables can be read.

## Look at these before you trust the numbers

- **Reuse.** The server only ever adds to a conversation, so that the model server can reuse what it has read. Three of
  the four models mix two kinds of attention, and vLLM has had problems with reuse for such models when pictures are added
  ([#43587](https://github.com/vllm-project/vllm/issues/43587) and
  [#75232](https://github.com/vllm-project/vllm/issues/75232), both open). `decide` warns when less than half was reused.
  Then the times say more about vLLM than about the model.
- **Thinking must be off.** `Answers with thinking` must be 0.
- **The format.** vLLM holds all models to the line format while they write, so none wins or loses by its habits. The
  server does not do this yet. It has to, before a model does as well in Maximus as in this test.
- **Unwanted consequences.** `decide` names the cases if there are only a few. Read them. One or two may be chance: of
  models that really do this in 2% of the cases, about a third still pass.
- **Places.** `Asked for places in` says how the model was asked. If the winner needs pixels, the server needs a setting
  for that, as in [`places.py`](places.py).
- **Precision.** Agent-Venus runs in BF16 and the two other large models in FP8, because that is what their makers
  publish. That may cost Agent-Venus some speed.
- **Guessing ahead is off** for all models. vLLM can speed up Qwen4 with its built-in draft module. Measure that in a
  second run, and only for the winner.
- **Untried parts.** Nobody has run these exact commands yet. The most likely to fail are Voxtral in the nightly image,
  and vLLM with the long pattern of the line format. The trial shows both. If vLLM refuses the pattern, the run goes on
  without it, and `Asked for places in` says so.
