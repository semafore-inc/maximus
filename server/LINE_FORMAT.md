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
6. A control from [the list](#what-the-model-reads) is named by its reference, such as `click A1`. See
   [references](#references).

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

### References

Each control in the list has a short reference, `A1` to `A9`, `B1` and so on. A line may give it in place of the
control's place, role and name:

| Line | Stands for |
|---|---|
| `click A1`, also `double` and `right` | `click X Y ROLE "LABEL"` |
| `type A1 "TEXT"` | `type ROLE "LABEL" "TEXT"` |
| `point A1 "TEXT"`, also `highlight` and `circle`. The text is optional | `point X Y "TEXT"`, without a size |
| `note A1 "TEXT"` | `note X Y "TEXT"` |
| `drag A1 B2` | `drag X Y X2 Y2 ROLE "LABEL"` |
| `arrow A1 B2 "TEXT"`. The text is optional | `arrow X Y X2 Y2 "TEXT"` |

After a reference comes nothing but the text, and a line never mixes references with places. Everything else is written
with places as before: what has no reference, a place in a canvas, a drag to an empty spot, a scroll, a picture without a
list. The model is told to prefer a reference.

[`references.py`](src/maximus_server/references.py) puts the place, role and name back before anything else reads the
line, so the step is the same and the device checks it alike. The conversation keeps the short line.

- **Which control.** A control keeps its reference in the next pictures while its role and name are the same and it is at
  about the same place. One that is alone with its role and name also keeps it when it moves, if at least half of the other
  names are still there, and at least one. Of several with one name, each has to be where it was, and none may be missing. In doubt it
  counts as another control and gets a new reference. None is given twice while a request goes on. The list of an older
  picture, one that the person pointed at, has references only for what the newest list has too.
- **When the screen has changed since the question.** The control is looked up in the newest picture of that display whose
  names are known. If it has moved, the step gets the new place and the number of that picture. If it is gone, or
  another one is there, the line is dropped as `gone_reference`. Without the names of the picture that was asked with,
  or of a newer one, the last place that was told counts, unless something may have changed there since. The device
  compares the spot in any case.
- **A reference that was never given** is dropped as `unknown_reference`, also one in small letters. Nothing is guessed.

### Words in a step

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
| `mode do` | How the model reads the request: `do`, `show`, `help` or `watch`. The first line of each answer to new words. See [the mode of a request](#the-mode-of-a-request) | No |
| `ask "TEXT"` | A question that must be answered first | Yes |
| `change "TEXT"` | The person changed the request. `TEXT` is the new one. The server raises `rev` | Yes |
| `done` or `done "TEXT"` | Everything asked for is finished. The server checks this before it says so. `done ""` counts as `done`; every other empty text is dropped | Yes |
| `fail "TEXT"` | It cannot be done | Yes |

## The mode of a request

Every request is answered in one of four modes. [`guiding.py`](src/maximus_server/guiding.py) decides which, and holds
every step to it.

| Mode | What the person wants | What is sent |
|---|---|---|
| `do` | Have it done | Everything |
| `show` | See where something is, or how it is done | Drawings and `scroll` |
| `help` | Do it themselves, led step by step | Drawings and `scroll`. The model points, waits with `wait "TEXT"` in the live view or asks otherwise, and goes on when the person has done it |
| `watch` | Be told when something has happened | Drawings only. The model answers `wait "TEXT"` until a picture shows it. It ends when that happens, when the person stops it, or after `Options.watch` seconds |

Two things say which mode it is: the person's words, by a few English patterns, and the model's `mode` line, in any
language. Where the words say nothing, the line decides. Where both speak, the more cautious one counts, in the order
`do`, `help`, `show`, `watch`. The line counts only for words that the model had read when it wrote it. If the words
give a mode, the model is told it in a line that begins with `mode of the request:`.

Where neither speaks, the mode is unknown, and no step is sent. English words that ask for something to be done, such as
"open the page", speak for `do`; [`unsaid.py`](src/maximus_server/unsaid.py) knows them. For all others the model is told
once to write its `mode` line and is asked again. If there is still none, the request counts as `do` for steps that change
little, such as opening an app, and the person is asked before any other.

A `click`, `double` or `right` that the mode does not permit becomes a `point` at its place with its LABEL, and a `drag`
an `arrow`, once per place. `type`, `key` and `open` are dropped, and so is every step while watching. The model is
told `not done`, why, and whether it was pointed at instead. A `done` in the same answer does not count. If the model
then points at that place itself, the server's point is cleared first.

## Reasons for dropping a line

| Reason | Example |
|---|---|
| `unknown_verb` | `Sure, I will click it` |
| `wrong_fields` | `click 5 5 "Bar"` |
| `bad_number` | `click 5.5 5 button "Bar"` |
| `out_of_range` | `click 5 1200 button "Bar"` |
| `bad_text` | `click 5 5 button Bar` |
| `bad_key` | `key command+s` |
| `bad_mode` | `mode explain` |
| `unknown_reference` | `click Z9`, if the list has no `Z9` |
| `gone_reference` | `click A1`, if that control is not in the newest picture any more |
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
"this" was said while the person pointed at 390 417 in picture 3, nearest are A4 A7 A5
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
controls in picture 4:
A1 button "Send"
A2 menu_item "Save as…"
A3 button "Remove" 900 200
A4 button "Remove" 900 400
button without a name at 960 40
```

The place is only told where the reference and the name are not enough: if another control has the same name, or if there
is no reference. A control without a name has none, because a step has to say a name. So the list is shorter than one
with all places. The up to three controls nearest to a place that the person pointed at are named with it.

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
