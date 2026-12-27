# The hosted server

Runs the live server for several people, with the model on the same machine. The same image runs on
the Semafore platform and on a GPU machine of your own. **Nothing has been deployed yet, and no model was
measured on a GPU.** For yourself alone, [SELF_HOSTING.md](../SELF_HOSTING.md) is simpler.

| Read | For |
|---|---|
| [SHAPE.md](SHAPE.md) | Why everything is in one container, and what happens on a cold start, a deployment and a full machine |
| [SIGN_IN.md](SIGN_IN.md) | From "a person signs in" to "the session is open", with every request |
| [PRIVACY.md](PRIVACY.md) | Where pictures, sound and words go, and how that is tested |

## Try it

```bash
server/deploy/rehearse.sh
```

This needs Python 3.12 or newer, and no GPU, account or internet after the first time. It takes about a minute. The
identity provider, the platform and the model are made up. The server, the sign-in service and all connections are
real. With `--docker`, the server runs in its container.

## Deploy it on Semafore

```bash
python3 server/deploy/release.py                     # puts the app together and checks it. Sends nothing
python3 server/deploy/release.py --deploy-and-pay    # deploys it, and rents a GPU while it runs
```

**Without a GPU,** the model can run at a hosted service instead. The image then has no vLLM and no weights:

```bash
python3 server/deploy/release.py --service openrouter --usd-per-day 5 --usd-per-session 2
```

The key is a secret of the platform with the name `model-key`. It is never in the image, in `app.json` or in a log. For the
first deployment, `release.py` says how to add it. Leave out `--service` to go back to a GPU. Before you use this shape:

- **Give it a key of its own, with a credit limit at the service that never resets.** That one holds whatever happens.
  Without it, the server asks the model nothing, and says so in the app. If you want to do without it all the same,
  give both `release.py` and `check_key.py` the option `--key-without-limit`. Then nothing holds over several days but the
  credit of the account, and not even that if the account buys more by itself. The limit for a day also holds for a new copy,
  because it asks the service what the key has spent today. The limit for a session begins again with each session. Nothing
  here holds over several days, because no folder of a copy lasts. If you also ask the model elsewhere, the limits of all keys
  add up. So with a budget of 100 USD you could give 70 to this key and 25 to the one for
  [tries on your own computer](../SELF_HOSTING.md#a-hosted-model). The rest is for questions that are open when a limit is
  reached.
- **Look at the key before you store it:** `python3 server/deploy/check_key.py --usd-per-day 5` asks for it, shows nothing of
  it, and says whether the key and its account have enough for a day. All keys of an account live on the same money, so the
  account can be empty while each key still has some. Nothing is asked that costs money.
- **One copy at most.** `release.py` refuses `--most 2` here. Copies hear only once an hour what the others have spent, so
  together they can pass the limit for a day. During a deployment, there are two for a while.
- **An empty copy stays for 15 minutes** (`idle_after_s`), and then its machine goes. With `--warm 0`, the default here, whoever comes after that
  waits a minute or two for a new one. The app says that the server is starting.
- **Do not add `resources` to `app.json`,** the field for processor, memory and disk. `sema-app validate` and the deployment
  accept it, but workers that cannot set such limits never start a copy. People then wait for about two minutes and get a 503.
  Without it, the platform decides what a copy gets.
- **Sessions do not need a restart in between** (`recycle` is `reuse`). What a session holds is only in memory. After a
  lost connection it stays there for two minutes, so that the same device can go on with its task, and then it goes. A restart
  in between would lose that task and make the next session wait.
- **Read [what goes to the service](PRIVACY.md#with-a-hosted-model).**
- **The log cannot be read there.** While a copy holds a secret, Semafore keeps back all of its output. To see speeds and
  costs, run the server somewhere else. Which semafore a copy runs, and how many pictures a second it lets through, it
  tells each app in `maximus.ready`: see [which semafore runs](../README.md#which-semafore-runs).

The image holds no key and no weights, so it can be public. The workflow
[`server-image`](../../.github/workflows/server-image.yml) puts it on GitHub's registry, as `ghcr.io/OWNER/REPOSITORY-server` with
the commit as its tag and label. It publishes only when somebody starts it by hand, on `main`:

1. Once, set the variable `SERVER_IMAGE_IS_PUBLIC` to `yes`: `gh variable set SERVER_IMAGE_IS_PUBLIC --body yes`.
2. Start it: `gh workflow run server-image.yml --ref main -f confirm=publish`. Without that word, it only builds and checks.
3. Once, make the package public on its page at GitHub, because a new one is private. This cannot be undone.

**Nobody else has to agree.** Everybody who may start workflows in the repository can publish. GitHub makes the environment
`server-image` by itself, without a reviewer. To have one, add yourself as a required reviewer in the settings of the repository.

Before that, [`check-image.sh`](check-image.sh) looks for keys, weights and personal folders in it, and compares each file of ours
with the commit. The run then shows the name with its digest. `sema-app image publish --image NAME@sha256:... --proof-out
image-proof.json` makes the proof that the first deployment needs.

The deployment waits until a copy is ready. With `--warm 1`, the default with a GPU, that copy and its GPU stay until you delete
the app or deploy again with `--warm 0`. After that, a GPU is rented only from the first session until a while after the
last, and the first person waits for a cold start. `--model` takes another file of `models/`, and `--places` sets how
many sessions share the GPU. `sema-app app delete` ends everything.

It needs a `sema-app` that knows `load`, `startup` and `observe` in `app.json`, and models above 32 GiB. Version 0.1.3
does not.

People can connect once the [sign-in service](SIGN_IN.md#running-the-service) runs too. It cannot run on Semafore.

## Host it yourself

You need a machine with an NVIDIA GPU, Docker, two names that point to it, and an identity provider that speaks OpenID
Connect.

```bash
cd server/deploy
python3 models/fetch.py holo4-35b-fp8 /srv/maximus-model
openssl genpkey -algorithm ed25519 -out grant.pem && openssl pkey -in grant.pem -pubout -out grant.pub
sudo chown 65532 grant.pem && sudo chmod 400 grant.pem
export MAXIMUS_WEIGHTS_FOLDER=/srv/maximus-model MAXIMUS_GRANT_PRIVATE_FILE=./grant.pem
export MAXIMUS_GRANT_KEY="$(cat grant.pub)"
export MAXIMUS_SERVER_NAME=maximus.example.com MAXIMUS_SIGNIN_NAME=sign-in.example.com
export MAXIMUS_SIGNIN_ALLOW=@example.com OIDC_ISSUER=https://id.example.com OIDC_CLIENT_ID=maximus
docker compose up --build
```

## Settings of the server

| Setting | Meaning |
|---|---|
| `MAXIMUS_ENTRY` | Who may open a session: `semafore` (behind its gateway), `grants` (from our sign-in service) or `token` (one person) |
| `MAXIMUS_HOSTED_MODEL` | A file of `models/`, or `demo` for none |
| `MAXIMUS_WEIGHTS` | The folder with the files of the model |
| `MAXIMUS_PLACES` | Sessions at once. Default: 8, a guess until it is measured |
| `MAXIMUS_SLOW_SECONDS` | Nobody new gets in while answers take longer than this to begin. Default: 0.8, and 60 with a hosted model |
| `MAXIMUS_MODEL_SERVICE`, `MAXIMUS_MODEL_...`, `MAXIMUS_READ_AHEAD` | [A hosted model](../SELF_HOSTING.md#a-hosted-model) instead of vLLM. `MAXIMUS_HOSTED_MODEL` still names the file, which says how to ask it |
| `MAXIMUS_STOP_SECONDS` | From the signal to stop until the end. Default: 4.5, because Semafore gives 5 |
| `MAXIMUS_IDLE_SECONDS` | A session in which neither side says anything ends after this. Default: 600. On Semafore, `app.json` sets it |
| `MAXIMUS_REST_MINUTES` | Who has had no open request for this long makes room when every place is taken. Default: 30 |
| `MAXIMUS_GRANT_KEY`, `MAXIMUS_TOKEN` | For the entries `grants` and `token` |
| `MAXIMUS_SPEECH` | `module:function` that returns a [`SpeechSource`](../src/maximus_server/speech.py). It gets the address and the key of the speech engine |
| `MAXIMUS_SPEECH_ENGINE` | A program to run beside the server, as `{"command": ["program", "--port", "{port}"], "health": "/health"}`. Its key is in `VLLM_API_KEY` |

A new model is one command. It writes a file into `models/`, with the size and SHA-256 of each file of the model.
`release.py --model NAME` then uses it:

```bash
python3 server/deploy/models/pin.py NAME OWNER/REPOSITORY FULL_COMMIT --gpu B300 --gpus 2 -- --max-model-len 65536
```

`gpus` is the number of GPUs for one copy, all in one machine: 1, 2, 4 or 8. The server tells vLLM to use them together.
A key `live` in the file belongs to the live server. `pin.py` leaves it as it is.

| Model | GPUs | Weights | Can Semafore run it today? |
|---|---|---|---|
| `holo4-35b-fp8` (the default) | 1 H100 | 38 GB | Its settings are accepted |
| `qwen4-35b-fp8` | 1 H100 | 60 GB | Its settings are accepted. It needs a machine with driver 595 |
| `muse-glimmer-1.5-30b` | 1 H200 | 60 GB | Its settings are accepted. Whether it has an H200 was not checked |
| `inkling-2-small` | 2 B300 | 394 GB | No: more weights than it takes, and no B300 |
| `deepseek-v4.1-flash-1214` | 4 B300 | 510 GB | No, for the same reasons |

The last two are for a machine of your own, for now. **None of the five has run in this server on a GPU yet.** Their
options come from the makers and from the recipes of vLLM.

Each model names the image with vLLM that it needs. The usual one is made for CUDA 12.9 and runs with NVIDIA driver 575
or newer. `muse-glimmer-1.5-30b` needs one for CUDA 13.0 and driver 580, and the other three one
for CUDA 13.2, which is made for driver 595. On your own machine, set
`MAXIMUS_ENGINE` to that image, and `MAXIMUS_GPUS` to the number of GPUs.

**There is no speech engine in the image yet**, because none was chosen and the published semafore 0.1.1 has no live
speech. Until then the server hears only words that the app recognises itself.

## Files

| File | Its job |
|---|---|
| [`front.py`](src/maximus_hosting/front.py), [`relay.py`](src/maximus_hosting/relay.py) | The only port: health, load, control, and the sessions |
| [`entry.py`](src/maximus_hosting/entry.py) | Who may open a session |
| [`shared.py`](src/maximus_hosting/shared.py) | The model and the places that all sessions share |
| [`engines.py`](src/maximus_hosting/engines.py) | Starts vLLM, watches it, and keeps back what it prints |
| [`stopping.py`](src/maximus_hosting/stopping.py) | The orderly end |
| [`src/maximus_signin/`](src/maximus_signin/) | The sign-in service |
| [`rehearsal/`](rehearsal/) | The made-up surroundings |

## Tests

```bash
cd server/deploy
python3.12 -m venv .venv && .venv/bin/pip install --require-hashes -r requirements-dev.lock
.venv/bin/pytest -n 3 && .venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy
```

After a change of a `requirements*.in`, write the lock files again:

```bash
uv pip compile requirements.in -c ../requirements.lock --universal --generate-hashes --python-version 3.12 --no-header -o requirements.lock
uv pip compile requirements-signin.in -c ../requirements.lock --universal --generate-hashes --python-version 3.12 --no-header -o requirements-signin.lock
uv pip compile requirements-dev.in -c ../requirements-dev.lock -c requirements.lock -c requirements-signin.lock --universal --generate-hashes --python-version 3.12 --no-header -o requirements-dev.lock
```
