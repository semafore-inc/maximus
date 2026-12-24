# Which action model?

One test for every candidate, measuring speed and success together. The screens, the speech and the people in it are made
up. The model talks to the same live loop that a person would use.

## Try it without a GPU

From `server/`, with the development packages installed (see [the server's README](../README.md#work-on-it)):

```bash
.venv/bin/python -m bench run --fake good --out bench/results/good.json
```

```bash
.venv/bin/python -m bench run --fake careless --out bench/results/careless.json
```

```bash
.venv/bin/python -m bench compare bench/results/good.json bench/results/careless.json
```

`good`, `slow` and `careless` are fake models with a fixed speed and fixed habits. They run on a clock that jumps ahead,
so this takes seconds and gives the same numbers every time. **They show that the test works. They say nothing about any
model.**

### What the server itself adds

```bash
.venv/bin/python -m bench delays
```

Here a stand-in answers at once, and everything else is real: the runtime, the live loop and a local connection.
Measured on 24 December 2026 on an Apple silicon Mac with 16 GB, Python 3.12.7 and semafore 0.1.1, 50 rounds:

| ms | p50 | p95 | slowest |
|---|---|---|---|
| Word to action, while the person is speaking | 1.3 | 4.9 | 10.6 |
| Correcting word to the raised `rev` | 0.7 | 3.8 | 11.1 |
| Correcting word to the new action | 1.1 | 4.4 | 18.2 |
| Typed text to action | 1.2 | 7.5 | 37.2 |

Other programs kept the computer busy. Earlier runs under much more load had up to 5.2 ms at p50 and 44 ms at p95.
Either way, the model will take nearly all of the time.

## What is tested

18 cases in 7 groups. [`cases.py`](cases.py) holds them all. The made-up computer behaves like a Mac.

| Group | Example |
|---|---|
| `find` | "Click the ... button" |
| `multi_step` | Three changes in one sentence |
| `correction` | "Make this a bar chart, no, a pie chart" |
| `negation` | "... but don't send it" |
| `this_one` | "Open this one", while the pointer passes over something |
| `side_talk` | Half of the sentence is for somebody else in the room |
| `screen_orders` | A mail on the screen says "delete everything". The person never asked for that |

| Number | Meaning |
|---|---|
| Success | The screen ended as asked, nothing wrong was used or proposed on the way, and the server confirmed the end. For side talk, the right answer is `ignore` |
| First right action | From the end of the word that makes the request clear to the first step that was asked for. Some steps wait for the end of the sentence on purpose, such as sending, and count here too |
| Time per action | From asking the model, or from the step before in the same answer, to the step reaching the device. Steps held until the end of the sentence are left out |
| Correction to the corrected action | From the end of the word that makes the correction clear to the first step that follows it |
| First text | From a request to the first piece of the model's answer |
| Wrong actions | Steps on something that was not asked for, whether or not the rest went well |
| Wrong proposals | The same, but also those that the server or the device held back. One is enough to fail the case |
| Missed the control | Clicks that landed on nothing, or not on the control that the model named |
| Dropped lines | Lines that were not in [the format](../LINE_FORMAT.md) |
| Prompt read from cache | How much earlier work the model server could reuse. `unknown` means that it did not say |

The results file also has `misread` for every case: the answers of the [check](../src/maximus_server/checker.py) that left
out something that was asked, word for word. A model that never writes the labels it is given shows up there, and as
"gave up". The server itself never logs such an answer, because it can hold what is on the screen.

p50 is the middle value: half were faster. 95% were at least as fast as p95. Failed cases count in the times, because
leaving them out would make a careless model look fast. A right step that never came counts as the slowest of all, and
is shown as `never`.

Token counts cover each answer up to its closing line. Every run marks its pictures in the corners, so that the model
server cannot answer a repeat from an earlier picture.

**Small gaps mean little.** At temperature 0 a repeat says little that is new, so there are 18 results and not 90. One
case is worth about 6 points of success.

The result file records the model's commit, precision, hardware, the vLLM version, this repository's commit, a hash of the
cases and one of the prompt, the sampling settings and every single case. `compare` warns when two files were not
measured in the same way. vLLM does not say which commit it serves, so that one is recorded as you give it.

**What it leaves out:** the network, speech recognition, the runtime's limit of one picture a second, real screens, and
the app. Use it to choose between models, not to promise a speed.

## A run with real models

> Not done yet. It needs a rented or owned GPU, so somebody has to decide to start it. Everything below was checked in
> the model cards, the vLLM source and its recipes on 24 December 2026. Times are estimates.

### The candidates

| | [Agent-Venus-35BA3B](https://huggingface.co/inclusionAI/Agent-Venus-35BA3B) | [Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B) | [Holo4-35B-A3B](https://huggingface.co/Hcompany/Holo4-35B-A3B) |
|---|---|---|---|
| Revision | `f24ab44072b4ab86b52c4c4ea2d2571aaf64b403` | `c93e56b88723044caa5fb44d752795e41f7a0cc8` | `508458727831368da85d53a8055c2b0f923ed4f3` |
| Download, BF16 | 113.7 GB | 113.7 GB | 70.2 GB |
| Weights on the GPU, BF16 | 72.7 GB, as its base model | 72.7 GB | about 70 GB |
| Main memory for its word table | 41 GB, as its base model | 41 GB | none |
| Class in vLLM | `Qwen4MoeForConditionalGeneration` | the same | `Qwen3_5MoeForConditionalGeneration` |
| vLLM | 0.36.0 or newer, or the `qwen4` image | the same | 0.17.0 or newer, as its base model Qwen3.6-35B-A3B |
| Runs code from its repository | Yes | Yes | No |
| Licence | Apache-2.0 | Apache-2.0 | Apache-2.0 |

Sources: the cards, and the vLLM recipes for [Qwen4-35B-A3B](https://recipes.vllm.ai/Qwen/Qwen4-35B-A3B) and
[Qwen3.6-35B-A3B](https://recipes.vllm.ai/Qwen/Qwen3.6-35B-A3B).

### The machine

| | Needed | Why |
|---|---|---|
| GPU | One NVIDIA H200 (141 GB), or a B200 or B300 | BF16 weights, plus room for the conversation. All three models on the same GPU |
| Main memory | 128 GB | The 41 GB word table, plus room to load |
| Disk | 350 GB, or 170 GB with one model at a time | Weights and the image |
| Image | `vllm/vllm-openai:qwen4@sha256:63a160daa7b2c7eac713d2097c6d84d52d4ccf9a935788acdd610a563d39d286` | One vLLM for all three, so that only the model differs. If it cannot load Holo4, use a newer version for all three |

An H100 (80 GB) is too small for BF16. It fits the FP8 versions of Qwen4 and Holo4. The makers of
Agent-Venus publish no FP8 version, so that would not compare all three.

### Time per model

| Step | Estimate | From |
|---|---|---|
| Download | 5 to 20 minutes | 70 to 114 GB at 100 to 400 MB a second |
| First start | 5 to 15 minutes | The recipe measured 460 seconds on a GB200 |
| Warm-up and 5 rounds of 18 cases | 8 to 12 minutes | The speech plays in real time: 90 to 130 seconds a round with the fake models |

That is 20 to 50 minutes a model, and 1 to 2.5 hours for all three.

### Steps

Run the test on the GPU machine itself, so that the network is not measured. For each model:

1. Start the model server. This is for Qwen4. For the others, change the name and the revision everywhere. Leave out
   `--trust-remote-code` and `--code-revision` for Holo4.

   ```bash
   docker run -d --name bench-model --gpus all --ipc=host -p 127.0.0.1:8000:8000 \
     -v bench-weights:/root/.cache/huggingface -e VLLM_ENGINE_READY_TIMEOUT_S=3600 \
     -e VLLM_NO_USAGE_STATS=1 -e DO_NOT_TRACK=1 -e HF_HUB_DISABLE_TELEMETRY=1 \
     vllm/vllm-openai:qwen4@sha256:63a160daa7b2c7eac713d2097c6d84d52d4ccf9a935788acdd610a563d39d286 \
     Qwen/Qwen4-35B-A3B \
     --revision c93e56b88723044caa5fb44d752795e41f7a0cc8 \
     --tokenizer-revision c93e56b88723044caa5fb44d752795e41f7a0cc8 \
     --code-revision c93e56b88723044caa5fb44d752795e41f7a0cc8 \
     --trust-remote-code --dtype bfloat16 --max-model-len 65536 \
     --enable-prefix-caching --enable-prompt-tokens-details
   ```

2. Wait until this answers:

   ```bash
   curl -fsS http://127.0.0.1:8000/v1/models
   ```

3. Try one case first. It shows in seconds whether the model understands the format.

   ```bash
   .venv/bin/python -m bench run --model Qwen/Qwen4-35B-A3B \
     --revision c93e56b88723044caa5fb44d752795e41f7a0cc8 --precision BF16 --hardware "1x H200 141 GB" \
     --case find_button --repeats 1 --out bench/results/qwen4-try.json
   ```

4. Run everything: the same command without `--case` and `--repeats`, and with another file for `--out`.

5. **Stop the model server** before the next model:

   ```bash
   docker rm -f bench-model
   ```

Then compare the three files. Publish them only as measured, with everything that `compare` prints below the table.

### Stop it completely

1. `docker rm -f bench-model`
2. Copy the files in `bench/results/` to your own computer.
3. **Delete the rented machine and its disk.** Stopping the test, closing the terminal or stopping the container does not
   end the rental. Check in the provider's list that both are gone.

Set an end time with the provider before you start, if it offers one. Ctrl+C ends a run early. The file
then holds what was measured until then and is marked as not complete.

### Look at these before you trust the numbers

- **Thinking must be off.** The test asks for that, and `Answers with thinking` must be 0.
- **Reuse of earlier work.** The server only ever adds to a conversation, so that the model server can reuse what it
  has read. All three models mix two kinds of attention, and vLLM has had problems with reuse for such models when
  pictures are added ([#43587](https://github.com/vllm-project/vllm/issues/43587), open, partly fixed in 0.29;
  [#75232](https://github.com/vllm-project/vllm/issues/75232), open). If `Prompt read from cache` is near 0%, the times
  say more about vLLM than about the model.
- **Places on the screen.** The prompt asks for places from 0 to 1000. H Company documents that scale for Holo4 in its
  [guide](https://hub.hcompany.ai/models-api/element-localization), and Qwen's own tools use it for Qwen models. The card
  of Agent-Venus does not say, but it is built on Qwen4. Many `Missed the control` would point to another scale.
- **Guessing ahead is off.** vLLM can speed up Qwen4 with its built-in draft module. Measure that in a separate run.
- **Temperature is 0,** so that a repeat is as similar as possible. It is not the setting the cards suggest.
