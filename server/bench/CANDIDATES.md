# The candidates

Checked on 24 December 2026 in the model cards, the file lists, the source of vLLM and the documentation of the server
programs. **None of these numbers is ours.** Each one says where it comes from:

- **maker**: the people who made the model say so.
- **other**: somebody else measured it.
- **estimate**: we worked it out, and nobody measured it.

[`candidates.toml`](candidates.toml) holds the exact versions and commands.

## Now: models for a live screen

Maximus is to watch the screen all the time. So these four come first, and a model gets a GPU only after it was good
enough behind a hosted service ([how](README.md#quality-first-behind-a-hosted-service)). None of them has passed that
gate without help yet.

| | [Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B) | [Muse-Glimmer-1.5-30B](https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B) | [DeepSeek-V4.1-Flash-1214](https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1214) | [Inkling-2-Small](https://huggingface.co/thinkingmachines/Inkling-2-Small) |
|---|---|---|---|---|
| Why it is here | The fastest of the four | Takes video, and the best maker's result of its size | The best result with a live screen | Between the others in speed |
| Commit | `c93e56b8` | `4bc2b405` | `1589ebaa` | `885d78bf` |
| Licence, also for business | Apache-2.0, yes | Apache-2.0, yes, with a policy for its use | MIT, yes | Apache-2.0, yes |
| Size | 35B, 3B active | 30B, all active | a large mixture of experts | 594B, 17B active (other) |
| Weights | 113.6 GB, or 60.2 GB in FP8 | 59.6 GB | 510.3 GB | 393.5 GB |
| Fits on one H200 | yes | yes | no | no |
| Thinking behind the hosted service | can be turned off | always, at least `low` | can be turned off | always, at least `minimal` |
| Whole tasks, OSWorld-50, live (FlashCUA) | 75.8% | 71.6%, version 1.0 | 87.6%, thinking `low` | not published |
| One turn, live (FlashCUA) | about 100 ms, 1 B300 | about 200 ms, 1 B300, version 1.0 | 134.9 ms, 4 B300 | 169.8 ms, 2 B300 |
| Whole tasks, OSWorld 2.1, thinking very hard (maker of Muse) | 17.2 | 32.1 | not published | not published |
| Pointing, ScreenSpot-Pro (maker of Muse) | 70.0 | 72.6 | not published | not published |

**Where the live numbers come from.** [FlashCUA](https://cmu-l3.github.io/blog/2026/flashcua/) sends a fast row of
pictures, and only the parts that have changed. Its authors measured Skydive at up to 88.3% in the same 50 tasks. Their
times need 4-bit weights and guessing ahead, which our test does not use, so ours will be longer. They
measured version 1.0 of Muse Glimmer and not 1.5. They also say that they would not yet use such untrained models for
real work.

**Models made for listening and watching at once are not there yet.** On the live test of
[MiniSkydive](https://arxiv.org/abs/2612.35593), with 1,000 points at most, Qwen3-Omni-30B got 45.8 and MiniCPM-o 4.5 got
12.3. MiniSkydive itself, which puts DeepSeek-V4.1-Flash behind separate parts for hearing and seeing, got 453.0.

**To watch:** [MiniCPM-o 5.5](https://github.com/OpenBMB/MiniCPM-o), 35B with 3B active, listens, watches and acts at the
same time. On 24 December 2026 only its service was open, and its weights were announced as "coming soon".

**Out:** Holo-3.1-4B. In our own run on 24 December 2026 it did something wrong in 36 of 135 cases, and in 9.6% it asked
for something with consequences that nobody wanted. How many cases it got right was not measured: our own question about
the finished request was unclear, and that counted against it.

## The first comparison: models that see and act

This table was made before that run, for one picture at a time.

| | [Holo-3.1-4B](https://huggingface.co/Hcompany/Holo-3.1-4B) | [Qwen4-35B-A3B-FP8](https://huggingface.co/Qwen/Qwen4-35B-A3B-FP8) | [Holo4-35B-A3B-FP8](https://huggingface.co/Hcompany/Holo4-35B-A3B-FP8) | [Agent-Venus-35BA3B](https://huggingface.co/inclusionAI/Agent-Venus-35BA3B) |
|---|---|---|---|---|
| Why it is here | Small and cheap to run | The best known general model of this size | Made for computer use | Built on Qwen4 for computer use, two days old |
| Commit | `8c88265a` | `96ea0a85` | `dbbd4137` | `f24ab440` |
| Licence, also for business | Apache-2.0, yes | Apache-2.0, yes | Apache-2.0, yes | Apache-2.0, yes |
| Size | 4B | 35B, 3B active | 35B, 3B active | 35B, 3B active |
| Download | 10.4 GB | 60.2 GB | 37.7 GB | 113.7 GB |
| GPU memory | 24 GB (estimate) | 39.7 GB for the weights, 48 GB or more | 48 GB (estimate) | 73 GB for the weights, 96 GB or more |
| Main memory for its word table | none | 20.5 GB | none | 41 GB |
| Pointing, ScreenSpot-Pro | 66.5 (maker) | 70.0, while thinking hard (other, a competitor) | not published | not published |
| Whole tasks, OSWorld | 75.8 (maker) | 61.2 on OSWorld-Verified (from the maker of Agent-Venus) | 80.8, in BF16 (maker) | 83.1 on OSWorld-Verified (maker) |
| Gives places as | 0 to 1000 | pixels (other) | 0 to 1000 | 0 to 999 |
| Runs code from its repository | no | yes | no | yes |

All four: one token for each 32 by 32 pixels, so about 1,000 for a picture of 1280 by 800 and 4,000 for 2560 by 1600
(estimate). All run in vLLM with prefix caching and structured output.

**Be careful with the pointing numbers.** Makers often measure while the model thinks first, and Maximus has no time for
that. For the larger sister of Holo-3.1-4B, the maker says 71.5. Somebody else measured 56.1 without thinking.

### Why one unreleased vLLM

Qwen4 needs vLLM 0.36, which is not released. The newest release, 0.35.0, cannot load it. So all four run in the same
nightly image of 24 December 2026, and only the model differs.

### Left out

| Model | Why |
|---|---|
| Holo4-27B | Its licence forbids business use |
| Holotron4 | A licence of its own |
| UI-Venus-2-9B | No licence yet. Worth adding when it has one |
| Holo-3.1-9B and 35B | Little better than the 4B, or replaced by Holo4 |
| duvo-eye-2 | Only points. **First reserve** if Holo4 points badly |
| UI-Venus-1.5-30B | Older. Reserve if reuse does not work with the others |
| Agent-Venus-125B, Qwen3.8-Flash-Next | Too large for one GPU |
| Qwen3.8-27B | All of its weights work on every word, so it is slower |
| Qwen3.5 and 3.6 | Replaced by Qwen4 and by models built on them |
| Fara1.5 | Browser and English only, and it thinks first |
| Gemma 4, GUI-Owl-1.5, MAI-UI, GTA1, Skydive-Reflex | Older or weaker at pointing, or not made for whole tasks |

## Models that hear

| | [Nemotron 3.5 ASR streaming](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b) | [Voxtral Mini 4B Realtime](https://huggingface.co/mistralai/Voxtral-Mini-4B-Realtime-2602) | [Nemotron speech streaming, English](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b) |
|---|---|---|---|
| Why it is here | Small, fast, many languages | More exact, and runs in vLLM too | The one to beat in English |
| Commit | `1c8deaec` | `8160ae27` | `ebe59e5a` |
| Licence, also for business | OpenMDW-1.1, yes | Apache-2.0, yes | NVIDIA Open Model License, yes according to its card |
| Languages | 40 | 13 | English |
| Download | 0.74 GB | 17.7 GB | 0.70 GB |
| GPU memory | 1 to 2 GB (estimate) | 16 GB (maker) | 1 to 2 GB (estimate) |
| Delay as we run it | 160 ms | 240 ms | 160 ms |
| Word errors in English, FLEURS | 8.9% at 160 ms (maker) | 5.9% at 240 ms (maker) | not published |
| Word errors in Spanish, FLEURS | 4.6% at 160 ms (maker) | 4.6% at 240 ms (maker) | does not know it |
| Server | [NeMo-Speech.cpp](https://github.com/NVIDIA/NeMo-Speech.cpp) 0.4.0 | vLLM, the same image | NeMo-Speech.cpp 0.4.0 |

The delay is how much sound the model waits for. Computing comes on top. Nobody has published how these three behave in
silence and noise, or whether they lose a "don't".

### Models that hear a whole sentence again

Nemotron keeps showing words while a person speaks. When the sentence has ended, one of these hears all of it once more
([how](../README.md#every-sentence-is-heard-twice)). Looked up on 27 December 2026. **None of them has run here yet.**

| | [Cohere Transcribe 2.0 Nano](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano) | [Qwen3-ASR 1.7B](https://huggingface.co/Qwen/Qwen3-ASR-1.7B) | [Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) |
|---|---|---|---|
| Licence, also for business | Apache-2.0, yes | Apache-2.0, yes | CC-BY-4.0, yes |
| Download, with 8 bits | 473 MB, and 18 MB for llama.cpp | 2521 MB, and 18 MB for llama.cpp | 714 MB. NeMo-Speech.cpp is there |
| Word errors, Open ASR Leaderboard (as Cohere shows it) | 5.77% | 6.15% | 6.95% |
| The same in meetings (AMI) | 7.70% | 8.31% | 9.01% |
| Names and numbers right, VoiceCodeBench (as Cohere shows it) | 86.6% | 86.6% | 77.7% |
| Word errors, [an independent test](https://kingy.ai/blog/cohere-transcribe-2/) that calls the first ones equal | 9.27% | 9.63% | 9.21% |
| Words where nobody speaks, [Hush-Bench](https://huggingface.co/datasets/udgamlabs/hush-bench) | 0.61% (maker) | 0% | 1.2% |
| Time for 11 s of sound, [transcribe.cpp](https://github.com/handy-computer/transcribe.cpp/tree/main/docs/models) | 222 ms on an M1 | 243 ms on an M4 Max | 60 ms on an M4 Max |
| Can be told which words to expect | no | [yes](https://arxiv.org/html/2608.05759): errors in listed words fell from 21.6% to 11.3% | no |

**We suggest Nano:** as exact as the largest ones here, small, and fast enough on an old chip. We are fairly sure of its size
and delay, and less sure that it is the best for one person's voice, because the tests differ by less than voices do. Qwen is
the one to try if names stay wrong. Nemotron itself, hearing the whole sentence, needs no download: with made-up voices it
wrote 5.2% wrong words in 10 hard sentences, where it had written 8.7% live.

### Left out

| Model | Why |
|---|---|
| Whisper large-v3-turbo | More word errors (11.8% in the independent test above), and it writes words where nobody speaks in 58% or more of Hush-Bench, unless something else finds the speech first |
| Cohere Transcribe 2.0, 2B | A little more exact than Nano, and about three times slower |
| Qwen3-ASR 0.6B | Not more exact than Nano, and larger |
| SenseVoice-Small | More word errors in English (8.5% on FLEURS, Nano 5.1%) |
| Voxtral Mini Realtime on a Mac | 1.8 s for 11 s of sound on an M4 Max |
| Apple's SpeechTranscriber | It needs the person's permission, which an app can ask for and a program in the background hardly can. So it belongs in `mac/`. It takes no expected words, which only DictationTranscriber does |
| Kyutai STT | Waits for 0.5 to 2.5 seconds |
| Qwen3-ASR, live | Works in pieces of 5 seconds |
| VibeVoice | Works in pieces of about 3 seconds |
| Cohere Transcribe, Nemotron Transcribe, live | Need the whole recording |
| Whisper, sent piece by piece | Not made for it: it changes and invents words |
| Parakeet unified and multitalker | English only, and the English Nemotron stands for them |
| GigaAM Multilingual | No server for it, and it runs code from its repository |
| Moonshine | A separate model for each language, and we found no server for it |

## The voice of the test

[Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) (Apache-2.0) speaks the sentences. One of the packages that it
needs is under the GPL, so it runs as a separate program that is not part of Maximus. The voices that come with macOS are
not used: their licence does not allow it.
