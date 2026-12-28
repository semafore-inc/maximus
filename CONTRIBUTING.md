# Contributing

Thank you for looking. Maximus is at an early stage, and all of this helps:

- **Tell us what happened.** Which task did you give it, with which model, and where did it go wrong?
- **Try what no test can try,** such as other apps, other Macs and real voices. [The list](mac/docs/testing.md#try-the-real-parts-by-hand)
  says what to do and what should happen.
- **Fix something.** For more than a small change, open an issue first, so that nobody works for nothing.

Please be kind to each other: [our code of conduct](CODE_OF_CONDUCT.md). Report security problems [in private](SECURITY.md).

## Build and test

`./start.sh` builds everything and opens the app. To work on one part, you need only that part.

**The safety core**, with Rust 1.88 or newer. The first command downloads its packages, and the others need no network:

```bash
cd core && cargo fetch --locked
```

```bash
cd core && cargo test --offline --locked && cargo clippy --offline --locked --all-targets -- -D warnings && cargo fmt --check
```

**The server**, with Python 3.11 or newer:

```bash
cd server && python3 -m venv .venv && .venv/bin/pip install --require-hashes -r requirements-dev.lock && .venv/bin/pip install --no-deps -e .
```

```bash
cd server && .venv/bin/pytest -n 4 && .venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy
```

**The Mac app.** It needs the core first:

```bash
cd mac && scripts/build-core.sh && swift test
```

**Its scripts**, and `start.sh`:

```bash
cd mac && python3 -m unittest discover scripts/tests
```

No test needs a key, a model, a real screen or a microphone. Tests that need a newer semafore, or the client library that is
[not published yet](README.md#the-client-library), are skipped and say so.

A change to the messages between the parts goes into [the contract](contract/README.md) and its examples first.

## Rules for every change

1. **Safety rules live on the device.** A model or a server may propose an action. Only the app on the person's
   computer may allow it.
2. **No real screens or voices.** Tests, examples and issues use made-up screens and generated speech. Never attach
   a recording of someone's real desktop.
3. **No secrets.** Keep keys, tokens and signing files out of commits, logs and screenshots.
4. **Write our own code.** Learn from other projects and credit the idea. Before reusing any code, check that its
   licence allows it, keep its notices, and say so in the pull request.
5. **Numbers need a source.** Label a figure as measured, published or estimated. For a measurement, name the
   hardware, the versions and how to repeat it.
6. **Test safety first.** A change to Stop, takeover, approvals or input needs a test that fails without it.

## Pull requests

- One change each, with a title such as `fix: the bar stays put while it asks`. We use `feat`, `fix`, `refactor`, `docs`, `test`,
  `chore`, `perf` and `ci`.
- Say what was wrong or missing, and how you know that it works now.
- Write for people who read English as a second language: short sentences, plain words.

By contributing, you agree that your work is licensed under [Apache-2.0](LICENSE).
