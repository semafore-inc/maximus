# Core

Decides what may run on the person's computer: the action queue, safety rules, approvals, Stop, takeover and what
happens after a lost connection. The app gives it an event and the time, and carries out the effects it returns. It has
no clock, threads, network, screen or input code.

The events and effects are in the [contract](../contract/README.md). The rules it enforces are in
[Safety and privacy](../docs/safety.md).

## Use it

```bash
core/scripts/build-macos.sh
```

This builds `core/target/macos/lib/libmaximus_core.a` for Apple silicon, with the header and a module map for Swift in
`core/target/macos/include/`. Add `--intel` for one file that also runs on Intel.

- Call one core from a single serial queue. It has no locks.
- Pass a time that never goes back, such as the time since the computer started.
- Carry out the effects in order. On `release_all`, let go of every key and button first.

## Test it

```bash
core/scripts/test.sh
```

```bash
core/scripts/test-c.sh
```

| File | What it proves |
|---|---|
| `tests/fixtures.rs` | Every shared fixture in `contract/fixtures` |
| `tests/safety.rs` | What each kind of control, key and typed text counts as |
| `tests/scenarios.rs` | Queue, speech, approvals, takeover, Stop and connection |
| `tests/requests.rs` | When a request opens and closes, and what happens to its work |
| `tests/settled.rs` | Which `ask` is settled when, and that settled is final |
| `tests/denied.rs` | A no covers the same step until the person asks for something again |
| `tests/element.rs` | A yes is for one control, and never for a window that was not read to its end |
| `tests/silence.rs` | How long the screen may be sent to a server that says nothing, and what brings it back |
| `tests/live.rs` | The live view starts nothing, and stops for a pause, a locked screen and a server that does not confirm what it saw |
| `tests/names.rs` | The names of the controls go to the server whole or not at all, only during a request, and change nothing else |
| `tests/wishes.rs` | The person's lasting wishes go to the server after every hello and once a change rests, and change nothing else |
| `tests/keeping.rs` | What gets into the lasting memory, who is asked first, and how a line is taken back |
| `tests/results.rs` | Which picture a result names, and where an `asked` says it came from |
| `tests/noise.rs` | Speech that the server ignores, and what it must leave alone |
| `tests/properties.rs` | The rules hold for random and hostile events, judged by a separate model that was written from the contract alone |
| `tests/roadmap.rs` | No input after Stop in 1,000 trials. Nothing consequential repeated across 200 disconnects |
| `tests/c_interface.c` | The header, the library and unreadable input, from C |

## How it decides

1. Nothing the server proposes counts until the person speaks, types or presses Resume. An action is then reduced to the
   fields the contract names. Anything else the server sent is dropped.
2. An old `epoch` or `rev`, an `ask` that is settled, an unknown task, a repeated `id` or a picture the
   server cannot have seen ends it.
3. When its turn comes, the app reads the real control. The level comes from that reading alone.
4. A consequential action is asked about. The approval holds a digest of the action and everything the app read. After
   the yes, the control is read once more. If anything differs, it asks again. So does a yes followed by new speech.
   After a no, the same step is turned down without a question until the person asks for something again.
5. It runs, and nothing else runs until the app reports how it ended.

If a step does not finish, the steps planned after it are cancelled.

Everything the person asks for has a number, its `ask`, which is settled or not. Settled is final. The screen is sent
and steps run only while one is unsettled or the person is speaking. After a long silence of the server, words alone do
not show the screen until it takes them up. [asks.rs](src/machine/asks.rs) keeps this, and the
[contract](../contract/README.md#when-a-request-is-open) says what settles what.

If the person chooses the live view, the screen is also sent without a request. That starts nothing, and steps still need
an `ask`. [live.rs](src/machine/live.rs) keeps this, and the [contract](../contract/README.md#the-live-view) says what
stops it.

The server may ask for the names of the controls in a picture. [names.rs](src/machine/names.rs) decides when a list may go,
and [controls.rs](src/controls.rs) what may be in it. The core keeps no name, so none can change a step. See the
[contract](../contract/README.md#names-of-the-controls).

### What it asks about

- **Buttons, switches and menu items** run without asking only if every word is on the harmless list in
  [words.rs](src/words.rs). An unknown word or another language asks.
- **Links, rows, tabs and text** can say anything, so they ask when a word warns. The warning list covers several
  languages, and is not complete.
- **Keys** run without asking only if the shortcut means the same nearly everywhere. Return asks, except in a search
  field, in a document, or in a browser's address bar holding a search or a short address without a query.
- **Drags** are read at both ends, and count as at least a click on any button there.
- **Apps** open without asking only if the app says which one would really open, and it is an ordinary one.
- **Files** open without asking only in the file manager, and only if the name ends like a document.
- **Terminals and code editors** ask about all typing and most keys, because text there can run at once.

### Limits

- A web page chooses its own labels and roles. A "Buy" button that calls itself "Show more" is not noticed.
- The rules are only as good as the app's reading. The role must come from the control's fixed role, never from a
  description that a page can write.
- An approval shows a recipient or a price only if the app sends it in `context`. Without it, the approval says so.
- A no is for what the approval showed. If the same step shows something else, such as a clock in its text, it asks
  again. The server decides whether new words were a noise, so it can lift a no by claiming to work on them.
- Text typed into a page is visible to that page at once, before Return. That counts as an edit.
