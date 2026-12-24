# The candidates

Checked on 24 December 2026 in the model cards, the file lists, the source of vLLM and the documentation of the server
programs. **None of these numbers is ours.** Each one says where it comes from:

- **maker**: the people who made the model say so.
- **other**: somebody else measured it.
- **estimate**: we worked it out, and nobody measured it.

[`candidates.toml`](candidates.toml) holds the exact versions and commands.

## Models that see and act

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
| Qwen3.8-27B, Muse Glimmer 1.5 | All of their weights work on every word, so they are slower |
| Qwen3.5 and 3.6 | Replaced by Qwen4 and by models built on them |
| Fara1.5 | Browser and English only, and it thinks first |
| Gemma 4, GUI-Owl-1.5, MAI-UI, GTA1, Skydive-Reflex | Older or weaker at pointing, or not made for whole tasks |

## Models that hear

| | [Nemotron 3.5 ASR streaming](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b) | [Voxtral Mini 4B Realtime](https://huggingface.co/mistralai/Voxtral-Mini-4B-Realtime-2602) | [Nemotron speech streaming, English](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b) |
|---|---|---|---|
| Why it is here | Small, fast, many languages | More exact, and runs in vLLM too | The one to beat in English |
| Commit | `ea30d66d` | `8160ae27` | `ebe59e5a` |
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

### Left out

| Model | Why |
|---|---|
| Kyutai STT | Waits for 0.5 to 2.5 seconds |
| Qwen3-ASR | Works in pieces of 5 seconds |
| VibeVoice | Works in pieces of about 3 seconds |
| Cohere Transcribe, Nemotron Transcribe | Need the whole recording |
| Whisper, sent piece by piece | Not made for it: it changes and invents words |
| Parakeet unified and multitalker | English only, and the English Nemotron stands for them |
| GigaAM Multilingual | No server for it, and it runs code from its repository |
| Moonshine | A separate model for each language, and we found no server for it |

## The voice of the test

[Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) (Apache-2.0) speaks the sentences. One of the packages that it
needs is under the GPL, so it runs as a separate program that is not part of Maximus. The voices that come with macOS are
not used: their licence does not allow it.
