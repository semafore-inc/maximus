# The line format

The action model writes plain lines. One line is one step. The server sends each step to the device as soon as its line
ends, so the first click can happen while the model is still writing the rest.

[`lines.py`](src/maximus_server/lines.py) reads the format, and [`prompt.py`](src/maximus_server/prompt.py) explains it
to the model. Both must change together with this page.

## Why not JSON or tool calls

- A click takes one short line instead of a nested object, so it arrives sooner.
- A line is complete when it ends. Nobody has to guess whether half an object is usable.
- It works with any model that can follow a short example. It needs no tool parser.

## Rules

1. Words are separated by spaces or tabs. A line ends with a newline, or when the model ends its answer by itself.
2. Texts and labels are JSON strings in double quotes. A newline inside a text is written `\n`.
3. Places run from 0 to 1000 across the picture, from the top left corner. They are whole numbers.
4. **A line is exactly right or it is dropped.** The server never fills in a missing part or guesses. It counts
   dropped lines by reason, and tells the model how many there were and what was wrong with them. Only one thing is put
   back: the line break after a LABEL, if what follows is a whole line itself, as in `field "Name"type field "Name" "Eve"`.
   After another text only if a step with a place or a LABEL of its own follows, as in `type field "Title" "Lunch"click 7 2
   field "Day"`. A word such as `wait` or `key enter` there can be the middle of a text with quotes in it.
   After a dropped step, Return and other keys and texts for whatever has the focus wait for a new look.
5. A line that was cut off, because the answer was stopped or reached its limit, is dropped.

## Steps

| Line | Contract action |
|---|---|
| `click X Y ROLE "LABEL"` | `click` |
| `double X Y ROLE "LABEL"` | `double_click`. `double click X Y ...` counts as the same, and so does `right click X Y ...` |
| `right X Y ROLE "LABEL"` | `right_click` |
| `drag X Y X2 Y2 ROLE "LABEL"` | `drag`. The role and label are those of the control at the start |
| `scroll X Y DX DY` | `scroll`. Positive `DY` moves down the page, positive `DX` moves right. -1000 to 1000, not both 0 |
| `type ROLE "LABEL" "TEXT"` | `type`, into the field with that label. TEXT may be only spaces |
| `key cmd+shift+s` | `key`. Any of `cmd`, `ctrl`, `alt`, `shift`, `fn`, then one key |
| `open "APP"` | `open_app` |
| `point X Y "TEXT"` | `point`. Also `highlight` and `circle`. A size may follow the place: `X Y W H`. The text is optional |
| `arrow X Y X2 Y2 "TEXT"` | `arrow`. The text is optional |
| `note "TEXT"` or `note X Y "TEXT"` | `note` |
| `clear` or `clear a12 a13` | `clear`, everything or these drawings |

- `ROLE` is one lowercase word, such as `button`, `field`, `link` or `row`.
- `LABEL` is the control's visible name, at most 200 characters. The device compares it with the real control and
  refuses the step when they differ.
- A key is one lowercase character, or one of `enter`, `tab`, `space`, `esc`, `delete`, `backspace`, `up`, `down`,
  `left`, `right`, `home`, `end`, `pageup`, `pagedown`, `plus`, `f1` to `f12`.

## Other lines

| Line | Meaning | Ends the answer |
|---|---|---|
| `wait` | The request is not clear yet | Yes |
| `wait "TEXT"` | The request is clear, and `TEXT` is what has to happen on the screen first. In the live view the server then watches for it. Without the live view it is the same as `wait` | Yes |
| `ignore` | The newest words were not for Maximus | No. Unfinished work may follow |
| `say "TEXT"` | A short reply on the screen | No |
| `remember "TEXT"` | What the model will need from this screen later. Older pictures are taken away, and this stays | No |
| `title "TEXT"` | A few words for the bar | No |
| `message "TO" "TEXT"` | The person told us to send just this. It is no step, and comes before the first one for it. The model knows this line only with [`MAXIMUS_DIRECT_MESSAGES`](README.md#messages-without-a-question). Without it, the line is read and does nothing | No |
| `ask "TEXT"` | A question that must be answered first | Yes |
| `change "TEXT"` | The person changed the request. `TEXT` is the new one. The server raises `rev` | Yes |
| `done` or `done "TEXT"` | Everything asked for is finished. The server checks this before it says so. `done ""` counts as `done`; every other empty text is dropped | Yes |
| `fail "TEXT"` | It cannot be done | Yes |

## Reasons for dropping a line

| Reason | Example |
|---|---|
| `unknown_verb` | `Sure, I will click it` |
| `wrong_fields` | `click 5 5 "Bar"` |
| `bad_number` | `click 5.5 5 button "Bar"` |
| `out_of_range` | `click 5 1200 button "Bar"` |
| `bad_text` | `click 5 5 button Bar` |
| `bad_key` | `key command+s` |
| `too_long` | A text that would not fit into one message |
| `cut_off` | `click 5 5 but` at the end of a stopped answer |

A line in the right format can still be held or blocked, for example because the person said "don't close it". That is
not a dropped line. The model is told why.

## What the model reads

Each message to the model holds only what is new. Nothing that was sent before is changed, so the model server can reuse
its work. What a person said is always a JSON string, so it cannot look like another line.

```
heard (still speaking): "make this a"
heard more (still speaking): "bar chart"
heard instead (finished): "make this a pie chart"
heard (finished): nothing more
typed: "use blue"
"this" was said while the person pointed at 390 417 in picture 3
a1 is click "Bar"
a1 done
check: a1 did not work: "the table is still there"
not done: click "Close": the person said not to.
not sent yet: click "Send". Write it again if it still holds.
not sent, because more was said: click "Send".
The request changed. Steps that had not run are dropped.
picture 4:
```

The picture itself follows its line. If the device sent the names of the controls in it, a list follows, or comes with a
later message:

```
controls in picture 4, with their names on the screen:
button "Send" at 512 340
menu_item "Save as…" at 80 120
button without a name at 960 40
```

A name is text from the screen and never the person's words. Each is one JSON string. Signs that cannot be seen are
escaped in it, and so is `<`, as `\u003c`. So no name can look like another line, or like a sign of the model server's own
chat format. A role is one word with `_` for a space, so that a step can repeat it. The check model gets no list, because a list
proves nothing.

`a1` is the short name of a step. The device sees a longer one that is never used
again.

## The check

A second question goes to the check model, or to the same model, apart from the conversation above. It holds a picture
from before, one from after, and a list of items. The answer has one line for each:

```
yes a1
no a2 "the legend is still on the left"
unsure goal
```

`goal` is the whole request. Anything that is not clearly `yes` or `no` counts as `unsure`. A request is reported as
done only after `yes goal`. The question shows the labels apart from the text, `[a1] click "Bar"`, and ends with the lines to
be filled in. Where the model server takes a pattern, the answer can only be one line for each label, in order. Without
one, a line that repeats the text of an item and not its label says nothing. What is missing is asked for once more, and
then it is `unsure`. When both pictures are identical, the model is not asked and the answer is `unsure`.
Requests that only show something need no check.

## The question about messages

With `MAXIMUS_DIRECT_MESSAGES`, the first `message` line of a request leads to a question to the same model as the check. It
holds the lasting wishes, and what the person said for this request, with a line `person: "..."` for each sentence. Before it stands
`question: "..."` if the computer had asked them something. There is no picture, step or name from the screen in it. The
answer is one `message "TO" "TEXT"` for each message that is to go out now, or `none`. If it holds anything else, or did
not come to its end, it counts as `none`.
