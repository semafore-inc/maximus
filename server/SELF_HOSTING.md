# Run your own server

Maximus needs two programs. The **live server** in this directory is small and needs no GPU. The **action model** runs
in a model server such as [vLLM](https://docs.vllm.ai) and does.

> The action model has not been chosen yet. [bench/README.md](bench/README.md) names the three candidates and what they
> need. Nothing on this page has run with a real model yet.

## Who may connect

Whoever can connect can use your GPU. So the server has a simple rule:

- On `127.0.0.1`, the default, it starts without a token. Only programs on this computer can reach it.
- **On any other address it does not start without a token.** The container always listens to the network, so it always
  needs one. Set `MAXIMUS_TOKEN` to at least 24 random characters:

  ```bash
  openssl rand -hex 32
  ```

- If something else already checks who connects, such as your platform's sign-in, `MAXIMUS_ALLOW_EVERYONE=yes` turns the
  rule off. Then everybody who gets as far as the server can use it.

Each connection must carry the header `Authorization: Bearer <token>`. The server reads the token from the environment
only, never prints it, and compares it in a time that says nothing about it. `GET /health` answers without a token and
says only that the server runs. Except on `127.0.0.1` without a token, `/agent` is the only other address that answers, and
only to a request for a WebSocket.

A token does not hide anything on the way. **Over a network, use encryption too:** the SSH tunnel or the door below. With
plain `ws://`, others on the network can read the token and the pictures of your screen.

## On your own computer

```bash
export MAXIMUS_MODEL=Qwen/Qwen4-35B-A3B MAXIMUS_MODEL_URL=http://127.0.0.1:8000/v1
```

```bash
maximus-server
```

It listens on `ws://127.0.0.1:8765/agent`. Other computers cannot reach that, but everything on this one can:

- **Web pages in your browser can connect too.** semafore 0.1.1 does not check which page asks. Such a page cannot see
  your screen or click anything, because only the Maximus app can. It can use your model.
- On a computer that you share, so can every other person who is signed in.

`MAXIMUS_TOKEN` works here as well, and keeps both away from that address. Behind the door, semafore listens on a random
port of `127.0.0.1` that other programs on this computer, and web pages, could find. The door gives every session a long
random name, and Maximus answers no session without one, nor a second one with the same name. So they cannot use your
model or get into your session. They can still keep Maximus from answering you, for example by opening very many
connections to that port. And semafore itself answers there without a token, also at addresses that are meant for its
own use. **So do not count on the token against other people on a computer that you share.** Stop the server when you do
not need it.

## On a GPU machine, just for you

Leave both programs on the machine's own address and use SSH as the door. Nothing is open to the network.

```bash
ssh -N -L 8765:127.0.0.1:8765 you@your-gpu-machine
```

The app then connects to `ws://127.0.0.1:8765/agent` on your computer. What the section above says about web pages and
shared computers holds here too, on both ends.

## On a GPU machine, with an address of its own

[`compose.yaml`](compose.yaml) starts three containers: the live server, the action model, and a door
([Caddy](https://caddyserver.com)) that adds encryption. Only the door can be reached from outside. The door and the live
server both check the token.

You need Docker, the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html),
and a name such as `maximus.example.com` that points to the machine. Ports 80 and 443 must be reachable.

1. Write the settings to a file named `.env` in this directory. Git ignores it.

   ```
   MAXIMUS_ADDRESS=maximus.example.com
   MAXIMUS_TOKEN=<your token>
   MAXIMUS_MODEL=Qwen/Qwen4-35B-A3B
   MAXIMUS_MODEL_REVISION=c93e56b88723044caa5fb44d752795e41f7a0cc8
   ```

   This makes a good token:

   ```bash
   openssl rand -hex 32
   ```

2. Start it. The first start downloads the weights, which can take a long time.

   ```bash
   docker compose --profile model up -d
   ```

3. Check that the door is closed without the token. This must print `401`:

   ```bash
   curl -s -o /dev/null -w "%{http_code}\n" https://maximus.example.com/health
   ```

The address for the app is `wss://maximus.example.com/agent`. Each connection must carry the header
`Authorization: Bearer <token>`.

`--trust-remote-code` lets the model's repository run its own code in the model's container. The Qwen4 models need it.
The revision pins that code, so read it once and it cannot change afterwards. Without a revision the model does not
start.

To stop everything and free the GPU:

```bash
docker compose --profile model down
```

The weights stay on the disk. Add `--volumes` to remove them and the certificates too.

### A model server somewhere else

Leave out `--profile model` and set `MAXIMUS_MODEL_URL`. Use `https://` for anything that leaves the machine, because
the requests hold pictures of your screen.

## On a container platform

The image is an ordinary web service. It listens on `PORT` (8765 unless set), answers `GET /health` with `200`, runs as
an ordinary user and writes nothing to disk. It needs `MAXIMUS_TOKEN`, best from the platform's secret store. The
platform must support WebSockets that stay open for hours, and must add encryption (`wss://`). A lost connection can only continue on the same copy of the server, so run one copy, or send each
person to the same one every time.

```bash
docker build -t maximus-server .
```

## Settings

| Variable | Meaning |
|---|---|
| `MAXIMUS_MODEL` | The action model's name, as its server knows it |
| `MAXIMUS_MODEL_URL` | The address of its server, ending in `/v1` |
| `MAXIMUS_MODEL_KEY` | The key for that server, if it has one |
| `MAXIMUS_CHECK_MODEL` | Another model for the check after each step. Without it, the action model checks |
| `MAXIMUS_CHECK_MODEL_URL`, `MAXIMUS_CHECK_MODEL_KEY` | Where that model is |
| `MAXIMUS_TOKEN` | What each connection must bring. Required on every address but `127.0.0.1` |
| `MAXIMUS_ALLOW_EVERYONE` | `yes` lets everybody in without a token. For servers behind another sign-in only |
| `SEMAFORE_HOST` | The address to listen on. `127.0.0.1` unless set, `0.0.0.0` in the container |
| `PORT` | The port. 8765 unless set |

## Privacy

- The live server keeps everything in memory and writes only counts and reasons to its log.
- vLLM does not log what it is asked unless you turn that on. Leave out `--enable-log-requests`: with it, and the
  `DEBUG` level, vLLM writes prompts to its log.
- vLLM reports how it is used to its makers unless told not to. `compose.yaml` turns that off with
  `VLLM_NO_USAGE_STATS=1` and `DO_NOT_TRACK=1`. Set both when you start vLLM yourself.
- The live server ignores proxy settings such as `HTTPS_PROXY`, so that pictures of your screen go only to the address
  you gave.
- vLLM keeps recent prompts in GPU memory to answer faster. They are gone when it stops, not when you choose
  "clear memory". Share a model server only with people you trust.
- The door writes no log of requests unless you add one.
