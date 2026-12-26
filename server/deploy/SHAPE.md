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

## Without a GPU

The other shape is for few people, for whom a GPU of their own would mostly wait. `release.py --service openrouter` makes it
from the same parts:

```
 Mac ── wss ──> gateway ──> front ──> live server ── https ──> hosted service ──> one provider
                              └ one small container, with a way out to the internet
```

| | With a GPU | With a hosted model |
|---|---|---|
| Image | vLLM, 11 GB | Python alone |
| What costs money | Each hour that a copy is there | A small machine for each hour, and each question |
| A cold start | Minutes | Seconds, once the machine is there |
| Pictures and words | Stay on one machine | Go to the service and the provider |
| Way out | None | The whole internet. The platform cannot allow a single address |
| Limits | The number of copies | USD for a day and for a session |

Everything about the front, the places, the sign-in and the end of a copy is the same. The start asks the model nothing. It
only checks the key and reads the prices, and a service that is away for a moment does not stop it. A refused key does.
`rehearse.sh` runs this shape, too, with a made-up service.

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
unless everybody has worked lately. The app gets code 1013 with `making_room`, and connects again when there is room.
This needs a live server that says when a request is open. With one that cannot, nobody counts as doing nothing.

## What a connection without work costs

In the contract's live view, the screen is also sent while no request is open. **Everything here is calculated, nothing
is measured.** The assumptions are 200 KB for a whole picture, 20 KB for a changed area, and that the server asks the
model nothing about these pictures. A day is the 12 hours that one person may be connected.

| For one connection, from the Mac to the server | At once | An hour | A day |
|---|---|---|---|
| A still screen: no picture, and `maximus.seen` every 5 seconds the other way, about 250 bytes with all headers | 0.4 kbit/s | 0.2 MB | 2 MB |
| Small changes: 1 area a second | 160 kbit/s | 72 MB | 0.9 GB |
| Constant changes, such as a film: 10 areas a second | 1.6 Mbit/s | 720 MB | 8.6 GB |
| The same with whole pictures: 4 a second, the most that the server takes today | 6.4 Mbit/s | 2.9 GB | 35 GB |

- **A place.** Each connection takes one, whether it works or not. With 8 places, 8 people who only have Maximus open
  fill a machine, and send it up to 51 Mbit/s in the worst row.
- **Memory.** Pictures of the last 10 seconds are 8 MB for each connection in the last row, and at most 42 MB with
  pictures of 1 MB, the largest that the server takes. For 8 people that is up to 336 MB.
- **The GPU does no work for it, but it stays rented.** With `--warm 0`, a machine can only be given back when nobody is
  connected. One person with the live view then keeps it for up to 12 hours a day, instead of the minutes of real work.
  This is by far the largest cost of an idle connection.
- **More places cost little**, as long as few people work at the same time: `MAXIMUS_SLOW_SECONDS` protects those who
  do. How many are right has to be measured.

## A cold start

The container starts vLLM, waits until the model is loaded, asks it one question, and only then says that it is healthy.
No person waits for a first, slow answer. How long this takes has to be measured: tens of gigabytes must be read, so
expect minutes. The start is reported in parts (`engines`, `first_answer`).

With `--warm 1`, a loaded copy always waits, which costs a GPU all the time. On an older platform, a first deployment needs
that, because nothing else starts a copy that shows whether it works. With `--warm 0`, the first person after a quiet time waits for
all of that.

## A deployment

1. The new copy starts beside the old one and gets sessions only once it is healthy. New sessions then go there.
2. Sessions on the old copy go on until they end, at most for `max_duration_s` (one hour).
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
