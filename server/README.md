# Maximus server

The live half of Maximus. It takes in words, typed text, pictures of the screen and results, and proposes the next step
while the person is still speaking. It decides nothing about safety: the core on the person's computer does that.

**You do not have to install it to use Maximus.** The Mac app brings this server and [runs it itself](../mac/README.md#the-server-inside-the-app).
This page is for people who change it, or run it somewhere else.

> **Status: early.** It has been used with a hosted model on one person's Mac. Its tests use made-up speech and models, and
> nobody has measured yet how well it does real tasks.

## Two loops

The part that turns words and pictures into steps exists twice:

| | Where | State |
|---|---|---|
| **The thin loop** | [`thin/`](src/maximus_server/thin) | The usual one. It carries out what the model writes, looks at a fresh picture and asks again. A reviewer decides when a request is done. Something else that you ask for puts the open task aside, and you can go back to it |
| The old loop | [`session.py`](src/maximus_server/session.py) and what it builds on | `MAXIMUS_LOOP=old` brings it back. It stays until [both have been compared on real tasks](bench/realtasks/README.md) |

They share the door, the messages, the hearing, the models and the rules about a "no". Where this page says how the live loop
decides, it means the old one, unless it names the thin loop.

## Try it without a GPU

You need Python 3.11 or newer.

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/maximus-server --demo
```

The server then waits at `ws://127.0.0.1:8765/agent`, which only this computer can reach. With `--demo`, a stand-in points at the middle of the screen and
shows what it heard. It never clicks or types.

To test another part of Maximus against this server, choose the answers yourself. This needs no GPU either:

```python
import semafore as sf

from maximus_server.app import build_agent
from maximus_server.models.scripted import ScriptedModel

steps = ScriptedModel(['click 500 300 button "Bar"\ndone "It is a bar chart now."'])
agent = build_agent(steps, check_model=ScriptedModel(then="yes a1\nyes goal"))
sf.run(agent, port=8765)
```

With a real model at a hosted service, still without a GPU: [`try-hosted.sh`](try-hosted.sh), which
[SELF_HOSTING.md](SELF_HOSTING.md#a-hosted-model) explains. Your screen then goes to that service.

To use a real model and to run it for yourself, read [SELF_HOSTING.md](SELF_HOSTING.md).

## Speech from the microphone

Words can come from the device, as `maximus.words`. Or the server listens to the microphone itself. For that it needs a
speech recogniser that you run: [Nemotron on a Mac](#on-a-mac), which the server starts itself, or any other one with an
address in `MAXIMUS_SPEECH_URL`. [SELF_HOSTING.md](SELF_HOSTING.md#speech-from-the-microphone) says how. Without one,
`maximus.ready` tells the app that there is no voice.

**Live words need a newer semafore than the released 0.1.1.** With 0.1.1 the server starts without voice, and its log
says why.

### On a Mac

NVIDIA's [Nemotron](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b) writes English down while a person
speaks. On a Mac with Apple silicon it runs beside the server. It costs nothing, and no sound leaves the Mac. One command
gets everything and starts the server with voice:

```bash
MAXIMUS_SEMAFORE=/path/to/semafore-0.2.0-cp311-abi3-macosx_11_0_arm64.whl ./voice-on-mac.sh --demo
```

In place of `--demo`, it takes a script of yours that starts the server with `$PYTHON`: `./voice-on-mac.sh ./my-start.sh`.

- **The first time, it downloads two files** into `~/.local/share/maximus/voice`, and compares them with the checksums that
  their makers published: the model from Hugging Face (700 MB, NVIDIA Open Model License) and
  [NeMo-Speech.cpp](https://github.com/NVIDIA/NeMo-Speech.cpp) 0.4.0, which runs it, from GitHub (7 MB, Apache-2.0).
- **It needs** Python 3.11 and a file with a newer semafore. In the source of semafore, `maturin build --release` in
  `python/` makes one. It is needed the first time only. If something for the voice is missing, the server starts without it
  and says why.
- **Typing does not wait for the recogniser.** It starts beside the server, and what a person says meanwhile is heard once
  it is there. If it cannot start, the server says why and goes on trying. Until then, people are told to type.
- **The recogniser ends with the server,** also if that is killed. If it ends by itself, or leaves two sentences in a row
  without an answer, it is started again. It listens on this computer only, and asks for a key that is new each time.
- **The server only believes its own recogniser.** NeMo-Speech.cpp shares its port, so another program of the same person
  could listen there too, get the sound and make up words. So for each sentence, the server checks that the program that it
  has started has the other end of the connection. Before that, no sound goes out and no word counts. Another program that
  has it, refuses the connection or hangs up may have seen the key, so the recogniser is started again with a new key and on
  another port. Each start is checked before anybody speaks. While the check fails, people are told to type. This works on
  macOS and Linux. Elsewhere, `MAXIMUS_SPEECH_PROGRAM` hears nothing.
- **The log `maximus.speed` has the time to the finished text,** from the end of the sound and from the last word. The
  second one includes the silence that ends the speech.

#### Every sentence is heard twice

Nemotron writes while a person speaks, so it cannot wait to see what a word was. When the sentence has ended, a second
model hears all of it again, and its text takes the place of the first one before it counts. `MAXIMUS_VOICE` chooses it:

| `MAXIMUS_VOICE` | Hears the whole sentence | Download |
|---|---|---|
| `nemotron-twice`, until `nano` is there | Nemotron once more, with everything in view | none |
| `nano`, as soon as its files are there | [Cohere Transcribe 2.0 Nano](https://huggingface.co/ggml-org/cohere-transcribe-2.0-nano-GGUF), Apache-2.0 | 491 MB |
| `parakeet` | [Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3), CC-BY-4.0 | 714 MB |
| `qwen` | [Qwen3-ASR 1.7B](https://huggingface.co/ggml-org/Qwen3-ASR-1.7B-GGUF), Apache-2.0. It knows the words in `words.txt` | 2539 MB |
| `nemotron` | nobody, as before | none |

```bash
./voice-on-mac/get.sh          # what there is, how large it is and where it comes from
./voice-on-mac/get.sh nano     # gets it, and compares it with the checksums of its makers
```

**Compare them on your own voice** before you believe a table. [`bench/hearing`](bench/README.md#your-own-voice) does that.
**Only `nemotron-twice` has been run.** The others are set up from the pages and the source of their makers.

- **The end comes a little later.** The second model starts when the sound ends, next to the last work of the first one. With
  `nemotron-twice` this took 20 to 170 ms more. If the second text is not there 900 ms after the first (1500 ms for `qwen`,
  or `MAXIMUS_SPEECH_SECOND_MS`), the first one counts, and the log says so. It never holds a word.
- **A "don't" cannot get lost on the way.** If the second text lacks a word that stops or limits, the first text counts. If
  each has one that the other lacks, neither counts, and the person is asked to say it again:
  [`careful.py`](src/maximus_server/recognisers/careful.py). Nothing is made up where the first model heard no word.
- **Numbers as digits:** `./voice-on-mac/get.sh numbers` gets the rules of NeMo-Speech.cpp for that (2 MB). Not tried yet.
- **The app has to send its sound to this server.** With speech on the Mac turned on, it uses its own Nemotron, and nothing
  of this is used.

Measured on a Mac with an M2 Pro and 16 GB, macOS 26.2, with NeMo-Speech.cpp 0.4.0 on the graphics chip and semafore 0.2.0
built from source. Other programs kept the Mac busy. The voices are [made up](bench/README.md#hearing). **No real voice, no
real microphone and no real action model were measured.**

| Through the whole server, with a sentence of 2.4 s, 10 times | Median | Lowest and highest |
|---|---|---|
| First sound to the first word on the device | 0.45 s | 0.44 to 0.95 s, the first time after the start |
| First sound to the first step, with a script as the model | 0.61 s | 0.60 to 1.00 s |
| Last sound to the final text. semafore waits half a second to see whether the person goes on | 0.64 s | 0.63 to 0.67 s |

| The recogniser alone, with the bench's 29 English sentences and 6 stretches without speech, once | |
|---|---|
| End of a word to the word shown | median 0.21 s, 95% within 0.70 s |
| Wrong words | 0.7%, and 3.2% with hiss or typing behind the voice |
| Lost words that turn the meaning round | 3 of 25: all are the same sentence, see below |
| Words made up in silence, hiss, typing, a hum or music | none |
| Memory, and the processor while it listens | about 420 MB, and 3% of one core. The graphics chip was not measured |

**It got one sentence wrong each time:** "make it a pie chart, no, a bar chart" became "nah, a bar chart" or "you know, a bar
chart". Every "don't", "never", "except" and "no wait" was right. The tables are from before a sentence was heard twice.

`voice-on-mac/measure.py` repeats the first table with a sound file of yours.

### Other recognisers

There are two clients: one for a streaming model behind vLLM's `/v1/realtime`, and one for NeMo-Speech.cpp. A program on this
computer with one of these two protocols can also be started by the server: `MAXIMUS_SPEECH_PROGRAM` names it, and
[`beside.py`](src/maximus_server/recognisers/beside.py) says what it is told. To add another provider, write a class with a
name, a sample rate and one method, `hear`, and add it to `PROVIDERS` in
[`recognisers/`](src/maximus_server/recognisers/__init__.py). In your own program, any
`sf.models.StreamingTranscriber` works too:

```python
from maximus_server.speech import LiveSpeech

agent = build_agent(model, speech=LiveSpeech(my_transcriber))
```

**CI does not test live speech yet,** because it runs with 0.1.1: the tests for it are skipped there, and each run says
so. Once a newer semafore is out, CI fails until it is used.

With 0.1.1, `FinishedSpeech` gives the text of a sentence once the person has stopped speaking. Nothing starts early then.

Sound can stop in the middle of a sentence, for example when the connection is lost. If the
recogniser vouches for every word on both sides of a `gap`, both parts are one sentence. Otherwise nobody knows what was
said in between, so the server asks the person to say it again, and nothing is done until then. Words that come before that
question, or sooner than three seconds after it, may be the rest of the sentence: "do not", a gap, "delete the files".
Nothing is done with them either, and the server asks once more. Later ones count as the answer, and as a request of their
own: the model is given only those, and no word from before the cut. Whoever repeats the whole sentence at once is heard,
too: if the words begin with everything that is known of it, and that is at least three words, they are no rest of it. Any
other quick answer has to be said twice.
Timing alone cannot tell an answer from somebody who simply goes on, so the question on the device before a risky step
matters here too.

A "do not" at the very end of the words that were cut off is kept for the next spoken words, even after Stop, "never mind" or
`clear_memory`. If those were for somebody else, it is kept once more. No other word outlives `clear_memory`.

## How it works

```
words, typed text ----> hearing ---+
pointer, pictures ----> seeing ----+--> briefing --> action model --> lines --> gate --> device
results ------------------------- -+                                                      |
                                   +<------------ check: before and after <----------------+
```

| Part | Its job |
|---|---|
| [`app.py`](src/maximus_server/app.py) | Connects sessions to [semafore-sdk](https://github.com/semafore-inc/semafore-sdk) and continues them after a lost connection |
| [`door.py`](src/maximus_server/door.py) | Lets in only those who know the token |
| [`guests.py`](src/maximus_server/guests.py) | The secret names of the sessions that came in through the door. No others are served |
| [`way_out.py`](src/maximus_server/way_out.py) | The one place that every step and every task message passes before it is sent |
| [`session.py`](src/maximus_server/session.py), [`work.py`](src/maximus_server/work.py), [`state.py`](src/maximus_server/state.py) | The live loop, and what it remembers |
| [`proof.py`](src/maximus_server/proof.py) | What a result means, when to check, and how a request ends |
| [`hearing.py`](src/maximus_server/hearing.py) | Tells more detail from a correction, giving up and side conversation |
| [`asking.py`](src/maximus_server/asking.py), [`noises.py`](src/maximus_server/noises.py) | Whether words ask for something by themselves, and which sounds are known to be none |
| [`seeing.py`](src/maximus_server/seeing.py) | Matches "this one" to the picture and the pointer at the moment the word was spoken |
| [`controls.py`](src/maximus_server/controls.py) | How the model reads the names of the controls in a picture, which are text from the screen |
| [`feed.py`](src/maximus_server/feed.py) | The live view: what the device shows, telling it that its pictures arrive, and deleting them in time |
| [`reading.py`](src/maximus_server/reading.py) | Has the model server read the newest picture before words come |
| [`watching.py`](src/maximus_server/watching.py) | Waits for something on the screen, as in "tell me when the download is finished" |
| [`traffic.py`](src/maximus_server/traffic.py) | Lets people who have just spoken go before those who only wait |
| [`leftovers.py`](src/maximus_server/leftovers.py) | Tells speech from before a Stop, whose words can come after it |
| [`pictures.py`](src/maximus_server/pictures.py) | Puts pictures together of which the device sends only the changed areas. Needs a newer semafore than 0.1.1 |
| [`asks.py`](src/maximus_server/asks.py), [`announcer.py`](src/maximus_server/announcer.py) | Answer every numbered request in time |
| [`briefing.py`](src/maximus_server/briefing.py), [`conversation.py`](src/maximus_server/conversation.py) | Tell the model only what is new, and never change what it was told |
| [`lines.py`](src/maximus_server/lines.py) | Reads the model's answer. See [LINE_FORMAT.md](LINE_FORMAT.md) |
| [`gate.py`](src/maximus_server/gate.py), [`rules.py`](src/maximus_server/rules.py), [`refusals.py`](src/maximus_server/refusals.py), [`phrases.py`](src/maximus_server/phrases.py) | Hold back or block a proposal, such as closing a window after "don't close it" |
| [`guiding.py`](src/maximus_server/guiding.py), [`unsaid.py`](src/maximus_server/unsaid.py) | Do it, show it, lead through it or watch: hold every step to what the person wants, and send none while nobody has said which. See [LINE_FORMAT.md](LINE_FORMAT.md#the-mode-of-a-request) |
| [`intent.py`](src/maximus_server/intent.py), [`drafts.py`](src/maximus_server/drafts.py), [`corrected.py`](src/maximus_server/corrected.py), [`onscreen.py`](src/maximus_server/onscreen.py) | Weighs a step against the request before it is sent: a draft that would be sent, text on the screen, another app, recipient or file, something just corrected. See [safety](../docs/safety.md#does-the-step-fit-the-request) |
| [`holding.py`](src/maximus_server/holding.py) | Keeps steps back: until a sentence is over, or until the model has seen a newer picture |
| [`harmless.py`](src/maximus_server/harmless.py), [`clear.py`](src/maximus_server/clear.py) | Which steps may start while the person still speaks, and when a part of a sentence is over |
| [`changes.py`](src/maximus_server/changes.py) | Whether the screen has changed since the model saw it, near a step or as a whole |
| [`checker.py`](src/maximus_server/checker.py) | Compares the screen before and after, also when no step ran. Only a line with the exact label of a question counts |
| [`tidying.py`](src/maximus_server/tidying.py), [`shorten.py`](src/maximus_server/shorten.py) | Keep the conversation with the model short |
| [`stuck.py`](src/maximus_server/stuck.py) | What happens if steps do not work: another way, one question, then the end. Also the log of the steps |
| [`trying.py`](src/maximus_server/trying.py) | Which steps wore out, what they really hit, and how far it got |
| [`models/`](src/maximus_server/models) | The model interface, a client for vLLM, one for a hosted model, and a scripted model |
| [`spending.py`](src/maximus_server/spending.py) | What a hosted model may cost, in a day and in a session |
| [`speed.py`](src/maximus_server/speed.py) | How long each request waits for its first token and its first step. Numbers only |
| [`unsettled.py`](src/maximus_server/unsettled.py) | Holds a step that may have run beyond the end of a request that failed |
| [`waits.py`](src/maximus_server/waits.py), [`waiting.py`](src/maximus_server/waiting.py) | Where the person waited: from the last word to the first step, from the screen to the next one, and what each wait went into. Numbers only, in the log `maximus.waits` |
| [`recognisers/`](src/maximus_server/recognisers) | The interface for a speech recogniser that you run, clients for vLLM and NeMo-Speech.cpp, the start of one beside the server, and a second one that hears the whole sentence |
| [`speech.py`](src/maximus_server/speech.py), [`joining.py`](src/maximus_server/joining.py) | The interface for speech to text, and one sentence made from its pieces |
| [`newer.py`](src/maximus_server/newer.py) | What only a newer semafore than 0.1.1 can do |
| [`bench/`](bench) | [Compares action models](bench/README.md) |

Messages between the server and the device follow the [contract](../contract/README.md).

### Choices worth knowing

- **Fast rules first, then the model.** Simple rules see every partial word, so "no, a bar chart" stops old work at once.
  The model has the last word on meaning, but not on a "don't": see the next two points.
- **Words that may stop or limit the work hold every step.** "Wait", "please stop", "only the first one" or "don't" hold
  what is being written and what is waiting, from the first partial word on. Only the model that has read them, or what
  the person says next, lets it go on. No timer does, and no list of side-talk phrases. The word list may only add
  caution.
- **Only the person takes back a "no".** After a refusal on the device, or a "don't", the model cannot propose that
  step again, whatever it answers. The person has to name the step again, or say yes to a question about it. A yes to
  another question does not count, and neither do words that were for somebody else. "Should I try again?" names no step,
  so a yes to it is about the one that was just turned down, or that may have run, and only if no other went out since.
  That "no" also counts in later
  requests, until the person asks for it or uses `clear_memory`. A plain "no" refuses what the question offered, "don't
  press the blue button" refuses that button, and what was given up with "never mind" or Stop has to be asked for
  again. A key such as Return is free again in the next request. The quick rules for this read English word by word.
  They block too much rather than too little, and are only a backstop behind the model and the question on the device.
- **The device alone decides which step needs a yes.** It reads the real control, and its rules do not depend on the
  language. The server has no list of its own for that, and does not ask in its place.
- **Only what should change nothing starts before the sentence is over:** opening an app, scrolling, putting the caret
  into a field, choosing a row or a tab, opening a menu. The kind of step and the kind of control decide that, never what
  the control is called, so it holds in every language. Buttons, links, menu items, typing and keys wait for the end. The
  model says what kind a control is, and may be wrong. The device knows the real one and judges the step again.
- **A switch starts once its part of the sentence is over.** A checkbox, a radio button or a switch is taken back with
  one more click. In "turn on dark mode, and then open the …" it need not wait for the rest. The model says when a part
  is over: it is shown the step again with the words that came since, and has to name it again after at least two more.
  Newer words that it has not read hold the step only if they may stop or change the work
  ([`clear.py`](src/maximus_server/clear.py)). In plain English the first answer is enough if the words say it: the
  control was named, and all that follows are orders of their own, such as "and open the notes". Whatever else follows,
  such as "and sounds for Slack", waits for the model ([`parts.py`](src/maximus_server/parts.py)).
- **So does a plain button that its counterpart undoes,** such as "Larger", "Bold" or "Zoom In". Every word of its name
  must be on a short English list, the control in the picture must be a button of that name, and no word may be on the
  list of words that send, buy, delete, submit, confirm or close. That list is checked whatever the model says. Any
  other button waits for the end, because nobody here knows what it does
  ([`harmless.py`](src/maximus_server/harmless.py)).
- **The end of a sentence does not always break an answer off.** If the model was asked about "open the settings", and
  the sentence ends with "and turn on dark mode", a step that only opens the settings still goes out. So does any step
  if the end is only a "please", and a switch or a plain button whose part was over. Everything else comes from the
  answer to the whole sentence.
- **A step that waits is kept ready.** Each new picture is compared with it. If the whole page moved, a step that one
  click undoes goes to the new place. If the control is gone, or a text was meant for another screen, the model looks
  while the person still speaks, once ([`prepared.py`](src/maximus_server/prepared.py)).
- **Every step is issued, executed, confirmed, uncertain, or it did nothing,** and each kind expects its effect: one
  more of something after "Add row", the keyboard elsewhere after Tab, a text in its field, an open menu, another view.
  One more of a step that would do it twice (an add, a switch, a text, a key, anything that sends) waits while the last
  one is uncertain. The check looks again, and if it cannot tell, the person decides
  ([`effects.py`](src/maximus_server/effects.py)).
- **The same step is not sent a third time after the device turned it down twice for the same reason,** whatever was
  clicked or said in between. The model hears what failed, and if it insists the person is asked.
- **The work goes on while the person speaks.** More words alone stop nothing. Words that may limit or change the request,
  such as "but not" or "wait", hold every step until the model has read them. After a "no, wait" or a "don't", a step that
  the device cannot have begun is taken back at once. A text that is being typed goes on. If the step had run all the
  same, the person hears that. That first look goes by a list of English words. Once the person has finished, the model
  reads whatever is new before any other step goes out, in every language.
  Only an "um" or a cough does not count.
- **Text and keys are for the screen that the model saw.** They go to whatever has the focus. If the screen changed while
  the model was writing, they are held once, and the model gets the newest picture. A click with a label never waits for
  that, since the device compares the label with the real control. After a click, a shortcut or Return in the same
  answer, a key needs a new look too, because nobody knows yet what has opened. Return right after a text does not, nor
  does a key that only moves the caret or selects, or the same key once more.
  Where the device sends only the areas that changed, a clock or a blinking caret does not count.
- **A step that cannot be taken back runs once.** The device says in `serious` whether the real control sends, pays,
  publishes or deletes for good. After that, no picture lets the step out again, however long its effect takes. The
  model looks once more, and then the person is asked. Only their clear yes, or their own new request, lets it out,
  once. It has to come after the question. The yes to the card for the first time is none. A model that reads nothing
  but their words decides on that, in every language, so "um", half a sentence and "no, leave it" are no yes. Return
  after a serious click counts as the same step. Another text makes it a new one, but not the same form filled in
  again. So does another control once the check has seen the first one work, or one of the same name that came up after
  it, as in a dialog that asks once more. For that, the names of the controls have to be known, and all others have to
  be where they were. That happens once after a step, so a list that grows does not go on for ever. For an app that
  does not send `serious`, words such as "Send" on the control have to do. If a result got lost with the connection,
  the step counts as serious. If the result still comes and says that it was not, an open question goes away and the
  work goes on.
- **A step that may have run stays held when its request fails.** The next request may go on with the failed one: Continue,
  Show me where or Try again in the app, the same words again, or just "go on". Then a step without a known end does not go
  out until the person says yes to a question about it, and neither does one that sends, pays or deletes and that no check has
  confirmed. A result that comes late and says that the step did nothing frees it. So does the end of a request about
  something else, Stop during the next one, and `clear_memory`. How to tell that a request goes on goes by the app's own
  words and a few English ones. Whoever asks for it in other words asks for it anew
  ([`unsettled.py`](src/maximus_server/unsettled.py)).
- **Any other step goes out as often as the task needs, if the one before had an effect.** Three buttons "Remove" are three
  steps, because they are in three places. "+" may be clicked ten times, each time as soon as the last one shows, and
  nobody is asked. What counts is the picture that the model saw when it wrote the step again. If the effect came later,
  the model gets the newer picture first. A clock or a film that moves is no effect: a click has to show close to it or
  change much, and a key has no place, so the check has to see it. Without either, the step goes out again after
  3 seconds. After two that changed nothing the model has to look, and then the person is asked, once for a request.
  What they answer is read in the same way. After a no, the step stays out.
- **Several keys in one answer are on purpose**, and so is a button with other steps in between, as in "5 + 5 =". The same
  click twice in a row may be a slip, so the model has to look after the first one.
- **The model hears that a step is done together with a picture of it.** Without one, it cannot know whether the
  step worked. So also new words wait for that picture, but 0.6 seconds at most; then the model is told that nothing shows
  the step yet. After several steps in one answer, an early picture may show only the first ones, so it waits until as
  many pictures brought a change. If it wrote steps again that were still under way, it waits up to 3 seconds, and new words do not.
- **A button that moved is still the same button.** If a banner pushes the page down, the names of the controls in both
  pictures tell it from a second one of that name. It is not pressed again until its effect shows, the check says that it
  worked, or 3 seconds have passed. Without the names, it counts as another button.
- **The model hears what is really there.** If a name or a place did not fit, it hears the real name of the control, as
  quoted text and at most 80 characters of it. It also hears if a step ran but hit something else, or if a text had no
  field to go to. If the device cannot tell whether a text went into the right field (`field_unknown`), the check looks
  where it is, and Return and other steps for the keyboard that are not out yet wait for a picture of it. If the
  device holds such a key back itself, that is no failed try.
  As long as the screen is unchanged at a place, no other name for it goes out, except the real one.
- **A spot that changed is no failed try.** If the device turns a click back with `screen_moved`, the model looks at the new
  picture and decides again. It counts only from the third in a row on, with no step done in between, so that a film
  cannot keep it going for ever.
- **A step that led nowhere twice at the same place is not sent a third time.** The model has to choose another way, unless
  another step opened something in between or the person has spoken since.
- **The model hears if the screen looks the same 3 seconds after a step**, since "done" only says that the step ran. The
  same step, or a click at the same place, then does not go out again, and the model has to take another way. Sooner it
  hears nothing, because a slow program would then do the same thing twice. Only for a step that may have sent something
  it hears at once not to send it again, and that never counts as a step that failed. All this needs a picture
  that is exactly as before, so a clock or a blinking caret hides it. A shortcut, a click into a field and an app that is
  opened may work without showing it, so nothing is said about them. If something moved on the screen before the step and
  stands still after it, the model hears that this may be what the step did, as with "Stop".
- **A click that changed nothing may aim anew.** If no picture shows a change 3 seconds after it, the same control may
  be clicked at another place, four times in all.
- **After two answers in a row that missed, the model makes a new plan.** It does not matter why they missed: a wrong name,
  a click that did nothing, a text without a field. The same happens if it insists on a step that led nowhere. It
  gets the request, a list of what failed and the newest
  picture, and is told to put right first what its steps changed and nobody asked for. This takes the place of the next
  question to the model, so it costs no extra one. There are three new plans for a request at most, and another one only
  if a step has done something since the last.
- **Then the person is asked once** whether to try something else. If that does not help either, the request ends, and the
  reply says how far it got and what was in the way.
- **A request that the model cannot begin leads to one question** and not to its end.
- **The app is not opened a third time.** If it had to be opened again because the person uses another one, they are asked
  whether to go on.
- **There is one limit on questions to the model.** After 60 without new words, checks included, the person is asked
  whether to go on. A long watch spreads its questions so that they last.
- **Where the words do not settle it, the model decides, with a second look.** In "don't save, just close it", "save" is
  refused, but "close" may be wanted. The first such step is held, the model is told to read the words again, and only
  what it writes again in its next answer is sent. "Don't open it and delete it" refuses both.
- **Half a sentence never becomes a whole one.** If the end does not come, because of a lost connection, a gap, silence or
  an empty end, the server asks for it again. That request gets only `asking` or `failed`, and earlier work gets no step
  either until the person has finished saying something new that itself asks for something: at least two words that are not
  fillers, or one from a short list of commands, such as "undo". For writing without spaces, the length counts. Nobody can
  list every noise, so everything else keeps the hold, in any language: "Ähm", "yes", "thanks", a name, or what
  recognisers make up in a silence. The server then says once more that it did not hear all of it. The price is that a
  short answer sometimes has to be said again as a sentence. What follows "don't" or "stop" asks for nothing either, so
  "stop sharing" waits too, while "click stop sharing" does not. Words that may stop the work still count at once. One place
  checks this for everything that is sent. What an unfinished sentence named, such as deleting, has to be asked for again.
- **Half a text is not completed twice.** While no picture is newer than the end of the typing, new words wait for one, for up
  to a second. A new answer that begins with a `type` into the same field is not sent before a picture shows the last one, for up
  to three seconds, and nor is what follows it. In one answer, the model may type into a field as often as it likes.
- **Nobody answers "Please say it again".** After 30 seconds, a request that was only that sentence ends as `failed`, so that the
  screen is not sent any longer. Never earlier. A request that was heard to its end before goes on waiting.
- **The device can say itself that a sentence was cut**, with `cut` in `maximus.words`. Nothing starts because of these
  words, and the person is asked for the rest.
- **A sentence that was cut never becomes a request again.** Once new words let the work go on, they are all that the model
  is given. The cut sentence is taken out of what it knows, with all that it made of it. The same holds once the question
  has run out, and after "never mind" or Stop. The model is only told that an earlier sentence was lost, and that nothing may
  be done because of it. What was really done stays. So it does no harm if words that say no in a language without a list let
  the work go on: "ne fais pas ça" has nothing before it that could be carried out. "And click General" has to be said again
  in full, too. Only if the device itself sends the rest of the same utterance is the sentence whole after all.
- **Side talk covers only what the model has read.** If the sentence goes on, or gets a "wait", it is read again as a
  whole.
- **Some steps wait for the end of the sentence,** such as sending, closing or deleting, and everything that presses
  Return or Space.
- **A step is never repeated on a guess.** If it may have run, the server looks at a newer picture first. If that does not
  help, the person can say "again". The same click twice in one answer is sent once, and the model has to look before the
  second one.
- **Words without an open number start nothing.** The device would refuse what comes of them, for example when a sentence
  goes on after Stop. The server asks the person to say it again.
- **The person need not wait for the check.** If every step ran and the screen changed, what was done is shown at once:
  `I clicked "Save". I am checking whether that worked.` The reply of the model is a claim, so it comes after the check.
  If that says no, the person hears it, and the work goes on. After a step that may have sent something, nothing is said
  before the check. Single steps are checked only if one may not have run, or if the model wants to repeat it.
- **The last check also sees apps that were left.** If a step opened another app, the check gets one more picture: what
  the app before it showed last, for two apps at most. It is the only proof of what was done there. An app that was
  changed by a click in the Dock or a shortcut is not noticed.
- **`done` needs proof.** It is sent only after the person has finished, and only when a picture taken after the last
  step shows it. Pictures that were on their way before the step ended do not count. If no step ran, the check looks at
  the screen as it was and as it is now, and at what the person was told. If a step of that answer was not sent, or a
  newer one was, its `done` does not count. Copying and the like change nothing on the
  screen. The request then ends once, and the reply names the step and says that the screen shows no change, or that no newer picture came. Such a step
  is not sent a second time. If the check cannot confirm it, or does not answer, the request ends as
  `failed`.
- **New speech gets `listening` at once,** before its first word, the model or a picture. After a silence the device shows
  no screen until the server has said something. It claims nothing: words are not shown, and can still be `ignored`, as a
  noise is. Words whose end was lost get
  none.
- **No text holds up the others.** All sessions share one event loop, so what is said is read in a time that grows with
  its length only: a few milliseconds for 300 words. A request may have 16,000 characters. With more it ends as `failed`
  and says so, because leaving out a part could leave out a "don't".
- **Nobody waits for ever.** A finished request gets an answer within seconds, even if the model is slow or unsure. If the
  model breaks or falls silent, the request ends as `failed`. While
  a request is open, the server says every 15 seconds that it is still there.

- **Pictures alone start nothing.** In the live view the screen also comes while nobody asks for anything, for as long as
  the device likes. The server then says only which picture it has seen, every 3 seconds, and asks no model.
- **A pause ends the work.** The device closes the request when the person pauses or the screen is locked. So does the
  server. What is asked meanwhile begins with a new picture.

- **The newest picture can be read before the words come.** This is off, because it sends pictures to the model that
  nobody has asked about, and a hosted model takes money for each. With a model server of your own,
  `MAXIMUS_READ_AHEAD=yes` switches it on. In the live view, the model server then gets the picture as soon as somebody
  begins to speak, and for two minutes after that at most once a second, if it changed. A question about it then has only
  the words to read. Nothing is read while a question is open, and no check runs beside one: steps are checked when the
  model is not asked anything, at the latest before `done`. So a step that did not work can be noticed later than without
  it. The gain has not been measured on a GPU yet.
- **A step that does not seem to belong to the request is held or doubted by rules, and a model can judge it.** The rules
  read the person's words and the step, take no time, and hold a step only where the words are reason enough. The other
  doubts are only counted: `intent_flagged` in the log. `MAXIMUS_ASK_ABOUT_INTENT=yes` has the checking model judge every
  step with a doubt before it is sent, and its answer counts. That is off by default. It costs one question for each
  doubt, and that step waits for it, for up to 8 seconds. A step without a doubt costs no question either way.
- **The conversation stays short.** Everything in it costs time with each question, and pictures most of all. So a
  question holds the newest picture, one before it, and at most two older ones: what the person pointed at, and what a
  step was planned on whose effect no picture shows yet. The others are taken away together, at every second picture or
  so. The words around them stay, with the names of some controls that were there. In between, each question goes on from
  the last one without any change, because a model server knows only an unchanged start again.
  After 12 answers a shorter conversation begins, with what was done so far in words, one line for each older request,
  what the model wrote down with `remember`, and the newest picture. With `MAXIMUS_READ_AHEAD=yes` old text costs
  little, so it may hold up to 12 pictures. The numbers are in `Options` in [`runtime.py`](src/maximus_server/runtime.py),
  where it also says how it was before. `python -m bench.questions` shows what each question holds.
- **The log says how large each question was.** For each answer it has the time to the first token, the tokens that were
  read, how many of them the model server knew already, how many pictures were sent and how many KB. It holds no words
  and nothing of the screen.
- **An empty answer is a fault, not "done" and not "wait".** The model is asked again, and after three faults in a row the
  person is told.
- **A model that hangs does not hold up the person.** If it has not answered at all for 8 seconds, new words end the wait,
  and it is asked again with them.

- **"Tell me when the download is finished" stays open.** This works in the live view only. The model says what it waits
  for, and the bar shows it. The model is asked again only when the screen has changed. The first 20 questions come soon
  after a change, because most things that somebody waits for happen within seconds: after 0.2 seconds, and more slowly,
  up to 2 seconds, while something goes on turning or counting. Once the screen rests, the next question comes at once.
  After those 20 it is asked at most every 2 seconds (10 at a hosted model), and more and more seldom, down to every 10
  seconds (30 at a hosted model). After a quiet time, a change is looked at soon again. Between two questions it also
  gets a picture or two from in between, so a notice that stays for 4 seconds is seen. People who have just spoken go
  first, for up to 10 seconds, but a question that is already running is not interrupted for another person. After 30
  minutes the server says that it has stopped. `MAXIMUS_WATCH_MINUTES` changes that.
- **Waiting gives no permission.** "When it is done, open it" acts afterwards under the same rules as always. It goes on
  watching while the person uses the computer, but sends no step until they rest. New words, Stop, a pause and a locked
  screen end or change it. A sentence that was cut off or that the model does not understand is never watched for.
- **What is gone when the check looks cannot be proven.** If the model saw a notice that has vanished since, the check
  before `done` may not confirm it, and the server goes on watching.

### What it does not do yet

- **An exact "this one" with speech from the microphone.** semafore counts the time of a word from the start of the sound.
  The server ties that to the clock of the pictures and the pointer by when both arrive, so a slow connection moves it. When
  a word began is an estimate too: NeMo-Speech.cpp tells about when it ended. vLLM tells no times, so there "this one" is
  left to the model.
- **Real voices, and a speech model behind vLLM.** Nemotron has only heard made-up voices. The client for vLLM was written
  from the source of vLLM 0.35.0 and tested against a made-up server that follows it.
- **Telling who said "stop".** Whoever says nothing but "stop" ends the work, also another person or a television. That is
  the safe mistake, and a Mac that recognises speech itself stops at once, before the server knows. No rule was found
  under which the person's own "stop" always counts and another's does not:

  | What could tell | Known today | Why it is not enough |
  |---|---|---|
  | How loud it is, against the person's own level | Whoever recognises the speech has the sound, and only compares it with the room | A person who leans back or says it softly is no louder than a television |
  | Where it comes from | No. The Mac app turns all microphones into one channel | The person moves, and a call or a television can stand in the same direction |
  | Whether that voice was in the middle of a sentence | When each word began, but not whose it was | The person says "stop" right after their own words, or into somebody else's sentence |
  | Whose voice it is | No. It needs a sample of the person's voice | One short word is little to go by, and some of the person's own would be turned down |

  Two things would help without a risk, and both need the device. It can take the sound that the computer itself plays out
  of the microphone's (the echo cancelling of macOS), so that a film on the same Mac is never heard. For other voices it can
  send with each utterance how sure it is that this was the person, from the sound of their voice, their level and the
  direction. That must never keep a "stop" from stopping everything at once. It may only decide what follows: today the
  request is given up, and with a doubt the server could ask "I stopped. Shall I go on?", so that a yes is enough. Without
  the field, or with a middling value, it stays as it is today.
- **Other languages.** The quick rules know English only. In another language the model alone decides.
- **More than one picture a second with semafore 0.1.1.** It accepts no more, and no picture above 256 KiB. A newer one
  takes 4 a second, of 1 MiB at most. The device reads the limits when it connects.
- **Only the changed areas of a picture with semafore 0.1.1.** The device then sends whole pictures. A newer one also
  takes just the areas, and tells the device so when it connects. The model always gets the whole screen.
- **The lock files name semafore 0.1.1,** because no newer one is released. So CI, the image and every build from them
  run with one picture a second. [Which semafore runs](#which-semafore-runs) says how to see that, and what to do
  once a newer one is out.

## Privacy

Pictures, sound, words and typed text stay in memory. Nothing is written to disk, and logs hold only counts, times, kinds of steps and reasons:
never a text, a label or the name of an app.
`maximus.answers` has one line for each answer of the model: what kind it was, such as a step or "wait", how long it took, what
set it off, and how far the last step was. So a log shows which answers led to nothing.
`maximus.steps` has one for each step. If its result shows that the person was asked first, the line has their yes or no, and whether that
was about a serious name, a name that nobody could read, a key, a text, a drag, an app or something else.
In the live view, a picture is deleted after ten seconds, except for these. They too are only in memory:

- The newest one, for as long as nothing on the screen changes, because no other comes.
- Those that the model was shown for a request, until that request ends, so that it can compare before and after. If
  nobody answers its question, that request ends after two minutes, and its pictures go with it. A "yes" after that
  is no answer any more.
- While it watches for something, which can take 30 minutes, only the one from the start, and the newest few.

Every picture is deleted at once at `clear_memory`, when the device says that the screen is off, and when the connection
ends. The names of the controls in it go with it. semafore itself keeps the last picture of an open connection, and the last
list of names. The model gets pictures only for a request, unless `MAXIMUS_READ_AHEAD=yes` is set. A model server may
keep them longer in a cache in its memory.
The thin loop remembers the last five requests of a session: what was asked, whether it was finished, what the person was
told last, and what the model noted. So "the same for June" means something. They are never written to disk, go to the
model with each question, and allow no step: that goes by the words of the request that is going on. They are gone when the
server stops.
`clear_memory` forgets the conversation at once. It keeps the person's lasting wishes, which the app sends from its
settings after every hello: they stand behind the rules in each prompt that decides what to do, are never logged or
written to disk, and only the app can change them. Sessions that lost their connection are kept for two minutes, 50 at
most. The model server is a separate program: [SELF_HOSTING.md](SELF_HOSTING.md) says how to keep it from logging what
it is sent.

## Work on it

```bash
.venv/bin/pip install --require-hashes -r requirements-dev.lock
.venv/bin/pip install --no-deps -e .
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy
.venv/bin/pytest -n 4 --cov
```

The tests in `tests/test_live_speech.py` that need a newer semafore are skipped with 0.1.1, and say so. With any other
release they fail instead. The last two in `tests/test_pictures.py` are skipped when semafore takes no changed areas.

`tests/test_random_sessions.py` plays two thousand made-up sessions with an erratic model and an erratic device, and checks
what must hold in all of them.

Most tests run on a clock that jumps ahead, so they are quick and give the same result every time. The ones in
`tests/test_end_to_end.py` use the real runtime over a real connection.

### Which semafore runs

The server says it in three places, so nobody has to guess:

- **In its log, once at the start:** `semafore 0.1.1: pictures 1 a second, of at most 256 KiB, always whole`. With the
  older one this is a warning.
- **In `maximus.ready`, as `runtime`,** for each connection. The Mac app writes it to its log:
  `log stream --predicate 'subsystem == "inc.semafore.maximus"'` shows `the server runs semafore ...` when it connects.
  This also works where nobody can read the log of the server.
- **With everything else that has a revision,** the server itself, the models and the speech recogniser: in one more
  line of the log, in `revisions` of `maximus.ready`, in the About section of the app's settings, and from
  `deploy/revisions.py` for a server of your own. See [which revisions run](deploy/README.md#which-revisions-run), which
  also says how a build gets the newer semafore today.
- **In the log `maximus.speed`, for each request, as `picture age`:** how long ago the newest picture had come when the
  model was asked. If there were several questions, it is the oldest. The line at the end of a session has the middle
  and the slowest.
- **In the log `maximus.answers`, for each request:** `a request (done) asked 18 questions, 11 used; not used: 2 broken
  off, 4 not sent, 1 wait`. Used means that the answer led to a step, an end, or words for the person. Looks at a
  watched screen are left out. The model is not asked while a step is still out, right after a click before the
  screen has stood still for 0.3 s (0.8 s at most), or while only something far from a click has moved (2 s at most):
  see [`steady.py`](src/maximus_server/steady.py).

All four lock files name the same semafore, and [`newer.py`](src/maximus_server/newer.py) says which one, as `LOCKED`,
and what a build from them gets, as `FROM_LOCKS`. `tests/test_which_runtime.py` fails if they differ. **0.1.1 is named
because it is the only release on the package index.** The newer one, 0.2.0, exists only as source: to try it, build a
file from it as [above](#on-a-mac) and install that into your environment. Once it is released, CI fails until the lock
files name it, and `NEWER` in the same file names the one that the server is written for. Then write them again as below, with `--upgrade-package semafore`, and the two in `deploy/`
([its README](deploy/README.md#tests) has the commands), and set `LOCKED` and `FROM_LOCKS` to what the tests then show.

After you change the dependencies in `pyproject.toml`, write both lock files again:

```bash
uv pip compile pyproject.toml --universal --generate-hashes --python-version 3.11 --no-header -o requirements.lock
```

```bash
uv pip compile pyproject.toml --extra dev --extra bench --universal --generate-hashes --python-version 3.11 --no-header -o requirements-dev.lock
```
