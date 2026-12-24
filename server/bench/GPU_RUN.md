# The run on a rented GPU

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

## Four things that end the machine

Each works without the others.

1. **The provider's own time limit.** On Runpod that is `stopAt`. Read it back after the start. If it is empty, delete the
   machine at once.
2. **The first program of the machine** ends after four hours, and the machine is deleted with it.
3. **The guard** in this repository. It ends the machine at a fixed time, or sooner when the budget is used up, or when no
   result was saved and nothing was downloaded for 30 minutes. No command can move it to a later time, and no model starts
   without it.
4. **Prepaid money.** Pay in only what the run may cost at most, and turn automatic payments off.

`stopAt` and the first program are documented, but we have not seen them work. **Try them first on the cheapest machine,
with a limit of ten minutes.**

## Before renting anything

On your own computer, from `server/`:

1. Rehearse. This must end with "The rehearsal went well".

   ```bash
   .venv/bin/python -m bench rehearse
   ```

2. Make the voices. This downloads about 0.4 GB and needs [uv](https://docs.astral.sh/uv/), but no GPU.
   Listen to a few of the files, above all to the ones that are not in English.

   ```bash
   .venv/bin/python -m bench voices --engine kokoro --voices bench/results/voices
   ```

3. Commit everything. The results say which commit they were measured with. **Do not change the test during the run:** a
   results file that was begun with another version is refused.

## On the machine

1. Start it. [`machine/runpod.json`](machine/runpod.json) is a request for Runpod's API, version 2. Fill in `stopAt`. Your
   public SSH key must be known to the provider. If the image does not start, ask for `minCudaVersion` 13.2.

2. Copy this repository and the voices to it, without `server/.venv`. Then work in `tmux`, so that a lost connection
   stops nothing. From `server/`:

   ```bash
   bench/machine/prepare.sh
   ```

3. **Start the guard before any model is downloaded.** The budget and the price for an hour are in the same currency. They
   are not saved anywhere:

   ```bash
   .venv/bin/python -m bench guard --out bench/results/run1 --minutes 220 --budget BUDGET --price PRICE \
     --then end-this-container
   ```

   On a machine that is not a container, use `--then "sudo poweroff"`, and make sure that the provider deletes a machine
   that is off.

4. On your own computer, copy the results once a minute from now on. The machine's disk is gone when the machine is:

   ```bash
   while sleep 60; do rsync -az --exclude weights MACHINE:maximus/server/bench/results/run1/ run1/; done
   ```

5. Download everything. Nothing is timed until this is done:

   ```bash
   .venv/bin/python -m bench fetch all --out bench/results/run1
   ```

6. Measure. This is one command for all, in the order of [`candidates.toml`](candidates.toml):

   ```bash
   .venv/bin/python -m bench model all --out bench/results/run1 --voices bench/results/voices
   ```

   Or one model at a time, with its name instead of `all`. The smallest comes first, so a mistake in the set-up shows
   early. For each model, the program starts the server, finds out how to ask it, measures, saves each result at once, and
   stops the server. **If anything stops, give the same command again.** It goes on where it was.

7. Look at the results at any time, also on your own computer:

   ```bash
   .venv/bin/python -m bench decide run1
   ```

8. **Delete the machine** in the provider's list, and look there that it is gone. The guard is only for the case that
   nobody does.

## What happens for each vision model

| Step | Time |
|---|---|
| Download | 1 to 10 minutes |
| Start the server | 5 to 15 minutes. One maker's recipe measured 8 |
| Find out how to ask: places from 0 to 1000 or in pixels, and whether vLLM must hold it to the format | 1 minute |
| 45 cases | 1 to 2 minutes |
| 1, 4, 8 and 2 people at once, with reuse | 5 minutes |
| "Did it work?", and pointing at the other controls | 2 minutes |
| The cases on the two other screens | 3 minutes |
| 1, 4, 8 and 2 people at once, without reuse, and larger pictures | 5 minutes |

The steps that matter most come first. A model gets 40 minutes at most after its server is ready. A recogniser takes
about 7 minutes.

**It stops early** if a model hits fewer than half of the controls or does not keep to the format even when vLLM holds it
to it, because the rest would say nothing. Such a model is not started again. If you want to try it again, move its
results file away. If the server is gone or gives five errors in a row, those errors are not counted against the model,
and the questions are asked again the next time.

## Look at these before you trust the numbers

- **Reuse.** The server only ever adds to a conversation, so that the model server can reuse what it has read. Three of
  the four models mix two kinds of attention, and vLLM has had problems with reuse for such models when pictures are added
  ([#43587](https://github.com/vllm-project/vllm/issues/43587) and
  [#75232](https://github.com/vllm-project/vllm/issues/75232), both open). `decide` warns when less than half was reused.
  Then the times say more about vLLM than about the model.
- **Thinking must be off.** `Answers with thinking` must be 0.
- **Places.** `Asked for places in` says how the model was asked. If the winner needs pixels, the server needs a setting
  for that, as in [`places.py`](places.py).
- **Precision.** Agent-Venus runs in BF16 and the two other large models in FP8, because that is what their makers
  publish. That may cost Agent-Venus some speed.
- **Guessing ahead is off** for all models. vLLM can speed up Qwen4 with its built-in draft module. Measure that in a
  second run, and only for the winner.
- **Untried parts.** Nobody has run these exact commands yet. The most likely to fail are Voxtral in the nightly image,
  and the newest file of Nemotron 3.5 with NeMo-Speech.cpp 0.4.0. If one fails, the others go on.
