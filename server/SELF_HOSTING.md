# Run your own server

**Most people do not need this page.** The Mac app brings the server and runs it by itself. Read on if the server should
run on another computer, or if you want to run the model yourself.

Maximus needs two programs. The **live server** in this directory is small and needs no GPU. The **action model** runs
in a model server such as [vLLM](https://docs.vllm.ai) and does.

> The hosted model of the app has done real tasks. **Running a model yourself, as this page says, has not been tried yet.**
> [bench/README.md](bench/README.md) names the candidates and what they need.

## Who may connect

Whoever can connect can use your GPU. So the server has a simple rule:

- On `127.0.0.1`, the default, it starts without a token. Only programs on this computer can reach it.
- **On any other address it does not start without a token.** The container always listens to the network, so it always
  needs one. Set `MAXIMUS_TOKEN`. This makes a good one:

  ```bash
  openssl rand -hex 32
  ```

- **A token has at least 24 characters, and only letters, digits, `-`, `.`, `_` and `~`.** Those stay the same on the
  whole way: in the app, in the header, in `.env` and in the door below. The server does not start with any other
  token. Base64 often has `/`, `+` or `=`, so do not use `openssl rand -base64`.

- If something else already checks who connects, such as your platform's sign-in, `MAXIMUS_ALLOW_EVERYONE=yes` turns the
  rule off. Then everybody who gets as far as the server can use it.

Each connection must carry the header `Authorization: Bearer <token>`. The server reads the token from the environment
only, never prints it, and compares it in a time that says nothing about it. `GET /health` answers without a token and
says only that the server runs. `/agent` is the only other address that answers, and only to a request for a WebSocket.

**Web pages cannot connect, with or without a token.** A browser lets every page open a WebSocket, and names the page in
the header `Origin`. The server refuses each connection with that header, so a proxy in front of it must not add one.
Only `GET /health` answers a web page as well, on purpose: it says no more than a refusal would, that a server runs here.

At most 50 sessions are open at once, because each keeps pictures in memory. `MAXIMUS_MOST_SESSIONS` sets another number.
The next one gets `503`.

**One address gets at most 10 of them**, so that nobody can take all. `MAXIMUS_MOST_SESSIONS_PER_ADDRESS` sets another
number. With IPv6, the first 64 bits count as the address. Behind a proxy, every device seems to have the address of the
proxy. If yours writes the real one to the end of `X-Forwarded-For`, as Caddy and nginx can, set `MAXIMUS_BEHIND_PROXY=yes`.
Do not set it without such a proxy, because then everybody could write there what they like.

A device whose network went away can come back before the server knows that its old connection is dead. It then takes the
place of its own old session, and that one ends. If there is no free place, a connection from an address that has a session
gets up to 10 seconds to show that it is such a device. Until then it is not served, and only one at a time gets the chance.

At most 100 connections may be silent, that is, not have sent their request yet. After that, the
address with the most of them loses its oldest. Somebody with very many addresses can still keep others out that way, so
put a proxy that limits connections in front of a server that everybody can reach.

A token does not hide anything on the way. **Over a network, use encryption too:** the SSH tunnel or the door below. With
plain `ws://`, others on the network can read the token and the pictures of your screen.

## On your own computer

```bash
export MAXIMUS_MODEL=Qwen/Qwen4-35B-A3B MAXIMUS_MODEL_URL=http://127.0.0.1:8000/v1
```

```bash
maximus-server
```

It listens on `ws://127.0.0.1:8765/agent`. Other computers cannot reach that, but every program on this one can. On a
computer that you share, so can every other person who is signed in. They cannot see your screen or click anything,
because only the Maximus app can, but they can use your model.

`MAXIMUS_TOKEN` works here as well, and keeps them away from that address. Behind the door, semafore listens on a random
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

## Another model

Models differ in how thinking is turned down and in how they give places. That stands in one file for each model, in
[`deploy/models/`](deploy/models), and is no code. Choosing a model is one setting, for each of its two jobs:

```bash
export MAXIMUS_MODEL_URL=http://127.0.0.1:8000/v1 MAXIMUS_MODEL_FILE=deploy/models/deepseek-v4.1-flash-1214.json
```

```bash
export MAXIMUS_CHECK_MODEL_URL=http://127.0.0.1:8002/v1 MAXIMUS_CHECK_MODEL_FILE=deploy/models/inkling-2-small.json
```

The first one acts and the second one checks each step. Without the second one, the first does both. The name of the file
is the name that the model server has to know the model by. If it is another one, set `MAXIMUS_MODEL` too.

**To add a model,** write a file with the object `live`. Every key can be left out:

```json
{
 "live": {
  "request": {"chat_template_kwargs": {"enable_thinking": false}},
  "think_tokens": 0,
  "temperature": 0,
  "places": "thousandths",
  "held": false,
  "tested_with": {"model": "somebody/their-model", "provider": "a-service/fp8"}
 }
}
```

| Key | Meaning |
|---|---|
| `request` | Sent along with every question. Thinking is turned down here: look into the model's `chat_template.jinja` for the word that it wants. Some model servers also take the size of pictures here, as `mm_processor_kwargs`. Left out, it is what the Qwen models need |
| `think_tokens` | More room for each answer, for a model that cannot stop thinking |
| `temperature` | Leave it at 0, so that the same screen gives the same step |
| `places` | `thousandths` of the picture, or `pixels`. A model that misses everything probably needs the other one |
| `held` | `true` lets vLLM allow only [the line format](LINE_FORMAT.md) while the model writes |
| `hints` | For a hosted service only, and off if left out. `["session"]` sends a made-up name for each session, so that its questions reach the same machine, which may still know the start of them. The service can then tell which questions belong together. `["marks"]` marks up to where a question can be remembered, which some providers need. Some of them take more money for what is marked |
| `providers` | Who is asked there, the first choice first, if not who it was tested with |
| `tested_with` | The service, provider and thinking of the comparison. The live server uses them only if [you choose a hosted model](#a-hosted-model) |

A mistake in the file stops the start with a sentence that says what is wrong. Then
[play the same cases](bench/README.md#quality-first-behind-a-hosted-service) as for all the others, with the same file:

```bash
.venv/bin/python -m bench run --hosted --file deploy/models/NAME.json --limit 1 --out bench/results/hosted/NAME.jsonl
```

**The live server never turns to a hosted service by itself,** not even when your own model server is down, because it
would send your screen to somebody you did not choose. It also refuses the address of a known one in `MAXIMUS_MODEL_URL`
alone. You choose one with a setting of its own:

## A hosted model

> **Your words and the pictures of your screen go to the service, and each request costs money there.**

**On your own Mac you need none of this:** the app runs this server itself, with your key from the Keychain. Start it by
hand to see its log while you change it, or to run it on another computer. [OpenRouter](https://openrouter.ai) is the first
service that it knows:

1. At the service, make a key **with a credit limit that never resets**, and turn on "ZDR only" in the privacy settings of the account.
2. Run `server/try-hosted.sh` and paste the key. Nothing of it is shown or stored.
3. In the app's Settings, choose "My server" at "Maximus runs on", with the address `127.0.0.1:8765` and no token.
4. Type a request in the bar, or say it if the app has its speech recognition.
5. End it with Control+C, or with `server/try-hosted.sh stop` from another window. Its log says how fast each answer was
   and what it did cost.

**All tries together may cost 4.80 USD.** `MAXIMUS_MODEL_USD_IN_ALL` changes that. What was spent stands in
`~/.local/state/maximus/spent.json`, so the limit also holds after a new start. To begin again, stop the server first and
then delete that file: a server that runs while its file is deleted or changed asks nothing any more.

To run it in another way, set `MAXIMUS_MODEL_SERVICE=openrouter`, `MAXIMUS_MODEL_FILE` and the key. `compose.yaml` cannot do
that: it is for a model of your own. To go back to one, leave out `MAXIMUS_MODEL_SERVICE` and set `MAXIMUS_MODEL_URL`.

- **Two providers.** `MAXIMUS_MODEL_PROVIDER` can name several, with commas, the first choice first. After a fault, such as
  an empty answer, the next question goes to the next one, and the first is tried again after a minute. An answer that broke
  off after it had begun is never repeated elsewhere: the server goes on from there at the same provider.
- **Privacy.** Each question names one provider and forbids any other. It demands that nothing is kept (`zdr`) and that
  nothing is used for training (`data_collection: deny`). If the provider cannot do that, the service refuses the
  question, and the server says so. If the answer names another provider all the same, the server asks nothing more. What the
  service promises is still a promise. OpenRouter also counts providers as `zdr` that keep what their safety filter
  finds, unless the account is set to "ZDR only". And it looks for pictures of child abuse itself, and may keep those.
- **Costs.** Before each question, the most that it can cost is set aside, and written down if there is a file. If that
  does not fit into the limit for the day, the session or all together, it is not asked, and the app says why. Afterwards,
  what the service reports counts. If that is far less than the tokens cost, those count at their price. If it reports
  nothing, all that was set aside does, until it says more. If a question took more than was set aside for it, that counts too,
  and the next ones set aside more. If the service itself says that it failed before it wrote anything, next to
  nothing counts, because it does not charge for that. If it was only too slow, or nobody waited for the answer, the most does
  until the service names the cost. If the service never gave the question an id, nobody can ask for its cost, and the most
  counts for good. The day begins at midnight UTC.
  Without a file, the server reads at its start, and about once an hour, what the key has spent today, so the limit for a
  day also holds after a new start. **The key then needs a credit limit at the service that never resets**, and the
  service has to say so. Else nothing is asked, because nothing here holds over several days.
  `MAXIMUS_MODEL_KEY_LIMIT=none` asks all the same. Several servers with one key can go over the limit for a day together.
  The limit of the key at the service is the one that always holds.
  When it starts, the server compares what the key and the account have left with what it may spend in a day, and its log
  says so if one of them has less. It starts all the same. When nothing is left, the service refuses each question, and the
  app says why. Not every key may see what the account has. Then the log says that too.
- **Nothing is sent while nobody asks for anything.** Pictures are not read ahead, unless you set
  `MAXIMUS_READ_AHEAD=yes` and pay for each. **"Tell me when ..." does ask again and again while the screen changes:** every 10 to 30 seconds, which is
  about 60 paid questions in the half hour after which it stops. `MAXIMUS_WATCH_MINUTES` makes that shorter, or `0` turns it off.
- **Failures.** A question that failed is asked again a few times, and never the steps that were already sent. After a
  refused key, or when the money is used up, nothing is asked again, and the request ends with the reason. If the account
  is empty, that is "The model account has no credit left. Add credit at your model provider." It works again with the next
  request after somebody has added some.

The other keys in these files are for [running the model](deploy/README.md).

## Speech from the microphone

**On a Mac with Apple silicon, one command does all of this:** [README.md](README.md#on-a-mac). The rest of this section is
about a recogniser that you start yourself.

> Not tried like this yet. The commands here come from the model card and vLLM's documentation, read on 24
> December 2026.

The server can listen to the microphone if you give it a speech recogniser that writes while a person speaks. It runs as
a program of its own. **Without one, people can only type, and the app is told so.** This also needs a newer semafore than
0.1.1. With 0.1.1 the server starts, leaves the recogniser alone, and says so in its log. **The container
image has 0.1.1, so for now it has no voice**, whatever you set.

The first supported kind is a model behind vLLM's
[`/v1/realtime`](https://docs.vllm.ai/en/v0.35.0/serving/online_serving/speech_to_text/#realtime-api). vLLM 0.35.0 lists
two:

| Model | Use it? |
|---|---|
| [Voxtral-Mini-4B-Realtime-2602](https://huggingface.co/mistralai/Voxtral-Mini-4B-Realtime-2602) | Yes. It writes about half a second behind the voice. 13 languages, Apache-2.0, a GPU with 16 GB or more |
| [Qwen3-ASR](https://huggingface.co/Qwen/Qwen3-ASR-0.6B) | No. There, vLLM passes it the sound in pieces of 5 seconds, too late to act or to stop while somebody speaks |

Start it with vLLM 0.20.0 or newer. Without `--host`, vLLM listens to the whole network:

```bash
uv pip install "vllm[audio]" "mistral-common[audio]>=1.9.0"
```

```bash
VLLM_DISABLE_COMPILE_CACHE=1 VLLM_NO_USAGE_STATS=1 vllm serve mistralai/Voxtral-Mini-4B-Realtime-2602 \
  --revision 8160ae27f7475eb76809dc4ac296817a05fc60e8 --tokenizer-mode mistral \
  --compilation_config '{"cudagraph_mode": "PIECEWISE"}' --host 127.0.0.1 --port 8001
```

Then tell the live server about it:

```bash
export MAXIMUS_SPEECH_URL=http://127.0.0.1:8001/v1 MAXIMUS_SPEECH_MODEL=mistralai/Voxtral-Mini-4B-Realtime-2602
```

Or run [Nemotron 3.5](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b) with
[NeMo-Speech.cpp](https://github.com/NVIDIA/NeMo-Speech.cpp) 0.4.0. That is a much smaller model:

```bash
nemo-speech serve --host 127.0.0.1 --port 8001 --no-ui --gpu 0 --asr-model nemotron-3.5-asr-streaming-0.6b.q8_0.gguf \
  --asr.streaming.rnnt_right_context 1
```

```bash
export MAXIMUS_SPEECH_URL=http://127.0.0.1:8001/v1 MAXIMUS_SPEECH_FILE=deploy/speech/nemotron-3.5-asr.json
```

For another speech model behind one of these two programs, a file like that is enough. `live` has only `provider` there:
`vllm` or `nemo`. A program with a protocol of its own needs a class in
[`recognisers/`](src/maximus_server/recognisers/__init__.py).

In a container, `127.0.0.1` is the container itself, so give it the address of the machine with the recogniser.

Leave `--max-model-len` as it is. A second of speech takes 12.5 tokens, and vLLM ends the text without an error when there
is no room left. The live server cannot tell that from the end of the sentence.

Use `https://` for a recogniser on another machine, because it is sent your voice. With `http://`, the server starts and
warns you. The address holds nothing else: a key goes into `MAXIMUS_SPEECH_KEY`. If the recogniser breaks in the middle of a sentence, the server asks the person to
say it again, and does nothing with the half that it heard.

## On a container platform

The image is an ordinary web service. It listens on `PORT` (8765 unless set), answers `GET /health` with `200`, runs as
an ordinary user and writes nothing to disk. It needs `MAXIMUS_TOKEN`, best from the platform's secret store. The
platform must support WebSockets that stay open for hours, and must add encryption (`wss://`). A lost connection can
only continue on the same copy of the server, so run one copy, or send each person to the same one every time.

```bash
docker build --build-arg MAXIMUS_REVISION="$(git rev-parse HEAD)" -t maximus-server .
```

With the build argument, the server can tell which commit it runs: see
[which revisions run](deploy/README.md#which-revisions-run).

## Settings

| Variable | Meaning |
|---|---|
| `MAXIMUS_MODEL` | The action model's name, as its server knows it |
| `MAXIMUS_MODEL_FILE` | What is special about that model: [a file](#another-model). Its name is the model's name, unless `MAXIMUS_MODEL` is set |
| `MAXIMUS_MODEL_URL` | The address of its server, ending in `/v1` |
| `MAXIMUS_MODEL_KEY` | The key for that server, if it has one |
| `MAXIMUS_TELL_MODEL_HOST` | `yes` tells the app the host in `MAXIMUS_MODEL_URL`, so that its bar names it as the place that gets the pictures. For a model on another computer than this server |
| `MAXIMUS_MODEL_KEY_FILE` | A file with that key instead, for platforms that give secrets as files |
| `MAXIMUS_MODEL_SERVICE` | `openrouter` if the model runs there: [a hosted model](#a-hosted-model). It needs `MAXIMUS_MODEL_FILE` and a key. The next seven belong to it |
| `MAXIMUS_MODEL_PROVIDER`, `MAXIMUS_MODEL_THINKING` | Who runs the model there, such as `deepinfra/fp8`, or several with commas, and how much it thinks: `none`, `minimal`, `low` and so on. Default: `providers` and `tested_with` in the model's file, as well as for `MAXIMUS_MODEL` |
| `MAXIMUS_MODEL_USD_PER_DAY`, `MAXIMUS_MODEL_USD_PER_SESSION` | The most that may be spent. Default: `5` and `2` |
| `MAXIMUS_MODEL_USD_IN_ALL` | The most that may ever be spent. It needs the file. Default: no limit |
| `MAXIMUS_MODEL_SPENT_FILE` | A file that remembers what was spent today and in all |
| `MAXIMUS_MODEL_KEY_LIMIT` | `none` also asks with a key that has no credit limit that never resets. That limit is needed only without the file |
| `MAXIMUS_CHECK_MODEL` | Another model for the check after each step. Without it, the action model checks |
| `MAXIMUS_CHECK_MODEL_FILE` | The same kind of file for that model |
| `MAXIMUS_CHECK_MODEL_URL`, `MAXIMUS_CHECK_MODEL_KEY` | Where that model is |
| `MAXIMUS_ASK_ABOUT_INTENT` | `yes` has the check model judge each step that the server doubts belongs to the request, before the step is sent. Without it, rules alone decide. Default: `no`. See [the README](README.md#choices-worth-knowing) |
| `MAXIMUS_REVIEW_THINKING` | How much a hosted model thinks when the thin loop has it look whether a request is getting anywhere: `none`, `low`, `high` and so on. Each model takes only some of them. `MAXIMUS_MODEL_THINKING` is for all other questions. Default: `low` |
| `MAXIMUS_STEP_THINKING` | How much a hosted model thinks about a step of the thin loop that is not plain: after answers that brought nothing on, after a correction, when a request that seemed finished was not, or when the model asks for time. If that does not help, it thinks one level more. Requests with several parts also get a plan. Plain steps are never thought about. `none` turns all of it off. Default: `low` |
| `MAXIMUS_LOOP` | Which loop does the work. Default: `thin`, in [`thin/`](src/maximus_server/thin). `old` brings back the one before it, until both have been compared on real tasks. The thin loop keeps apart what you ask for: something else puts the open task aside, and you can go back to it. What you forbade there still holds, and a serious step is asked about once more. How well a hosted model understands that shows `python3 -m maximus_server.thin.meaning_try`, for about 0.01 USD. It does not use the check model, `MAXIMUS_ASK_ABOUT_INTENT` or `MAXIMUS_READ_AHEAD` |
| `MAXIMUS_READ_AHEAD` | `yes` has the newest picture read before words come. Only for a model server of your own: it reads pictures that nobody has asked about. Default: `no` |
| `MAXIMUS_WATCH_MINUTES` | How long "tell me when ..." watches the screen, in minutes. `0` does not watch. Default: `30`. The model is asked again up to every 2 to 10 seconds while the screen changes, and every 10 to 30 with a hosted model |
| `MAXIMUS_TOKEN` | What each connection must bring. Required on every address but `127.0.0.1`. At least 24 letters, digits, `-`, `.`, `_` or `~` |
| `MAXIMUS_SPEECH_URL` | The address of your speech recogniser, ending in `/v1`. Without it, people can only type |
| `MAXIMUS_SPEECH_MODEL` | The speech model's name, as its server knows it |
| `MAXIMUS_SPEECH_KEY` | The key for that server, if it has one |
| `MAXIMUS_SPEECH_PROVIDER` | What kind of server that is: `vllm`, which is the default, or `nemo` |
| `MAXIMUS_SPEECH_FILE` | A file that says so instead, from [`deploy/speech/`](deploy/speech) |
| `MAXIMUS_SPEECH_PROGRAM` | The full path of a recogniser on this computer, which the server starts itself. It takes the place of `MAXIMUS_SPEECH_URL` and `MAXIMUS_SPEECH_KEY`: [`beside.py`](src/maximus_server/recognisers/beside.py) says what the program is told |
| `MAXIMUS_SPEECH_SECOND` | Who hears each sentence again when it has ended: `same`, which asks the first recogniser (only with `nemo`), or a program with the HTTP address of llama.cpp's server (`llama`) or of NeMo-Speech.cpp (`nemo`) |
| `MAXIMUS_SPEECH_SECOND_PROGRAM` | The full path of that program, for `llama` and `nemo`. The server starts it like `MAXIMUS_SPEECH_PROGRAM` |
| `MAXIMUS_SPEECH_SECOND_MS` | How much later than the first text the second one may come, from 100 to 3000. Default: 900 |
| `MAXIMUS_SPEECH_WORDS_FILE` | Words that people often say, one in each line, 50 at most. Only some models use them |
| `MAXIMUS_VOICE` | For `voice-on-mac.sh`: which model hears each sentence again. [The list](README.md#every-sentence-is-heard-twice) |
| `MAXIMUS_VOICE_FOLDER` | Where `voice-on-mac.sh` keeps the speech model. Default: `~/.local/share/maximus/voice` |
| `MAXIMUS_ALLOW_EVERYONE` | `yes` lets everybody in without a token. For servers behind another sign-in only |
| `MAXIMUS_MOST_SESSIONS` | How many sessions may be open at once. 50 unless set |
| `MAXIMUS_MOST_SESSIONS_PER_ADDRESS` | The same for one address. 10 unless set |
| `MAXIMUS_BEHIND_PROXY` | `yes` if a proxy writes the address of the device to the end of `X-Forwarded-For` |
| `SEMAFORE_HOST` | The address to listen on. `127.0.0.1` unless set, `0.0.0.0` in the container |
| `PORT` | The port. 8765 unless set |

## Privacy

- The live server keeps everything in memory and writes only counts and reasons to its log. When a connection is lost, it
  drops the pictures at once, but for those that the check of an open request needs. It keeps the rest for two minutes.
- vLLM does not log what it is asked unless you turn that on. Leave out `--enable-log-requests`: with it, and the
  `DEBUG` level, vLLM writes prompts to its log.
- vLLM reports how it is used to its makers unless told not to. `compose.yaml` turns that off with
  `VLLM_NO_USAGE_STATS=1` and `DO_NOT_TRACK=1`. Set both when you start vLLM yourself.
- The live server ignores proxy settings such as `HTTPS_PROXY`, so that pictures of your screen and your voice go only to
  the addresses you gave.
- vLLM keeps recent prompts in GPU memory to answer faster. They are gone when it stops, not when you choose
  "clear memory". Share a model server only with people you trust.
- The door writes no log of requests unless you add one.
