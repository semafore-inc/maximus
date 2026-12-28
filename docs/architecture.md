# Architecture

This describes the code in this repository. [The roadmap](roadmap.md#where-it-stands) lists what works and under which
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

On a person's own Mac, the live server is no program of its own to look after: it is inside the app, with its own Python, and
the app starts and ends it ([`MaximusServer`](../mac/Sources/MaximusServer)). It listens on 127.0.0.1 only. The same server
can run [on another computer](../server/SELF_HOSTING.md).

## One request, step by step

Steps 3 to 5 and 8 describe the old loop of the server. Since December 2026 the [thin loop](#two-loops-in-the-server) does the
work by default. It has the same messages and the same core, and fewer parts.

1. **Words.** The person types, or speaks. With the download for speech, the Mac turns speech into text itself
   ([`MaximusHearing`](../mac/Sources/MaximusHearing)) and sends words with their times as `maximus.words`. Otherwise
   the app sends sound, and the server needs a recogniser ([`speech.py`](../server/src/maximus_server/speech.py)).
   With speech on the Mac, the shape of a sentence decides how much quiet ends it
   ([`Endpoint.swift`](../mac/Sources/MaximusKit/Endpoint.swift)), and a spoken "stop" ends the work without the server
   ([`SpokenStop.swift`](../mac/Sources/MaximusKit/SpokenStop.swift)). A short command such as "scroll down" goes to the
   core as a step, if nothing else is under way, and needs no model
   ([`SimpleRequest.swift`](../mac/Sources/MaximusKit/SimpleRequest.swift)). The server is told of it afterwards.
2. **Pictures.** The app captures one display at a time, the one that the person works on ([`ScreenCapture.swift`](../mac/Sources/MaximusSystem/ScreenCapture.swift)),
   without hidden apps. If the server offers it, the app sends only the areas that changed, and a full picture from
   time to time ([`ServerConnection.swift`](../mac/Sources/MaximusLink/ServerConnection.swift)). The server puts them
   together ([`pictures.py`](../server/src/maximus_server/pictures.py)).
3. **Hearing.** The server tells more detail from a correction, giving up and side talk
   ([`hearing.py`](../server/src/maximus_server/hearing.py)). Words that may stop or limit the work hold every step.
   Each request has a mode: do it, show it, help the person do it, or watch for something
   ([`guiding.py`](../server/src/maximus_server/guiding.py)). Only "do" lets a click or a key out. The app is told the mode
   in `maximus.task`, and the bar says it.
4. **The model.** It gets the words, the picture and what happened so far. It answers in short lines, such as a step,
   `wait` or a question ([line format](../server/LINE_FORMAT.md)). The server reads each line as it arrives
   ([`lines.py`](../server/src/maximus_server/lines.py)). It is not asked while a step is out or the screen still moves
   after one, because such an answer could not be used ([`steady.py`](../server/src/maximus_server/steady.py)).
5. **Gate and holding.** The server may hold a step back or drop it, for example one that would do what the person
   said not to do ([`gate.py`](../server/src/maximus_server/gate.py),
   [`holding.py`](../server/src/maximus_server/holding.py)). A step that goes beyond the request is held, and the person
   is asked ([`intent.py`](../server/src/maximus_server/intent.py)). Before the sentence is over, only steps that should
   change nothing go out, and a click that one more click undoes, once its part of the sentence is over
   ([`harmless.py`](../server/src/maximus_server/harmless.py), [`clear.py`](../server/src/maximus_server/clear.py)).
6. **The core decides.** It drops a step from an old version of the request, has the app read the real control under
   the point, and judges that control ([`advance.rs`](../core/src/machine/advance.rs),
   [`safety.rs`](../core/src/safety.rs)). A step that sends, pays, deletes and the like asks first
   ([`approval.rs`](../core/src/approval.rs)). If the spot looks different from the picture that the step was based
   on, it can end as `stale` with `screen_moved`, and the model looks again.
7. **Input.** The app clicks or types ([`InputRunner.swift`](../mac/Sources/MaximusSystem/InputRunner.swift)) and
   reports the result and the last picture from before the input ended. To keep the person's app in front, it can ask a
   native control to press itself ([`QuietPress.swift`](../mac/Sources/MaximusSystem/QuietPress.swift)).
8. **Check.** A second question to the model compares pictures from before and after
   ([`proof.py`](../server/src/maximus_server/proof.py), [`checker.py`](../server/src/maximus_server/checker.py)). By
   default not every step is checked on its own: a step is checked if it may not have run or if the model wants to
   repeat it. Each kind of step has an effect that is expected of it, and one more that could do it twice waits until
   that is clear ([`effects.py`](../server/src/maximus_server/effects.py)). A request is called done only after a check.
9. **If it does not finish,** the bar says which steps were done and which one was not, from what the core reported, and
   offers to go on, to point at the place, or to try what is left
   ([`NotFinished.swift`](../mac/Sources/MaximusKit/NotFinished.swift)). These are ordinary typed words to the server.

## The app

- **Mac app in Swift.** The parts are under [`mac/Sources`](../mac/Sources): `MaximusSystem` (real screen,
  microphone, Accessibility, input), `MaximusKit` (session and messages), `MaximusLink` (the connection),
  `MaximusUI`, `MaximusSetup` and `MaximusHearing`.
- **Core in Rust** ([`core/`](../core/README.md)). It has no clock, threads, network, screen or input code. The app
  gives it events and carries out the effects that it returns. A Windows app is meant to use it too. None exists yet.

## The live server

A Python program on [semafore-sdk](https://github.com/semafore-inc/semafore-sdk).

### Two loops in the server

- **The thin loop** ([`thin/`](../server/src/maximus_server/thin)) is the usual one. It carries out what the model writes, looks
  at a fresh picture and asks again. A reviewer, a second question to the model, decides whether a request is done. It keeps
  tasks apart: something else that the person asks for puts the open one aside, and they can go back to it.
- **The old loop** comes back with `MAXIMUS_LOOP=old`. It stays until both have been
  [compared on the same real tasks](../server/bench/realtasks/README.md).

### The old loop

The session is one class, `LiveSession`, built from a chain of classes: state, checking ([`proof.py`](../server/src/maximus_server/proof.py)),
holding ([`holding.py`](../server/src/maximus_server/holding.py)), questions to the model
([`work.py`](../server/src/maximus_server/work.py)), listening, watching and more, ending in
[`session.py`](../server/src/maximus_server/session.py). [The server's README](../server/README.md#how-it-works) lists
the modules. The chain has grown long, and [splitting it](roadmap.md#what-is-still-open) is not done.

When an app connects, the server says in `maximus.ready` which versions and models run
([`revisions.py`](../server/src/maximus_server/revisions.py)), what its Semafore lets through, and the host of a hosted
model service, never its whole address or a key. The app shows this in setup and in Settings > About.

**No agent framework in the live loop.** The loop must react while the person is mid-sentence and drop stale actions at
once. The runtime already owns the session, so a second system tracking the same state would add work without a benefit.
A framework such as LangGraph may suit long background jobs later. It would run as a background task, outside the live
loop, and only if our own planner becomes hard to manage.

### What depends on the Semafore version

The lock files install `semafore==0.1.1`, the newest on the package index. [`newer.py`](../server/src/maximus_server/newer.py) checks what the
installed version can do.

| With 0.1.1 | With a newer version that has it |
|---|---|
| At most 1 picture a second, of 256 KiB | 4 a second, of 1 MiB |
| Whole pictures only | Only the changed areas |
| `maximus-server` starts without voice, so speech works only with the download on the Mac | The server's recogniser is used, with words while the person speaks |

The Mac app also needs the Swift client of the same library, which is not published. A default build leaves it out
([`Package.swift`](../mac/Package.swift)), and then the app cannot connect to a server, not even to its own.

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
([`models/`](../server/src/maximus_server/models)). **One is used, and none has been measured:** the app asks DeepSeek V4.1 Flash unless the
person picks another one, and only a comparison can say which is best.
[The bench](../server/bench/README.md) compares candidates on made-up screens, and
[CANDIDATES.md](../server/bench/CANDIDATES.md) says which. [`modeleval`](../server/bench/modeleval/README.md) asks several
models the same recorded questions, and has only run with scripted ones. Speech on the Mac uses NVIDIA's
[Nemotron Streaming](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b).

The best one will be found by one test that measures speed and success together, with thinking turned off.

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
changes. Actions are short lines that run as they arrive. A fixed list of English phrases runs on the device.

**No target has been measured with a real model.** The bench has tools that measure the server's own share
(`python -m bench delays` and `python -m bench.moments`, see [the bench](../server/bench/README.md#what-the-server-itself-adds))
and a load test of a model server ([`load.py`](../server/bench/load.py)). In use, the server's log says for each request
where the person waited, and for what ([`waiting.py`](../server/src/maximus_server/waiting.py)).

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
