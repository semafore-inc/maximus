# Maximus for Mac

The app: the bar, the drawings on the screen, the approval card, setup and settings. It sees the screen, hears you, clicks and
types, and runs [the live server](../server/README.md) inside itself.

**To build and open it, run `./start.sh` in the root of the repository.** This page is for people who change the app.

| Read | For |
|---|---|
| [How the app behaves](docs/behaviour.md) | Setup, the live view, the microphone, answers, Stop, what goes where, and known limits |
| [Testing](docs/testing.md) | What the tests cover, how to run them against a real server, and what only a person can try |
| [Releasing](RELEASING.md) | How the download for other people is made |
| [A hosted Maximus](docs/hosted.md) | The sign-in to a server that somebody else runs. Nobody offers one today |

## Requirements

- **macOS 14 or later.** The app uses Observation, which needs macOS 14. It has only been run on macOS 26.
- **Xcode 26 or its command line tools,** for Swift 6.2 or newer.
- **Rust,** from [rustup.rs](https://rustup.rs). The safety core is written in it, and nothing here builds without that core.
- **Python 3,** which comes with those tools, for the scripts. The app brings its own for the server.

## Build and test

Run these in `mac/`, the first one first. Without the core, `swift test` stops and says so.

| Command | What it does |
|---|---|
| `scripts/build-core.sh [core folder]` | Builds the Rust core from `../core`, or from another checkout. Run it again when the core changes |
| `swift test` | All tests |
| `scripts/build-server.sh` | Puts the live server and a Python of its own into `.server/`. `make-app.sh` calls it |
| `scripts/make-app.sh` | Makes `dist/Maximus.app` for your own Mac, not for sharing. With `--keep-permissions`, macOS keeps its permissions after the next build |
| `python3 -m unittest discover scripts/tests` | Tests the scripts, `start.sh` too |
| `MAXIMUS_PICTURES=<folder> swift test --filter DrawsInLightAndDark` | Saves pictures of every bar state, setup page and settings page, without showing a window |
| `scripts/release.sh` | Makes the disk image that people download. [RELEASING.md](RELEASING.md) says how, and which keys it needs |

Tests use a made-up screen, microphone and mouse. They cannot reach the real ones: the app stops at once if a test makes them. Pictures are
drawn by the windows themselves, so the screen is never read. `swift run Maximus` opens the real app, but without the server inside it.

## The server inside the app

With "This Mac" chosen at **Settings > Where it runs**, the app runs the server itself (`Sources/MaximusServer`):

- **Its own Python.** `scripts/build-server.sh` puts the server, the packages of `../server/requirements.lock` and a Python from
  [python-build-standalone](https://github.com/astral-sh/python-build-standalone) into the app. Every download is compared with a checksum.
- **Its own door.** It listens on 127.0.0.1, on a free port and with a token that are new at each start. So it does not matter what else runs
  on the Mac, such as a server that you started by hand.
- **The key** for the model is in the Keychain. The server gets it, and the token, through its standard input, so no list of programs, file or log shows them.
  A key belongs to one address, port and encryption included, and is never sent to another.
- **It ends with the app,** also if the app crashes. If it ends by itself, the app starts it again and waits longer each time. If it cannot
  start at all, the bar and Settings say why in the server's own words.
- **None of the app's permissions.** It cannot see the screen, listen or click. The app hands it what it needs.

| What it keeps | Where |
|---|---|
| What was spent today | `~/Library/Application Support/Maximus/Server/spent.json` |
| The log of this run, and of the one before | `~/Library/Logs/Maximus/server.log`, `server-before.log`. Times and counts, and no word that anybody said or typed |

## Connect to a server of your own

Choose "My server" at **Settings > Where it runs**, and enter its address and its token. To see the connection work without a model or a key:

1. In `../server`, start the stand-in. It points at the middle of the screen, shows what it heard, and never clicks or types:

   ```bash
   .venv/bin/maximus-server --demo
   ```

2. In Settings, enter `127.0.0.1:8765` without a token, and press "Save and connect". The bar must say "Connected".
3. Type "hello". A pointer with your words appears in the middle of the screen.
4. End the server with Control+C. The bar must say "Trying again". Start it again, and the bar says "Connected" after at most 15 seconds.

[Self-hosting](../server/SELF_HOSTING.md) says how to run one on another computer.

## The client library

The connection uses the Swift client of [semafore-sdk](https://github.com/semafore-inc/semafore-sdk) (product `SemaforeClient`). **It is not published
yet.** Without it everything else builds and is tested, and the app says that it cannot connect. Name the folder of its package when you build:

```bash
export MAXIMUS_CLIENT=/path/to/the/client/package
```

It must be a version whose tracks have `discardWaiting()` and whose `openPictures` takes `after:`. Once it is published, `publishedClient` in
`Package.swift` names its version, and nobody needs the variable any more. [RELEASING.md](RELEASING.md#when-the-client-library-is-published) has the steps.
`MAXIMUS_SEMAFORE` does the same for the Python side: it names the file of a newer semafore than the one in the server's lock file.

## Which versions run

**Settings > About** shows what is in play, and **Copy** there gives all of it as text, for a report:

| Line | Where it comes from |
|---|---|
| Maximus | The version of the app and the commit that it was built from. `scripts/release.sh` writes the commit into the app as `MaximusCommit`. A build with changes that are in no commit, and `swift run`, say `revision unknown` |
| Core | The core says it itself (`maximus_core_revision`): its version and its commit, with `+changes` if its source differed |
| Client library | The protocol of the client library, and the commit of the folder that `MAXIMUS_CLIENT` named, which the build writes into the app as `MaximusClient`. Or `built without it` |
| Server, live connection, action model, checking model, speech recogniser | What the server said in `maximus.ready` on this connection, as `revisions` and `runtime`: see [the contract](../contract/README.md#which-revisions-run). Of an address it is only the name of the host, and never a key |

Below them, in plain words, is what matters: a copy that was built without the client library, a server with the older
semafore (one picture a second, always whole, in place of four and only what changed), a server that says nothing about
itself because it is older than this app, and that nothing is known while there is no connection. The client library has no
version number of its own yet, so its protocol and its commit stand in for one.

## Keep the permissions after a new build

`./start.sh` does this for you, with `scripts/make-app.sh --keep-permissions`. Otherwise macOS takes every build for another app and asks for Screen Recording and Accessibility again. The first time, this makes a certificate that is only
for this Mac, in `~/Library/Application Support/Maximus/Local signing`. It needs no Apple account and no release key, and changes neither your keychains nor their list. After that, `scripts/make-app.sh` alone uses it too. If you allowed an earlier
build, remove that "Maximus" with the minus button under both permissions in System Settings first, and allow the new one once. The Keychain is stricter: it still asks after each build before Maximus may read a saved
token or sign-in. Any program that you run could use this certificate to pass for your Maximus, so delete the folder, and the permissions, when you are done.

It signs with a keychain that exists for some seconds, and cannot be interrupted during that time. If signing fails or is stopped before, it leaves no half-made app or certificate. macOS should ask nothing here. If it does ask for the
password of a keychain named "release", press Cancel: that one is not yours, and no password of yours opens it.

## What the app may do

It has two entitlements. Without `com.apple.security.device.audio-input`, macOS blocks the microphone in the released app, and people could not talk to
Maximus. The other one lets it load Sparkle, and a stricter rule of our own takes its place. Seeing the screen and clicking need no entitlement, only the person's yes in System Settings. [RELEASING.md](RELEASING.md) lists the words
that people see, and what is left out on purpose.

## One core, two computers

The Rust core in `../core` decides everything, in the tests and in the app alike. What differs is the computer behind it:

| | Tests | The app |
|---|---|---|
| Screen, microphone, controls | Made up | Yours, within the permissions macOS gives |
| Clicks and keys | Change a made-up window only | Go to your apps |

Sending real input needs a `RealInputPermit`, and only `Live.swift` can make one. The made-up computer is in `Tests/MaximusDemo` and is no part
of the app.

`scripts/build-core.sh` also notes where the contract's examples for that core are, and the tests replay those.

## Layout

| Folder | What it holds |
|---|---|
| `Sources/MaximusKit` | Messages, the session that carries out what the core says, the bar's words, settings |
| `Sources/MaximusRustCore`, `CMaximusCore` | The link to the Rust core |
| `Sources/MaximusSystem` | Real screen, microphone, Accessibility and input |
| `Sources/MaximusHearing` | Words recognised on this Mac, by a program that the app starts |
| `Sources/MaximusServer` | Runs the server that comes inside the app, and keeps the key for its model |
| `Sources/MaximusChild` | Starts a program that has none of the app's permissions and ends with the app |
| `Sources/MaximusLink` | The connection to a server: address, token, what waits and what is dropped |
| `Sources/MaximusSignIn` | Signing in to a hosted Maximus, which [nobody offers today](docs/hosted.md) |
| `Sources/MaximusSemafore` | The only code that names the client library. Built only when there is one |
| `Tests/MaximusDemo` | A made-up computer, a story and a scripted server, for the tests only |
| `Sources/MaximusUI`, `MaximusApp` | The windows, and the app itself |
| `Sources/MaximusSetup` | The first-time setup |
| `Sources/MaximusUpdate` | Looks for new versions, with Sparkle, and waits for the end of a task |
| `App`, `VERSION` | What goes into the app besides the program, and its version |
| `docs` | How the app behaves, and how it is tested |
