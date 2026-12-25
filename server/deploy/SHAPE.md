# How the server is hosted, and why

**One container for each copy of the model, with all the GPUs that the model needs. It holds the live server, the vision
model and the speech recogniser, and they talk over the machine's own loopback. Several sessions share it.**

```
 Mac ── wss ──> gateway ──> front ──> live server ──> vLLM ──> GPU
                              │            └────────> speech (when chosen)
                              └ one port, one container, no way out to the internet
```

## The choices

| Shape | Path of a picture | Why, or why not |
|---|---|---|
| **One container with everything** | Mac → gateway → GPU machine | **Chosen.** The shortest path, and pictures stay on one machine. The server needs little CPU, which a GPU machine has to spare |
| The server on a cheap machine, the model in an app of its own | Mac → gateway → server → gateway → GPU machine | Semafore has no private network between apps. Each question would go through the public gateway again, with a grant of its own. Worth it only when one server needs many GPUs |
| A shared model service | as above | Not our choice of model or cache, and pictures would leave our app |
| One session for each GPU | as chosen | A person speaks to Maximus for a few seconds a minute. The GPU would mostly wait, and be paid for |

## Sharing a GPU

- vLLM works on the questions of all sessions at once. `MAXIMUS_PLACES` says how many sessions may be there. **8 is a
  guess.** It has to be measured with the chosen model: the most sessions for which the first words still come in time.
- When answers begin too slowly (`MAXIMUS_SLOW_SECONDS`), the server reports that it takes nobody new. Those who are
  there stay.
- vLLM remembers the start of prompts, which makes answers faster. Each conversation gets a secret salt, so nobody can
  find out from the speed of an answer what somebody else has said.
- The container is kept after a session (`"recycle": "reuse"`). A restart would load the model again each time. So the
  separation of people is up to the server, which gives every connection a session of its own.
- The live server has more ways in than the one for sessions. The front lets nobody near them: it writes the request
  itself, and passes on what the device sends only once the server has opened that session.
  [`test_no_way_around.py`](tests/test_no_way_around.py) tries to get past it.

## A full machine

The front answers a new session with 429 before it opens. Semafore's gateway then tries another copy once, and starts
one more if `--most` allows it. Otherwise the app gets 503 with `Retry-After` and tries again. Nobody who is in a
session notices.

**Who does nothing makes room.** When every place is taken, the connection that has had no open request for the longest
time is ended, if that is at least half an hour (`MAXIMUS_REST_MINUTES`). So one place stays free for the next person,
unless everybody has worked lately. The app gets code 1013 with `making_room`.
**This does not work well yet:** the Mac app does not know that reason. It connects again after half a second and can
take the free place itself. What should change is
[further down](#what-somebody-notices-who-only-has-it-open).
This needs a live server that says when a request is open. With one that cannot, nobody counts as doing nothing.

## What a connection without work costs

In the contract's live view, the screen is also sent while no request is open. **Everything here is calculated, nothing
is measured.** The assumptions are 200 KB for a whole picture and 20 KB for a changed area. A day is the 12 hours that
one person may be connected.

| For one connection, from the Mac to the server | At once | An hour | A day |
|---|---|---|---|
| A still screen: no picture, and `maximus.seen` every 3 seconds the other way, about 250 bytes with all headers | 0.7 kbit/s | 0.3 MB | 4 MB |
| Small changes: 1 area a second | 160 kbit/s | 72 MB | 0.9 GB |
| Constant changes, such as a film: 10 areas a second | 1.6 Mbit/s | 720 MB | 8.6 GB |
| The same with whole pictures: 4 a second, the most that the server takes today | 6.4 Mbit/s | 2.9 GB | 35 GB |

- **A place.** Each connection takes one, whether it works or not. With 8 places, 8 people who only have Maximus open
  fill a machine, and send it up to 51 Mbit/s in the worst row.
- **Memory.** Pictures of the last 10 seconds are 8 MB for each connection in the last row, and at most 42 MB with
  pictures of 1 MB, the largest that the server takes. For 8 people that is up to 336 MB.
- **The GPU does almost no work for it, but it stays rented.** The model reads new pictures ahead for two minutes after
  somebody has spoken, at most one a second (`MAXIMUS_READ_AHEAD`). After that it does nothing. With `--warm 0`, a
  machine can only be given back when nobody is connected. One person with the live view then keeps it for up to 12
  hours a day, instead of the minutes of real work. This is by far the largest cost of an idle connection.
- **More places cost little**, as long as few people work at the same time: `MAXIMUS_SLOW_SECONDS` protects those who
  do. How many are right has to be measured.

## A cold start

The container starts vLLM, waits until the model is loaded, asks it one question, and only then says that it is healthy.
No person waits for a first, slow answer. The start is reported in parts (`engines`, `first_answer`).

**How long it takes. Calculated, not measured:**

| Model | GPUs | Files | A new machine | A restart, files already there |
|---|---|---:|---:|---:|
| Holo4 | 1 H100 | 38 GB | 11 to 12 min | 3 to 4 min |
| Qwen4 | 1 H100 | 60 GB | 11 to 12 min | 3 to 5 min |
| Muse Glimmer 1.5 | 1 H200 | 60 GB | 11 to 12 min | 3 to 5 min |
| Inkling 2 | 2 B300 | 394 GB | 33 to 42 min | 6 to 14 min |
| DeepSeek V4.1 Flash | 4 B300 | 510 GB | 42 to 52 min | 7 to 18 min |

- A new machine is the sum of: getting the machine (2.5 min), downloading the image and the model side by side (the
  image takes 4 to 5 min, the model 2 to 25), checking the files, reading them into the GPU, and the rest of vLLM's start.
- The speeds come from one start of another, smaller model on an H100. The rest of vLLM's start, 167 s, comes from one
  start of Qwen4 on an H200, which took 196 s with the files there. For the other models it is a guess, and with several
  GPUs it is probably longer. The two ends of each range are a slow and a fast disk.
- For the three smaller models the image takes longer than the model. A machine that already has the image would save 1
  to 3 minutes. Keeping vLLM's compiled code saves a part of the 167 s. Neither saves more than that. Only a copy
  that is already loaded, or one that is restored from a snapshot of its memory, is there in seconds.

**So nobody may be the one who waits for it:**

1. **One loaded copy always waits**: `--warm 1`, the default. It costs a GPU all the time. A first deployment needs it
   too, because nothing else starts a copy that shows whether it works. With `--warm 0`, the first person after a quiet
   time waits for all of the above.
2. **The next copy must start before the last place is taken.** As `release.py` deploys it today, it does not: only one
   copy is allowed, and with `--most 2` the second one starts when the ninth person comes. That person waits 11
   minutes. A share of spare places has to be set as well. With 8 places and half as many again, the second copy
   starts with the sixth person, and two more can come while it loads. **Not built yet.**
3. **The app connects when it opens.** It does, if the live view is on. Without the live view it connects at the first
   use, and a wait falls there.
4. **The app says that Maximus is starting.** It does not yet. It says "Connecting" and "No connection to your server".
   It also gives up: each try waits 10 seconds and uses up a grant, and after 10 grants without a session the app stops
   until the person does something. By calculation that is after about 10 minutes, so before a new machine is
   ready. Each of these tries also takes 40 seconds from both daily limits. A start must not count as a failure.

## What somebody notices who only has it open

The live view stays on for as long as Maximus is open. Three limits could end it. Read in the code, not tried:

| Limit | What happens | Noticed? |
|---|---|---|
| `idle_timeout_s`, 10 minutes | Nothing. It counts messages in both directions, and the server sends `maximus.seen` every 3 seconds, even for a still screen | No |
| `max_duration_s`, one hour | The platform cuts the connection without a word before, even in the middle of a request. The app connects again after about half a second and sends the whole picture | **Yes**: every hour the bar says for a second or two that there is no connection. Words spoken in that moment are lost. With several copies a running request can be lost too |
| `making_room`, 30 minutes without a request | Only when every place is taken. The front ends the quietest connection, and the app comes straight back | **Yes**, the same flash. It can repeat, and the new person may still not get the place |

There is a fourth: after 12 hours connected in a day, the sign-in service gives no new grant, and the live view stays
off until the next day (UTC).

What should change. **None of it is built:**

- **The hour:** allow a longer session, up to 12 hours, in `app.json` and in the grant. Shortly before the end, the
  front closes the connection itself, at a moment when no request is open and nobody speaks.
- **Making room:** start another copy instead. Ending somebody's connection is only for when no more copies are allowed,
  and then the app has to know the reason, wait longer, and say so.
- **The app:** a connection that is back within two seconds needs no message.

## A deployment

This is also how one model takes the place of another. Nobody waits for the new one to load.

1. The new copy starts beside the old one and gets sessions only once it is healthy. New sessions then go there. It is
   one copy, however many old ones there are, so the next one must be allowed to start (`--most`).
2. Sessions on the old copy go on until they end, at most for `max_duration_s` (one hour). Until then both are paid for.
   Moving each session at a quiet moment instead would be better: nobody would notice, and the old copy could go within
   minutes. For that the front has to hear early that its copy is being replaced. **Not built yet.**
3. When the old copy is told to stop, it takes nobody new. Requests that can end within 2 seconds do. For the others the
   server gives up on the model, and each session tells the app `failed`, as the contract says. Every connection is then
   closed between two messages, with code 1001 and the reason `server_stopping`. All of this fits into the 5 seconds
   that Semafore gives.
4. The app connects again with its `resume`. The new copy does not know that session and answers `"resumed": false`. The
   app then looks at the screen afresh. Nothing runs twice, because the core runs each action at most once.

**A session continues only on the same copy**, because it is kept in memory and nowhere else. With one copy, a lost
connection always continues. With several, the gateway may choose another one, and the app starts afresh. Semafore can
bring a session back to its copy only if each session has a copy to itself, which does not fit a shared GPU.

## What hosting adds

Measured with `rehearse.sh` on an Apple laptop that was busy with other work, over loopback, from typed words until
the server says that it is listening. No model is part of it. 30 rounds, in milliseconds, so p95 is only a rough number:

| | Words alone, p50 / p95 | Behind a picture of 200 KB, p50 / p95 |
|---|---|---|
| The live server alone | 0.68 / 1.06 | 0.68 / 1.01 |
| With our front | 0.87 / 1.40 | 1.01 / 1.36 |
| And a made-up gateway | 0.99 / 1.46 | 1.17 / 1.40 |

**At the median, hosting adds less than half a millisecond**, of the 350 ms that we have. The way over the internet and
the real gateway are not in these numbers. They have to be measured after the first deployment.
