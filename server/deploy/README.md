# The hosted server

Runs the live server for several people, with the model on the same machine. The same image runs on
the Semafore platform and on a GPU machine of your own. **Nothing has been deployed yet, and no model was
measured on a GPU.** For yourself alone, [SELF_HOSTING.md](../SELF_HOSTING.md) is simpler.

| Read | For |
|---|---|
| [SHAPE.md](SHAPE.md) | Why everything is in one container, and what happens on a cold start, a deployment and a full machine |
| [SIGN_IN.md](SIGN_IN.md) | From "a person signs in" to "the session is open", with every request |
| [QUIET_MOMENT.md](QUIET_MOMENT.md) | A design, not built: sessions of up to 12 hours that nobody notices ending |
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

The settings are made for one person. A GPU is rented only from the first connection until a while after the last, and
whoever comes first waits for a [cold start](SHAPE.md#a-cold-start): more than ten minutes, by calculation. The app is
told that Maximus is starting. **An open app with its live view on is a connection, so it keeps the GPU.**

| Option | Meaning |
|---|---|
| `--warm` | Copies that wait for people, 0 or 1. Default: 0 |
| `--most` | The most copies for sessions. Default: 1 |
| `--spare` | Places to keep free, in percent of those taken. Default: 0. Needs `--most 2` or more |
| `--places` | How many sessions share a GPU. Default: 8, a guess |
| `--model` | Another file of `models/` |

**Once several people use it, take `--warm 1 --most 2 --spare 50`.** One loaded copy then waits all the time and is paid
for, and a second one starts [before the last place is taken](SHAPE.md#a-cold-start). `sema-app app delete` ends
everything.

It needs a `sema-app` that knows `load`, `startup` and `observe` in `app.json`, and models above 32 GiB. Version 0.1.3
does not. With `--warm 0`, the first deployment also needs a platform that starts a copy once by itself, to see whether
it works. If yours does not, deploy with `--warm 1` first.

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
| `MAXIMUS_SLOW_SECONDS` | Nobody new gets in while answers take longer than this to begin. Default: 0.8. A model that always thinks first, such as `inkling-2-small` and `muse-glimmer-1.5-30b`, needs more, because its thinking counts |
| `MAXIMUS_STOP_SECONDS` | From the signal to stop until the end. Default: 4.5, because Semafore gives 5 |
| `MAXIMUS_IDLE_SECONDS` | A session in which neither side says anything ends after this. Default: 600. On Semafore, `app.json` sets it |
| `MAXIMUS_REST_MINUTES` | Who has had no open request for this long makes room when every place is taken. Default: 30 |
| `MAXIMUS_COPIES` | The most copies of this server. With more than 1, nobody has to make room. `release.py` sets it. Default: 1 |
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
