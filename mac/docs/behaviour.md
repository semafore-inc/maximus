# How the Mac app behaves

What the app does in detail, and why. [The app's README](../README.md) says how to build it, and [the main
README](../../README.md) how to use it.

- [Setup](#setup)
- [The live view](#the-live-view)
- [The microphone](#the-microphone)
- [Sound or words](#sound-or-words)
- [Answering a question](#answering-a-question)
- [The download for speech](#the-download-for-speech)
- [What goes where](#what-goes-where)
- [Words recognised on this Mac](#words-recognised-on-this-mac)
- [What Stop does](#what-stop-does)
- [Known limits](#known-limits)

## Setup

Setup opens the first time, and again from the Maximus menu under "Set up again...". It has four steps:

1. **Connect.** Where Maximus runs, and what goes there. "On this Mac" stands first: it asks for the model and the key, and the app then runs the server
   itself. The other choice is a server of your own. The page checks what you enter as Settings does, saves only with Continue, and says how the connection
   stands. Nothing is sent before that.
2. **Screen.** Screen Recording. Once it is allowed, the page shows what pointing looks like and asks when Maximus may look. Going on is the answer.
   Without the permission the question is not on the page, and comes once after setup instead.
3. **Control.** Accessibility. How to stop (Stop in the bar, Escape twice) stands above everything else there. Once it is allowed, one step can be shown:
   it is drawn inside the setup window, and no real input is sent.
4. **Voice.** The microphone and the download for speech, if wanted, and what a first request still lacks.

Hidden apps, the shortcut for the bar and the rest are in Settings. Password managers are still hidden from the first start.

**What setup says about data.** With the server in the app, setup knows the model and names the place where it runs. With a server of your own, requests, pictures and sound go from the Mac to that server. What the server does with them, only the server
knows: with a hosted model it sends requests and pictures on to that service (see [`server/deploy/PRIVACY.md`](../../server/deploy/PRIVACY.md)). So setup promises only what the Mac
does, names both cases, and repeats what the server in use said through `SetupHost.passedOn`, which the app fills from `hosted` in
`maximus.ready`. Once a server that says so is connected, the Connect page and the choice to look all the time name the service, as the bar
does. Before that, and for a server that sends no `hosted`, setup names both cases and never says that pictures stay at the server.

**Progress from the longer setup.** Setup had ten pages before. A saved page from then leads to a step of today: `screen` and `accessibility` stay,
`hiddenApps` and `view` lead to Screen, `firstTask` to Voice, and every page before the server was chosen leads to Connect.

It explains each permission before macOS asks, notices by itself when one
is given, and offers to open Maximus again where macOS needs that. It then comes back to the same page. If a permission that was given is refused
later, setup opens at that page the next time you come to it. Everything can be left out. `Sources/MaximusSetup` knows nothing about the rest of the app: it reaches it through the
protocol `SetupHost`, and the tests put a made-up one in its place.

**A permission of an older copy.** macOS ties each entry under Privacy & Security to the signature of one copy of the app. For a copy with another
signature, the entry stays in the list with its switch on, but does nothing, and turning it off and on does not help. If macOS allowed something before
and refuses it now, setup and the bar say so: if the switch is on already, select the app in the list, press the minus button, and allow it again. After
that the app is in no list until it asks macOS again, so the button in setup always asks first and then opens System Settings.

**What is missing is said at once.** Without a server, or without Screen Recording, a request is not sent. The bar says what is missing, has a button that
leads there, and keeps your words in the field. "Stop" and "Clear the drawings" always work.

Keys: Tab moves between everything, the space bar presses, Return continues, and Command+[ goes back.

## The live view

Maximus can see your screen all the time while it is open, and not only while it works on a request. The [contract](../../contract/README.md#the-live-view)
has the rules, and the core keeps them. This is what the app adds:

- **Your choice.** Setup asks on the page "When it looks". In a new installation "all the time" is ticked, but it counts only after you went on from that
  page and finished setup. If you used Maximus before, it asks once, with "only while it works on a request" ticked. Closing that window changes
  nothing. Settings has the same choice under Privacy.
- **Always visible.** While pictures may be sent, the bar says so, with the name of the server and a Pause button. With a server on this Mac it says that
  Maximus sees your screen, and that its server runs here. If the server says that it uses a hosted service (`hosted` in `maximus.ready`), the bar names it.
  An older server does not say that, and then the bar does not claim that the pictures stay on this Mac. A minimised bar leaves a small strip with the
  same words. "Hide Others" in another app does not take them away. If they are not on the screen for any other reason, no picture is taken.
- **Pause** also holds for requests, and stays when Maximus starts again. The menu bar and Command+P have it too. The button with which macOS
  ends screen recording counts as Pause.
- **If the pictures end by themselves**, as just after the Mac wakes or when a display is unplugged, the bar says so, and Maximus tries again after 1, 2 and 4
  seconds, but not while the screen is locked. After that it pauses until you press Continue.
- **Lock and sleep** end it at once, also when another person uses the Mac. It comes back by itself. The microphone pauses as well, with every
  server, and comes back by itself too. What you said just before is dropped, and what the
  server has to know, such as that you deleted its memory, goes out on the next connection.
- **How Maximus knows of a lock.** Apple [documents](https://developer.apple.com/forums/thread/850327) no notice for it, so `Away.swift` uses several ways,
  and each one is enough. macOS sends `com.apple.screenIsLocked`. Maximus asks to hear it at once, because macOS otherwise keeps such notices back from every app
  that is not the active one. Maximus also reads the state itself, every two seconds and before each picture, and does not use the picture if the screen is
  locked. The one documented way is that macOS seals protected data while the Mac is locked, though not on every Mac and perhaps a moment later. The
  screen saver, sleep and a change of user count as well. If the end of the screen saver is not told, it is over once the Mac is unlocked and you use the mouse
  or the keyboard. If macOS says nothing at all about the session, nothing is sent, and the bar says why. If macOS no longer says whether the screen is locked, Maximus writes that once to the system log:
  `log show --last 1h --predicate 'subsystem == "inc.semafore.maximus" && category == "screen"'`.
- **A still screen sends nothing.** Pictures leave no faster than you and the server want, 10 a second at most. The newest one is never left out.
- **After Stop, after hiding an app, after "Forget everything" and when the reason for the pictures changes** a new full picture follows, because on a still
  screen the server would go on with the old one, or have none.
- **Without a server**, or without the Screen Recording permission, there is no live view.

## The microphone

- **On by default.** After setup, Maximus listens as soon as it runs and the server can hear, without a press on Talk. It needs the Microphone and Screen
  Recording permissions for that, and never asks for them by itself.
- **Always visible.** The bar says "Mic on", and so does the strip of a minimised bar. One press there turns it off. So do Command+D and the switch in
  Settings under Privacy. That choice stays when Maximus starts again.
- **It pauses** while a password field has the focus and while the Mac is locked or asleep, and comes back by itself. The rest of a sentence that was
  cut off is not sent.
- **If nobody turns your speech into text**, the bar says so once, and what would help: the download, or a newer Mac. The microphone comes on by itself
  with the first connection to a server that can.

## Sound or words

What you say leaves this Mac in one of two ways, and Settings says under Privacy which one is in use:

| | What leaves this Mac | What the server needs |
|---|---|---|
| With [the download for speech](#the-download-for-speech) | Only text (`maximus.words`), while you speak. Never sound, also not if something fails | `"words": true` in `maximus.ready` |
| Before you get it, or on a Mac that cannot use it | The sound of your voice (`mic`) | Speech recognition of its own |

- **This Mac decides, and no server does.** Once the download is there, Maximus changes over as soon as no task is going on, with a new connection.
- **It never goes back to sound by itself.** If the files of the download are gone or damaged, or cannot be read, the microphone goes off, the bar asks you
  to type, and Settings says what is wrong. Changed files are loaded again by themselves, once each time that Maximus runs. After that, and if you deleted
  them, it takes a press. Files that could not be read are kept, and "Try again" only looks again. The microphone comes back once they are fine.
  To send the sound meanwhile, press "Send the sound to my server instead" in Settings under Privacy. That holds until your Mac can do it again.
- **A server that does not take words** gets no sound instead. The bar then asks you to type.
- **Each word has its time**, so that "this one" means what the pointer was on when you said it. A sentence of more than about 350 words goes without
  the times, because one message has room for only 16 KB.
- **A sentence ends after half a second of quiet.** One that is broken off says so to the server, with only the words from before. After Stop, nothing of it follows.
  After a minute without a pause, a new one begins. A yes at its start does not count, because it may be the rest of something else.
- **In English only.** For another language, use a server that hears, without the download.

## Answering a question

- **With the card's buttons, or by typing "yes" or "no" in the bar.** Only a sentence that is nothing but a yes counts as one: "yes, but change the
  time" is a new request. "No", "stop", "don't" and "wait" anywhere in a sentence say no, and what else it says goes out as a request.
- **Only for the card that you could read.** While the bar is minimised or something covers all of it, no yes counts. When the card is back, it takes
  a moment until a yes counts again. If it changes, or if you began to type before it was there, press Return again.
- **By voice**, in English, once [the download for speech](#the-download-for-speech) is there and the microphone is on. Say "yes" or "no" when you
  have read the card, which then says so. The words are recognised on this Mac. Those that the server recognises never count, because it could then agree to its own steps.
  A program on this Mac does this while the microphone is on, and takes about 420 MB of memory.
- **While this Mac plays sound, no spoken yes counts**, unless only headphones play it. Otherwise a web page could say yes to its own step. The card then
  does not offer it, and the button and Return work as always. A spoken no still counts if it can be told from the sound. Without a short pause
  before it, as during a video, it cannot: use the card's button, or Escape in the bar. macOS says which programs play something,
  not whether it can be heard, so a call or a silent player that keeps its sound open counts too. So do wireless headphones that do not say what they are, and AirPlay as long as it is the Mac's output.
  Speakers in the socket for headphones look like headphones.
- **Any voice in the room counts.** Maximus cannot tell yours from that of somebody else who says yes to the card.
- **"Yes ... but change the time."** If you go on before the step has begun, the yes is taken back, and Maximus asks again. A yes counts after half a
  second of quiet, and the step often begins less than half a second after that. What you say later is a new request, and the step has happened.
  If the microphone goes off or changes in that time, for example because headphones connect, nobody hears whether you go on. Maximus then asks again too.
- **If the recogniser fails in the middle of a sentence**, the card stops offering a spoken yes until the recogniser works again.
- **While the screen is paused**, nothing that you say or ask for is sent. The bar says so, and its button ends the pause.

## The download for speech

- **A press starts it.** Setup offers it at the page about the microphone, once that is allowed, and says how large it is and where it comes from.
  "Later" loads nothing. The same button is in Settings. Typing works without it.
- **It belongs to the app**, not to a window: it goes on when setup is closed. After a break, "Go on" loads only what is left.
- A Mac that cannot use it is offered nothing.
- **If you quit Maximus while it loads**, it goes on at the next start. After "Pause", or "Later" when it had failed, it does not.
- **What it is for:** your requests leave as text and no longer as sound, and you can answer a question by voice. The page "What is sent" and the
  server choices say what is true at the moment. See [Sound or words](#sound-or-words).
- **Licences:** the model is under the [NVIDIA Open Model License](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-license/),
  and NeMo-Speech.cpp under Apache 2.0. Neither is part of the app.

## What goes where

- **Address.** Every connection is encrypted (`wss://`). Only an address on this Mac (`localhost`, `127.x.x.x`, `::1`) works without it. A
  name, a password or a token in the address is refused.
- **Token.** It is kept in your login Keychain, one for each server, and never goes to another one. No log and no settings file holds it.
  Use letters, digits and `-`, `.`, `_`, `~`. Maximus cannot send a token with `/`, `=` or a space, and says so when you enter it.
  `openssl rand -hex 32` always works. `openssl rand -base64 32` mostly does not.
- **Pictures** leave only while the core says `capture`: JPEG pictures, made smaller until they fit what the server takes. Only the newest one waits.
- **Only what changed** goes to a server that offers `video.areas`. Maximus compares every pixel with the last picture that it handed over, which
  takes well under a millisecond on a quiet Mac, and sends the rectangles that differ. A full picture goes first on every connection, for another display, after an app was
  hidden or shown, after anything was dropped, whenever the server asks, with the first change after 10 seconds, and when the areas would not be
  clearly smaller. The areas are cut out of the picture that would have been sent in full, so they can show nothing else. What macOS reports as changed is
  not used for this: comparing costs about a hundredth of what encoding a full picture costs, and a report that left something out would leave an old
  part of the screen with the server. The last picture stays in memory for this until something is dropped or the connection ends.
  If the server cannot use what it got, it asks, and Maximus sends the last picture again in full, also if nothing has changed since.
- **The size of pictures** is up to 1600 pixels on the longer side. A server can ask for smaller ones with `"picture": {"width": 1280, "height": 800}` in
  `maximus.ready`. No server does yet.
- **Nothing old is sent again** after a lost connection. The core knows what is unfinished and says so itself. There is one exception, for
  connections that Maximus ends itself: see "Stop always arrives" below.
- **The names of the controls** go to a server that asks for them, only while you have a request open, and only as a complete list for one
  picture. Maximus reads them through Accessibility at most twice a second, away from the main thread, and stops for every step. If an app
  does not answer, a window moves, or an app leaves too large a part of a window unexplained, there is no list for that
  picture. Too large is a table, list or bar of 100 by 100 points that says nothing about what is in it. From 200 by 200 points, it is also one piece
  of more than 5% of the window that lies in nothing but the window itself, or of more than 25% anywhere in the window or a page. There is no
  list either if a picture had to be held back since, because of an app you hid. The same goes for a picture with a password field. Words count as a name only where they show, and a minimized window in the Dock
  is only called "Minimized window". What a field holds is never read as a name: if the two share all their words, the control has no name. A hidden
  app and Maximus's own windows are in no list. Nothing of it is written to a disk or a log.
- **Dropping.** Stop, hiding an app, a password field, the end of a request and a screen that can no longer be read drop the picture that waits. Stop and a password field also drop
  sound. Whatever only waits is taken back, also from the client library, and the connection stays. What is already on its way to the
  network cannot be taken back: at most one picture and 100 ms of sound, and what macOS has taken to send. If that is stuck, or if a picture or sound could
  not even begin to leave for 50 ms, Maximus ends the connection and makes a new one, so that `stop` does not wait behind it. It also does so
  if sound is dropped at a password field, because the server has to notice that a part of the sentence is missing.
- **Picture numbers go on** over the next connection, so the server can tell which pictures are newer than a step. No number ever
  stands for two pictures that left.
- **What a step did** only shows in a picture that was taken after the step's last input. Maximus compares the times that macOS gives for both, and
  tells the core with `performed` which picture was the last one before. A picture from before the end that comes late waits for 150 ms, and
  leaves only if no newer one comes, because then nothing has changed. A core that does not know this field yet ignores it.
- **A server that cannot hear** can say so with `"voice": false` in `maximus.ready`. That matters only without the download for speech. The microphone then
  goes off, the bar says it once, and it comes on by itself when a later connection can hear.
- **A server that stops hearing** says so with `maximus.voice`, and also when it can hear again. The microphone shows "No voice" and nothing goes out as speech.
  A sentence that was under way counts as cut off. If you had the microphone on, it comes back by itself, but not for the rest of that sentence. The bar
  only explains it if you have spoken or pressed Talk, so whoever types sees no warning. With the download for speech, none of this matters.
- **While the server does not hear,** in either case, the microphone can still be turned off, with both buttons and with Command and D. It then shows "Mic off" and stays
  off when the server can hear again. Another press wants it on again, and the bar says why nobody hears you.
- **Stop always arrives.** If Maximus ends a connection itself, the server might miss what the core said just before. So the next connection
  begins with the results of steps, `stop` and "clear memory" that may not have arrived, in their order and once each. They say what happened, and hearing them twice
  changes nothing. If that connection ends as well, they go along to the one after it, up to ten times. It is the same if the client library ends a connection,
  because a server sent too much at once. Words, requests, sound and pictures never go along.
- **No holes in a sentence.** If you are cut off while you speak, the rest of the sentence is not sent, or "do not delete it" could arrive as "delete
  it". That holds for Stop, a lost connection, a password field, another microphone, and when you mute and press Talk again within 10 seconds.
  Maximus hears you again after a second of quiet.
  If the server did not understand a sentence to its end, the app tells the core. That can be a moment after you stopped, and nothing waits for it
  today, because every message asks. Before messages may go out without a question (`tells` in the contract), the core has to wait for it.
- **A server cannot keep Stop waiting.** Messages of more than 256 KB end the connection. The rest is read away from the main thread, at most
  200 messages and 1 MB a second. If far more keeps coming, the connection ends. A message with more than 1000 values is left out, and so is a text that no person
  writes and that takes seconds to show, such as a letter with thousands of marks. Only the newest 64 drawings stay, with up to 200 characters each.
- **A question is one sentence.** For example: Send “Hi” to Mom in WhatsApp? Below it are at most three short lines, such as a file that goes
  out as well, the total, or what could not be read. Yes works as soon as you can see the card. With the bar's empty field in focus, Return is yes and Escape is no.
  "Details" or Command and I opens everything that Maximus read of the window. You never need it for an answer.
- **Long texts come in parts.** Laying out a long text at once takes up to several seconds, and Stop would wait for that. So the details of a
  question and long answers show one part at a time. The arrows or Command and `[` or `]` turn to another part, unless you are writing in the
  field. Each step takes the main
  thread less than 50 ms, also with 20,000 characters of the worst kinds, such as mixed directions or nothing but line breaks. One case can
  take a little longer, once after each start: a text of hundreds of rare signs from many scripts, whose fonts macOS has to load first.

## Words recognised on this Mac

`Sources/MaximusHearing` turns sound into words with NVIDIA's Nemotron. It runs in a program of its own, NeMo-Speech.cpp, which
the app starts and talks to directly. No sound leaves the Mac this way, and no server can make up what the person said.

`HearingDownload` gets the program (7 MB, from GitHub) and the model (700 MB, from Hugging Face) once the person asks for them, into
`~/.local/share/maximus/voice`. After a break it goes on where it stopped. [`server/voice-on-mac.sh`](../../server/README.md#on-a-mac)
uses the same files. Without them, `LocalHearing.isPossible()` is false, and people type.

- **Each finished sentence is heard twice** (`HeardTwice`). While the person speaks, words show as before, and a spoken "stop" counts from
  them. When the sentence is over, all of its sound goes to a model once more, which is mostly more exact, and that text counts. If it fails or
  comes more than 0.9 s after the first one, the first text counts. So it does if the person goes on speaking, because a "stop" must not wait. The log (category `hearing`) says which one it was and how long that took, and never a word.
  With Nemotron both times, a sentence was ready 90 to 290 ms after its end instead of 50 ms, measured on an M2 Pro with made-up voices. After 20 to
  28 s of speech, it was up to 0.9 s, and after 44 s up to 1.7 s.
- **It hears 600 ms from before the first loud moment**, because many sentences begin softly. In 96 made-up voices the first sound came up to 494 ms before
  the app noticed speech. None of that sound leaves the Mac. After Stop, and for sound that goes to a server, it stays [a fifth of a second](#what-stop-does).
- **The second model can be another one** (`SecondModel`). If the files of Cohere Transcribe 2.0 Nano are in the same folder when Maximus starts, it hears
  the whole sentences, in a second program, llama.cpp. Otherwise Nemotron does. The app does not load these files: `server/voice-on-mac/get.sh nano` does,
  491 MB. Keep the archive that it leaves there, because the app compares the unpacked program with it. If the files are not the published ones, or the
  program does not start, Nemotron hears twice, and the log says so. This has only been tried with a made-up program so far, not with the real Nano.
- **No refusal is lost that way** (`Careful`, the same rules as the server's `careful.py`). If the second text lacks a "don't", "stop" or "no" of the first
  one, the first one counts. If each refuses something that the other does not, neither counts, and the person is asked to say it again. An
  answer to a question is a yes only if both texts are one.
- **The program gets none of the app's permissions.** macOS lets a program that Maximus starts use what the person has allowed
  Maximus: to see the screen, to click, to listen. This one needs nothing of that, because the app hands it the sound. Apple has
  no public function to refuse it, so the app looks for `responsibility_spawnattrs_setdisclaim` when it runs. If macOS does not
  have it any more, the program is not started.
- **Its files are compared with known checksums before each start,** because other programs of the same person can write into that
  folder. Once the program runs, the app looks whether it has loaded exactly these files, and whether none of them was changed in the
  meantime. If not, it is ended, and all of it is compared again. A file that cannot be read is read once more after a second, and does not count as changed. Another program could still change the model later, while it runs.
- **The app only believes its own program.** The program shares its port, so another program of the same person could listen there
  too, take the sound and answer "yes". So for each sentence, the app checks that the program that it has started has the other end
  of the connection. Before that, no sound goes out and no word counts. If somebody else has it, the app starts its program again on
  another port.
- **It ends with the app,** also if that crashes. If it ends by itself, or leaves two sentences in a row without an answer for 4 seconds
  each, it is started again. If it keeps failing, each start waits longer, up to 10 minutes.

The tests use a made-up program. Only this one starts the real one, which takes about 420 MB of memory. It needs a sound file of
16 kHz, and prints how long the words take:

```bash
MAXIMUS_HEAR=/path/to/sentence.wav swift test --filter theRealOne
```

## What Stop does

- **Typing** ends, and held keys come up.
- **A press** that is half done is moved to the edge of the display and let go there, not on its control. Escape is not
  pressed, because it could close a dialog. So a file or a tab under the press may be dropped at the edge.
- **A drag** that has not moved yet ends like a press. Once it has moved it is called off: Maximus presses Escape, takes the pointer back to where the drag began and lets go there. It
  only does so on things where a click does no more than select, such as rows, text, sliders and drawing areas. Anything else, such as a
  button, a link, a picture or a card on a page, could be clicked that way, so there it is let go at the edge after Escape.
- **The microphone** may stay on so that you can speak again, and the bar says so. No sound is sent until Maximus hears new
  speech after a full second of quiet, so that the rest of a sentence that Stop cut off does not begin a new request. This is decided on your Mac by loudness alone, so a loud noise can count as speech. Up to
  a fifth of a second from before it goes along, so that the first word is whole. If it does not notice a soft voice, mute and turn the
  microphone on again. Mute always turns the microphone off.
- The last picture is removed from memory. A password field does that too.

A takeover, a password field and a changed request end typing, presses and drags in the same way.

Some apps can still act on a press or a drag that was called off. macOS ends a drag between windows when Escape is pressed, which should
cover Finder, Mail and most other apps, but this has not been tried with a real drag yet. Apps that do their own dragging
may not know Escape: drawing and design apps, maps, games, timelines, and many pages in a browser, such as boards with cards.
They get their thing back where it was, or at the edge of the display, and some may count that as a drop or a click there, or keep a
step in their undo list. A game or a drawing that fills the whole screen also covers its edge, so it may take the press after all, and a window that was held by
its title bar may move or tile. If an app uses Escape for something else, such as closing a panel, that can happen too. Maximus does not press Escape while a
password is being typed.

## Known limits

- The pictures show one display at a time: the one with the window in front or the one that the pointer rests on. Steps, the
  cursor and drawings work on every display. This is only tested with made-up displays so far.
- If a connection is made while you are in a password field and you stay there for 15 seconds, the live view goes off until you ask for something. The core
  then takes the server for silent, although it got no picture that it could confirm.
- An older server does not know the live view. Maximus says so, and sends the screen for requests only.
- Without a server, asking for something in the real mode gets one fixed answer.
- There is no setting for the model's speed: the contract has no field for it, and the server nothing that would take it.
- While the bar's field holds words, key and text steps for other apps wait, and the bar says that you took over. Clicks go
  on. Sending or clearing the words lets the steps go, and Resume does so at once. The core needs no rule for this: it is
  told of the person's input for as long as the wait lasts. All these times are in `PauseTimes`.
- "Keep focus on your app" only covers a plain click on a button, checkbox, radio button, disclosure triangle or link, which
  the control's own app is asked to press. Everything else goes with the mouse as before. Keys and text always go to the app
  in front, so they bring nothing forward.
- It does not cover anything inside a web page, in a browser or in an app that shows one: a control below an `AXWebArea`
  always gets the mouse, and the app then comes to the front. In a run with Safari, a press on a link or button of a page
  was answered with success and the page did nothing. Pressing first and clicking when nothing changed would do twice
  whatever did answer late, so the app does not try. A browser's own toolbar is still pressed. Whether native controls
  are as reliable everywhere was not tried app by app.
- An older server ignores the custom instructions, and the app cannot tell.
- After a lost connection in the middle of a task, a server with the live view cannot see whether the last step worked. It says so and ends the task. It does not
  repeat the step. A server with the live view deletes its pictures when a connection ends, so it has none from before the step to compare with.
- An answer without any step may not be shown: the server sends it before it names the task, and the core shows only answers for a task it knows.
- Speaking needs a server that turns sound into words. If it says that it cannot, the bar shows "No voice", and a press only turns that wish off and on. An older server
  does not say whether it can.
- If the server gives a request up, the bar says "Not finished", names it, and says what was done and what was not: in the server's
  words, or, if it said nothing, from how the core says each step ended ("I opened Calendar, but could not click “Saturday”, because
  that control could not be read"). That sentence knows only the steps, not what the screen shows. "Continue" goes on from there,
  "Show me where" only points, and "Try again" asks only for what is left: it names the steps that are done, the one that failed and any that may have run,
  also from earlier tries. If no step ran, it sends the same request again. After you said no to a step, none of the three names a control, so that your no
  holds at the server. The server and its model decide what they make of these words.
  Without a connection, "Try again" only puts your words back into the field. If the server cannot tell whether a step worked, it says so, and the bar goes back to "Ready".
- The bar moves off the place that Maximus is about to press, and comes back after the work. Before Maximus types,
  it also leaves the field as far as it can. A field as large as the screen stays covered in one corner, and the bar does not know where in it the words appear.
  While it asks about such a step, it stays where it is.
- The details of a question list the window's selected rows, fields, choices and all its text, as far as the app tells macOS about them. It says that it
  can miss others: a colour or a picture without a name, for example, is not noticed. A text that is too long is cut. The card then says that a part was not read, and the details say how much. They also get a code made
  from the whole text, so any change asks again.
- If a window cannot be read to its end, the card says "Not read", and you can still say yes or no. That happens when
  an app does not answer, when reading takes longer than two seconds, as on a very large page, and while a password is being typed.
- For a drag, only the window where it starts is read. Of the place where it ends, the details show the control and the app.
- A control without a window, such as an icon in the Dock or on the desktop, still asks. The card then says that what it would affect could
  not be read. For a menu, the details show the window that the app has in front, and say that the menu may be about something else.
- An app can use the same button again for another item. The card therefore says the words of the row that a button is in, or of the
  nearest group that has words. If neither is there, it says the title of the window. A change of any word in the window asks again.
- A tick box or radio button that does not tell its state is listed as "State not told". Look at it in the window yourself.
- If a step changes after each of three yeses, it is left to you as well.
- If a window changes at every look for ten looks in a row, such as a page with a running clock or an app that builds its controls anew all
  the time, nobody could read and answer the card. Maximus then leaves the step to you and says so.
- After a password, Maximus looks and listens again once the app in front answers that no password field has the keyboard. With an app that
  never answers, it stays paused until you switch to another one.
- If you type in the bar at the moment Maximus begins to type, the bar loses the keyboard and your next letters go to the other
  app. That counts as taking over, so Maximus stops.
- Maximus only types while its own windows do not have the keyboard. With Settings in front, it does not type.
- A click where a hidden app's window lies in front is refused, although the picture shows what is behind it.
- An app that builds its controls anew all the time can make Maximus say that a control changed, although it looks the same.
- Only apps in the Applications folders can be opened, and not those made with AppleScript, Automator or Platypus, or
  whose program is a script. Another tool that wraps a script in a compiled program is not recognised. This cannot be
  tried by hand yet either.
- In a browser whose toolbar cannot be recognised, the address bar counts as part of the page, so Maximus asks more often.
- If the safety core fails inside, everything ends and the bar offers Restart, which makes a new core and a new connection.
- A shortcut is only pressed if one key on your keyboard layout gives that letter.
- Text size is chosen in Settings. It does not follow the text size in System Settings.
- Escape twice in another app is only noticed with the Accessibility permission. Stop in the bar always works.
- How often the list of the controls is complete in real apps is not known. "Count the controls" measures it. On made-up screens there is a list for 10
  of 17 windows whose app tells everything, and for none of 15 others. The 7 are lost because an empty margin looks the same through
  Accessibility as something that an app draws itself: a mail of two lines, a form with two fields, a short page of settings.
  So a list can still have a gap, and the contract says so too: what an app draws without a word is not noticed if it is smaller than 200 by 200
  points or 5% of its window, such as a row of tabs, or up to 25% inside a page or a group that has something else in it. Nor is
  one large picture that has a name. Of 8 made-up sides and bars that nothing described, 7 were noticed. A window that can be
  seen through is only noticed if its middle lets a press through.
- Scrolling, dragging and shortcuts in real apps cannot be tried by hand yet, because "Try each part" has no
  button for them. They have only been tested without sending anything.
- macOS ties permissions to the signature of the app. An app that is not signed by a developer has a new one after each build. See "Setup".
- One action can type at most 20,000 characters. The core refuses more.
