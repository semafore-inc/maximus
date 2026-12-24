# The contract between the parts

The app, the core and the server are built separately. This page is what they agree on. Version: **1**, draft.

| Folder | What it is | Language |
|---|---|---|
| `core/` | Action queue, safety rules, Stop, takeover, approvals. No screen, input or network code | Rust |
| `mac/` | Bar, overlay, capture, microphone, permissions, input | Swift |
| `server/` | Live loop, action model, scripted model, model comparison | Python, on semafore-sdk |
| `contract/` | This page and the fixtures that every part tests against | JSON |

**Changing it:** add optional fields freely. Agree any other change with the other parts first, and update the
fixtures in the same change. Ignore unknown fields. Refuse unknown action kinds.

## Rules that never bend

1. The server proposes and the core decides. The core never trusts a safety level, or a claim of approval, from the
   server.
2. Every action carries `epoch`, `task`, `rev` and `frame`. The core drops an action whose `epoch` or `rev` is old.
3. Stop raises `epoch` on the device at once, without waiting for the server.
4. The core runs one action `id` at most once, including after a reconnection.

## Server to device

Sent as semafore-sdk app events.

`maximus.task`: what is being worked on. The server raises `rev` when the request changes, not when it gains detail.

```json
{"v": 1, "epoch": 3, "task": "t1", "rev": 2, "state": "working", "title": "Changing the chart to bars"}
```

`state` is one of `listening`, `working`, `asking`, `done`, `failed`. `done` is sent only after the result was checked.

`maximus.action`: one proposed step.

```json
{"v": 1, "epoch": 3, "task": "t1", "rev": 2, "id": "a17", "frame": 482, "display": 1,
 "kind": "click", "x": 512, "y": 340, "target": {"label": "Bar", "role": "button"}, "from_partial": true}
```

- `x` and `y` run from 0 to 1000 across the display that `frame` shows.
- `from_partial` is true when the person had not finished speaking.

| Kind | Extra fields |
|---|---|
| `point`, `highlight`, `circle` | `x`, `y`, optional `w`, `h`, `text` |
| `arrow` | `x`, `y`, `x2`, `y2`, optional `text` |
| `note` | `text`, optional `x`, `y` |
| `clear` | optional `ids`; without it, clears every drawing |
| `click`, `double_click`, `right_click` | `x`, `y`, `target` |
| `drag` | `x`, `y`, `x2`, `y2`, `target` |
| `scroll` | `x`, `y`, `dx`, `dy` |
| `type` | `text`, `target` |
| `key` | `keys`, such as `["cmd", "s"]` |
| `open_app` | `app` |

`maximus.say`: a short reply shown on the screen. A separate `speech` field is reserved for the second version.

```json
{"v": 1, "epoch": 3, "task": "t1", "text": "The legend is on the right now."}
```

## Device to server

Sent as JSON observations. The track name is in the first column.

| Track | Example | When |
|---|---|---|
| `maximus.result` | `{"v":1,"epoch":3,"id":"a17","status":"done","frame":483}` | An action ended |
| `maximus.control` | `{"v":1,"epoch":4,"event":"stop"}` | Stop, `takeover`, `resume`, `clear_memory` |
| `maximus.typed` | `{"v":1,"epoch":3,"text":"use blue"}` | The person typed to Maximus |

Result `status` is one of `done`, `denied`, `refused`, `stale`, `cancelled`, `failed`, `unknown`. `unknown` means it may have
run: look at the screen before trying again.

Pictures and the microphone use semafore-sdk's own media tracks, named `screen` and `mic`.

## App and core

The core is a state machine with no clock, threads or input and output of its own. The app gives it an event and the
time. It answers with effects for the app to carry out, in order. Both sides are JSON over a small C interface, so the
Windows app can use the same core.

```c
maximus_core *maximus_core_new(const char *settings_json);
char *maximus_core_handle(maximus_core *core, const char *event_json, uint64_t now_ms); /* returns a JSON array */
void maximus_string_free(char *s);
void maximus_core_free(maximus_core *core);
```

| Event | Fields |
|---|---|
| `task`, `action`, `say` | `message`: the server message above |
| `target_checked` | `id`, `found`, and `label`, `role`, `secure`, `app` as read from the real control |
| `performed` | `id`, `ok`, optional `reason` |
| `frame` | `frame`, `display` |
| `user_input` | `source`: `mouse` or `key`. Never sent for the app's own input |
| `speech` | `state`: `started`, `partial` or `ended` |
| `stop`, `resume`, `escape` | none |
| `approval` | `approval`, `digest`, `yes`. Only from the app's own button |
| `connection` | `up` |
| `settings` | `settings` |
| `tick` | none. Sent when a `wake` time is reached |

| Effect | Fields |
|---|---|
| `check_target` | `id`, `display`, `x`, `y`, `target`. Read the control under the point |
| `perform` | `id`, `action`. Carry it out now |
| `draw`, `clear` | `action`, or `ids` |
| `release_all` | none. Let go of every key and button |
| `approval_show` | `approval`, `digest`, `summary`, `details` |
| `approval_hide` | `approval` |
| `bar` | `state`: `idle`, `listening`, `working`, `review`, `paused` or `offline`, and `text` |
| `capture` | `on` |
| `send` | `track`, `payload` |
| `wake` | `at_ms` |

## Defaults to try first

These are starting points to adjust in testing. Each one is a setting.

| Setting | Default |
|---|---|
| Carry on after the person stops using the mouse or keyboard | 1500 ms |
| Wait before an edit that came from unfinished speech | 400 ms |
| Approval | The button only, not voice |
| Send the screen | Only while there is a request |
| Where it runs | Nothing chosen in advance |
