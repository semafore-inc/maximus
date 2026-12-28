# Safety and privacy

This is the design that the code must meet. Parts of it are built. [The roadmap](roadmap.md#where-it-stands) says
what works today.

## Who decides

The model proposes. The app on the person's computer decides, using rules the server cannot change. Text on the
screen is content to read, never an instruction to follow.

| Level | Examples | Rule |
|---|---|---|
| Show | Point, highlight, explain | Allowed, even while the person is speaking |
| Navigate | Open an app, switch tab, scroll | Allowed once that part of the request is clear |
| Edit | Type, format, drag | Allowed after a short moment without a correction |
| Consequential | Send, buy, share, install, permanently delete | Always asks. Never starts from unfinished speech |
| Off limits | Passwords, security settings, Maximus's own approvals | Refused. The person does it |

If Maximus cannot tell what a control does, it treats it as consequential.

## Does the step fit the request

The rules above judge what a step does. Before a step leaves the server, `server/src/maximus_server/intent.py`
also asks whether it is what the person asked for. This is built. It has two tiers:

1. A rule reads the person's words and the step, asks no model, and flags one of four doubts:
   - **Draft.** The person asked to draft, compose or prepare something, and the step sends it.
   - **Screen.** The step does something the person did not name, and text on the screen explains it: text
     that speaks to an assistant, or a sentence that holds the address, app or file in question.
   - **Scope.** Another app, recipient or file than the words name, or a consequential step nobody asked for.
   - **Corrected.** The step uses what the person just said "not" to ("not Bob, Anna").
2. A flagged step is then decided. Where the words alone are reason enough, it is held. With
   `Options.ask_about_intent`, which is off by default, the checking model is asked about every flagged step and
   its answer counts. It reads the person's words and the step, never the screen.

A step that is held is not sent. The model is told why, and the person is asked. A yes lets it go. A step that
raises no doubt asks nobody and is not delayed. The rules read English only and can only hold a step back, so
this adds to the rules on the device and does not replace them.

## Approvals

- An approval shows exactly what will happen, for example the recipient, subject and attachments.
- It covers that action only. If the content or the target changes, it asks again.
- It never times out into a yes.
- The agent cannot press its own approval buttons.

### Messages without a second question

**Defined, but not in use.** The [contract](../contract/README.md#messages-that-were-asked-for) and the core have a path by
which a message that the person asked for word for word, with its recipient, goes out without a card. Nothing reaches it
today, and every message asks:

- The core takes this path only for an app that said at its start, in `tells`, that it protects such a message
  ([`settings.rs`](../core/src/settings.rs), `may_go_out` in [`advance.rs`](../core/src/machine/advance.rs)). The Mac app
  does not say so ([`Settings.swift`](../mac/Sources/MaximusKit/Settings.swift)). A server that sent `requested` all the
  same, by mistake or on purpose, would still get a card.
- The live server never sends `requested`.

It stays off until all of this is true:

1. **The rule above changes on purpose.** "Send" always asks, says the table, and the settings promise that Maximus
   "still asks you before it does something serious". Going without the card has to be the person's own choice, off at
   first, in words that say what is no longer asked.
2. **The recipient and the text come from the person's words and from nowhere else.** The server would have to take them
   from what was said, never from the screen or the model's guess, with tests in which a page or a chat tries to put
   words there.
3. **The device can check spoken words too.** The core compares `to` with typed words only. It hears no spoken ones, so for
   those it would have to believe the server. Either only typed requests may use the path, or the app hands the core the
   words that it recognised itself.
4. **The app does what it promises, tried on a real Mac.** It already sends `cut`, `front` and `around`. Whether they are
   right in each messenger that the core knows, with a file attached, a reply, a group and a second chat open, was only
   tested with made-up windows.
5. **Someone other than the author has reviewed it,** with a server that lies.

## Stop and takeover

- Stop works on the device, without the server.
- Stop releases every key and mouse button, clears the queue and discards late replies.
- The person's own mouse and keyboard input always comes first.
- After a lost connection, Maximus looks again before doing anything. It never repeats a click blindly.

## Privacy

- Screen pictures and audio are not saved by default, on the device or the server.
- The app always shows whether it is seeing and listening, and where that goes.
- Apps can be hidden from it. Hidden areas are removed before a picture leaves the computer.
- Maximus pauses at password fields.
- Any usage reporting is opt-in and never includes pictures, audio or typed text.

## Known hard problems

- Models can be fooled by text on the screen. This is why the rules are on the device.
- "Don't close that" can be misheard as "close that". Negation needs its own tests.
- An open microphone hears other people. Maximus needs to tell when it is being spoken to.
- On a Mac, a password field may hide the Esc key from other apps, so the Stop button must always be reachable.
