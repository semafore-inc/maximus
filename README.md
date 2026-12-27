# Maximus

An open-source desktop assistant that sees your screen, listens while you talk, and starts working before you
finish the sentence. It is an open alternative to [OpenAI Skydive](https://openai.com/index/meet-skydive/).

> **Status: design stage.** There is nothing to install or run yet. This repository holds the design, and the code
> will be built here in the open.

## What it will do

- **Work while you speak.** It opens apps, scrolls and finds its way as your request takes shape.
- **Change course when you do.** Keep talking, or type, and it adjusts.
- **Show, not only do.** It points, draws and writes short notes on top of your screen.
- **Give way to you.** Your mouse and keyboard always win. Stop works even when the server does not answer.
- **Ask before it matters.** Sending, buying and permanent deletion wait for a clear yes.
- **Run where you choose.** Use a hosted server or your own, with open-weight models.

The first version answers with on-screen text. Spoken conversation comes in the second.

## Read the design

| Document | What it covers |
|---|---|
| [Product](docs/product.md) | What the first version does, screen by screen |
| [Architecture](docs/architecture.md) | The app, the live server, the models and the latency targets |
| [Safety and privacy](docs/safety.md) | What it may do, when it asks, and what leaves your computer |
| [Contract](contract/README.md) | What the app, the core and the server agree on |
| [Roadmap](docs/roadmap.md) | The order of work and how we know each step is done |

## Contributing

Ideas and questions about the design are welcome as issues. Read [CONTRIBUTING.md](CONTRIBUTING.md) first.

## Licence

[Apache-2.0](LICENSE). Models are separate downloads with their own licences.

Maximus is an independent project. It is not affiliated with or endorsed by OpenAI. "Skydive" and "ChatGPT" are
names used by OpenAI and appear here only to describe what the project is an alternative to.
