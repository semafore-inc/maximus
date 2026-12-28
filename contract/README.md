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

**A new voice holds an older step.** Somebody who speaks up while a step waits may want something else, and the server hears
the words later than the device. So a step whose `ask` is older than what the person began to say is not checked, asked about
or run for 1.5 seconds from the first sound. A higher `rev` in that time takes it back as always. The step goes on at
once if the server says `ignored` for all the newer words, or sends a step for the newest of them. `working` alone does not
end the wait, because the server also says that while it thinks. Each new sound starts that time again, but new voices hold
one step for 4 seconds at most in all, whatever still sounds. Otherwise nothing would run beside a television. That time
begins when nothing else keeps the step waiting, and it goes on when the step is read again. Only input of the person
starts it anew. What the app read before the voice began does not count after the wait. Drawings do not wait, and neither
does a step that the person was already asked about, because the words may be their yes.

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
Mac app that is in [`mac/docs/behaviour.md`](../mac/docs/behaviour.md). This is one more reason why a list is help and no proof.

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

`mode` is optional: `show`, `help` or `watch`. It says that nothing is done for the person in this request, so the bar can
say so. With `show` the server explains and points. With `help` the person does it themselves and the server points at
each next control. With `watch` it only says when something has happened on the screen. In all three the server sends
drawings and, except with `watch`, `scroll`, and no other action, whatever the model writes. Without `mode` the request
is carried out, as it always was. The mode can change while a request is open, for example after "okay, do it": then a
later `maximus.task` has another `mode` or none. A core or app that does not know the field leaves it out: it permits
nothing and settles nothing, and every rule about `ask`, `rev` and `epoch` stays as it is.

The Mac app says the mode in the bar's one message: "Showing you where…", "Your turn: …" and "Watching for: …". While the
server waits for something on the screen, it begins `title` with `Waiting: ` and what it waits for, and the app shows that
part. With `help`, the last `maximus.say` before that title takes its place, because it says what to do. Any other value of
`mode` counts as none.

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
- `target` says which control is meant, by the name that shows. Apps often call a control something else, and an ordinary
  step runs all the same. See [Names that do not fit](#names-that-do-not-fit).
- `from_partial` is true when the person had not finished speaking.
- `clause_clear` is optional. With `from_partial`, it says this part of the request is already clear, so navigation may
  run at once. Without it, navigation waits as long as an edit does. It never applies to edits.
- `requested` is optional, for the one step that sends a message. Defined but not in use: no server here sends it. See
  [Messages that were asked for](#messages-that-were-asked-for).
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
| `type` | `text` of at most 20,000 characters, optional `target`. A longer one is `refused`. See below |
| `key` | `keys`, such as `["cmd", "s"]` |
| `open_app` | `app` |

`dx` and `dy` are thousandths of the display's width and height, from -1000 to 1000. Positive `dy` moves down the page,
and positive `dx` moves right.

A `type` without `target` is for text right after a shortcut such as Command and T, when no field has been seen yet. It goes
to the control that has the keyboard, and only if that is a text field, a text area, a search field, a combo box or a cell.
Any other control, also one with an unknown role, ends as `refused` with the reason `takes_no_text`, every time. Nothing else
is different: a password field and Maximus's own controls are `refused`, the step ends as `stale` with `target_not_found` if
nothing with the keyboard can be read, and the same steps ask. Leave the field out: `null` or anything malformed is `refused` with `bad_fields`. Send it only to a device
that said `"untargeted_type": true` in `maximus.hello`. An older one refuses it with `bad_fields`.

`maximus.say`: a short reply shown on the screen. A separate `speech` field is reserved for the second version. It is
shown only for the current task. So the server names the task with `working` or `asking` first, also when it answers
without a step.

```json
{"v": 1, "epoch": 3, "task": "t1", "text": "The legend is on the right now."}
```

With `failed`, the `maximus.say` before it should say what was done and what was not, in plain words: "I opened the
calendar, but couldn't find Saturday's event". The app shows it as it is. If none came, the app makes that sentence itself
from the `maximus.result` of each step of the request: the steps that ended as `done`, by their `kind` and the `label` of
their `target`, and the last step that ended otherwise, with its `status` and `reason` in plain words. It never shows the
name of a state or a reason, and never what a step typed.

After `failed`, the app offers up to three choices. Each is an ordinary `maximus.typed` with a new `ask`, so a server
needs to know none of them, and no message was added. A server may recognise how they begin. The one here does, and keeps
holding a step of the failed request that may have run:

| Choice | `text` | What the person expects |
|---|---|---|
| Continue | `Go on from where you stopped, and leave out what is done: <the request>.`, then optionally ` Done so far: clicked “File”, typed into “Name”.` with the last six steps that ended as `done`, and `3 earlier steps` before them if there were more, and ` This may be done already, so look at the screen first: clicked “Send”.` with those that ended as `unknown` | The rest of the request, and nothing twice |
| Show me where | `Show me where to do this. Only point, do not click or type: <the request>`, then optionally ` It stopped at: click “Save”.` with the step that did not end as `done` | Only `point`, `highlight`, `circle`, `arrow` or `note`. No input |
| Try again, if no step ran | `<the request>`, word for word | The same request from the start |
| Try again, if one did or may have | `Do only what is left of this request: <the request>.`, then what is known: ` Done already: opened Calendar, clicked “New event”.` with steps as for Continue, ` Still to do: click “Saturday”, and what comes after it.` with the step that did not end as `done`, or `Still to do: the rest.`, and ` This may be done already, so look at the screen first: clicked “Send”.` with those that ended as `unknown` | Only what is left. A step that may have run is looked for before it is done |

The parts after the request come from the device, and the names in them from the screen. They are help and no proof, like
[the names of the controls](#names-of-the-controls): the server looks at a new picture before it decides. Continue is
offered only if the server said something or a step ended as `done`. Without a connection only Try again is left, and it
then sends nothing: the words go back into the field for the person to send. If a try fails too, the next one also names what
the earlier ones did.

A server reads these words as the person's own, so nothing that the app adds may take back what the server holds a step for:

- None of it says "again", "anyway", "once more", "repeat" or "retry", not even as in "do not repeat". In the name of a
  control, `…` takes the place of such a word: “Send …” for “Send again”. The request itself is left as the person said it.
- If the person said no to a step (`denied`), no control is named, because naming a step can take back the no. The text then
  only counts: `Done already: 2 steps. Still to do: the rest.` and `One step may be done already, so look at the screen
  first.` Show me where then says nothing after the request.

`maximus.ready` may have `local` true: the server knows the control `local`, see [Simple requests on the
device](#simple-requests-on-the-device). It holds for this connection only.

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
| `maximus.control` | `{"v":1,"epoch":3,"event":"local","text":"scroll down","action":{"kind":"scroll","display":1,"x":400,"y":600,"dx":0,"dy":500},"status":"done"}` | The device carried out a [simple request](#simple-requests-on-the-device) by itself. Only to a server that said `local` true in `maximus.ready` |
| `maximus.instructions` | `{"v":1,"epoch":3,"text":"Use British spelling."}` | The person's [lasting wishes](#lasting-wishes), after `maximus.hello` and when they change |

Result `status` is one of `done`, `denied`, `refused`, `stale`, `cancelled`, `failed`, `unknown`. `unknown` means it may have
run: look at the screen before trying again. An optional `reason` says why, such as `old_rev`, `screen_moved` or
`unfinished_speech`. When one step was tried or turned down and does not end as `done`, the steps waiting behind it are
`cancelled`. A step that ends only because its `ask` was settled takes no other step with it.

`target` is optional: the `label` and `role` of the real control, as in [Names that do not fit](#names-that-do-not-fit). It
comes with `target_changed`, and with every click, drag, text or key that was carried out, also when it ends as `done`,
`failed` or `unknown`. For a text or a key it is the control that had the keyboard. `done` says that the input was sent, not
that it hit what was meant, so the server compares `target` with what it wanted. An empty `label` is a control without a
name, such as the space between two messages.

`check` is optional and comes only with `target_changed`. It says which check it was: `beside` for a click beside the
icons of the Dock, `no_text` for text that would go onto a button or a link, and `question` if a question was on the
screen and the control needs none by now. Older devices also say `name` or `kind`, for a control with another name or
role. It is for a log, so that nobody has to guess. Other words may be added, and nothing may be decided by it.

`serious` comes with `done`, `failed` and `unknown`, and is then always true or false. It is true if the step, on the real
control and right before it ran, did or may have done one of the things that [ask](#what-asks). It stays true if the person
said yes, or had asked for that message. The server never sends such a step again by itself. If the field is missing, the
device is older and nothing is known. It does not come with the other states, because then nothing ran.

`no_field` is optional and true if a text or a key had no text field and no cell to go to. That can be right, as for a
calculator or a shortcut. Otherwise the text went nowhere, and the server clicks the field first.

```json
{"v": 1, "epoch": 3, "id": "a17", "status": "done", "frame": 483,
 "target": {"label": "Search", "role": "button"}, "serious": false}
```

`now` optionally contains observations made on the device around a completed step. The Mac currently sends
`text` as two nonnegative occurrence counts before and after typing, and `changed` as a boolean for a field's
value before and after typing or a key. Both reads must identify the same non-secret control. Field contents
stay on the device. A field that says it is empty counts as read, so `"text": [0, 0], "changed": false` after a `type` says
that the keys went out and the field still does not hold the text. That is no proof that nothing shows: an editor that draws
its own text, as Google Docs does, can keep an empty field for the keys. Look at the picture before typing again. The device
looks for the text for up to about half a second, and takes other quotes, dashes, spaces and capitals for the same text.
Missing observations prove nothing. The core strips unknown fields and malformed values,
and forwards observations only for a step that completed successfully. The server still requires a later
picture and its usual checks for consequential actions and task completion.

`times` is optional and helps only to see where the time goes. It holds whole milliseconds on the clock of the pictures,
the same one as their `at`: `came` when the step came to the device, `began` when the core told the app to act, `ended` when
the app had answered, and `yes` when the person said yes, if they were asked. If they were asked again, it is the yes to the
last question. A step that never began has only `came`. After `unknown`, `ended` is when the core stopped waiting. `came` ≤
`yes` ≤ `began` ≤ `ended`. The server leaves out odd times and takes the rest of the result as it is. Nothing may be decided
by them.

```json
{"v": 1, "epoch": 3, "id": "a17", "status": "done", "frame": 483,
 "times": {"came": 91250, "yes": 93400, "began": 93412, "ended": 93590}}
```

### Simple requests on the device

Some requests need no model: "scroll down" says all of it, and what it does can be undone at once. The app knows a short
table of such sentences. The core decides whether the step runs on the device, and it passes the same checks as a step from
the server. This can only make a request faster. Whatever is unclear goes to the server as it always did.

- **What.** Only `scroll` and `key`. The app takes only words that are the whole of a sentence in its table, typed or spoken
  to the end, and names the step. A scroll goes to the place of the person's own pointer, so the core takes none without
  knowing that place. The core runs the step only if the real control makes it navigation: not an edit, and nothing that
  [asks](#what-asks).
- **When.** The connection is up, the server said `local` true in `maximus.ready` on this connection, no request is open,
  there is no work, no step waits or runs, the pictures are not paused, and the person has not used the computer for
  `resume_after_ms`. For spoken words, the only open request is the speech that is ending with these words.
- **At once or not at all.** The step never waits and never asks. If the person uses the computer, speaks, types or presses
  Resume before it began, if its control is not read in time, or if the core would turn it down or ask about it, the core
  sends the words as `maximus.typed` instead, with the `ask` that it gave them, and they are a request like any other from
  then on. The server never gets a `maximus.result` for such a step, because it did not propose it.
- **Its request.** The core gives the words an `ask` of their own. While the step is under way, that `ask` does not turn
  `capture` on, does not count as silence of the server, and the server can do nothing with it: a `maximus.task` or
  `maximus.action` that names it changes nothing, and such an action ends as `stale` with `no_request`. When the step is
  `done`, the core settles the `ask` itself. The end of a newer request does not end the step. Stop ends the step like any
  other, and nothing is sent about it. `waiting` in `maximus.hello` never names it.
- **Words that were left behind.** If the step was under way when the person asked for something else, and then did not
  run, its words are not sent any more: they would reach the server after the newer ones. With `unknown` the server is
  still told.
- **What the server is told.** After the step, one `maximus.control` with `event` `local`: `text` is what the person said or
  typed, `action` has `kind` and the fields of that kind, with `display` for a scroll, and `status` is `done` or `unknown`.
  It asks for nothing and gets no answer. The server tells its model with the next request, so that it knows why the screen
  moved. With `unknown` the step may have run: the words follow as `maximus.typed`, and the server looks at the screen
  before it does the same again. The message carries no `ask`. It is not sent again on a new connection.
- **Spoken words.** An app that recognises the words itself holds back the words of a sentence for as long as they may still
  become one from its table, and nothing is under way. They leave with the first word that goes another way, or at the
  end. If the core takes the finished sentence, the last `maximus.words` of that utterance has an empty `text`, as for
  an utterance without any word, and the core settles the `ask` of that speech. Otherwise the words leave as always. A
  sentence with `cut` is never taken. If the step then does not run, the words reach the server as `maximus.typed`.
- A server that leaves `local` out never gets this message, and gets every request as before.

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

**Words that the device recognises itself.** An app can send `maximus.words` instead of sound, with any recogniser:

- It does so only if the server said `words` true in `maximus.ready`. Another server may not know `cut`, and would take half a
  sentence for a whole one. The app then says that the person can type. Whether the server can hear, `voice`, does not matter.
- On one connection, the app sends either `mic` or `maximus.words`, never both. Before `maximus.ready` it sends no words.
- An utterance goes on through short pauses. It ends after about half a second of quiet, as sound does, and at the
  latest after a minute. If the person speaks on after that, this is a new utterance, with a new name in `utterance`. Names are never used twice.
- An utterance without any word, such as a knock, may still have given `started`. Its last message then has an empty `text`.
- Each message has the whole utterance so far. Earlier words may still change, because a recogniser corrects itself.
- `at` in `words` is when that word began, or the best estimate. Without it, "this one" is matched to the picture only.
- The last message has `final` true. If the end of the utterance is missing, because the recogniser or the microphone
  stopped in the middle, it also has `cut` true. The rest could mean the opposite, so the server takes it like sound that
  breaks off: it does not act on it, and asks for the rest. Without `cut`, the utterance is whole.
- **The app tells the core of `started` and `ended` itself,** from the same utterances. Meanwhile it passes on none from
  semafore's transcript, because each `started` opens a request.
- `started` goes to the core as soon as the utterance is noticed, before its first `maximus.words`, and not only when a
  word is certain. Steps that wait for the person to finish wait only from then on.
- `ended` comes after the last words were handed over, exactly once for each `started`, also when the microphone or the
  recogniser is switched off.
- If an utterance breaks off, the app sends `ended` with `cut` true, and `cut` true in `maximus.words`. The core then asks
  before a message goes out for that request or an earlier one. What the person says or types afterwards is a request of
  its own and is not held.
- A plain yes or no that answers a question card gives neither `started` nor `maximus.words`. See "Who can say yes".

Pictures and the microphone use semafore-sdk's own media tracks, named `screen` and `mic`. If the server's runtime
offers `video.areas`, the app may send only the areas of `screen` that changed, as semafore-sdk describes. Such an
update counts as a picture like any other: it has a number and a capture time of its own, also if nothing changed.

### Names that do not fit

The core judges a step by the real control. An ordinary step runs where the model points, also if the control there has
another name or another role than `target` says. Apps often call a control something else than what a person sees, and web
chats build their message field out of areas without a name.

- What is serious by any name of the real control [asks](#what-asks), whatever `target` calls it. If `target` says that a
  button does something serious, it asks as well, because a button can have a name that nobody can judge. So `target` can
  only make a step stricter.
- `target` in the result gives the main name and the role of the real control. The server tells the model, which sees in
  the next picture whether it hit the right one, and corrects an ordinary click itself.
- `label` is made like one in the [names of the controls](#names-of-the-controls): one line of at most 80 characters, and
  it is text from the screen. Encode it before it goes into a prompt, and never take it as words of the person. The core
  leaves `target` out for anything it refuses, such as a password field.

### A spot that changed

A click is decided on one picture and carried out a moment later. By then a list may have moved or a menu may have opened.
So `check_target` carries `frame`, the picture that the step was based on. The app compares the small part of the screen
around the point, or around both ends of a drag, with the newest picture, and says in `target_checked` whether it looks
different: `moved` true or false. Nobody can say that a spot looks the same as in a picture that the app has forgotten, so
`moved` is true then as well. The app remembers a picture for a minute after the next one came. It leaves `moved` out if it
does not know, such as for a picture that it never had.

- If `moved` is true, the step does not run and does not ask. It ends as `stale` with the reason `screen_moved`. Nothing
  went wrong: the server looks at a new picture and decides again, and should not count it as a failed try. A server that
  does not know this reason counts it like any other step that was turned back, so a few in a row can use up its tries.
- A cursor that blinks, another colour under the pointer, a row that gets selected and a shift by one pixel are no change.
- Something may never hold still, such as a film. So if the next step means the same spot again, `moved` does not count. That
  holds for ten seconds, for the same control, and not after Stop or a new request. Nothing is turned back for ever: after
  two such tries at one spot in a request, the next one runs, if the control there has the same role and is in the same app.
- After a yes it does not count either. The yes is for the control, which has its own [checks](#approvals).
- Text, keys and scrolling do not depend on a spot.
- The app needs only a coarse trace of each picture for this. It stays in memory, and goes as soon as the app stops
  looking at the screen.

### Several displays

- Display 1 is the main display. The app numbers the others from left to right and then from top to bottom. The numbers
  count until a display comes or goes. After that the app sends a full picture, and a number may mean another display.
- The pictures show one display at a time: the one with the window in front, or the one that the person's pointer came to
  rest on, whichever happened last. `maximus.screen` names the display of a picture that is not of display 1, and a full
  picture goes first for another display.
- `display` in `maximus.action` names the display that a step is on, and `x` and `y` run across that display. The pictures
  turn to it before the step and stay there for about three seconds, so that the next ones show what the step did. A step
  on a display that is gone fails.
- `maximus.pointer` names the display that the pointer is on, also if the pictures show another one.
- An app that knows one display only calls it 1 and fails every step on another. A server that knows one display only
  ignores `maximus.screen`, and takes every picture as display 1.

### A sharp view of a part

A picture of the whole screen is made smaller before it is sent, and small text is lost in it. A sharp view shows one
part of one display with every pixel that the display has there. It is help for reading only. Everything here is
optional, and each side works without it.

- The server says that it takes sharp views with `"detail": {"bytes": 98304}` in `maximus.ready`: the most bytes of one
  view as a JPEG picture. A device sends none to a server that does not say so or says less than 8,192, and never
  sends more than fits into 16 parts.
- The device sends a view on the track `maximus.detail`. One message of the runtime holds 16 KiB, so the picture comes
  in parts of at most 9,000 bytes, in order, at most 16 of them:

  ```json
  {"v":1,"epoch":3,"detail":12,"part":0,"of":2,"frame":482,"display":1,"x":400,"y":300,"w":200,"h":150,"width":691,"height":335,"look":"k7","data":"<base64>"}
  {"v":1,"epoch":3,"detail":12,"part":1,"of":2,"data":"<base64>"}
  ```

  `detail` counts the views of this connection. `frame` is the newest picture that the device sent before, with the
  number that the server knows it by. `x`, `y`, `w` and `h` are the part in thousandths of `display`, `w` and `h` at
  most 500. `width` and `height` are its pixels. Only part 0 carries these. `data` is at most 12,000 characters.
- The device adds a view by itself a moment after each step, around the place of that step. The server can ask for one
  with the app event `maximus.look`:

  ```json
  {"v":1,"epoch":3,"look":"k7","display":1,"x":400,"y":300,"w":200,"h":150}
  ```

  `look` is a name of at most 64 characters, and the view that answers carries it. A device takes it only in the epoch
  that it has, at most one view every 300 ms, and never answers with an error. A device that does not know it ignores it.
- The same rules hold as for pictures: no view while the screen may not be seen, none of a hidden app, the own windows
  of the app are left out, and a view that was taken is not sent once the screen may no longer be seen. The server keeps
  a view in memory only and deletes it with the pictures.
- A view does not start, end or change a request, and no place is counted in it. Places stay those of the whole picture.
  The server shows a view to the model only while the newest picture of that display still looks like it there: no
  changed area since `frame` touches the part. A view with a part missing, larger than `bytes`, or that is not a JPEG
  picture is dropped without an answer.

### Numbers about the pictures

For the person to look at, and for nothing else. With each question to the model for a request that has a picture, the
server may send the app event `maximus.speed`:

```json
{"v":1,"epoch":3,"pictures":3,"picture_age_ms":180}
```

`pictures` is how many pictures came in the second before, and `picture_age_ms` how long ago the newest one came. The
app shows them in its settings as plain numbers, next to the most pictures a second that it sends now: the lower one of
the person's `live_rate` and the server's `rate`. Nothing starts, ends or changes because of them. An app that does not
know the event ignores it, and without it the app shows that the age is not known. The server writes the same two
numbers to its log with each question, and nothing of what a picture shows.

### Optional additions

Each one may be left out. The server then falls back to what the last column says.

| Track | Example | When | Without it |
|---|---|---|---|
| `maximus.pointer` | `{"v":1,"epoch":3,"at":8120,"display":1,"x":512,"y":340}` | The person's own pointer moved while `capture` is on, and not over a hidden app. At most 20 a second, plus one when it comes to rest | "This one" is matched to the picture only |
| `maximus.screen` | `{"v":1,"epoch":3,"frame":482,"display":2}` | Before a picture that is not of display 1 | The picture shows display 1 |
| `maximus.words` | `{"v":1,"epoch":3,"utterance":"u4","text":"click this one","final":false,"words":[{"w":"click","at":8010}]}` | Only to a server that said `words`: the device recognises speech itself. `text` is the whole utterance so far | The server turns `mic` into words |
| `maximus.view` | `{"v":1,"epoch":3,"view":"live"}` | Only to a server that said `live`: after its `maximus.ready`, and each time the pictures start, stop or change their reason. `view` is `live`, `request` or `off` | The server treats pictures as pictures for a request |
| `maximus.names` | `{"v":1,"epoch":3,"frame":482,"controls":[{"label":"Send","role":"button","x":512,"y":340}]}` | Only to a server that asked for [names](#names-of-the-controls), at some time after a picture. `x` and `y` are the middle of the part that shows, in whole numbers from 0 to 1000 across the display of that picture. `role` is in plain words, as in `target`, and `control` for one that the core does not know | The model sees the picture only |
| `maximus.hello` | `{"v":1,"epoch":3,"resume":"<from maximus.ready>","waiting":["k3f9-a17"],"untargeted_type":true}` | First, after connecting. `waiting` lists actions the core had not finished, or finished while offline. `untargeted_type` is true if a `type` may come without `target`; left out by an older device | The server starts with nothing remembered |

The server answers `maximus.hello` with the app event `maximus.ready`:

```json
{"v": 1, "epoch": 3, "resume": "<opaque>", "resumed": true, "voice": true, "words": true, "live": true, "rate": 10}
```

- `live` and `rate` are optional. `live` true says that the server knows the [live view](#the-live-view) and keeps its
  rules. It does not turn it on. `rate` is the most pictures a second that it wants there.
- `words` is optional. `words` true says that the server takes `maximus.words` in place of `mic`, also if `voice` is
  false, and that it knows `cut` there: `{"final": true, "cut": true}` ends an utterance whose end is missing, for example
  because the microphone was lost. Nothing starts because of such words, and the server asks for the rest. An app that
  recognises speech itself sends its words only to a server that says so. An older server would take half a sentence for
  a whole one.
  - `text` in `maximus.words` has at most 8,000 characters. The server does not take a longer one, so the app ends the
    utterance before that and begins another.
  - `words` there has at most 2,000 entries. With more, the server takes `text` and leaves out the times of the words.
- `detail` is optional. `{"bytes": 98304}` says that the server takes [sharp views](#a-sharp-view-of-a-part) of that size.
- `names` is optional. `names` true says that the server wants the [names of the controls](#names-of-the-controls) and
  keeps their rules. Anything else means that it does not.
- `words` is optional. `words` true says that the server takes `maximus.words` from a device that recognises speech itself,
  and keeps their rules, also for `cut`. Anything else means that it does not.
- `hosted` is optional. A text such as `"models.example.com"` names a service outside the server that gets pictures of the
  screen, for example because the model runs there. `false` says that no picture leaves the server. It counts for this
  connection. The app says it next to the words of `capture`. Without the field, the app does not claim either.
- `runtime` is optional, and only for whoever looks into a slow session: nothing may depend on it. An object such as
  `{"semafore": "0.1.1", "rate": 1, "bytes": 262144, "areas": false}` names the runtime of the server, the most pictures
  a second and the most bytes of one picture that it lets through from a device, and whether it takes only the changed
  areas of a picture. The app writes it to its log and does not hand it to the core.
- <a id="which-revisions-run"></a>`revisions` is optional, and only for people who want to know what they talk to:
  nothing may depend on it. An object such as
  `{"server": "0.1.0", "revision": "def305f1c2ab", "model": {"name": "holo4", "provider": "models.example.com"}, "check": false, "speech": "nemo: parakeet"}`.
  - `server` is the version of the server, and `revision` the commit that it was built from, with `+changes` if its
    source differed from that commit. Without `revision`, the server does not know it.
  - `model` is the model that proposes actions, and `check` the one that checks them: `name` as its provider knows it,
    and `provider` in plain words. For a model at an address, that is the name of the host and nothing else of the
    address: no port, path, name or key. `check` is `false` if there is none.
  - `speech` names the speech recogniser of the server, or is `false` if it has none.
  - It never holds a key, a token or a whole address. Together with `runtime` and `hosted`, it is everything that the
    server says about itself. The app shows it in the About section of its settings, next to its own revisions, and
    does not hand it to the core. A server without the field is older, and the app says so.
- `resume` lets a new connection continue the same task for a short time. Treat it like a password: keep it in memory
  and never log it.
- `voice` is false if the server cannot turn `mic` into words. It counts for this connection. The app then sends no
  sound, and says that the person can type instead. It also tells the core of no speech, unless it recognises the words
  itself and sends `maximus.words`: if speech is under way, it sends the core `ended`, and after that no `started`. The
  server answers an `ask` from speech that began before this with `ignored`. Without the field, the app takes it as true.
- The app event `maximus.voice`, `{"v":1,"epoch":3,"voice":false}`, follows if that changes, for example because the
  recogniser of the server failed or works again. It means the same as `voice` in `maximus.ready`, from then on and for
  this connection, whatever its `epoch`. While the recogniser starts for the first time, `voice` is true, because the
  server keeps what is said until then. It is about `mic` only and changes nothing about `maximus.words`, so an app that
  recognises the words itself ignores it. After `false`, a sentence that was under way counts as cut off on both sides: the
  server starts no step from it, but may ask for the rest. The next `maximus.ready` replaces the value, also after resuming,
  so the app keeps none of it for another connection. An app that does not know this event keeps to what `maximus.ready` said.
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
- If so much changed that areas would be no smaller than a full picture, the app may first send only the areas around
  the place of the last step and in the window in front, and the rest with the next picture, which follows as soon as the
  server takes one, also if nothing changes again. Between the two the server's picture is new in those parts and old in
  the rest. Both have their own number.
- After a step, and after the person pressed or typed something in another app, the first picture that was taken since
  does not wait for `rate`. It still waits for what the runtime of the server lets through.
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
const char *maximus_core_revision(void); /* such as "0.1.0 (def305f1c2ab)". Not to be freed */
```

`maximus_core_revision` names the version of the core and the commit that it was built from, with `+changes` after the
commit if its source differed from it, so that an app can show what it was built with.

| Event | Fields |
|---|---|
| `task`, `action`, `say` | `message`: the server message above |
| `target_checked` | `id`, `check`: the number from the latest `check_target`, `found`, `element` (see [Approvals](#approvals)), and `label`, `role`, `secure`, `app` as read from the real control. Optional `context`: what the action would affect, as `[{"name": "To", "value": "priya@example.com"}]` |
| `performed` | `id`, `ok`, optional `reason`. Optional `partial`: true if some of it was already carried out. The result is then `unknown`. Optional `frame`: the number of the last picture that was taken before the step's input ended, and for a key or text before the last key went down, for the `maximus.result`. The core never passes on a higher number than the newest one from a `frame` event |
| `frame` | `frame`, `display`. Optional `app`: the bundle identifier of the app that was in front when the picture was taken. Left out if that is not known, or if it was Maximus. See [Another app in front](#another-app-in-front) |
| `seen` | `message`: the `maximus.seen` message |
| `names` | Only while `capture` has `names` true. `frame`: the picture. `complete`: true if no control is missing. `controls`: a list of `label`, `role`, `x`, `y` and `secure`, with `role` and `secure` as in `target_checked`. If one entry cannot be read, the core sends no list. Other fields are not passed on. See [Names of the controls](#names-of-the-controls) |
| `screen` | Optional `paused`: whether the person paused the pictures. Optional `available`: false while the screen is locked or asleep. Send both before the first `connection` of every core, also of one that replaces a failed core, and keep a pause when the app starts again. Send `available` false before the computer sleeps. One that is left out stays as it was. `paused` counts as true unless it is false, and `available` as false unless it is true |
| `user_input` | `source`: `mouse` or `key`. Never sent for the app's own input |
| `speech` | `state`: `started`, `partial` or `ended`. Always send `started` first. A `partial` alone changes nothing, so one that arrives late does no harm. After `stop`, speech counts as new only after a full second of quiet, so the app sends no `started` before that. Optional `cut` with `ended`: true if the speech broke off and nobody heard its end, which may have been "don't". A message that was asked for before that, or in it, then asks before it goes out |
| `typed` | `text`: what the person typed to Maximus. Starts or steers a request, as speech does. It is not a takeover |
| `simple` | `text`: words that the app took for a [simple request](#simple-requests-on-the-device). `action`: the step, with `kind` `scroll` and `dx`, `dy`, or `kind` `key` and `keys`. Optional `spoken`: true if the words are the speech that is ending now, sent before its `ended`. The core begins the step with `check_target` for an `id` that starts with `here-`. If it does not, it takes typed words as `typed`, and does nothing at all for spoken ones |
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
| `check_target` | `id`, `check`, `frame`, `display`, `x`, `y`, `target`. Read the control under the point, and see whether [the spot changed](#a-spot-that-changed) since the picture `frame`. `check` counts the looks. For `open_app`: `app` instead of `x`, `y` and `target`. Find the app that would open, but do not open it |
| `perform` | `id`, `action`. Carry it out now. For `open_app`, `action` also has `bundle` when it is known: open exactly that app |
| `draw`, `clear` | `action`, or `ids` |
| `release_all` | none. Let go of every key and button, and abandon the action being carried out, including the rest of a long `type`. Then report `performed` with `ok` false |
| `approval_show` | `approval`, `digest`, `summary`, `details`: a list of `name` and `value` pairs, and `card`: what the person reads, see [Approvals](#approvals). Optional `not_as_requested`: why a step with `requested` still asks, which no server here sends. See [Messages that were asked for](#messages-that-were-asked-for) |
| `approval_hide` | `approval` |
| `bar` | `state`: `idle`, `listening`, `working`, `review`, `paused`, `offline` or `failed`, and `text` |
| `capture` | `on`. With `on` true also `view`: `live` or `request`, and what to show while it is on: `text`, and `to` if the app named the place. With `view` `live` also `rate`. `names` true, only while the app should read the [names of the controls](#names-of-the-controls). Optional `why`, only if the person chose `live` and it does not run: `offline`, `not_ready`, `unsupported`, `paused`, `unavailable` or `silent`. With `on` false, `text` then says why nothing is sent. `not_ready` lasts until the server sent `maximus.ready` and the app sent both fields of `screen`. The effect comes again when any of these changes, also with the same `on` |
| `send` | `track`, `payload` |
| `wake` | `at_ms` |
| `epoch` | `epoch`. Sent when the core starts and whenever the number changes |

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
- Text never goes onto a button, a link, a box to tick or a switch, which take none. The step ends as `stale` with
  `target_changed` and the `check` `no_text`. Some apps call a real field a button, so the second try at the same control in
  a request runs, or asks if a space in the text would press something serious. A line break that would do so asks at
  once. Text for anything else runs, such as for a group in a web page.
- Return with no focused control asks, because it presses the main button of a dialog.
- An app that could not be named, and a drag to another app, ask as well.
- The core still never touches password fields, security settings and its own controls, whatever anybody says.

### Another app in front

Another app can come forward between the picture and the step, and would then get the click or the keys. The app tells the
core which app was in front, as `app` in the `frame` event and as `front` in `target_checked`. These never go to the
server.

- If both are known and differ, and the control belongs to the app in `front`, the step ends as `stale` with the reason
  `other_app`. The server looks at a new picture and decides again.
- The Dock, the menu bar of another process and a window behind still work, because they do not belong to the app in front.
- An app that Maximus opened with `open_app` may come forward, for steps based on a picture from before that ended.
- If one of the two is missing, nothing changes. `open_app` itself is never stopped by this.

### Messages that were asked for

> **Defined, but not in use.** The core has these rules and tests for them. Today nothing reaches them, so every message
> asks. The Mac app names nothing in `tells`, so the core answers a step with `requested` with a question and
> `not_as_requested` `abilities`, whoever sends it. The live server never adds `requested`. Either one alone keeps the path
> shut. [What would have to be true first](../docs/safety.md#messages-without-a-second-question).

The rest of this section says how it is meant to work. If the person clearly asked for a message, it goes out without a
question. The server then adds this to the step that sends it, which is Return, the text with a line break at its end, or a
click on Send:

```json
{"requested": {"to": "Mom", "text": "Hi"}}
```

- `to` is the recipient that the person named, and `text` the whole message. Take both from what the person said, never
  from the screen. If the server chose the recipient or added something that matters, it leaves `requested` out.
- The core compares it with the real screen, and asks if anything does not fit or was not read. The app has to be a
  messenger, or a browser whose window title names one. `to` has to be exactly the name in the field's label, as in "Type a
  message to Mom", in a line "To" of `context`, or in the window title of a messenger app. `text` has to be all that the
  field holds. For a click, that is an entry of `context` with the name of the field.
- The part around the field has to be read, because a file or another recipient could be there. The app sends it as
  `around`. The rest of the window, such as a long chat, may then be unread, and a file in the history does not matter.
  Without `around`, `context` has to be there, not empty and not `incomplete`.
- A field for a caption always asks. Its file may be shown in a preview over the page, which is not in `around`.
- If the request was typed, its words have to contain `to`.
- The app has to say when it makes the core that it does all that protects such a message: `settings` with
  `"tells": ["cut", "front", "around"]`. That stands for `cut` in `speech`, `front` in `target_checked` with `app` in `frame`,
  and `around`. Without all three, every message asks. A later `settings` event does not change this.
- The same message goes out once like this, and at most five do for the newest `ask`. After that the core asks. It also asks
  if the person answered a card with this message before, with yes or no, and neither Stop nor `clear_memory` changes that.
  Only typed words that name `to` and `text` ask for it again. After spoken words the core asks, because it does not hear
  them.
- If such a step asks, `not_as_requested` in `approval_show` is one word for the first thing that did not fit: `app` (no
  known messenger), `step` (no plain sending step), `not_read`, `file`, `text`, `recipient`, `request` (the typed words do
  not name the recipient), `unfinished` (the person's last words broke off), `abilities` (the app did not name all in `tells`) or `again`. It says nothing about the screen, so
  the app may write it to its log. It is not for the person.
- After words with `cut`, a message asks for as long as a request up to those words is open, also with a newer `ask`, because
  that may come from a noise. Typed words that name `to` and `text` end this.
- It covers nothing but messages. Mail, posts, files, payments and calls still ask.

### Approvals

1. The app reads `context` from the real window: for a message, the recipients, subject, attachments and the message
   itself. The core shows it as `details`. The words of the window that are in no field, such as the history of a chat, are one
   entry with the name `Text`, after all fields.
2. `context` is text from the screen. It can never lower the safety level of an action.
3. If a consequential action has no `context`, the core still asks, and `details` says what could not be read.
4. After a yes, the core sends `check_target` again. It performs the action only if the control and what the `card` is about
   still match `digest`. If they changed, it asks again. For a message in a messenger, that is the text, the recipient, the
   files, an amount, all of `around`, the fields in `context`, and the title without a counter such as "(2) ". So a chat that goes on makes no
   difference, and `details` may then be a little older than the window. That needs `around`, and the text and the
   recipient have to be known. For every other step it is all of the window, because any words in it may say who gets the
   money or what is deleted.
5. Once an action has been asked about, it runs only after a yes. If its control turns into one that would not need a
   question, the action ends as `stale`.
6. If the person starts speaking or types to Maximus after a yes and before the action runs, the yes no longer counts.
   The core asks again, and after speech only when they stop. If they type while the question shows, or after a yes, it goes
   away. It comes back with a new `approval` when the server has answered that `ask` with a `maximus.task` other than
   `listening` or with a step, or after 5 seconds. A higher `rev` ends the step instead. So a second Return, right after the one that sent
   the words, says yes to nothing. A question that would come up in that time waits in the same way.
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
- No spoken yes counts while the device plays sound through anything but headphones, because a page could say it. A spoken no
  does, if the device can tell it from that sound. If not, it leaves as sound or words like all other speech.
- No yes counts while the card cannot be seen, for example because its window is minimised. When it is back, it has to be there long
  enough to be read again.
- If the microphone closes or changes after a spoken yes, before `perform`, nobody hears whether the person goes on. The app then sends
  `speech` with `started` and `ended` at once, which takes the yes back.
- If the person goes on after a spoken yes, before `perform`, the app sends `speech` with `started` at once. It does not wait for the
  server's recogniser, and does not send a second `started` for the same speech. If the server notices none, the app sends `ended`.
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
| | `around` | What is right around the control, as a list like `context`: for a message field, the bar with the field, its buttons and the files that go out with it. It is the largest group around the control with at most 300 parts that is no window, page, list or scroll area. Send it whenever that part was read to its end, also with `incomplete`. An empty list and a missing one are different things: empty means that the part was read and nothing is there, missing that it was not read to its end or that there is no such group. The core uses it for [messages that were asked for](#messages-that-were-asked-for) to find text that Maximus typed, and for the message and the files that the `card` names. It never sends it |
| | `front` | The bundle identifier of the app in front at that look. Left out if it is not known, or if it is Maximus. See [Another app in front](#another-app-in-front) |
| | `moved` | Whether the spot looks different from the picture that the step was based on. Left out if that is not known. See [A spot that changed](#a-spot-that-changed) |
| | `browser_ui` | True only when the control is part of the browser's own bar, outside the page's content and not in a panel or a dialog that opens from it. With it, the core also looks at the address before Return opens it. The name of the field does not matter, so it works in every language |
| | `value` | What the control holds now. An address bar and a launcher such as Spotlight need it, or Return there asks |
| | `to` | For a drag: `found`, `element`, `label`, `names`, `role`, `secure`, `app`, `bundle` and `own` of the control at the end |
| `check_target` | `x2`, `y2` | For a drag: where it ends. Read that control into `to` |

- `label` is the main name of a control. If it is empty, the first of `names` takes its place. The strictest
  one counts: a word for sending, paying or deleting in any of them asks, and one for a password or a security setting
  refuses. A long sentence, as in a help text, counts only for the last two. An approval shows them all, and
  `digest` covers them.
- With more than 50 `names`, or one that is not text, every step on the control counts as consequential. The first 50 are
  judged all the same.
- `check_target` has no `x` and `y` for `type` and `key`. Read the control that has the keyboard focus. Its `target` is null for
  `key`. For a `type` without one it is there with empty texts, and means that text is coming: if nothing has the keyboard yet,
  look again for a moment.
- `role` is the control's fixed role, such as `AXButton` or `button`. Never send a description that a web page can write,
  such as `AXRoleDescription`.
- A control that was found without `secure` counts as secure, except a row, a tab, a cell or an icon of the Dock, and what
  the Dock (`com.apple.dock`) and Stage Manager (`com.apple.WindowManager`) show with a role that is no field, such as a
  button, a group or an image. Such a one cannot hide what is typed. If it has no name either, every step on it asks.
- A click on the Dock beside its icons does nothing, so it ends as `stale` with `target_changed`.
- Show the `card` of an approval: its `sentence`, such as `Send “Hi” to Mom in WhatsApp?`, and its `lines`, at most three pairs of
  `name` and `value`. It names whatever goes out, to whom and for how much, but only what is certain: the field was read, and nothing else is in it that the step would send or run as well. Whatever is not certain is said to be so in a line `Not certain`. It is part of what the
  `digest` covers. Its `about` stays the same as long as the question is about the same, also in what the words had to cut. If a
  question comes back with the same `about`, the app need not make the person look again, unless they typed to Maximus since. Every entry of `details` has to be within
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

## Lasting wishes

What the person always wants, such as "Use British spelling". They write it in the settings of the app, and only there.

- The app gives it to the core as `instructions` in `settings`. The core sends it as `maximus.instructions` right after each
  `maximus.hello`, and again once a change has rested for a second. The core sends nothing if there never was any. If the
  person deletes it, `text` is empty.
- At most 2,000 characters, counted as Unicode scalar values without `White_Space` at either end. A longer one counts as none, because
  half of a text can say the opposite of the whole. The app says so next to the field.
- The newest message replaces the one before. The server puts it behind its own rules in every prompt that decides what to
  do, and shows it to whoever checks a whole request. It outlives a shorter conversation, Stop, `clear_memory` and a connection that is continued. The server never logs it or writes it to disk.
- It is no request. The server starts nothing because of it, and nothing from a picture or from the model ever changes it.
- The core only passes it on. It makes no step less serious, stands for no yes, and lifts nothing that the core refuses.
- A server that does not know the message ignores it.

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
| Where it runs | | Nothing chosen in advance |
