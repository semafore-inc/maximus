<div align="center">

<img src="docs/images/icon.png" width="112" alt="">

# Maximus

**Talk to your Mac, and it does the work.**

Maximus sees your screen, listens to you, and clicks and types for you.<br>
It can begin while you are still speaking, and stops the moment you say "stop".

[Start](#start) · [Use it](#use-it) · [Models and cost](#models-and-cost) · [What leaves your Mac](#what-leaves-your-mac) · [If something does not work](#if-something-does-not-work) · [How it is built](#how-it-is-built)

</div>

<!-- Screenshot to add here: docs/images/bar.png, the bar while Maximus works on a request. -->

- **One app.** No account with us and no server to set up. You bring a key for the model.
- **Your Mac decides.** The model only proposes steps. Before Maximus sends, buys, shares or deletes anything, it asks you.
- **Your voice stays with you.** Speech is turned into text on your Mac. Only the text is sent.
- **Any model you like.** Pick one in Settings, or use a model server of your own.

> [!IMPORTANT]
> **Maximus is young, and one piece is still missing for everybody else.** The app talks to its own server through a
> client library whose Swift part [is not published yet](#the-client-library). Without it, everything builds and the app
> opens, but it cannot do any work. There is no download yet either, so you build Maximus yourself.

## Start

You need:

| | |
|---|---|
| **A Mac** with macOS 14 or newer | Tried on macOS 26 with Apple silicon. Nobody has tried an Intel Mac yet, and speech does not work there |
| **Xcode 26**, or only Apple's command line tools | `xcode-select --install` |
| **Rust 1.88** or newer | From [rustup.rs](https://rustup.rs) |
| **About 3 GB** of free space | 0.7 GB more for speech |
| **A key from [OpenRouter](https://openrouter.ai/settings/keys)** | It pays for the model. Or [a model of your own](#a-model-of-your-own), which needs none |

Then run one command:

```bash
git clone https://github.com/semafore-inc/maximus.git && cd maximus && ./start.sh
```

It checks what your Mac needs, says plainly what is missing, builds everything and opens **Maximus**. The first time
takes some minutes. You do not have to install Python or start a server: both are inside the app.

`./start.sh --check` only looks, and builds nothing.

### The first time you open it

Setup leads you through four steps. You can skip any of them and come back later.

1. **Connect.** Paste your OpenRouter key and pick a model. The key goes into your Mac's Keychain.
2. **Screen.** Allow *Screen Recording*, so that Maximus can see what you see.
3. **Control.** Allow *Accessibility*, so that it can click and type.
4. **Voice.** Allow the *Microphone*, and download the speech recognition (about 700 MB). Or skip it and type.

macOS sometimes wants the app to be reopened after a permission. Maximus offers that, and goes on where you were.

## Use it

Press **Control+Space**, or just speak. The bar at the top of your screen shows what Maximus is doing.

| You want to | Say or type something like |
|---|---|
| Have something done | "Open Notes and write down milk, eggs and bread" |
| See where something is | "Show me where I turn on dark mode" |
| Be led through it | "Help me make a pivot table, I want to click myself" |
| Be told when something happens | "Tell me when the download is finished" |
| Correct it | "No, the blue one". Just say it, also while it works |
| Do something else first | "First open my calendar." It puts the open task aside |
| Go back | "Go on with the list" |
| Stop | **"Stop"** |

**Three ways to stop. They work at once, and without the internet:** say "stop", press **Stop** in the bar, or press **Escape**
twice. If you only move the mouse or type, Maximus pauses and lets you go first.

**Speaking.** Maximus listens all the time while it is open. There is no key to hold. Click the microphone in the bar to
turn it off, or press Command+D to change between speaking and typing. Speech recognition understands English.

**Questions.** Before a serious step, a card says exactly what will happen, such as *Send "Hi" to Mom?* Say or press yes or
no. Nothing happens until you answer.

## Models and cost

Change the model at any time in **Settings > Model**.

| Model | Where it runs | State |
|---|---|---|
| **DeepSeek V4.1 Flash** | OpenRouter | The usual choice. Maximus is tried out with this one |
| Inkling 2 Small | OpenRouter | Was tried out before |
| Qwen4 35B | OpenRouter | Not tried with real tasks yet |
| Muse Glimmer 1.5 | OpenRouter | Not tried with real tasks yet |
| Holo4 35B | Your own model server | Not tried with real tasks yet |
| Any other model that can see pictures | Your own model server | Not tried |

"Tried" means that people used it for everyday tasks. Nobody has compared the models properly yet.

**Maximus is free. The model is not.** OpenRouter charges your key for each answer. As one example, eight minutes of work
with DeepSeek V4.1 Flash cost about 2 US cents on 27 December 2026. Prices and tasks differ, so Maximus stops for the day
at a limit that you choose: 5 US dollars, unless you change it. For a second safety net, give your key a limit at OpenRouter.

### A model of your own

Any server that speaks the OpenAI chat format and takes pictures can do it, such as [vLLM](https://docs.vllm.ai). Choose
**Settings > Model > My own model server**, and enter its address and the name of the model. If it runs on the same Mac,
your screen and your requests never leave it. [Self-hosting](server/SELF_HOSTING.md) has the details.

## What leaves your Mac

| | Where it goes |
|---|---|
| **Pictures of your screen** | To the model that you chose. Apps that you hide are cut out first |
| **What you say** | As text to the model. The sound stays on your Mac |
| **What you type to Maximus**, and the names of buttons on the screen | To the model |
| **Your key** | Into your Keychain. It is only ever sent to OpenRouter |
| **Usage statistics** | There are none |

- **At OpenRouter,** Maximus only uses providers that promise not to keep your data and not to train on it. If none is there,
  it asks nothing. A promise is still a promise: choose "ZDR only" in OpenRouter's privacy settings as well.
- **Password fields** make Maximus stop looking and listening. It never types into one.
- **The bar always shows** whether Maximus sees your screen and hears you, and where the pictures go. Pause is next to it.
- **Nothing is saved.** Pictures, sound and requests are not written to your disk. The log holds times and counts only.
- **The server inside the app** can be reached from your Mac alone, and only with a password that is new at each start.

[Safety and privacy](docs/safety.md) says what Maximus may do, when it asks, and what can still go wrong.

> [!CAUTION]
> Models make mistakes, and text on your screen can mislead them. Stay near your Mac while Maximus works, and hide apps that
> it should never see: **Settings > Privacy**.

## If something does not work

| You see | Do this |
|---|---|
| `start.sh` says that something is missing | Get it and run `./start.sh` again. After installing Rust, open a new Terminal window first |
| "This version of Maximus cannot connect to a server yet" | See [the client library](#the-client-library) |
| "Maximus needs your OpenRouter key" | Paste it in Settings > Model |
| OpenRouter does not accept the key, or has no credit left | Look at your account there. The bar and Settings > Model say which one it is |
| "The limit for today is used up" | Raise it in Settings > Model, or wait for the next day. A day ends at midnight UTC |
| macOS allows a permission, but Maximus says that it does not have it | The entry belongs to an older copy. Select Maximus in the list, press the minus button, and allow it again |
| It does not hear you | Is the microphone on in the bar? Is the speech recognition there, under Settings? Until then, type |
| It does not click | Allow Accessibility: Settings > This computer |
| The server ended by itself | It starts again. If it does not, press Retry. The log is `~/Library/Logs/Maximus/server.log` |

Still stuck? [Open an issue](https://github.com/semafore-inc/maximus/issues/new/choose), with the text from
**Settings > About > Copy**. Please never attach a picture of your real screen, or a key.

### The client library

The app and its server are two programs. They talk through [semafore-sdk](https://github.com/semafore-inc/semafore-sdk), an open
library for live connections. Its Python part is published, and the server uses it. **Its Swift part, which the app needs,
is not published yet.** Once it is, `./start.sh` gets it by itself.

If you have a copy of it already, name its folder:

```bash
MAXIMUS_CLIENT=/path/to/its/folder ./start.sh
```

### Remove Maximus

Quit it, and put `Maximus.app` in the Trash. What it keeps on your Mac is here, and you can delete it:

- `~/Library/Application Support/Maximus` and `~/Library/Logs/Maximus`
- `~/.local/share/maximus`, the speech recognition
- In the app Keychain Access: the entries that begin with "Maximus"

## How it is built

```mermaid
flowchart LR
    you(["You"]) -- "speak, type" --> app
    subgraph mac ["Your Mac"]
        app["<b>App</b> · Swift<br>bar, screen, speech, clicks"]
        core["<b>Safety core</b> · Rust<br>rules, questions, Stop"]
        server["<b>Live server</b> · Python<br>understands, plans, checks"]
        app <-- "may I?" --> core
        app <-- "words, pictures / steps" --> server
    end
    server <-- "text, pictures" --> model(["Model<br>OpenRouter or your own"])
```

1. You speak. The app turns it into text and sends it to the server with a picture of the screen.
2. The server asks the model for the next step, such as *click "Save"*.
3. The core looks at the real button and decides: allowed, ask first, or never.
4. The app does it, and the server looks at a new picture to see whether it worked.

| Folder | What is in it |
|---|---|
| [`mac/`](mac/README.md) | The app: bar, drawings, setup, settings, screen, microphone, input |
| [`core/`](core/README.md) | The safety core. It decides what may run, and the server cannot change its rules |
| [`server/`](server/README.md) | The live server. It comes inside the app, and can also [run elsewhere](server/SELF_HOSTING.md) |
| [`contract/`](contract/README.md) | The messages that the three agree on, with examples that all of them are tested against |
| [`docs/`](docs) | [Product](docs/product.md) · [Architecture](docs/architecture.md) · [Safety and privacy](docs/safety.md) · [What works, and what is next](docs/roadmap.md) |

## Take part

Questions, problems and ideas are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) says how to build and test each part. Please
report a security problem [in private](SECURITY.md).

## Licence

[Apache-2.0](LICENSE). The app includes the work of others: their licences are in the app, in
`Contents/Resources/Licences.txt`. Models have licences of their own.

Maximus is an open alternative to [OpenAI Skydive](https://openai.com/index/meet-skydive/). It is an independent project, and not
affiliated with or endorsed by OpenAI.
