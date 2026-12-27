# Architecture

This describes the code on `main`. [The roadmap](roadmap.md#where-it-stands) lists what works and under which
conditions. Figures are targets or estimates unless a source is given.

```
+------------------- Person's computer (trusted) -------------------+
| App (Swift): bar, overlay, capture, microphone, input             |
|              speech to text, if downloaded                        |
| Core (Rust): action queue, safety rules, approvals, Stop, takeover|
+---------+-------------------------------------------^-------------+
          | pictures, words or voice, typed text,     | proposed actions,
          | control names, results                    | checks, on-screen text
          v                                           |
+------------------------- Live server ---------------+-------------+
| Speech to text | Live loop | Gate and holding | Checker           |
+---------+-------------------------------------------^-------------+
          v                                           |
+------------------------- Model server --------------+-------------+
| Action model (vLLM, a hosted service, or a script for tests)      |
+-------------------------------------------------------------------+
```

## One request, step by step

1. **Words.** The person types, or speaks. With the download for speech, the Mac turns speech into text itself
   ([`MaximusHearing`](../mac/Sources/MaximusHearing)) and sends words with their times as `maximus.words`. Otherwise
   the app sends sound, and the server needs a recogniser ([`speech.py`](../server/src/maximus_server/speech.py)).
2. **Pictures.** The app captures the main display ([`ScreenCapture.swift`](../mac/Sources/MaximusSystem/ScreenCapture.swift)),
   without hidden apps. If the server offers it, the app sends only the areas that changed, and a full picture from
   time to time ([`ServerConnection.swift`](../mac/Sources/MaximusLink/ServerConnection.swift)). The server puts them
   together ([`pictures.py`](../server/src/maximus_server/pictures.py)).
3. **Hearing.** The server tells more detail from a correction, giving up and side talk
   ([`hearing.py`](../server/src/maximus_server/hearing.py)). Words that may stop or limit the work hold every step.
4. **The model.** It gets the words, the picture and what happened so far. It answers in short lines, such as a step,
   `wait` or a question ([line format](../server/LINE_FORMAT.md)). The server reads each line as it arrives
   ([`lines.py`](../server/src/maximus_server/lines.py)).
5. **Gate and holding.** The server may hold a step back or drop it, for example one that would do what the person
   said not to do ([`gate.py`](../server/src/maximus_server/gate.py),
   [`holding.py`](../server/src/maximus_server/holding.py)). Before the sentence is over, only steps that should
   change nothing go out ([`harmless.py`](../server/src/maximus_server/harmless.py)).
6. **The core decides.** It drops a step from an old version of the request, has the app read the real control under
   the point, and judges that control ([`advance.rs`](../core/src/machine/advance.rs),
   [`safety.rs`](../core/src/safety.rs)). A step that sends, pays, deletes and the like asks first
   ([`approval.rs`](../core/src/approval.rs)). If the spot looks different from the picture that the step was based
   on, it can end as `stale` with `screen_moved`, and the model looks again.
7. **Input.** The app clicks or types ([`InputRunner.swift`](../mac/Sources/MaximusSystem/InputRunner.swift)) and
   reports the result and the last picture from before the input ended.
8. **Check.** A second question to the model compares pictures from before and after
   ([`proof.py`](../server/src/maximus_server/proof.py), [`checker.py`](../server/src/maximus_server/checker.py)). By
   default not every step is checked on its own: a step is checked if it may not have run or if the model wants to
   repeat it. A request is called done only after a check.

## The app

- **Mac app in Swift.** The parts are under [`mac/Sources`](../mac/Sources): `MaximusSystem` (real screen,
  microphone, Accessibility, input), `MaximusKit` (session and messages), `MaximusLink` (the connection),
  `MaximusUI`, `MaximusSetup` and `MaximusHearing`.
- **Core in Rust** ([`core/`](../core/README.md)). It has no clock, threads, network, screen or input code. The app
  gives it events and carries out the effects that it returns. A Windows app is meant to use it too. None exists yet.

## The live server

A Python program on [semafore-sdk](https://github.com/semafore-inc/semafore-sdk). The session is one class,
`LiveSession`, built from a chain of classes: state, checking ([`proof.py`](../server/src/maximus_server/proof.py)),
holding ([`holding.py`](../server/src/maximus_server/holding.py)), questions to the model
([`work.py`](../server/src/maximus_server/work.py)), listening, watching and more, ending in
[`session.py`](../server/src/maximus_server/session.py). [The server's README](../server/README.md#how-it-works) lists
the modules.

**No agent framework in the live loop.** The loop must react while the person is mid-sentence and drop stale actions at
once. The runtime already owns the session, so a second system tracking the same state would add work without a benefit.
A framework such as LangGraph may suit long background jobs later. It would run as a background task, outside the live
loop, and only if our own planner becomes hard to manage.

### What depends on the Semafore version

The lock files install `semafore==0.1.1`. [`newer.py`](../server/src/maximus_server/newer.py) checks what the
installed version can do.

| With 0.1.1 | With a newer version that has it |
|---|---|
| At most 1 picture a second, of 256 KiB | 4 a second, of 1 MiB |
| Whole pictures only | Only the changed areas |
| `maximus-server` starts without voice, so speech works only with the download on the Mac | The server's recogniser is used, with words while the person speaks |

The Mac app also needs Semafore's Swift client, which is not published. A default build leaves it out
([`Package.swift`](../mac/Package.swift)), and then the app has no server to connect to.

### Where new pieces go

| The missing piece | Where it goes |
|---|---|
| Useful to any realtime agent | semafore-sdk |
| Specific to controlling a desktop, or to this product | This repository |

Anything added to semafore-sdk must be general purpose. At least two unrelated kinds of app could use it, its names and
defaults assume nothing about desktops or Maximus, developers can replace or extend its parts, and existing apps are
unaffected unless they turn it on. If it cannot meet that, it stays here.

Everything a person needs to run their own server must be in one of these two public repositories. The unpublished
Swift client does not meet this yet.

## Models

Models are replaceable. The server has a client for vLLM, one for a hosted service and a scripted one for tests
([`models/`](../server/src/maximus_server/models)). **No action model has been chosen or measured.**
[The bench](../server/bench/README.md) compares candidates on made-up screens, and
[CANDIDATES.md](../server/bench/CANDIDATES.md) says which. Speech on the Mac uses NVIDIA's
[Nemotron Streaming](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b).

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

Where these four stand: the server only adds to what it told the model, but it starts a shorter conversation
after a few pictures ([`tidying.py`](../server/src/maximus_server/tidying.py)). The app sends pictures when the screen
changes. Actions are short lines that run as they arrive. Exact commands on the device are not built.

**No target has been measured with a real model.** The bench has tools that measure the server's own share
(`python -m bench delays` and `python -m bench.moments`, see [the bench](../server/bench/README.md#what-the-server-itself-adds))
and a load test of a model server ([`load.py`](../server/bench/load.py)).

## Room for speech later

A second version may add a voice model beside the action model. It is not built. The contract keeps a separate
`speech` field in replies for it ([contract](../contract/README.md)).

## Ideas we learned from

We write our own code. These projects shaped the design:

- [MiniSkydive](https://arxiv.org/abs/2612.35593): act first, check afterwards, and cancel waiting actions when the
  person interrupts.
- [FlashCUA](https://cmu-l3.github.io/blog/2026/flashcua/): compact actions, changed areas only, and preparing
  shorter context in idle moments.
- [Open-Skydive-Reflex](https://huggingface.co/zachreichert2000/Open-Skydive-Reflex-4B-v5.0): match "that one" to
  the moment the word was spoken.
- [Cua Driver](https://github.com/trycua/cua): work in an app without taking the person's focus.
