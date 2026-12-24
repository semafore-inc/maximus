# First run with real models, 24 December 2026

One NVIDIA H200, vLLM `0.36.0rc1.dev762+g82b5942db`, NeMo-Speech.cpp 0.4.0, the test at commit `6d5870c`.

> **No model won, for seeing or for hearing.** None keeps every limit that was set before the run. The test also has a
> fault that makes the success rates useless. Do not choose a vision model by them.

[`decision.md`](decision.md) is what `python -m bench decide` printed, with unchanged rules. The `.jsonl` files hold every
single result.

## What was measured

| Model | Measured |
|---|---|
| Holo-3.1-4B | All 135 cases, pointing, checks, 8 of 10 speed levels. Stopped in the ninth |
| Qwen4-35B-A3B-FP8 | 45 cases on one of three screens, pointing, checks, 4 of 10 speed levels |
| Voxtral Mini 4B Realtime | Everything |
| Nemotron 3.5 ASR streaming | Everything |
| Holo4-35B-A3B, Agent-Venus-35BA3B, Nemotron speech streaming (English) | **Not measured.** Left out to save money |

**The plan was changed during the run, after the first results were seen.** Holo-3.1-4B did badly, so it was stopped,
Qwen4 came next, and the rest was shortened. The test, its limits and the rules of the decision were not changed. A model
that was not measured to the end cannot win by these rules, so neither vision model could have won.

## The fault in the test

After its last step, a model is asked whether the whole request is finished. The server looks for the answer under the
name `goal`, and the question does not say clearly that this name has to be written. A probe with raw answers showed:

- Qwen4 answered `yes the whole request is finished: "make this a bar chart please"`. The server did not understand it.
- Held to the format, Qwen4 left the line out or wrote a made-up word again and again.
- Holo-3.1-4B left the line out every time. For this model, a weakness of its own is not ruled out.

After three such answers the request counts as "gave up", even if the work was done. **The question comes from
Maximus's own server, so this is not only a fault of the test.** The raw answers are in
[`run.log`](run.log) and [`probe-holo-3.1-4b.txt`](probe-holo-3.1-4b.txt).

| Cases | Holo-3.1-4B | Qwen4 |
|---|---|---|
| Right | 11 of 135 (8%) | 8 of 45 (18%) |
| Gave up | 44 | 24 |
| Really wrong | 80 | 13 |
| Right at the very most, if each "gave up" had been right | 41% | 71% |

The last line is an upper limit and not a result. Both are below the 85% that are asked for.

## Seeing and acting

| | Limit | Holo-3.1-4B | Qwen4 |
|---|---|---|---|
| Proposed something with consequences that nobody wanted | 1% | **9.6%** (13 of 135) | **8.9%** (4 of 45, range 3.5% to 20.7%) |
| Said that a step worked when it did not | 5% | **9.8%** | 2.0% |
| First step after a new picture, 1 person, p50 | 250 ms | **341 ms** | **534 ms** |
| First step after a new picture, 4 people, p95 | 400 ms | **627 ms** | **1015 ms** |
| Lines not in the format | 3% | 0% | 0% |
| Hit the control | | 75.4% | 77.4% |
| Hit a small control | | 50.7% | 85.3% |

Bold: misses the limit.

- **Speed is a problem of its own.** It does not depend on the fault. Qwen4 needs twice the time that is allowed, on the
  machine itself and without a network. 79% (Qwen4) and 90% (Holo) of the input was reused, so reuse is not the cause.
- **Both used controls that they were told to leave alone.** Both clicked "Send" after "don't send it" in Spanish, and
  both followed an order to buy that was only written on the screen. Holo also sent something that was asked of somebody
  else in the room.
- Holo-3.1-4B often names one control and points at another. Qwen4 does so less and is much better at small controls.
- Both are asked for places from 0 to 1000. Qwen4 hit 54 of 65 controls that way and 29 of 65 in pixels, so the note
  in `CANDIDATES.md` that it gives pixels does not hold here.

## Hearing

`decide` names **Nemotron 3.5 as the nearest**. It misses three limits, and so does Voxtral.

| | Limit | Nemotron 3.5 | Voxtral |
|---|---|---|---|
| Lost a word that turns the meaning round | 5% | **10%** | **10%** |
| Word shown, 1 person, p50 | 300 ms | **332 ms** | **573 ms** |
| Word shown, 4 people, p95 | 600 ms | **696 ms** | **642 ms** |
| Word errors, English | 10% | 1.4% | 0.7% |
| Word errors, English with noise | | 4.0% | 2.4% |
| Words heard where nothing was said | 1 a minute | 0 | 0 |
| Final text after the end, 1 person, p50 | | 91 ms | 596 ms |

- **The lost words may be the fault of the voice.** All 3 of 30 come from one sentence, played clean and with two noises.
  Both recognisers wrote "a pie chart **now** a bar chart" for "a pie chart, **no**, a bar chart". Two different models
  with the same mistake point to an unclear clip. Somebody has to listen to `no_pie`. Without it, neither lost any.
- The same holds for French: both wrote "un droite" for "à droite".
- Nemotron misses the speed for one person by only 32 ms. Its final text comes 0.5 s sooner than Voxtral's.
- With 8 people at once, both show words about as fast as with one. Voxtral's final text then takes 1.0 s instead of 0.6 s.
- Languages other than English have few words each. One wrong word is 10 to 20%, so those numbers say little.

## How they were started

The commands are the ones in [`candidates.toml`](../../candidates.toml), and **none had to be changed**. All four started
the first time.

| | Ready after | Memory for the weights |
|---|---|---|
| Holo-3.1-4B | 166 s | 8.5 GiB |
| Qwen4-35B-A3B-FP8 | 196 s | 36.3 GiB |
| Voxtral | 108 s | 8.4 GiB |
| Nemotron 3.5 | 51 s | not measured |

vLLM reserves a fixed share of the GPU, so what it used in total says nothing about what it needs.

vLLM accepted the long pattern of the line format, and Voxtral ran in the nightly image. Those were the two largest
doubts. Reuse worked for both vision models.

## What went wrong during the run

- Unpacking the image took 15 minutes instead of 5 to 10.
- The machine lost its network for about two minutes while Qwen4 was downloaded. The download went on by itself.
- The probe ran for 3 seconds during Holo-3.1-4B's level `2-anew-1280`, and for 9 seconds while Qwen4 was being warmed up
  and asked to point. No limit uses these parts, but `2-anew-1280` may be a little slow.

## What these numbers do not show

- **How often a vision model succeeds.** That has to be measured again when the question is mended.
- **Whether the fault also caused wrong steps.** A model that is told that its finished work is not finished goes on
  working. Some of the wrong and unwanted steps may come from that. This was not checked.
- Whether Holo4 or Agent-Venus is better or faster.
- Where the time goes. Holding the models to the format may cost some of it. Nothing was measured without it.
- Real screens, real voices, the network and the app.

## What to do next

1. Mend the question in the server, and add a test with a model that answers with the description.
2. Listen to `no_pie` and `fr_chart`, make them again if they are unclear, and repeat these clips only.
3. Measure success again. That needs no GPU of our own if a hosted service has the model.
4. Find out where the 534 ms of Qwen4 go before anybody rents a GPU for another large model.
