# Safety and privacy

This is the design that the code must meet. None of it is built yet.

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

## Approvals

- An approval shows exactly what will happen, for example the recipient, subject and attachments.
- It covers that action only. If the content or the target changes, it asks again.
- It never times out into a yes.
- The agent cannot press its own approval buttons.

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
- The lasting memory holds only what the person asked for in their own words, never what a page or the model says. The
  list is a file on their computer. The app shows each line and asks
  before it saves it, and then shows it once more with Undo.
- Any usage reporting is opt-in and never includes pictures, audio or typed text.

## Known hard problems

- Models can be fooled by text on the screen. This is why the rules are on the device.
- "Don't close that" can be misheard as "close that". Negation needs its own tests.
- An open microphone hears other people. Maximus needs to tell when it is being spoken to.
- On a Mac, a password field may hide the Esc key from other apps, so the Stop button must always be reachable.
