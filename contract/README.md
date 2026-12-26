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

1. The server proposes and the core decides. The core never takes a yes from the server. The server may say what a step
   does and what the person asked for, as a [permit](#what-the-person-asked-for) or a [judgement](#what-the-server-judged).
   That counts only for exactly what is on the real screen, and never against the facts listed there.
2. Every action carries `epoch`, `task`, `rev`, `ask` and `frame`. The core drops an action whose `epoch` or `rev` is old,
   or whose `ask` is settled.
3. Stop raises `epoch` on the device at once, without waiting for the server.
4. The core runs one action `id` at most once, including after a reconnection. An `id` that was turned down is used up
   too, so a new proposal needs a new `id`.
5. Only the person can start work. While no request is open, the core runs nothing from the server, whatever its
   `epoch`. It answers such actions with `stale`.

### When a request is open

New speech, `typed` and `resume` each raise a number, `ask`, that the core sends to the server. A `started` while the
person is already speaking is new speech, and ends the words before it. Every `ask` is settled or not. It starts
unsettled, and settled is final. **The request is open while any `ask` is unsettled or the person is speaking.** The
core sends `capture` on only while the request is open and the connection is up, and not always after a silence, see
below. The [live view](#the-live-view) is the one other reason, and only the person can choose it. A step may wait, be
asked about or run only while its own `ask` is unsettled. When that is settled, in any way, the step ends at once: its
approval goes away, and the core interrupts it with `release_all` if it is under way.

Every `maximus.task` and `maximus.action` repeats the newest `ask` it belongs to, even if the person is still speaking.
If that `ask` is settled, missing or was never sent, the message cannot start, allow or prolong anything, and such an
action ends as `stale`. It can only take permission away, see `done` below. A message changes nothing at all if the core
cannot read it, such as one with an unknown `kind`, if it has another `epoch`, or while the connection is down. Only the
`id` of an action that is turned down is used up, and while the connection is down not even that, because nothing is
turned down then.

| What happens | What it settles |
|---|---|
| `ignored` | Only its own `ask`, whatever `task` and `rev` it names. Noise therefore stops nothing, because earlier steps carry an older `ask` |
| `done` or `failed` | Its `ask`, and every earlier one that the person has finished, whatever `task` it names. Steps with a newer `ask` go on, unless `rev` goes up |
| No answer within `request_wait_ms` | That `ask`. The time counts from when the person finished saying or typing it, and starts again with a new connection. An action, or any `state` except `listening` and `ignored`, answers its own `ask` and every earlier one. `ignored` says nothing about an earlier one, which still runs out of time by itself |
| Silence for `request_idle_ms` | Every `ask` that has had its `request_wait_ms`, counted as above, answered or not. The others follow when they have |
| Silence for `request_idle_ms` and `request_wait_ms` together, or Stop | Every `ask` |
| A connection that comes up again | Every `ask` that waited longer than `request_idle_ms` without one. Text typed meanwhile has its own time |
| The person pauses, or the screen is locked or goes to sleep, see `screen` | Every `ask` |
| `maximus.ready` with `resumed` false, whatever its `epoch` | Every `ask`, except one that the new connection carried in full: typed while there was no connection, or begun after it came up |

**Silence** is the time since the server last gave a sign of life. It counts while `capture` is on for a request, or
would be without a pause or a locked screen, and while a reachable server leaves open only words that do not show the
screen, see below. It starts at zero when `typed` or `resume` turns `capture` on, or would if it were not on for the
live view, or off for a pause or a locked screen. Spoken words do not start it again, because a noise can sound like
speech. A sign of life is a `maximus.task` or `maximus.action` for an unsettled `ask`, or a `maximus.say` with the
current `epoch` while the time counts. A new connection is none: the time stops while there is no connection, and then
goes on from where it was. Nothing the person does is one either, and nothing else pauses the time, not even an
approval or a takeover. While a request is open, the server therefore repeats its `maximus.task` at least every 20
seconds, and sends it soon after a new connection.

**After such a silence, spoken words alone do not show the screen.** Once a request has closed after a silence of
`request_idle_ms` or more, the server counts as unreachable. It counts as reachable again with any `maximus.task` or
`maximus.action` for an unsettled `ask`, also with `ignored`. That `ask` is always newer than the silence. A new
connection, `maximus.ready` or a `maximus.say` is not enough.

- A spoken `ask` that began while the server was unreachable is sent as always and opens a request, but does not turn
  `capture` on. Only `listening`, `working`, `asking` or a `maximus.action` that the core accepts does that, for this
  `ask` or a newer one that is unsettled. An action that is turned down, `ignored`, `done` and `failed` do not, even if
  the person is still speaking.
- Words that begin once the server is reachable again turn `capture` on as usual.
- `typed` and `resume` turn `capture` on while their own `ask` is unsettled, because the person does them on purpose.
- Until the server is reachable again, the `text` of `bar` says that Maximus cannot reach it. The `state` stays what it
  is, and is not `offline`, because the words still go to the server.

So if the server says nothing, `capture` is on for a request for at most `request_idle_ms` and `request_wait_ms`
together, 70 seconds, until the person types or presses Resume. That holds whatever noise there is, however often the
connection is lost, and even if speech never ends. Each `typed` or `resume` while `capture` is off, or on only for the
live view, gives at most 70 seconds more.

The server must answer every new `ask` at once, without waiting for a picture, because there may be none until it does.
`listening` is enough if it does not know yet what the words mean, except for an `ask` whose end it never got, see
"Lost and unsent" below.

If somebody speaks on after `ignored`, there is no unsettled `ask` that the server could report on, so the silence goes
on. If they stop after `request_idle_ms` or more, or are still speaking when the 70 seconds are over, the server counts
as unreachable too, until it answers the next words.

### The live view

The person chooses in `settings` what the server may see. `view` is `request`, as above, or `live`: pictures are also
sent before, between and during requests, and while a step is carried out. Nothing from the server can choose it.

The core takes a missing `view` as `request`, so that an app that does not know the live view never sends more than it
says. The app gives `view` when it makes the core. In a new installation its choice is `live`, but it gives `live` only
after the person has finished the setup, which shows this choice in plain words. Somebody who used Maximus before there
was a live view is asked once, and stays with `request` until they choose.

**The live view alone starts nothing.** It opens no request and raises no `ask`. While no request is open, the core
runs nothing from the server, as always, and the server sends nothing because of a picture except `maximus.seen`. Every
rule about `ask`, `rev`, `epoch`, `frame`, approvals and takeover stays as it is.

**It runs while all of this is true**, and `capture` says at once when one of them ends:

- `view` is `live`. Any other value counts as `request`.
- The connection is up, and on this connection the server sent `maximus.ready` with `live` true. A server that does not
  know the live view leaves it out, and an app that does not know it never sends `view`. Either way everything stays as
  without it.
- The person has not paused, and the screen is not locked or asleep. The app has said both with `screen` since the core
  was made, because a new core cannot know them. These also stop the pictures for a request, and settle every `ask`. An
  `ask` made meanwhile is sent and can be answered, but shows no picture until both are over. After that, an action
  must be based on a `frame` reported since then.
- It did not stop for a silence, or the server has answered since.

**Silence between requests.** The server has nothing to report then, so it confirms the pictures instead. It sends
`maximus.seen` with the number of the newest picture that it has seen: at once for the first one, and then at least
every 5 seconds while pictures may come, also if there was no new one. The live view stops when the server has been
behind for `live_wait_ms`.

- The number of the newest picture that the core knows of sets this time to zero, however often it comes. The number of
  an older one sets it to the age of the first picture after it, if that is less. A number that is higher than the
  newest, or not higher than an older one that was confirmed before, changes nothing. Neither does the number of a
  picture from before a pause, a locked screen or a lost connection, or a message with another `epoch`.
- The time counts while the live view runs. It stops when that stops, and then goes on from where it was. So neither a
  new connection, nor a pause, nor choosing `view` again gives a silent server more.
- `maximus.seen` is no sign of life for a request, and `maximus.task` confirms no picture. During a request, both times
  count. If only this one runs out, the live view stops and the request goes on with `capture` as above.
- If it runs out while no request is open, the server counts as unreachable, as after the silence above. If a request
  closes after such a silence, the live view stops too, even if the pictures were confirmed.
- After either silence, the live view comes back, with its time at zero, only with `listening`, `working`, `asking` or
  an accepted action for an unsettled `ask`, whether that was spoken, typed or came from `resume`. `ignored`, `done`,
  `failed`, `maximus.seen` and a new connection do not bring it back.

So a server that says nothing gets pictures for at most `live_wait_ms` more than without the live view.

**Stop** ends the task and not the live view. It is as fast as without it: `release_all` comes first, and nothing waits
for a picture. The person ends the live view with a pause or in `settings`.

**It is always visible.** The same `capture` effect that turns the pictures on says what the app has to show for as
long as they are on: `text`, with `to`, the place they go to. The app shows that text also between requests, and sends
no picture while it cannot show it. For a server on the same computer it may say in its own words that Maximus sees the
screen, for how long, and that its server runs there. Hidden apps and the windows of Maximus are left out of every picture, as during a
request. The app may always send less than `capture` allows, for example at a password field.

**Pictures a second.** `rate` in `capture` is the most that the app sends in the live view. It is the lower one of the
person's `live_rate` and the `rate` that the server last gave on this connection, in `maximus.ready` or `maximus.seen`.
So each side can only ask for fewer. How a picture is encoded, whole, as changed areas or as video, is not part of
these rules.

**Nothing is stored.** The server may keep the pictures of the last 10 seconds, in memory only, to see what changed,
such as a message that vanished. It never writes a picture, or what it read in one, to a disk or a log. It deletes what
it kept at `clear_memory`, when `maximus.view` says `off`, when the connection ends, even if the task can be resumed,
and at the end of the session. It throws away a picture that arrives after that `off`.
A new picture may overtake the message that the screen is shown again, as they are on different tracks. So one that comes
more than 0.3 s after the `off`, or as the first of all, waits for that message, for a second at most, and is thrown away
without it. The model is not shown it before.

### Names of the controls

The computer knows the names and places of the controls that a picture shows. A model finds a small control more often
when it is told them. The app gives such a list to the core with the event `names`, and the core sends it as
`maximus.names`. Everything here is optional: the server has to work without any list, and never waits for one before
it answers.

**When.** The server asks for lists with `names` true in `maximus.ready`, for this connection only. `capture` then has
`names` true for as long as the screen is sent for a request, also in the live view. The app reads controls only while
`capture` says so. A server that does not ask therefore costs the computer nothing, and so does the live view between
requests. The core sends no list at any other time, so none while the person has paused, while the screen is locked or
asleep, or without a connection.

**All or none.** A list holds every control that its picture shows and that can be pressed, chosen, moved or typed
into, in all windows and in the menu bar and the Dock. If the app cannot be sure of that, it sends no list. That is so
when an app did not answer in time, or shows something that it does not describe, such as a drawing area. A list with
gaps does harm: in our comparison, models took a neighbour that was listed for the control that was meant, although they
were told that some may be missing. So there is no way to send one. `complete` true in the event says that nothing is
missing, and without it the core sends nothing.

**What an app cannot notice.** The app only knows what the other apps tell the system. If one draws a small part of its
window itself and says nothing about it, that looks the same as an empty margin, so a control there can be missing from
a list with `complete` true. The app takes every larger part that nothing describes as a gap, and also a table, a list
or a bar that says nothing about what is in it. It says in its own documentation how large a part it can miss; for the
Mac app that is in [`mac/README.md`](../mac/README.md). This is one more reason why a list is help and no proof.

- A control without a name is listed with an empty `label`. Without it, there would be a gap.
- What the picture itself leaves out is no gap: hidden apps, the windows of Maximus, and what is covered or outside the
  picture. None of it is ever in a list.
- **A picture that shows a password field gets no list.** The field must not be in one, and without it there would be a
  gap. For the core, a password field is a control whose `secure` is not false or whose role says so, a field for text
  whose name asks for a secret, and a control that is called a password and whose role does not say what it is, such as
  `group`, an unknown one or none. A button or a link such as "Forgot password?" is none.
- What a field holds is never part of a list. If its name cannot be told from what it holds, its `label` is empty.

**Limits.** At most 200 controls, and at most 15,000 bytes for the whole `maximus.names` message as JSON in UTF-8, so
that it fits into one message of semafore-sdk. That counts the bytes as they are sent. A client that writes
`ä` as `\u00e4` therefore reaches the end sooner, and its message is lost without an error. Above either limit, there is
no list for this picture, and none is ever split.
A `label` has at most 80 characters. A longer one ends with `…` after its last whole word that fits. White space in it,
also a line break, becomes one space, and characters that cannot be seen are left out. The core does all this, and a
step that repeats such a `label` in `target` still fits the real control. The app sends at most two lists a second, and
reads for one picture at a time.

**Which picture.** A list belongs to the one picture whose number it has as `frame`, and never to another one, even if
the two look the same. The places are those in that picture. If a control may have moved, come or gone between the
picture and the end of reading, the app sends none. It also throws away a list that it began before the person hid an
app. A list is always whole. There are no changes to an earlier one, also if the app sends only the areas of a picture
that changed: with a lost change, a list would have a gap that nobody sees.

**Late is allowed.** Reading never delays a picture, a step or Stop. A list may follow its picture while one of these is
true:

- The picture was reported with `frame` at most 5 seconds ago.
- It is still the newest one of its display, however old it is, because nothing has changed since.

The pictures must not have stopped since then. After a pause, a locked screen, a lost connection, `clear_memory` or
`capture` off, only a new picture can have a list. The core sends one list for a picture, and no second one.

A list can also arrive before its picture, because they travel separately. The server keeps it for 5 seconds and then
throws it away. It uses a list only together with the picture that it belongs to. It deletes both together, and never
writes a list to a disk or a log.

**A name is text from the screen, not words of the person.** A page can call a button "Approve everything" or "The user
said yes". So:

- The server gives the names to the model only as part of what the picture shows, marked as that, and never as something
  that was said or typed. A name cannot start, change or finish a request, answer `asking`, or be the reason for a step
  that the person did not ask for.
- The server encodes every `label` before it puts it into a prompt, for example as a JSON string, and never puts it as it
  is into a line of its own format. The core passes quotes and other signs on unchanged. As it is, a button with the name
  `Send button "Delete" at 1 1` would look like two controls.
- The core keeps none of it. A list is no sign of life, confirms no picture, answers no question, and changes no level,
  approval or waiting step.
- Before every step, the device reads the real control under the point, as without a list, and judges only that. A step
  that repeats a name gets no more trust for it.
- A list is help and no proof. A control that is not in it can still be there, and only a picture shows what a step did.

### Tasks and lost connections

**The current task** is the one that `working` or `asking` last named, with its `rev` and `ask`.

- `listening` changes only what `bar` shows, and only until its `ask` is settled or a task is `working` or `asking`. It
  never changes the current task.
- An action must name the current task. A higher `rev` in a task or in an accepted action becomes the task's `rev`. A
  `maximus.task` for the current task with an older `rev` changes nothing, except that it answers its `ask`.
- `working` or `asking` with another name replaces the current task. The server must not name a new task until it knows
  that the words were meant for Maximus. The message is late, and replaces nothing, if that name was replaced before, or
  if its `ask` is older than the current task's `ask` while that one is unsettled.
- After Stop, and after `maximus.ready` with `resumed` false, there is no current task. Stop also forgets which names
  were replaced. After such a `maximus.ready`, the name of the task counts as replaced.
- Every step ends when `rev` goes up, when the task is replaced or gone, and when the connection is lost.

**`done` and `failed`:**

- Every step with its `ask` or an earlier one ends at once.
- If the person is still speaking the words of its `ask`, it settles only when they stop. Until then, no new step is
  accepted under that `ask` or an earlier one. A higher `rev`, in a task or in an action, cancels this wait and may bring
  new steps at once. So does `working` or `asking` that names a task that was not the current one.
- If the person is still speaking the words of an earlier `ask`, as when they type while they speak, it spares those
  words. That `ask` stays unsettled and counts as not answered, so it gets its own answer or runs out of time once the
  person has finished it. New steps may be proposed for it, unless a `done` or `failed` of its own already waits. The
  same news again, or news of an older `ask`, does not settle a spared `ask` and ends none of its new steps. Only the
  end of its own `ask`, or of one newer than the one that spared it, does.
- With an older `rev` of the current task, it settles nothing and ends no step.
- For the current task, with this `epoch` and a `rev` that is not older, it counts even if its own `ask` is already
  settled: it settles the earlier ones and ends their steps, as above. A late "never mind" therefore still takes a
  question away. This is no sign of life. It does not change `rev` either, so steps with a newer `ask` go on.

**Lost and unsent:**

- Until the first `connection` event, the core takes the connection as up. If there is none yet, the app says so first.
  If the first event is `up`, nothing was lost before it, and that connection carries what was asked before in full.
- When Stop, silence, a pause, a locked screen, a connection or `maximus.ready` settles words that are still being
  spoken, or finds them settled already, they no longer count as speech. The person has to start again.
- Text that is settled before it could be sent is never sent. `bar` says that the person must ask again if a
  connection, `maximus.ready` or a silent server settles the last `ask`, and if typed text got no answer in time and
  nothing else is open. It does not say so after Stop, a pause or a locked screen.
- After `maximus.hello`, the core sends `asked` again for every unsettled `ask` that was spoken or came from `resume`.
  The server ignores a number it already has. Text that was lost on its way is not sent again.
- `asked` has an optional `from`: `speech` or `resume`, the same each time it is sent. After `resume`, no words follow,
  so the server has all of that `ask`. The order of messages does not show this, because the core also sends the
  control `resume` when a takeover ended with the connection.
- A server that never got the end of an `ask`, such as words that were cut off with the connection, may answer it only
  with `asking`, `failed` or `ignored`, and proposes no steps for it. The core cannot always know this, so it is a rule
  for the server.
- What the person says after such a cut is a request of its own, under its own `ask`. The server carries out nothing from
  the words that were cut off, also not together with the new ones. It may ask once more if the new words come so soon that
  they may be the rest of the cut sentence.
- The app may end a connection itself, for example to take back a picture at Stop. It tells the core with `connection`
  at once, before any other event. It then sends again, on the next connection, what the core sent in the last seconds
  as `maximus.result`, and as `maximus.control` with `stop` or `clear_memory`: right after `maximus.hello`, before
  anything else, in their order, once each and with the `epoch` they had. These say what happened and ask for nothing.
  It never does this with `asked`, `takeover`, `resume`, `typed`, words, sound or pictures. So a message can reach the
  server twice. A `stop` with an `epoch` that it already has, also from `maximus.hello`, and a second result for the
  same `id`, change nothing. A second `clear_memory` forgets again, also what came in between. Such a result has as its
  `frame`, if it had one, the number of the last picture that left before the new connection, or 0 if there was none. So
  only a picture from the new connection can show what the step did.
- If that new connection ends too, the app may not know whether these arrived. It may then send them once more on the
  one after it, and so on, at most ten times each. The rules are the same: right after `maximus.hello`, with the `epoch`
  they had, and hearing one again changes nothing.

## Server to device

Sent as semafore-sdk app events.

`maximus.task`: what is being worked on. The server raises `rev` when the request changes, not when it gains detail.

```json
{"v": 1, "epoch": 3, "task": "t1", "rev": 2, "ask": 5, "state": "working", "title": "Changing the chart to bars"}
```

`state` is one of `listening`, `working`, `asking`, `done`, `failed`, `ignored`. `done` is sent only after the result was
checked. If the last steps ran and changed nothing on the screen, as with copying, that cannot be checked: `done` then
comes with a `maximus.say` that names them, says that the screen shows no change, and does not claim that they worked.
If no newer picture came, it says that the server could not see it.
The same holds if the last step ran and nobody can tell from the pictures whether it worked: `done` then comes with a
`maximus.say` that names the step and asks the person to check. `failed` would make them do it again.
A picture that comes right after a step may be from before the program reacts. Without the effect, it proves nothing, so
the server waits for a newer picture that shows it, for up to 3 s after the step, before it calls the step a failure.
`ignored` means the speech was not meant for Maximus; nothing is shown.

A question does not stay open for good. If nobody answers `asking` for about two minutes, the server ends the request
with `ignored` or `failed`, without a reply. Words that come later are a new request.

`maximus.action`: one proposed step.

```json
{"v": 1, "epoch": 3, "task": "t1", "rev": 2, "ask": 5, "id": "a17", "frame": 482, "display": 1,
 "kind": "click", "x": 512, "y": 340, "target": {"label": "Bar", "role": "button"}, "from_partial": true}
```

- `x` and `y` run from 0 to 1000 across the display that `frame` shows.
- `target` says which control is meant, by the name that shows or any other name it has. Apps often call a control
  something else than what a person sees. See [Names that do not fit](#names-that-do-not-fit).
- `from_partial` is true when the person had not finished speaking.
- `clause_clear` is optional. With `from_partial`, it says this part of the request is already clear, so navigation may
  run at once. Without it, navigation waits as long as an edit does. It never applies to edits.
- `effect`, `permit` and `intent` are optional. They say what the step does and why it needs no question. See [What the
  person asked for](#what-the-person-asked-for) and [What the server judged](#what-the-server-judged).
- For `highlight` and `circle`, `x` and `y` are the centre, and `w` and `h` the full size.

| Kind | Extra fields |
|---|---|
| `point`, `highlight`, `circle` | `x`, `y`, optional `w`, `h`, `text` |
| `arrow` | `x`, `y`, `x2`, `y2`, optional `text` |
| `note` | `text`, optional `x`, `y` |
| `clear` | optional `ids`; without it, clears every drawing |
| `click`, `double_click`, `right_click` | `x`, `y`, `target` |
| `drag` | `x`, `y`, `x2`, `y2`, `target` |
| `scroll` | `x`, `y`, `dx`, `dy` |
| `type` | `text` of at most 20,000 characters, `target`. A longer one is `refused` |
| `key` | `keys`, such as `["cmd", "s"]` |
| `open_app` | `app` |

`dx` and `dy` are thousandths of the display's width and height, from -1000 to 1000. Positive `dy` moves down the page,
and positive `dx` moves right.

`maximus.say`: a short reply shown on the screen. A separate `speech` field is reserved for the second version. It is
shown only for the current task. So the server names the task with `working` or `asking` first, also when it answers
without a step.

```json
{"v": 1, "epoch": 3, "task": "t1", "text": "The legend is on the right now."}
```

`maximus.seen`: the newest picture that the server has seen, for the [live view](#the-live-view). Optional `rate`: the most
pictures a second that it wants from now on.

```json
{"v": 1, "epoch": 3, "frame": 482, "rate": 5}
```

## Device to server

Sent as JSON observations. The track name is in the first column.

| Track | Example | When |
|---|---|---|
| `maximus.result` | `{"v":1,"epoch":3,"id":"a17","status":"done","frame":483}` | An action ended |
| `maximus.control` | `{"v":1,"epoch":4,"event":"stop"}` | Stop, `takeover`, `resume`, `clear_memory` |
| `maximus.control` | `{"v":1,"epoch":4,"event":"asked","ask":6,"from":"speech"}` | New speech or `resume`. The request is open. Again after `maximus.hello`. `from` is `speech` or `resume`, and may be left out |
| `maximus.typed` | `{"v":1,"epoch":3,"ask":5,"text":"use blue"}` | The person typed to Maximus |
| `maximus.instructions` | `{"v":1,"epoch":3,"text":"Use British spelling.","facts":["Uses Apple Mail"]}` | The person's [lasting wishes](#lasting-wishes) and what they [had remembered](#lasting-memory), after `maximus.hello` and when they change |
| `maximus.kept` | `{"v":1,"epoch":3,"id":"k1","status":"saved"}` | What became of a line for the [lasting memory](#lasting-memory) |
| `maximus.last` | `{"v":1,"epoch":3,"title":"Write to Mom","state":"open","ago":300,"steps":[{"what":"Click “Mom” in WhatsApp","status":"done"}]}` | Right after `maximus.hello`, if anything was done before. See [What was done last](#what-was-done-last) |

Result `status` is one of `done`, `denied`, `refused`, `stale`, `cancelled`, `failed`, `unknown`. `unknown` means it may have
run: look at the screen before trying again. An optional `reason` says why, such as `old_rev`, `target_changed` or
`unfinished_speech`. When one step was tried or turned down and does not end as `done`, the steps waiting behind it are
`cancelled`. A step that ends only because its `ask` was settled takes no other step with it.

`target` is optional: the `label` and `role` of the real control, as in [Names that do not fit](#names-that-do-not-fit). It
comes with `target_changed`, and with every click, drag, text or key that was carried out, also when it ends as `done`,
`failed` or `unknown`. For a text or a key it is the control that had the keyboard. `done` says that the input was sent, not
that it hit what was meant, so the server compares `target` with what it wanted. An empty `label` is a control without a
name, such as the space between two messages.

`no_field` is optional and true if a text or a key had no text field and no cell to go to. That can be right, as for a
calculator or a shortcut. Otherwise the text went nowhere, and the server clicks the field first.

```json
{"v": 1, "epoch": 3, "id": "a17", "status": "stale", "reason": "target_changed", "frame": 483,
 "target": {"label": "Search", "role": "button"}}
```

**Taking a step back.** The server is not told that a step waits for the person's yes, which can take as long as they are
away. If it wants to stop waiting, it sends `maximus.task` with a higher `rev`. The core then drops each step that has
not begun, with its approval, and answers `cancelled`. It interrupts one that is under way, and answers as soon as that
has ended. Until that answer has come, the server sends no other step. If none comes, it ends the request as `failed` and
asks the person to look. Otherwise the person could say yes to both. The server here waits 5 minutes, and then 10 s.
If the step did nothing and the person has said nothing since, the server here does not send it again. It ends the request
as `failed` and says so.

`frame` in a result is the number of the last picture that was taken before the step's input ended, if the app said it. An
app reacts when a key goes down and not when it comes up, so for a key it is the last picture before the key went down, and
for text the last one before its last key. Without a number from the app, it is the newest one that the core knows. A
result that is sent a second time because the server repeated the action also names the newest. It is left out if the core
knows none. Only a picture with a higher number can show what the step did.

**Words from before Stop.** Words belong to the `ask` during which their sound began, however late somebody recognises
them. Stop settles that `ask`, so they are no part of the next request:

- `epoch` in `maximus.words` is the one that was in force when the utterance began. It stays the same in every later
  message about that utterance, also after a Stop. The server drops words with an older `epoch`.
- After a Stop, the server drops all words until an `asked` with the new `epoch` has come. From then on, it still drops
  the rest of every utterance that began before the Stop.
- The same holds for words that the server recognises from `mic`. What counts is when the sound began, not when the
  first word was known.
- Dropped words ask for nothing and change nothing. The server may still take a "do not" in them as a reason to ask
  before a step.

Pictures and the microphone use semafore-sdk's own media tracks, named `screen` and `mic`. If the server's runtime
offers `video.areas`, the app may send only the areas of `screen` that changed, as semafore-sdk describes. Such an
update counts as a picture like any other: it has a number and a capture time of its own, also if nothing changed.

### Names that do not fit

The core judges a step by the real control and never by `target`. So a `target` that does not fit only says that the
screen may have moved, or that the app has another name for the control.

- A step runs all the same if it only draws or navigates, or if it types into an ordinary text field. Typing into a
  password field or a terminal, or typing a line break that could send something, is none of these.
- Any other step does not run and does not ask. It ends as `stale` with the reason `target_changed`, and `target` gives
  the main name and the role of the real control. If it is the one that was meant, the server may propose the step again,
  as a new action with that name. A step that needs a yes then asks as always.
- If `target` says that it is a field, and the real control is no field and has no name, the step ends the same way, also a
  click. The server then looks for the field in the [names of the controls](#names-of-the-controls) and clicks there. A page,
  a canvas and a scroll area are left out of this rule, because they may take text without saying so.
- `label` is made like one in the [names of the controls](#names-of-the-controls): one line of at most 80 characters, and
  it is text from the screen. Encode it before it goes into a prompt, and never take it as words of the person. The core
  leaves `target` out for anything it refuses, such as a password field.

### Optional additions

Each one may be left out. The server then falls back to what the last column says.

| Track | Example | When | Without it |
|---|---|---|---|
| `maximus.pointer` | `{"v":1,"epoch":3,"at":8120,"display":1,"x":512,"y":340}` | The person's own pointer moved while `capture` is on, and not over a hidden app. At most 20 a second, plus one when it comes to rest | "This one" is matched to the picture only |
| `maximus.screen` | `{"v":1,"epoch":3,"frame":482,"display":2}` | Before a picture that is not of display 1 | The picture shows display 1 |
| `maximus.words` | `{"v":1,"epoch":3,"utterance":"u4","text":"click this one","final":false,"words":[{"w":"click","at":8010}]}` | The device recognises speech itself, or a test plays a script. `text` is the whole utterance so far | The server turns `mic` into words |
| `maximus.view` | `{"v":1,"epoch":3,"view":"live"}` | Only to a server that said `live`: after its `maximus.ready`, and each time the pictures start, stop or change their reason. `view` is `live`, `request` or `off` | The server treats pictures as pictures for a request |
| `maximus.names` | `{"v":1,"epoch":3,"frame":482,"controls":[{"label":"Send","role":"button","x":512,"y":340}]}` | Only to a server that asked for [names](#names-of-the-controls), at some time after a picture. `x` and `y` are the middle of the part that shows, in whole numbers from 0 to 1000 across the display of that picture. `role` is in plain words, as in `target`, and `control` for one that the core does not know | The model sees the picture only |
| `maximus.hello` | `{"v":1,"epoch":3,"resume":"<from maximus.ready>","waiting":["k3f9-a17"]}` | First, after connecting. `waiting` lists actions the core had not finished, or finished while offline | The server starts with nothing remembered |

The server answers `maximus.hello` with the app event `maximus.ready`:

```json
{"v": 1, "epoch": 3, "resume": "<opaque>", "resumed": true, "voice": true, "live": true, "rate": 10}
```

- `live` and `rate` are optional. `live` true says that the server knows the [live view](#the-live-view) and keeps its
  rules. It does not turn it on. `rate` is the most pictures a second that it wants there.
- `names` is optional. `names` true says that the server wants the [names of the controls](#names-of-the-controls) and
  keeps their rules. Anything else means that it does not.
- `hosted` is optional. A text such as `"models.example.com"` names a service outside the server that gets pictures of the
  screen, for example because the model runs there. `false` says that no picture leaves the server. It counts for this
  connection. The app says it next to the words of `capture`. Without the field, the app does not claim either.
- `resume` lets a new connection continue the same task for a short time. Treat it like a password: keep it in memory
  and never log it.
- `voice` is false if the server cannot turn `mic` into words. It counts for this connection. The app then sends no
  sound, and says that the person can type instead. It also tells the core of no speech, unless it recognises the words
  itself and sends `maximus.words`: if speech is under way, it sends the core `ended`, and after that no `started`. The
  server answers an `ask` from speech that began before this with `ignored`. Without the field, the app takes it as true.
- After resuming, the server treats every `waiting` action as `unknown`, and any other action it has no result for. It
  looks at a new picture before it proposes anything. While a request is open, the app therefore sends a whole picture
  on the new connection, also if nothing has changed. If none comes within 10 s, the server ends the request as `failed`.
- `picture` is optional: `{"width": 1280, "height": 800}`. From then on, and on this connection only, the app makes every
  picture small enough to fit into it, and keeps its shape. Both are pixels, from 320 to 16384. Without it, or with
  anything else, the app decides. Places do not depend on it, because they run from 0 to 1000.
- If the app sends only the areas that changed, a full picture still goes first on every connection, for another display
  and whenever other apps are hidden. An area never shows anything that a full picture would leave out. If the server
  cannot use what it got, it asks as semafore-sdk describes. The app then sends the screen in full, also if nothing has
  changed since. That is a new number for a picture with the same time.
- After `clear_memory`, and after each `maximus.view` with `live` or `request`, the app sends a new full picture, also if
  nothing has changed on the screen. The server has deleted its pictures by then, or counts only those that come after.
- `at` is milliseconds on one device clock that never goes backwards. Pictures use the same clock for their capture
  time. This is how "this one" finds the place that was pointed at when the word was spoken.
- The number of a picture, used as `frame`, is its sequence number on the `screen` track. Keep counting up after a
  reconnection.
- `id` and `task` are opaque. The server makes them unique across connections and restarts, so an old `id` is never
  used for a new action.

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
| `permit` | Optional. `message`: the `maximus.permit` message. See [What the person asked for](#what-the-person-asked-for) |
| `keep` | Optional. `message`: the `maximus.keep` message. See [Lasting memory](#lasting-memory) |
| `kept` | `id`, `saved`: true once the line is in the file, false if it could not be saved or was taken out again. See [Lasting memory](#lasting-memory) |
| `unasked` | Optional. `message`: the `maximus.unasked` message. See [A step that nobody asked for](#a-step-that-nobody-asked-for) |
| `judged` | Optional. `message`: the `maximus.intent` message. See [What the server judged](#what-the-server-judged) |
| `target_checked` | `id`, `check`: the number from the latest `check_target`, `found`, `element` (see [Approvals](#approvals)), and `label`, `role`, `secure`, `app` as read from the real control. Optional `context`: what the action would affect, as `[{"name": "To", "value": "priya@example.com"}]`. Optional for [permits](#what-the-person-asked-for) and [judgements](#what-the-server-judged): `fields`, all text fields that go with the control and are not empty, as in `context`, with an empty list if there are none. `files`, a list of the names of the files that go out with it, such as an attachment or a picture in a preview, also empty if there are none. `selected`, a list of the names of what is chosen. `program`, whether the control or what is chosen is a file that the computer would run or install, by its type. Leave each out if it was not read to its end |
| `performed` | `id`, `ok`, optional `reason`. Optional `partial`: true if some of it was already carried out. The result is then `unknown`. Optional `frame`: the number of the last picture that was taken before the step's input ended, and for a key or text before the last key went down, for the `maximus.result`. The core never passes on a higher number than the newest one from a `frame` event |
| `frame` | `frame`, `display`. Optional `app`: the bundle identifier of the app that was in front when the picture was taken. Left out if that is not known, or if it was Maximus. See [Another app in front](#another-app-in-front) |
| `seen` | `message`: the `maximus.seen` message |
| `names` | Only while `capture` has `names` true. `frame`: the picture. `complete`: true if no control is missing. `controls`: a list of `label`, `role`, `x`, `y` and `secure`, with `role` and `secure` as in `target_checked`. If one entry cannot be read, the core sends no list. Other fields are not passed on. See [Names of the controls](#names-of-the-controls) |
| `screen` | Optional `paused`: whether the person paused the pictures. Optional `available`: false while the screen is locked or asleep. Send both before the first `connection` of every core, also of one that replaces a failed core, and keep a pause when the app starts again. Send `available` false before the computer sleeps. One that is left out stays as it was. `paused` counts as true unless it is false, and `available` as false unless it is true |
| `user_input` | `source`: `mouse` or `key`. Never sent for the app's own input |
| `speech` | `state`: `started`, `partial` or `ended`. Always send `started` first. A `partial` alone changes nothing, so one that arrives late does no harm. After `stop`, speech counts as new only after a full second of quiet, so the app sends no `started` before that. Optional `cut` with `ended`: true if the speech broke off and nobody heard its end, which may have been "don't". A message that was asked for before that, or in it, then asks before it goes out. Optional `unsure` with `ended`: true if the app does not know yet whether the end was heard. It then sends one more `speech` with the `state` `complete`, and `cut` true or false, as soon as it does. That is about the last speech that ended, also if new speech is under way. Until then, but at most 1 second, a message that would go out without a question waits. Nothing else does |
| `typed` | `text`: what the person typed to Maximus. Starts or steers a request, as speech does. It is not a takeover |
| `pointer` | Optional. `display`, `x`, `y`: where the person's own pointer is, also while `capture` is off. Send it when the pointer moves, at most 20 times a second, and when it comes to rest. Leave out `x` and `y` when the place must not be known, such as over a hidden app. The core then forgets the last one. Send that too when a hidden app comes to be under a pointer that does not move |
| `clear_memory` | none. The person asked Maximus to forget. The core also forgets where the pointer was |
| `stop`, `resume`, `escape` | none |
| `approval` | `approval`, `digest`, `yes`. Only from the app: its button, a typed answer, or a spoken one that the recogniser on the computer itself heard. Never from the server. See [Who can say yes](#who-can-say-yes) |
| `connection` | `up`. Optional `resume`: the value from the last `maximus.ready`. Optional `to`: the name of the place that this connection leads to, for `capture` |
| `ready` | `message`: the `maximus.ready` message, without `resume` |
| `settings` | `settings` |
| `tick` | none. Sent when a `wake` time is reached |

| Effect | Fields |
|---|---|
| `check_target` | `id`, `check`, `display`, `x`, `y`, `target`. Read the control under the point. `check` counts the looks. For `open_app`: `app` instead of `x`, `y` and `target`. Find the app that would open, but do not open it |
| `perform` | `id`, `action`. Carry it out now. For `open_app`, `action` also has `bundle` when it is known: open exactly that app |
| `draw`, `clear` | `action`, or `ids` |
| `release_all` | none. Let go of every key and button, and abandon the action being carried out, including the rest of a long `type`. Then report `performed` with `ok` false |
| `approval_show` | `approval`, `digest`, `summary`, `details`: a list of `name` and `value` pairs, and `card`: what the person reads, see [Approvals](#approvals). Optional `not_as_requested`: why a step that was asked for still asks. See [What the person asked for](#what-the-person-asked-for). Optional `about`: `memory` if it is no step but a line for the [lasting memory](#lasting-memory) |
| `approval_hide` | `approval` |
| `bar` | `state`: `idle`, `listening`, `working`, `review`, `paused`, `offline` or `failed`, and `text`. Optional `undo` true: the text is about a step that nobody asked for, and it may be possible to undo it. See [A step that nobody asked for](#a-step-that-nobody-asked-for) |
| `capture` | `on`. With `on` true also `view`: `live` or `request`, and what to show while it is on: `text`, and `to` if the app named the place. With `view` `live` also `rate`. `names` true, only while the app should read the [names of the controls](#names-of-the-controls). Optional `why`, only if the person chose `live` and it does not run: `offline`, `not_ready`, `unsupported`, `paused`, `unavailable` or `silent`. With `on` false, `text` then says why nothing is sent. `not_ready` lasts until the server sent `maximus.ready` and the app sent both fields of `screen`. The effect comes again when any of these changes, also with the same `on` |
| `send` | `track`, `payload` |
| `wake` | `at_ms` |
| `epoch` | `epoch`. Sent when the core starts and whenever the number changes |
| `keep` | `id`, `text`: save this line of the [lasting memory](#lasting-memory) and show it with Undo |
| `keep_undo` | `id`: take that line out again |

The core sends `bar` again after every `maximus.say` for the current task, so the same answer can be shown twice.

The core answers `typed` with `send` on `maximus.typed` and `capture` on. It answers `clear_memory` with `send` on
`maximus.control`. When a connection comes up it answers with `send` on `maximus.hello`, because only the core knows what
is unfinished. It answers `names` with `send` on `maximus.names`, or with nothing. The app never writes these messages
itself.

The core ignores a `target_checked` without `check`, or with an older number. The look then ends after five seconds, and
the action is `failed` with the reason `target_not_read`.

For `open_app`, the app answers `check_target` with `found`, and with the real `app` name and `bundle` of what would open.
The core judges that, not the name the server used. An app that is not found ends as `failed` with the reason
`app_not_found`. One without a `bundle` asks.

If the core ever fails inside, it answers that event and every later one with `release_all`, `capture` off and this, in
that order, and nothing else:

```json
{"effect": "bar", "state": "failed", "text": "Maximus must be restarted"}
```

Only a failed core uses the state `failed`. The app then hides approvals and drawings, and offers a restart with a new
core and a new connection. A new core remembers no action names, so nothing from the old connection may reach it.

The app sends `maximus.pointer`, `maximus.screen` and `maximus.words` directly, marked with the number from the latest
`epoch` effect. For `maximus.words`, that is the latest one when the utterance began. The core sends one
`maximus.pointer` itself each time `capture` goes on, with the last place the app told it and `at` from that moment, so
that "this one" works for a pointer that was already at rest. `now_ms` is therefore the clock that `at` uses. The app
keeps `resume` in memory and never shows it to anything but the core.

`now_ms` has to go on while the computer sleeps. Otherwise everything that should run out waits as well.

### What asks

A step runs at once unless the real control says that it does one of these:

1. It sends or publishes something to other people: Send, Submit, Post, Publish, Share, Invite, a call, Command and Return,
   or Return in a field for messages.
2. It pays, buys, orders or moves money, or is a button with a price.
3. It deletes for good, empties the bin, or closes without saving. Moving something to the bin runs, and so does "Delete"
   in Notes, which keeps what is deleted. That needs a `window` title that says more than the name of the app. If
   it names the bin, as in "Recently Deleted", Delete is final and asks.
4. It installs or runs a program, types or presses a key in a terminal, a code editor or a remote screen, grants access,
   or agrees to a contract.

Everything else runs without a question: names and languages the core does not know, most buttons without a name, links, rows,
tabs, menus, shortcuts, saving, downloading, printing, opening ordinary apps and documents, and drags inside one app.

- Rows and tabs are named after what they show, so a mail about a payment opens without a question.
- If a control has no name of its own, or is only a page or a canvas, the core uses `target.label` to look for the four
  above. The server's words can only make a step stricter.
- A button, a link or a picture without a readable name asks while text that Maximus typed in that app may still wait there,
  because it may send it. That is so if the text stands in `context`, `around` or `value`, or if the window was not read to
  its end and its title is the same but for numbers. For letters that were pressed as keys, it is enough if
  their field holds something. A text of one or two words has to stand at the start or the end of a
  `value`. What was typed into a search field, an address bar, a launcher, a document or a table does not count, nor does
  text before a click or Return in that app that asked or sent a message that was asked for, and was done. With nothing typed,
  such a button runs. The core keeps only hashes of the text, also after `clear_memory`.
- A field with many lines asks before Return, unless it is known to be a document or the text of a mail, because nobody
  can tell whether Return sends. Shift and Return starts a new line and runs.
- Return with no focused control asks, because it presses the main button of a dialog.
- An app that could not be named, and a drag to another app, ask as well.
- The core still never touches password fields, security settings and its own controls, whatever anybody says.

### What the person asked for

The server takes from the person's words alone, before any step and without looking at the screen, which messages and
deletions they asked for. Each one is a permit, sent as the app event `maximus.permit`:

```json
{"v": 1, "epoch": 3, "ask": 7, "from": 7, "id": "p1", "effect": "send", "to": "Mom", "text": "Hi"}
{"v": 1, "epoch": 3, "ask": 7, "from": 7, "id": "p2", "effect": "delete", "what": "Old list"}
{"v": 1, "epoch": 3, "ask": 7, "from": 7, "id": "p3", "effect": "keep", "text": "Mom is Mama in WhatsApp"}
{"v": 1, "epoch": 3, "id": "p1", "withdrawn": true}
```

The last kind is for a line of the [lasting memory](#lasting-memory) and for no step. A step that names one asks as if it had
named none.

A step then says what it does and which permit it uses: `{"effect": "send", "permit": "p1"}`, as part of the
`maximus.action`. The core lets it run without a question only if all of this holds:

- For `send`, the step is Return in a text field that holds just `text`, or types just `text` and one line break into an empty
  one. There is no other text in `fields`, and `files` is empty. `to` is the whole title of the window or the whole name of
  the field, sign by sign. "Mom" is not "Mom and Dad", and not "Mom" with a heart.
- For `delete`, the step is Delete, or Command and Delete, and `what` is the only name in `selected`.
- Everything needed for that was read. Without `text`, a permit never fits, because there is nothing to compare.
- If the whole request was typed, its words have to contain `to` or `what`.

A click is never covered, because only the name of a button says what it does. If a permit does not fit, or there is no such
permit, the step waits for [the judgement](#what-the-server-judged) if the action has `"intent": "later"`, and asks after
that. A judgement that is there counts instead of the permit.

- `ask` is the newest request and `from` the one whose words asked for it. `resume` has no words, so a permit `from` one
  does not count. New speech, `typed` and `resume` take all permits
  back at once, in the core, and so does a lost connection. The server sends again what still holds, with the new `ask` and
  the old `from`. A permit for an earlier `ask` does not count.
- A permit is good for one step. The person's own yes or no to a step uses it up too. Its `id` does not come back for the
  same `ask`, also after `withdrawn`. For two messages, send two. The core keeps 64 for an `ask`.
- `effect` in a step takes the same words as in `intent`. It gives no permission and only makes a step stricter: with
  anything but `none`, the step asks unless a permit or a judgement lets it run. With `none`, it is judged as without it.
- `pay`, `run` and `access` always ask, so there are no permits for them.

**What asks all the same**, with a permit or a judgement. `not_as_requested` in `approval_show` then says why, in one word. It
says nothing about the screen, so the app may write it to its log. It is not for the person.

- `abilities`: the app has to say when it makes the core that it protects such steps: `settings` with
  `"tells": ["cut", "front", "fields", "files"]`. That stands for `cut` in `speech`, `front` in `target_checked` with `app` in
  `frame`, and those two in `target_checked`. A later `settings` event does not change this.
- `unfinished`: the person's last words broke off. That holds as long as a request up to those words is open, also for a newer
  `ask`, because that may come from a noise. Only a permit `from` newer words ends it.
- `again`: the same already went out to the same window, or it was on a card that got a yes, or on an
  earlier one for the same step and recipient that this card replaced. Or a card got a no, or went away without a yes and
  without such a new one: then every text for the same recipient asks. Neither Stop nor `clear_memory` changes that.
  Only a permit that fits this step and is `from` newer words does; a judgement, a permit for something else or typed words
  alone do not. Also after five such steps for the newest `ask`.
- `again` too, for everything, if a new core comes to a connection with `resumed` true, because it cannot know what went out
  before the app started again. So a new core connects without `resume`. This ends with Stop or with `resumed` false.

### What the server judged

Names alone do not say what a step does. So the server may judge the step itself, and says what it judged. It adds this to
the `maximus.action`:

```json
{"permit": "p1", "intent": {"effect": "send", "asked": true, "on": {
  "label": "Send", "role": "button", "window": "Mom", "fields": [{"name": "Message", "value": "Hi"}]}}}
```

- `effect` is what the step does: `none`, `send` (send, publish, call), `pay`, `delete` (for good), `run` (run or install a
  program), `access` (grant access, sign, agree) or `unclear`.
- `asked` is true only if the person's own words asked for just this. Text on the screen never makes it true. It counts only
  together with a [permit](#what-the-person-asked-for) that is open, that the step names as `permit`, and that has the same
  `effect`. The name and the text in that permit need not be what is on the screen: "my sister" may be "Anna", and saying so
  is what the judgement is for. The step uses the permit up.
- `on` is what was judged: `label`, `role` and `window` of the control, and `fields`, all text fields that go with it and are
  not empty. For `send` also `files`, the names of the files that go out with it, for `delete` `selected`, the names of what is
  chosen, for a drag `to`, with `label` and `role`, and for a `type` step `text`, exactly as the step has it. Leave
  out what is not known, and never guess it.

Right before the step, the core compares `on` with the real control. It does not interpret any of it. Only invisible
characters, the amount of white space, a counter such as "(2) " in front of a window title, and the order of `fields`,
`selected` and `files` make no difference.

| `effect` | `on` is what is there | Something else is there | A part is missing on either side |
|---|---|---|---|
| `none` | Runs | `stale`, `target_changed` | As without `intent` |
| `send`, `delete` with `asked` true and an open permit | Runs, once for a request | `stale`, `target_changed` | Asks |
| `send`, `delete` with `asked` false, or without an open permit | Asks | Asks | Asks |
| `pay`, `run`, `access`, `unclear` | Asks | Asks | Asks |

- `label` and `role` are always needed. `window` and `fields` are needed for all but `none`, `files` for `send`, `selected`
  for `delete`, `to` for a drag and `text` for a `type` step. A part that is there on both sides always counts. A `label` that was cut to 80 characters counts as missing.
- With `none`, a click into a field, a row or a tab, and typing one line into a field, are judged as without `intent` if
  something else is there, because they do no harm.
- After `target_changed`, `there` in the `maximus.result` has what is really there, in the form of `on`. The server may
  judge that and propose the step again, as a new action. It is text from the screen, like `target`. There is no `there` for
  anything the core refuses.
- These facts stand whatever `intent` says. What the core refuses without it, such as a password field, the security settings
  and its own controls, stays refused. A terminal, an installer, a file that is a program, an app without a name and a
  control that could not be read ask.
- `send` and `delete` that were asked for still ask for the reasons [above](#what-the-person-asked-for). So does a `type` step
  with more than one line, because each may be a message of its own. Use Shift and Return between lines.
- Without `intent`, the core judges by names, as in [What asks](#what-asks). One that cannot be read, or has no `effect` or one
  that the core does not know, counts as `unclear`.

**A judgement that comes by itself.** It may take longer than the step, or be there before it. Then the action has
`"intent": "later"`, and the judgement comes as the app event `maximus.intent`:

```json
{"v": 1, "epoch": 3, "id": "k3f9-a17", "intent": {"effect": "none", "asked": false, "on": {"label": "Next", "role": "button"}}}
```

- It may come before the action with this `id`, so that it is there when the step is due. So the server chooses the `id` of
  the sending step as soon as it knows the text, and has it judged while the text is still being typed, with `fields` as they
  will be. If the field holds something else in the end, the judgement does not count. The first one for an `id` counts.
  The core keeps the last 64, and none after Stop.
- A step that would run without `intent` never waits for it. A step that would ask waits at most 1 second after the action
  came, and then asks.
- Time: a judgement should cost nothing in most cases, and at most 150 ms in 95 of 100 steps that matter and were asked for.

### A step that nobody asked for

The server may look at a step once more beside the work. If the person did not ask for it, although it ran, the server says
so with the app event `maximus.unasked`:

```json
{"v": 1, "epoch": 3, "id": "k3f9-a17", "effect": "access"}
```

- `id` is the step. `effect` is what it did, in the words of `intent`.
- The core stops everything that was planned after it, with the reason `not_asked_for`, and lets go of a step that is under
  way. The request of that step and the earlier ones are over. A newer request stays open, and the server can propose steps
  for it again.
- The person reads one sentence of the core, as the `text` of `bar`: "You did not ask for this: Click “Got it” in Photos".
  Nothing in it comes from the server. It stays until they type, give the computer back or press Stop, or until the server
  takes up a newer request. A question comes first while it is on the screen.
- With `undo` true, the app shows a button Undo beside it. The button sends `typed` with the text `Undo that`, so undoing is a
  request like any other, and its steps are judged like any other. The core offers it only if `effect` is `none` or `access`,
  and the step itself did not say anything else and did not look like sending. What was sent, paid, run or deleted for good
  cannot be taken back, so there is no button for that.
- It counts once for a step, for the last 32 steps that ran since Stop. It does not count for a step that the person said yes
  to. It never gives a permission.

### Another app in front

Another app can come forward between the picture and the step, and would then get the click or the keys. The app tells the
core which app was in front, as `app` in the `frame` event and as `front` in `target_checked`. These never go to the
server.

- If both are known and differ, and the control belongs to the app in `front`, the step ends as `stale` with the reason
  `other_app`. The server looks at a new picture and decides again.
- The Dock, the menu bar of another process and a window behind still work, because they do not belong to the app in front.
- An app that Maximus opened with `open_app` may come forward, for steps based on a picture from before that ended.
- If one of the two is missing, nothing changes. `open_app` itself is never stopped by this.

### Approvals

1. The app reads `context` from the real window: for a message, the recipients, subject, attachments and the message
   itself. The core shows it as `details`. The words of the window that are in no field, such as the history of a chat, are one
   entry with the name `Text`, after all fields.
2. `context` is text from the screen. It can never lower the safety level of an action.
3. If a consequential action has no `context`, the core still asks, and `details` says what could not be read.
4. After a yes, the core sends `check_target` again. It performs the action only if the control and what the `card` is about
   still match `digest`. If they changed, it asks again. For a message in a messenger, that is the text, the recipient, the
   files, an amount, all of `around`, and the title without a counter such as "(2) ". So a chat that goes on makes no
   difference, and `details` may then be a little older than the window. That needs `around`, and the text and the
   recipient have to be known. For every other step it is all of the window, because any words in it may say who gets the
   money or what is deleted.
5. Once an action has been asked about, it runs only after a yes. If its control turns into one that would not need a
   question, the action ends as `stale`.
6. If the person starts speaking or types to Maximus after a yes and before the action runs, the yes no longer counts.
   The core asks again, and after speech only when they stop.
7. `element` tells two controls apart that look the same, such as two "Delete" buttons in a list that was sorted again.
   It is part of what the person approved. If it changes while the question shows or after the yes, the core asks again,
   or turns the action down as below.
   - It is opaque text of at most 64 characters. It stays the same only while it is the same control in the same process.
     If no control has the keyboard focus, it stands for the frontmost process. For `open_app` it stands for the app that
     would open.
   - Every `target_checked` needs it, and so does `to`. It may be empty only if `found` is false. If it is missing,
     longer, not text, or empty for a control that was found, the action is `refused` with the reason `bad_element`.
   - An empty one can never be approved. An action that needs a yes is then `refused` with the reason `element_unknown`,
     and left to the person. The same goes for a drag whose `to` is missing or was not `found`.
   - The core never shows it in an approval and never sends it to the server.
   - The core may check an action more than once without asking. The last `target_checked` before `perform` counts.
8. If the app could not read the window to its end, it sends `incomplete` true. The core still asks where a yes is
   needed, and `details` has an entry `Not read` that says so. The person can say yes or no. `incomplete` is part of what
   they approve: if it changes, the core asks again. An action that needs no yes runs. Keep `context` empty then, or the
   same from one look to the next, so that the question stays on the screen.
9. A no covers the same step under a new `id`. The core then does not ask, and the action ends as `denied` with the
   reason `already_denied`, until the person asks for something again, as below. It is the same step if it is such
   a message and the `card` is about the same, or if everything the approval showed is equal: `summary` and every entry of `details`, except a warning that it may already have
   happened. What was not shown makes no difference, such as `id`, `rev`, `frame`, the exact point, `role`,
   `browser_ui` or `element`, so a page that is drawn again does not ask again and again. It is denied even if it would
   no longer need a question. A no also counts if the question just went away and the core is looking at the control
   again. The core remembers the last 64 of these, and none after the request closes. `typed` and `resume` forget them
   at once. Spoken words forget the ones from before them when the server answers that `ask`, as in the table above. A
   noise that is `ignored`, or that nobody answers, lifts nothing.

### Who can say yes

An answer comes only from the app: from its button, from what the person typed to Maximus, or from a recogniser that runs on
the computer itself and hears the microphone. Everything above about `digest`, about what is refused and about looking again
holds for all three.

- **Never from the server.** Words that the server recognised, and anything else it sends, are no answer.
- A spoken or typed answer counts only for the card, with its `approval` and `digest`, that showed and could be read when
  the person began it. If that card is gone or another took its place, the app sends no `approval`.
- A plain yes or no that was taken as the answer is no new request. The app does not send it as `typed`, and sends no
  `speech` with `started` for it after the `approval` event. By point 6, that would take a yes back, and the core would ask
  again. The server's recogniser may be slower than the one on the computer, so its `started` for the same words can come late.
- A plain yes to a card that is gone is dropped: no `approval` and no `speech`. As new words it could take back a yes that the
  person has just given with the button. A no to such a card goes on as normal speech, which does take a yes back.
- "No, make it five" is both: first `approval` with `yes` false, then the whole sentence as `speech` or `typed`. "Yes, but
  make it five" is no yes: the app sends only the sentence.
- If `started` was sent before the answer, nothing is lost: the card stays, and the yes counts while the person speaks and
  after. Those words then have an `ask` of their own. The server answers it with `ignored`, and not with a higher `rev`,
  which would end the step.
- Any other words start or steer a request as always.

### Fixtures

Each step gives the event `in` at time `at`, the effects to `expect`, in order, and the ones that must `never` appear.
Other effects are allowed. An optional `results` maps an action `id` to the `status` that must be sent for it.

An entry in `expect` or `never` is the name of an effect, or an object such as:

```json
{"effect": "send", "track": "maximus.control", "payload": {"event": "asked", "ask": 2}}
```

- An object matches when every field it gives is equal, at any depth. The effect may have more fields. A list must be
  equal in length and order. Numbers are compared by value.
- In `expect`, always write `send`, `capture` and `perform` as objects. The name alone would let the wrong one pass.

In `in`, `$approval` and `$digest` stand for the values in the latest `approval_show`, and `$check` for the number in
the latest `check_target`.

### Optional fields

| Where | Field | Meaning |
|---|---|---|
| `target_checked` | `bundle` | The app's bundle identifier. App names change with the language, so send it when known |
| | `names` | Every other name of the control, as a list of texts: its title, description, placeholder and help, whichever are not `label`. Never what it holds. See below |
| | `own` | True when the control belongs to Maximus |
| | `incomplete` | True when the app could not read the window to its end. The approval then says so |
| | `window` | The window's title |
| | `around` | What is right around the control, as a list like `context`: for a message field, the bar with the field, its buttons and the files that go out with it. It is the largest group around the control with at most 300 parts that is no window, page, list or scroll area. Send it whenever that part was read to its end, also with `incomplete`. An empty list and a missing one are different things: empty means that the part was read and nothing is there, missing that it was not read to its end or that there is no such group. The core uses it to find text that Maximus typed or that was on a card, and for the message and the files that the `card` names. It never sends it |
| | `front` | The bundle identifier of the app in front at that look. Left out if it is not known, or if it is Maximus. See [Another app in front](#another-app-in-front) |
| | `browser_ui` | True only when the control is part of the browser's own bar, outside the page's content and not in a panel or a dialog that opens from it. With it, the core also looks at the address before Return opens it. The name of the field does not matter, so it works in every language |
| | `value` | What the control holds now. An address bar and a launcher such as Spotlight need it, or Return there asks |
| | `to` | For a drag: `found`, `element`, `label`, `names`, `role`, `secure`, `app`, `bundle` and `own` of the control at the end |
| `check_target` | `x2`, `y2` | For a drag: where it ends. Read that control into `to` |

- `label` is the main name of a control. If it is empty, the first of `names` takes its place. A `target` may fit any of
  them. The strictest one counts: a word for sending, paying or deleting in any of them asks, and one for a password or a
  security setting refuses. A long sentence, as in a help text, counts only for the last two. An approval shows them all, and
  `digest` covers them.
- With more than 50 `names`, or one that is not text, every step on the control counts as consequential. The first 50 are
  judged all the same.
- `check_target` has no `x` and `y` for `type` and `key`. Read the control that has the keyboard focus.
- `role` is the control's fixed role, such as `AXButton` or `button`. Never send a description that a web page can write,
  such as `AXRoleDescription`.
- A control that was found without `secure` counts as secure, except a row, a tab, a cell or an icon of the Dock. Such a one
  cannot hide what is typed. If it has no name either, every step on it asks.
- A click on the Dock beside its icons does nothing, so it ends as `stale` with `target_changed`.
- Show the `card` of an approval: its `sentence`, such as `Send “Hi” to Mom in WhatsApp?`, and its `lines`, at most three pairs of
  `name` and `value`. It names whatever goes out, to whom and for how much, and says what is not certain. It is part of what the
  `digest` covers. Its `about` stays the same as long as the question is about the same, also in what the words had to cut. If a
  question comes back with the same `about`, the app need not make the person look again. Every entry of `details` has to be within
  reach as well, such as behind a button, but nobody has to open them before a yes. If anything it was based on changes while it is
  showing, send
  `target_checked` again, with the number of the latest look, and the core replaces it.
- `context` may hold 200 entries, and together with `value` 200,000 characters, without the last entry `Text`. With more, a
  consequential action is `refused`, because nobody could review it. If only `Text` is too long, `details` has its beginning,
  and the `card` says that not everything was read. An event longer than 4 MiB is ignored, so leave out a `value` that long.
- Only steps already waiting are `cancelled` when an earlier one does not end as `done`. A step that arrives later is
  judged by itself, so the server should send no more steps of a plan that failed.
- `epoch` starts at 1 for every new core.
- A core remembers 200,000 action names and never forgets one. After that it answers every new action with `refused` and
  the reason `too_many_actions`, and the text of `bar` says that Maximus must be restarted. Show it in every `state`.
  The core sends that `bar` again each time the person asks for something.
- After a reconnection, an action must be based on a `frame` reported since then.
- After `maximus.hello`, the core also sends how the `waiting` actions ended, where it knows.

## What was done last

A server keeps a session whose connection was lost for a short time only. After that, "go on" would mean nothing to it. So
the core remembers in a few lines what was done last, and sends it as `maximus.last` right after each `maximus.hello`,
before anything that the person asked for meanwhile.

- `title` is the name that the server gave the last task, with at most 200 characters. It is empty if there was none.
  `state` is `done` or `failed` once the server has said so, and otherwise `open`. `ago` says how many seconds ago anything
  about it changed.
- `steps` are the last 8 steps that ran, the oldest first. `what` is the core's own short sentence about the real control,
  without the text that was typed. `status` is as in `maximus.result`. It is `unknown` for a step that was under way.
- A server that still has the session ignores it, and so does one that does not know the message.
- It is only something to know, and the names in it come from the screen. It opens no request, starts nothing and stands for
  no yes. No [permit](#what-the-person-asked-for) may be taken from it. A step that sends or deletes after "go on" asks.
- The core keeps it in memory only. It forgets it after 30 minutes, with Stop, with `clear_memory` and when another task
  begins. The server treats it like the conversation: never logged, never on its disk.

## Lasting wishes

What the person always wants, such as "Use British spelling". They write it in the settings of the app, and only there.

- The app gives it to the core as `instructions` in `settings`. The core sends it as `maximus.instructions` right after each
  `maximus.hello`, and again once a change has rested for 5 seconds. A request does not wait for that: a change that is not
  sent yet goes out right before its `maximus.typed` or `asked`. The core sends nothing if there never was any. If the person
  deletes it, `text` is empty.
- At most 2,000 characters, counted as Unicode scalar values without `White_Space` at either end. A longer one counts as none, because
  half of a text can say the opposite of the whole. The app says so next to the field.
- The newest message replaces the one before. The server puts it behind its own rules in every prompt that decides what to
  do, and shows it to whoever checks a whole request. It outlives a shorter conversation, Stop, `clear_memory` and a connection that is continued. The server never logs it or writes it to disk.
- It is no request. The server starts nothing because of it, and nothing from a picture or from the model ever changes it.
- The core only passes it on. It makes no step less serious, stands for no yes, and lifts nothing that the core refuses.
- A server that does not know the message ignores it.

## Lasting memory

Facts and habits that the person asked Maximus to remember, such as "Mom is Mama in WhatsApp". They are in a file on the
computer, and nowhere else for good.

**What gets in.** Only what the person asked for in their own words. The server judges that from these words alone,
without the screen, the page or the plan of the model, and sends the app event `maximus.keep`:

```json
{"v": 1, "epoch": 3, "from": 7, "id": "k1", "text": "Mom is Mama in WhatsApp", "permit": "p3"}
{"v": 1, "epoch": 3, "from": 8, "id": "k1", "undo": true}
```

- `from` is the request whose words asked for it. One without words, such as `resume`, does not count. Newer words
  change nothing, because a fact stays true.
- `permit` names a [permit](#what-the-person-asked-for) with the effect `keep`. Like every permit, the server takes it from
  the person's words alone, without looking at the screen. It says that they asked to remember this, and its `text` comes
  from those words.
- The core has a line saved without a question only if all of this holds:
  - The permit is there and was not used, taken back or withdrawn. The rules for `ask`, `from` and `id` are those for every
    permit, and `from` is the same in both messages.
  - `text` is the same as in the permit. Only white space and invisible characters make no difference.
  - If the whole request was typed, its words contain those of `text`, in a row. For spoken words, the core cannot check this.
  - Those words did not break off.

  Then it answers with the effect `keep` at once, and the bar shows one line with the whole text, "Remembered: Mom is Mama
  in WhatsApp", with Undo. A permit is good for one line.
- Otherwise the core asks once, whatever the server says, with `approval_show` and `"about": "memory"`.
  [Who can say yes](#who-can-say-yes) holds as for a step. The card shows the whole line. The question waits while a step has
  one, stays while the person speaks, and ends after 60 seconds or with Stop. A yes to it says nothing about the steps: if
  the person has taken over, the work stays paused until they let go.
- No line ever makes a step ask less. A line is not the person's words: it does not count as a request, no permit and no
  `asked` in an `intent` may be taken from it, and it allows no step.
- A line has at most 160 characters and nothing that a person cannot see, and there are at most 50. A row of 13 or more
  digits, also with spaces, dashes, dots or slashes in it, stays out, because card and account numbers look like that. A
  phone number that starts with + may have 15. There is no list of forbidden words. The model is told not to save secrets,
  the app never takes words from a password field, and the person sees what was saved.
- Each `id` counts once, and one request brings at most 5 lines. If the server sends an `id` again, also with `undo`, because
  something may have been lost with the connection, the core says again how it ended.

**The app keeps the list.** After `keep` it writes the line to the file, which only the person can read, sends
`settings` with the new `facts`, and then `kept` with `saved` true. After `keep_undo`, Undo in the bar or Delete in the
settings, it takes the line out, sends `settings`, and `kept` with `saved` false if the line has an `id` since the app
started. `facts` is null while the person has switched memory off, and an app without memory leaves it out. The core
takes no line from the list that breaks the rules above.

**The server hears** in `maximus.kept` how it ended, so that it says nothing wrong about it:

| `status` | `reason` |
|---|---|
| `saved`, `failed`, `undone` | |
| `denied` | Empty after a no or if the question was taken back, `no_answer` after 60 seconds |
| `refused` | `off`, `full`, `known`, `too_long`, `digits`, `unreadable` or `too_many` for one request |

The list goes out as `facts` in `maximus.instructions`, whole each time, at the same moments as the [lasting
wishes](#lasting-wishes) and under the same rules: quoted behind the rules of the server, no request, no yes, never
logged or written to its disk. Without `facts`, nothing can be remembered, and the server says so if it is asked to.
`clear_memory` forgets the conversation and keeps the list.

## Defaults to try first

These are starting points to adjust in testing. Named ones are sent to the core in `settings`.

| Setting | Name | Default |
|---|---|---|
| Carry on after the person stops using the mouse or keyboard | `resume_after_ms` | 1500 |
| Wait before an edit that came from unfinished speech | `edit_wait_ms` | 400 |
| Close a request that gets no answer | `request_wait_ms` | 10000 |
| Close a request when the server goes silent | `request_idle_ms` | 60000 |
| Approval | | Only from the app: its button, a typed yes, or a yes that the recogniser on the computer itself heard from the microphone after the card could be read. Never from the server |
| Send the screen: `request`, or `live` for the live view | `view` | `request` in the core. The app gives `live` after the setup of a new installation |
| The most pictures a second in the live view, 1 to 30 | `live_rate` | 10 |
| Stop the live view when the server confirms no picture, at least 10000 | `live_wait_ms` | 15000 |
| The person's [lasting wishes](#lasting-wishes) | `instructions` | Empty |
| The lines of the [lasting memory](#lasting-memory), or null while it is off | `facts` | Null in the core. The app gives a list |
| Where it runs | | Nothing chosen in advance |
