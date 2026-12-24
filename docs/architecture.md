# Architecture

Nothing here is built yet. Figures are targets or estimates unless a source is given.

```
+------------------- Person's computer (trusted) -------------------+
| Bar and overlay | Screen capture | Microphone                     |
| Core: action queue, safety rules, Stop, takeover, connection      |
+---------+-------------------------------------------^-------------+
          | changed pictures, voice, typed text       | proposed actions,
          v                                           | on-screen text
+------------------------- Live server ---------------+-------------+
| Speech to text | Action model | Background check | Task log       |
+-------------------------------------------------------------------+
```

## The app

- **Mac app in Swift:** bar, overlay, capture, microphone and permissions.
- **Shared core in Rust:** the action queue, safety rules, Stop, takeover and the connection. The Windows app will
  use the same core.

## The live server

One container handles a session: pictures, voice, text and actions. It is meant to run on Semafore or on a person's
own GPU machine, from the same image.

| Layer | What we use | Its job |
|---|---|---|
| Session runtime | [semafore-sdk](https://github.com/semafore-inc/semafore-sdk) | Live connection, interruptions, dropping cancelled output, shared context, background tasks |
| Agent logic | Our own small loop | Decide whether to act, wait, ask or ignore |
| Model serving | vLLM | Run the action model |
| Safety and input | The app | Allow and carry out each action |

**No agent framework in the live loop.** The loop must react while the person is mid-sentence and drop stale actions at
once. The runtime already owns the session, so a second system tracking the same state would add work without a benefit.
A framework such as LangGraph may suit long background jobs later. It would run as a background task, outside the live
loop, and only if our own planner becomes hard to manage.

### Closing gaps

When the runtime lacks something Maximus needs, we build it. Where it goes depends on who else can use it:

| The missing piece | Where it goes |
|---|---|
| Useful to any realtime agent | semafore-sdk |
| Specific to controlling a desktop, or to this product | This repository |

Anything added to semafore-sdk must be general purpose. At least two unrelated kinds of app could use it, its names and
defaults assume nothing about desktops or Maximus, developers can replace or extend its parts, and existing apps are
unaffected unless they turn it on. If it cannot meet that, it stays here.

Everything a person needs to run their own server must be in one of these two public repositories.

Gaps we know about:

| Gap | Where |
|---|---|
| Words while the person is still speaking, from any streaming speech model. Tested: the runtime can start, keep and cancel work from partial words, but its microphone path waits for speech to end | semafore-sdk |
| Updates that arrive close together can reach the app out of order | semafore-sdk |
| A native Mac client for the runtime's protocol | Swift client in this repository first, then semafore-sdk once it is stable |
| Changed areas from any video source, at a higher rate | semafore-sdk |
| Light, fast actions. Durable actions stay for consequential steps such as sending | General mechanism in semafore-sdk, desktop actions here |

## The loop

1. The app compares each new picture with the last and sends only what changed, plus a full picture regularly.
2. Speech becomes a growing transcript. Each word keeps its time.
3. The action model sees the screen, the transcript and the task log. It can act, wait, ask or ignore.
4. Actions come back as short text commands. The app runs each one as soon as its line is complete.
5. Every action names the task version, the picture it was based on and its target. The app checks all three again
   just before it clicks.
6. A slower check compares the screen before and after. A step is shown as done only when it is confirmed.

New speech that corrects the request cancels waiting actions. Speech that adds to it does not.

## Models

Models are replaceable. These are the first candidates. We have not tested them ourselves yet.

| Role | Candidates |
|---|---|
| Seeing and acting | [Agent-Venus-35BA3B](https://huggingface.co/inclusionAI/Agent-Venus-35BA3B), [Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B), [Holo4-35B-A3B](https://huggingface.co/Hcompany/Holo4-35B-A3B) |
| Speech to text | [Nemotron Streaming](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b), [Nemotron 3.5](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b) |

The action model will be chosen by one test that measures speed and success together, with thinking turned off.

## Latency targets

| Moment | Target |
|---|---|
| Screen change to action, typical | 350 ms |
| Screen change to action, 95% of the time | 500 ms |
| Stop, on the device, 95% of the time | 50 ms |

What should help most:

1. Never rewrite earlier context, so the model server can reuse it.
2. Send pictures when the screen changes, not on a timer.
3. Keep actions to a few tokens and run them as they arrive.
4. Handle exact commands such as "scroll down" on the device.

## Room for speech later

The second version adds a voice model beside the action model. To avoid a rewrite, the first version already has a
shared task log, separate fields for what is shown and what could be said, an audio path in both directions, and
separate controls for "stop talking" and "stop acting".

## Ideas we learned from

We write our own code. These projects shaped the design:

- [MiniSkydive](https://arxiv.org/abs/2612.35593): act first, check afterwards, and cancel waiting actions when the
  person interrupts.
- [FlashCUA](https://cmu-l3.github.io/blog/2026/flashcua/): compact actions, changed areas only, and preparing
  shorter context in idle moments.
- [Open-Skydive-Reflex](https://huggingface.co/zachreichert2000/Open-Skydive-Reflex-4B-v5.0): match "that one" to
  the moment the word was spoken.
- [Cua Driver](https://github.com/trycua/cua): work in an app without taking the person's focus.
