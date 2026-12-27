# Maximus

An open-source desktop assistant that sees your screen, takes spoken or typed requests, and can start working before
you finish the sentence. It is an open alternative to [OpenAI Skydive](https://openai.com/index/meet-skydive/).

> **Status: early.** The Mac app, the safety core and the live server exist and have tests. No action model has been
> chosen or measured, so nobody knows yet how well it does real tasks. There is no release to download. You build it
> yourself, and the Mac app needs a client library that is not published yet to reach a server.

## What works today

"Works" means that the code is in this repository. It does not mean that it has been tried with a real model or a
real voice. [The full list](docs/roadmap.md#where-it-stands) has the conditions and the files.

| Feature | State |
|---|---|
| Bar, drawings, approval card, setup and settings | Works |
| Safety rules, approvals, takeover and Stop on your computer | Works |
| Connection from the app to a server | Needs the client library. A default build leaves it out |
| Typed requests | Works, with a server and a model |
| Speech turned into text on the Mac | Works on Apple silicon, in English, after a download |
| Speech turned into text on the server | Needs a recogniser that you run, and a newer Semafore than 0.1.1 |
| Answering an approval by voice | Works with speech on the Mac |
| Corrections and interrupted sentences | Works. The quick word rules are English |
| A click whose spot changed | Works: the step is not run, and the model decides again |
| Outcome checks before a request is called done | Works |
| Sending only changed areas, and 4 pictures a second | Needs a newer Semafore than 0.1.1 |
| More than the main display | Not built |
| "Model speed" and "Keep focus on your app" in Settings | Only saved. They do nothing |
| Spoken replies | Not built |
| Windows app | Not built |

## How the three parts fit

| Part | Folder | What it does |
|---|---|---|
| Mac app, in Swift | [`mac/`](mac/README.md) | Captures the screen and microphone, shows the bar and approvals, clicks and types |
| Safety core, in Rust | [`core/`](core/README.md) | Decides what may run: the action queue, safety rules, approvals, Stop, takeover, lost connections |
| Live server, in Python | [`server/`](server/README.md) | Takes words and pictures, asks the model, proposes steps and checks results |

The server proposes and the core decides. The app carries out what the core allows. All three agree on the
[contract](contract/README.md). [Architecture](docs/architecture.md) follows one request through them.

## Build and test

Each part is built and tested on its own. Run the commands from the root of the repository.

### Core

Needs Rust 1.88 or newer.

```bash
cd core && cargo fetch --locked
```

```bash
cd core && cargo test --offline --locked
```

### Server

Needs Python 3.11 or newer.

```bash
cd server && python3 -m venv .venv && .venv/bin/pip install --require-hashes -r requirements-dev.lock && .venv/bin/pip install --no-deps -e .
```

```bash
cd server && PYTHONPATH=src:. .venv/bin/python -m pytest -q
```

The lock files install `semafore==0.1.1`. With it, the tests that need a newer Semafore are skipped.

To try the server without a model or a GPU:

```bash
cd server && .venv/bin/maximus-server --demo
```

The stand-in points at the middle of the screen and shows what it heard. It never clicks or types.

### Mac app

Needs macOS 14 or newer, Xcode 26 or its command line tools, and Rust. It has only been run on macOS 26. Build the
core first. Without it, the Swift package does not build.

```bash
cd mac && scripts/build-core.sh
```

```bash
cd mac && swift test
```

```bash
cd mac && scripts/make-app.sh
```

This makes `mac/dist/Maximus.app`. It has no connection to a server unless `MAXIMUS_CLIENT` names the folder of the
client library. [The app's README](mac/README.md#connect-to-a-server) has the details.

## Read more

| Document | What it covers |
|---|---|
| [Product](docs/product.md) | What the first version is meant to do, screen by screen |
| [Architecture](docs/architecture.md) | One request from words and pictures to a checked step, models and latency |
| [Safety and privacy](docs/safety.md) | What it may do, when it asks, and what leaves your computer |
| [Contract](contract/README.md) | What the app, the core and the server agree on |
| [Roadmap](docs/roadmap.md) | What is built, the order of work and how we know each step is done |
| [Self-hosting](server/SELF_HOSTING.md) | Running the server and a model for yourself |

## Contributing

Questions, problems and ideas are welcome as issues. Read [CONTRIBUTING.md](CONTRIBUTING.md) first.

## Licence

[Apache-2.0](LICENSE). Models are separate downloads with their own licences.

Maximus is an independent project. It is not affiliated with or endorsed by OpenAI. "Skydive" and "ChatGPT" are
names used by OpenAI and appear here only to describe what the project is an alternative to.
