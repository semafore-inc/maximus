# Moving a session at a quiet moment

**A design. Nothing of it is built.** It allows sessions of up to 12 hours instead of one, and lets nobody notice when
one ends. The two belong together: a longer session that still ends in the middle of a sentence is only a rarer mistake,
and a mistake that needs 12 hours to show is harder to find.

**In short:** the server says early that a connection has to move. The app picks the moment, because only the app knows
at once that somebody has begun to speak. It opens the new connection before it closes the old one.

## When a connection has to move

| Why | How long before the end the server says so |
|---|---|
| The session has reached its longest time | 60 minutes before |
| A newer version of the server runs, and the old copy waits only for its sessions | As soon as the old copy hears of it, with 60 minutes to go |
| The copy must stop now | Not at all: there are 5 seconds. This stays as [it is](SHAPE.md#a-deployment) |

Making room for somebody else is not on the list. There the connection ends and does not come straight back.

## Who decides that a moment is quiet

Both, each for what it alone can know. The moment is quiet when all of this is true:

| | Known by |
|---|---|
| No request is open. Each one since the connection began has ended as `done`, `failed` or `ignored` | The server, which says so. The core knows its own side of it: no unsettled `ask` |
| No question to the person is pending. It belongs to an open request (`asking`), so this is the same rule | The server |
| No step is being carried out, and none waits for a confirmation | The core |
| Nobody speaks, and nobody has spoken, typed or clicked on Maximus for 5 seconds | The app |

The server alone cannot decide: words need up to a few hundred milliseconds to reach it, and in that time it would close
the connection on them. The app alone cannot decide either: it does not know that its time is nearly over.

**A still screen is not needed.** The first picture on the new connection is a whole one.

## What happens, step by step

1. The front tells the live server that this session has to move, and until when. The live server sends
   `maximus.move` with `{"v": 1, "within_s": 3600, "keeps": true}`. `keeps` says whether the next connection can
   go on with the same conversation.
2. The app waits for a quiet moment. If `keeps` is false, it waits for 5 minutes without a request instead of 5 seconds,
   because "and now the other one" would mean nothing to the next copy.
3. The app gets a grant and opens the new connection. **The old one still works.** If something begins now, the app
   closes the new connection and goes on with the old one, and later begins at 2 again.
4. The app sends nothing more on the old connection, closes it, and sends `maximus.hello` with `resume` on the new one.
   The server waits up to a second for the end of the old one, because the two can arrive in the wrong order.
5. After `maximus.ready` the app sends a whole picture. Sound from between 4 and 5 is kept and sent then, at most 5
   seconds of it.

Between 4 and 5 lies one round trip and no new connection: less than 100 ms, by calculation. The bar shows nothing. If
it takes longer than 2 seconds, it is a lost connection like any other, and the bar says so.

If the new connection does not open, the old one stays, and the app tries again after a minute.

## An open request, and a pending question

**They stay where they are, and the move waits.** Nothing is handed over in the middle: a step that has been carried out
but not yet reported is what must never run twice.

- A long request that is still open 10 minutes before the end goes on. From then on, the app moves as soon as it has
  ended, also if `keeps` is false.
- **A question that nobody answers** would block the move for ever. 10 minutes before the end, the server ends a
  question that is older than 10 minutes. The task becomes `failed`, with the text "This took too long. Please ask
  again", and nothing is done.
- One minute before the end, the server ends whatever is still open as `failed`, just as it does before it stops, and
  the app moves. After a whole hour of warning this should almost never happen. It is counted, without any content.

## An app or a server that does not know about it

- The app offers `moves: true` in `maximus.hello`. Without it, the front closes the connection itself at a moment that
  is quiet as far as the server knows, with code 1012 and `moving`. The app connects again at once.
- A server that never sends `maximus.move` is what we have today: the platform cuts the connection at the end.

## What each part has to do

| Part | Work |
|---|---|
| Contract | `maximus.move`, `moves`, and code 1012 with `moving` |
| Live server | Send `maximus.move`. Say whether a request is open (`is_open`, which exists on its own branch). End an old question. Wait up to a second for the end of the old connection |
| Front | Know the end of each session. Close quietly for apps that do not know `maximus.move` |
| Core | Say whether everything is settled |
| App | Pick the moment, hold two connections for a moment, keep the sound of the gap, say nothing within 2 seconds |
| Sign-in service | Grants of 12 hours. While a person moves, two sessions for up to 30 seconds. Today a new one ends the oldest, at the next look or when it is claimed |
| `app.json` | `max_duration_s` of 43200 |

**A place for the move.** For a moment, a person has two places. On a full machine there is none, so the app closes the
old connection first and takes its own place again. The sign-in service answers `full` in that case, and the app
must close the old connection only then.

**The time of a session has to reach the front.** A server of our own has it in the grant. On Semafore the container
does not hear how long its session may last. It knows the longest time from its settings, which is enough as long as
all grants have the same.

**What a longer session changes for safety.** Taking access away still works within about 10 seconds, because the
sign-in service ends the session. But if that service is down, a session now ends after 12 hours at the latest instead
of one. The front of a server of our own could ask for a sign of life every hour. On Semafore that is not possible.

## How it will be tested

With the made-up gateway of the [rehearsal](rehearsal/), and an hour that lasts seconds:

- Someone speaks at every moment of the move, in steps of 10 ms. Every word arrives once.
- A request, a step and a question are open when `maximus.move` comes. None is cut, and no step runs twice.
- The new connection fails, is slow, or is refused with `full` or `starting`. The old one goes on.
- A question stays without an answer until the end.
- An old app, and an old server.
- 50 people move in the same minute after a deployment. The app waits a random part of the time, so that they do not
  all come at once.
