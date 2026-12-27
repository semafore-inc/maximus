# What happens to pictures, sound and words

**They are in memory while a session needs them, and nowhere else.** They are not stored, logged or sent on. The one
exception is [a hosted model](#with-a-hosted-model), which whoever runs the server has to choose.

| | Pictures | Sound | Words, spoken or typed | Who it is |
|---|---|---|---|---|
| Mac | Its own rules | Its own rules | Its own rules | Key in the Secure Enclave |
| Gateway | Passes through, encrypted from the Mac | Passes through | Passes through | Sees a grant, not a person |
| Front | Passes through. It follows only the length of messages | Passes through | Passes through | Sees the name of the session |
| Live server | In memory, the newest few | In memory, until it is words | In memory. Kept for 120 s after a lost connection, so that the session can go on | Nothing |
| vLLM | In the memory of the machine and the GPU, until other prompts need the room | – | The same | Nothing. A salt separates conversations |
| Sign-in service | Never | Never | Never | Digests, see below |

The sign-in service keeps: a digest of the person and of the email address, made with a key of its own; the public key
of each device; when it was added and last used; open sessions; and seconds used today and yesterday. It never keeps a
name, an address, or a token of the identity provider. `DELETE /v1/me` removes the person and
the devices at once. The digest stays with the seconds used and the latest grants for up to two days, or else this would
be a way around the limits. A blocked person stays blocked.

## With a hosted model

With `MAXIMUS_MODEL_SERVICE`, **each question goes to the hosted service and from there to one provider**: the words of the
request, the newest pictures of the screen, and what was said and done before in the session. Sound does not.
The server tells the app the host name of the service, and the app says it while pictures are sent.

- Nothing goes there while nobody asks for anything, unless reading ahead was turned on.
- Each question demands one provider and no other, that nothing is kept, and that nothing is used for training. The
  service refuses it otherwise. That is a promise of the service, and cannot be checked from here.
  [What it still may keep](../SELF_HOSTING.md#a-hosted-model) stands with the settings.
- The service sees the address of the server and its key, and not who the person is. All people share the one key.
- The container has a way out to the internet, because the platform cannot allow the service alone. So the line about
  the network below does not hold here. The server itself follows no redirects and uses no proxy.
- The log gets times, counts of tokens and costs. An error of the service is written down as its number and kind, never in
  its own words, which can repeat the question.

## How it is kept that way

- **Recording is off.** `app.json` has no `learn` section and says `"observe": {"capture": "off"}`. The server does not
  start if the environment turns on recording.
- **Nothing can leave.** `"network": "none"` leaves only the way through the gateway. In `compose.yaml` the server is on
  an internal network.
- **Nothing can be written.** The container is read-only, except for `/tmp`, which is in memory and gone with it.
- **The engine is not trusted to be silent.** After its start, only its numbers and the kinds of its errors are passed
  on, never a line as a whole. It learns no secret and sends no reports about its use.
- **A crash leaves nothing.** Core dumps are off for the server and the engine.
- **No list of requests.** Neither the front nor the sign-in service logs who asked for what. The server
  reports only for how many seconds of each session a request was open, under the name of the session.

## How it is tested

`rehearse.sh` and [`test_rehearsal.py`](tests/test_rehearsal.py) put a random word and random bytes into requests and
pictures. The made-up engine prints everything that it is asked, to make this hard. At the end, the test searches
everything that the servers have printed and every file that they have written, also for the same data as base64. A
second test proves that the search finds such data. [`test_engines.py`](tests/test_engines.py) and
[`test_signin.py`](tests/test_signin.py) check the engine's output and the database on their own.

## What this does not cover

- What Semafore itself keeps: names and times of sessions, for billing, and the output of the container. That
  output has the seconds with an open request for each session, and nothing about what was asked.
- Whoever runs the machine can read its memory. Those who do not want that can host the server themselves.
- A real engine was not part of the test. Its output goes through the same filter.
