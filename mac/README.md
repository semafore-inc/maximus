# Maximus for Mac

The bar, the drawings on the screen, the approval card, setup and settings. The app always works on the real screen, and needs a Maximus server
to do anything. It can only connect to one when it is built with a client library that is not published yet. See "Connect to a server".

## Requirements

- **macOS 14 or later.** The app uses Observation, which needs macOS 14. It has only been run on macOS 26.
- **Xcode 26 or its command line tools.** The package needs Swift 6. It is tested with Swift 6.3.
- **Rust.** The safety core is written in it, and nothing here builds without that core.
- **Python 3**, which comes with those tools, for the licence texts in the app.

## Build, test and watch

Run these in `mac/`, the first one first. Without the core, `swift test` stops and says so.

| Command | What it does |
|---|---|
| `scripts/build-core.sh [core folder]` | Builds the Rust core from `../core`, or from another checkout. Run it again when the core changes |
| `swift test` | All tests |
| `MAXIMUS_PICTURES=<folder> swift test --filter DrawsInLightAndDark` | Saves pictures of every bar state, setup page and settings page, without showing a window |
| `scripts/make-app.sh` | Makes `dist/Maximus.app` for your own Mac, not for sharing. With `--keep-permissions`, macOS keeps its permissions after the next build |
| `scripts/release.sh` | Makes the disk image that people download. [RELEASING.md](RELEASING.md) says how, and which keys it needs |

Tests use a made-up screen, microphone and mouse. They cannot reach the real ones: the app stops at once if a test makes them. Pictures are
drawn by the windows themselves, so the screen is never read. `swift run Maximus` opens the real app.

## One core, two computers

The Rust core in `../core` decides everything, in the tests and in the app alike. What differs is the computer behind it:

| | Tests | The app |
|---|---|---|
| Screen, microphone, controls | Made up | Yours, within the permissions macOS gives |
| Clicks and keys | Change a made-up window only | Go to your apps |

Sending real input needs a `RealInputPermit`, and only `Live.swift` can make one. The made-up computer is in `Tests/MaximusDemo` and is no part
of the app.

`scripts/build-core.sh` also notes where the contract's examples for that core are, and the tests replay those.

## What the app may do

It has two entitlements. Without `com.apple.security.device.audio-input`, macOS blocks the microphone in the released app, and people could not talk to
Maximus. The other one lets it load Sparkle, and a stricter rule of our own takes its place. Seeing the screen and clicking need no entitlement, only the person's yes in System Settings. [RELEASING.md](RELEASING.md) lists the words
that people see, and what is left out on purpose.

## Setup

Setup opens the first time, and again from the Maximus menu under "Set up again...". It has four steps:

1. **Connect.** Where Maximus runs, and what goes there. A copy without `MaximusSignInAddress` offers only a server on this Mac or one of your own, and no
   sign-in. The page checks the address and the token as Settings does, saves only with Continue, and says how the connection stands. Nothing is sent
   before that.
2. **Screen.** Screen Recording. Once it is allowed, the page shows what pointing looks like and asks when Maximus may look. Going on is the answer.
   Without the permission the question is not on the page, and comes once after setup instead.
3. **Control.** Accessibility. How to stop (Stop in the bar, Escape twice) stands above everything else there. Once it is allowed, one step can be shown:
   it is drawn inside the setup window, and no real input is sent.
4. **Voice.** The microphone and the download for speech, if wanted, and what a first request still lacks.

Hidden apps, the shortcut for the bar and the rest are in Settings. Password managers are still hidden from the first start.

**What setup says about data.** Requests, pictures and sound go from the Mac to the chosen server. What the server does with them, only the server
knows: with a hosted model it sends requests and pictures on to that service (see `server/deploy/PRIVACY.md`). So setup promises only what the Mac
does, names both cases, and repeats what the server in use said through `SetupHost.passedOn`. The app does not fill that in yet (`Session` keeps
`hosted` from `maximus.ready` to itself), so until then setup always names both cases, and only the bar names the service.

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

## Connect to a server

The connection uses the Swift client of semafore-sdk (product `SemaforeClient`). Until that is published, name the folder of its package
when you build. It must be a version whose tracks have `discardWaiting()` and whose `openPictures` takes `after:`.
Without the variable everything else builds and is tested, and Settings says that this copy has no connection.

```bash
export MAXIMUS_CLIENT=/path/to/the/client/package
scripts/build-core.sh
scripts/make-app.sh
```

### Keep the permissions after a new build

Build with `scripts/make-app.sh --keep-permissions`. Otherwise macOS takes every build for another app and asks for Screen Recording and Accessibility again. The first time, this makes a certificate that is only
for this Mac, in `~/Library/Application Support/Maximus/Local signing`. It needs no Apple account and no release key, and changes neither your keychains nor their list. After that, `scripts/make-app.sh` alone uses it too. If you allowed an earlier
build, remove that "Maximus" with the minus button under both permissions in System Settings first, and allow the new one once. The Keychain is stricter: it still asks after each build before Maximus may read a saved
token or sign-in. Any program that you run could use this certificate to pass for your Maximus, so delete the folder, and the permissions, when you are done.

It signs with a keychain that exists for some seconds, and cannot be interrupted during that time. If signing fails or is stopped before, it leaves no half-made app or certificate. macOS should ask nothing here. If it does ask for the
password of a keychain named "release", press Cancel: that one is not yours, and no password of yours opens it.

### Try it on your own Mac

The stand-in for the model points at the middle of the screen and shows what it heard. It never clicks or types.

1. In the `server` folder, start it as its README says, with `--demo`. It waits at `ws://127.0.0.1:8765/agent`, which only this Mac can reach.
2. Build the app as above, with `--keep-permissions` if you will build it again. Run `open dist/Maximus.app`, and allow Screen Recording and Accessibility in setup.
3. In setup or in Settings, choose "This Mac" at "Maximus runs on". The bar must say "Connected".
4. Type "hello" in the bar. While it works, the bar says "Screen → this Mac". A pointer with your words appears in the middle of the screen. Then the bar says "Not looking".
   **Type, do not speak:** the server as it is started here has nothing that turns sound into words. The bar says so once.
5. End the server with Control+C. The bar must say "Trying again". Start it again: after at most 15 seconds, or at once with Retry, the
   bar says "Connected".
6. Type something and press Stop at once. Nothing may appear afterwards.
7. Click in a password field. The bar must say that it is neither looking nor listening.
8. Choose "Not chosen" at "Maximus runs on" and type "hello". The bar must ask you to choose first, and keep the word.

With a token, start the server like this, and copy the token that it shows:

```bash
export MAXIMUS_TOKEN=$(openssl rand -hex 32)
echo $MAXIMUS_TOKEN
.venv/bin/maximus-server --demo
```

Then choose "My server" in Settings, enter `127.0.0.1:8765` and the token, and press "Save and connect". With a wrong token the bar must say
"Not connected". The token is in the Keychain app as "Maximus server token". After a rebuild macOS may ask whether Maximus may read it, because
the app is not signed by a developer.

### The hosted Maximus

Semafore can run Maximus for people who do not want a server of their own. The app then signs in at the service that `server/deploy/SIGN_IN.md`
describes. `MaximusSignInAddress` in `App/Info.plist` holds its address. **While that is empty, the app offers no sign-in**, neither in setup nor
in Settings. For a copy for your own Mac, set it like this. A release takes it only from `App/Info.plist`, and only with encryption.

```bash
export MAXIMUS_SIGN_IN_ADDRESS=https://sign-in.example.com
scripts/make-app.sh
```

If the service runs on Semafore (`MAXIMUS_SIGNIN_PLATFORM=semafore`), the app tells it the name of each session, or the service ends the session after
half a minute. The client library has that name as `AgentSession.platformSessionID`. An older one without it does not build. It also needs `AdmissionRefusal.kind`, which tells a server that is starting from one that is busy or cannot start.

Nobody has to sign in for "This Mac" or for a server of their own. `Sources/MaximusSignIn` does all of it:

- **The key of this Mac.** Made at each sign-in, in the Secure Enclave. The Keychain only holds what that chip gives out for it, which is of no use on
  another Mac. A Mac without the chip keeps the key in the Keychain, marked so that it cannot be read out. Signing out removes it.
- **The sign-in** is OpenID Connect with PKCE, in the sign-in window of macOS. Maximus sees neither the page nor the password, only the code at the
  end. The code works only for the key that asked for it.
- **Each request** has a signature of its own, for this one request at this one service, and for one minute.
- **Each connection** gets a grant of its own. It works once, is only ever in memory, and no log holds it.
- **Connected only while it is used.** The service counts the time that a session is open. The app connects when you open the bar, begin to type,
  press Talk or begin to speak while the microphone is on. Until then all sound stays on this Mac. Loud noise can count as speech and connect too. What you write or say before the connection is there waits on this Mac, up to a second and a half of speech, and then goes out in order.
  If you said more than that, nothing of it goes out, and the bar asks you to say it again.
  A typed request waits up to three minutes for a server that is starting. After that it is not sent, and its words are back in the field.
- **Nobody listens for nobody.** When the server is lost or refuses, the microphone goes off, and it comes back with the connection. Stop during a start keeps it off
  until you ask for something, press Talk or press Retry.
  Until then the bar says "Mic on, waiting for the connection", and one press there turns it off for good.
  Five minutes after the last use the app ends the session, and at once if the screen is locked or goes to sleep. The bar then says "Ready". It never
  connects only because it runs, except for the live view below, which keeps it connected until you pause it. `Staying.swift` has the rule. Other servers
  stay connected all the time.
- **Waiting.** A session ends after an hour, and Maximus goes on with a new one by itself. For about a second, the bar says so. After failures, and
  after sessions of less than three minutes, it waits 1, 3, 8, 20, 40 and then 60 seconds, counted from the last grant, because each grant uses up a
  part of the day. After ten such grants in a row it stops until the person tries again. That also ends the quarrel of two Macs over the only session
  of an account. When only the person can help, such as after a sign-in that has ended, it says so and stops asking.
- **A server that is starting.** With a large model the first start can take more than half an hour. The bar says "Maximus is starting", with the rough
  time if the service knows it, and asks again as often as the service says. None of this counts as a failure, and it uses up nothing of the day. It
  goes on until the server is there, the screen is locked, or you press Stop or Pause. If you only opened the bar and asked for nothing, it ends after five
  minutes, because a start costs whoever runs the server. With the live view on, it goes on. The microphone goes off meanwhile and comes back by itself. What you typed is sent
  once the server is ready. If that takes three minutes or longer, it is not sent, since you may be doing something else by then, and its words are back in
  the field. What you said aloud is not kept: the bar asks you to say it again.
  The bar also says when all places are taken, when the server cannot start, and when somebody else needed your place. The last one comes back when
  you use Maximus, or after five minutes. The section "Before a session is open" of the contract has the messages.
- **A machine that has to start first.** After a quiet time no machine runs for your own app at Semafore, and starting one took 80 to 100 seconds. Semafore
  holds the call meanwhile, and the app waits up to two and a half minutes for it. The bar says "Waiting for Semafore. If Maximus has to start there, this can
  take up to 2 minutes", and Stop ends the wait. Then the app calls once more, and four minutes after the start it stops and offers Retry. A wrong key, a missing app
  or no free place shows at once. A server on this Mac or one of your own has 10 seconds to answer, as before.
- **Settings** shows the Macs that are signed in, removes them, signs out, and deletes everything at the service. Signing out works without the
  service too. Deleting does not, so the key stays until it has worked.

The tests start the real service with a made-up identity provider, both only on this Mac. They never open a sign-in page and never touch the
Keychain. They need the folder `server/deploy` of a checkout that has the service, and a Python with what it needs:

```bash
export MAXIMUS_SIGNIN_SOURCE=/path/to/server/deploy
export MAXIMUS_SERVER_PYTHON=/path/to/python
swift test --filter MaximusSignInTests
```

### Your own app at Semafore

**For one person only.** Somebody who has [deployed the server to Semafore](../server/deploy/README.md#deploy-it-on-semafore) for themselves alone needs
no sign-in service: the app asks the platform itself for a grant. As soon as anybody else is to use the same app, the sign-in service above takes the
place of this. A key would let each of them in as the same person, for its whole life, and only all at once could be shut out.
A copy with a `MaximusSignInAddress` therefore does not offer it, unless there is a key already.

1. In Settings, choose "My own app at Semafore" at "Maximus runs on", and enter the address of the platform and the ID of your organisation.
2. Run the command that Settings shows. It makes a key and puts it on the clipboard, without showing it.
3. Press Paste. Maximus empties the clipboard. If a program on your Mac keeps a history of it, or shares it with your other devices, delete the key there.

- **What the key can do.** It opens sessions of this one app, and nothing else. Maximus refuses any other: one with more scopes, one for all apps, one
  that can renew itself, and one for longer than 30 days. It relies on what the command prints about the key. Only the platform enforces it.
- **Where it is.** In your login Keychain, which does not hand it to your other devices. A backup of the Mac holds it as well. It goes to the address that was saved with it, always encrypted, and to no other. No settings
  file and no log holds it, and the app is shipped without one.
- **It runs out** after 30 days at most. From seven days before, Settings says so, and the bar once a day when Maximus connects. Press "Use another key…" then, and do steps 2 and 3 again.
- **To take it back,** run `sema-app org-key revoke`. Settings shows the whole command. "Forget the key" removes it from this Mac only. No new session
  opens after that. One that is open ends within an hour, because Maximus asks for no longer ones.
- **After another key,** or after "Forget the key", Settings still shows the command that revokes the last one, until you press Done or the key has run out.
  Only its name is kept for that, with the settings, and never the key.
- **After an update** macOS may not let Maximus replace the key, because another build made that entry. Settings then says so. Open the app Keychain
  Access, delete "Maximus key for your app at Semafore", and press Paste again: the new key is still on the clipboard.
- **Starting.** The first connection can take two minutes or more, because Semafore starts the app only when you use it. The bar says "Maximus is
  starting". If all places are taken it says that it is busy, and if the app is paused, suspended or broken, what you can do. Stop works all the time.
  After four minutes, or twice the time that the server named, Maximus gives up and says so. Time without a network and sleep do not count. Press Retry
  to go on. The hosted Maximus and a server of your own have no such limit.
- **Connected only while it is used,** and waiting after failures, as with the hosted Maximus. Semafore counts the time of each session, and with the live
  view on, there is one all the time.

`AppKey.swift`, `AppKeys.swift` and `AppEntry.swift` do this. No automated test reaches Semafore. How macOS keeps the key is tested by
`scripts/tests/test_own_key.py`, and only on GitHub: such a test can make macOS ask for passwords, and can stop the service that all keychains of a Mac
need. Do not run it on a Mac that you use. With the variables above and
`MAXIMUS_CLIENT`, one test opens a session of the real server through a stand-in for the platform.

### The live view

Maximus can see your screen all the time while it is open, and not only while it works on a request. The [contract](../contract/README.md#the-live-view)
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

### The microphone

- **On by default.** After setup, Maximus listens as soon as it runs and the server can hear, without a press on Talk. It needs the Microphone and Screen
  Recording permissions for that, and never asks for them by itself.
- **Always visible.** The bar says "Mic on", and so does the strip of a minimised bar. One press there turns it off. So do Command+D and the switch in
  Settings under Privacy. That choice stays when Maximus starts again.
- **It pauses** while a password field has the focus and while the Mac is locked or asleep, and comes back by itself. The rest of a sentence that was
  cut off is not sent.
- **If nobody turns your speech into text**, the bar says so once, and what would help: the download, or a newer Mac. The microphone comes on by itself
  with the first connection to a server that can.

### Sound or words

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

### Answering a question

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

### The download for speech

- **A press starts it.** Setup offers it at the page about the microphone, once that is allowed, and says how large it is and where it comes from.
  "Later" loads nothing. The same button is in Settings. Typing works without it.
- **It belongs to the app**, not to a window: it goes on when setup is closed. After a break, "Go on" loads only what is left.
- A Mac that cannot use it is offered nothing.
- **If you quit Maximus while it loads**, it goes on at the next start. After "Pause", or "Later" when it had failed, it does not.
- **What it is for:** your requests leave as text and no longer as sound, and you can answer a question by voice. The page "What is sent" and the
  server choices say what is true at the moment. See [Sound or words](#sound-or-words).
- **Licences:** the model is under the [NVIDIA Open Model License](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-license/),
  and NeMo-Speech.cpp under Apache 2.0. Neither is part of the app.

### What goes where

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

### Words recognised on this Mac

`Sources/MaximusHearing` turns sound into words with NVIDIA's Nemotron. It runs in a program of its own, NeMo-Speech.cpp, which
the app starts and talks to directly. No sound leaves the Mac this way, and no server can make up what the person said.

`HearingDownload` gets the program (7 MB, from GitHub) and the model (700 MB, from Hugging Face) once the person asks for them, into
`~/.local/share/maximus/voice`. After a break it goes on where it stopped. [`server/voice-on-mac.sh`](../server/README.md#on-a-mac)
uses the same files. Without them, `LocalHearing.isPossible()` is false, and people type.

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

### Test it against the real server

These tests start the Maximus server on a free port of this Mac, with made-up answers, pictures and sound. Run them by themselves: other
tests keep the main thread busy for seconds, and then the core rightly gives up on a step.

```bash
export MAXIMUS_CLIENT=/path/to/the/client/package
export MAXIMUS_SERVER_PYTHON=/path/to/the/server/.venv/bin/python
swift test --skip MaximusSemaforeTests
swift test --filter MaximusSemaforeTests
MAXIMUS_MEASURE=60 swift test --filter MeasureTests
MAXIMUS_MEASURE=60 swift test --filter AreasTests
MAXIMUS_MEASURE=60 MAXIMUS_MEASURE_MEGABITS=20 swift test --filter AreasTests
```

CI does not run them, because the client library is not published yet.

`FloodTests` lets a server send as much as it can, and as much as Maximus allows, and presses Stop. It must work within 50 ms.

The last three commands measure everything but the model. The first one, on an M-series Mac, against a server with a semafore newer than 0.1.1, the slower of two runs:

| From | To the action's arrival, p50 / p95 | To `perform`, p50 / p95 |
|---|---|---|
| Finished words | 7 / 18 ms | 8 / 19 ms |
| A changed picture of 1470 × 956, with 90 ms for the cursor | 11 / 15 ms | 103 / 106 ms |

The first line is at the action speed "Fast", where nothing waits for the cursor. The visible way of the cursor before a click adds 90 ms at "Balanced" and 400 ms at
"Deliberate". The time that macOS takes to give a new picture, and the network, are not in it. The server takes four pictures a second, or one with semafore 0.1.1. A picture that comes sooner
after the last one waits for up to that long.

The other two compare changed areas with full pictures: bytes that Maximus sends, and the time from the change until the server has the
whole picture. Made-up screen of 1470 × 956, 60 changes each, against a server with changed areas (semafore 0.2.0), the calmer of two runs:

| Change | Full: mean size | Areas: mean size (median) | On this Mac, full / areas, p50 | At 20 Mbit/s, full / areas, p50 | At 20 Mbit/s, p95 |
|---|---|---|---|---|---|
| Typing | 441 KB | 16 KB (1.4 KB) | 10 / 19 ms | 134 / 17 ms | 135 / 24 ms |
| Video in a part of the screen | 387 KB | 49 KB (37 KB) | 8 / 19 ms | 113 / 20 ms | 114 / 26 ms |
| Scrolling | 435 KB | 435 KB, goes in full | 8 / 13 ms | 133 / 138 ms | 137 / 144 ms |
| Switching windows | 345 KB | 345 KB, goes in full | 8 / 12 ms | 84 / 122 ms | 128 / 132 ms |

- The mean of the areas has the full picture in it that goes every 10 seconds.
- The server needs about 13 ms to put a picture together. So areas arrive later than full pictures if the server runs on the same Mac, and much
  sooner over a network.
- When most of the screen changes, a full picture goes. Finding that out takes about 5 ms.
- The two windows make pictures of 286 and 404 KB in turn, so the median time of a window switch can be that of either. The p95 compares the same one.
- The slower network is a relay on this Mac without any delay of its own. It lets the first 50 ms' worth through at once, so a full picture takes about 40 ms longer on a
  real one of that speed.

## What the tests cover

They run on made-up controls, pictures and events, and reach about 84% of the lines (`swift test --enable-code-coverage`).
That does not count `Sources/MaximusApp`, which only the running app uses as a whole. What is left, and why:

| Left out | Why |
|---|---|
| Starting the screen picture and the microphone, asking for permissions, the global shortcut | They reach the real Mac |
| Asking other apps about their controls, and sending events | The same. Everything after the answer is tested |
| Showing, dragging and stacking windows | Tests never put a window on your screen |
| What each button in a window calls | SwiftUI gives tests no way to press one. The functions behind them are tested |

Typing must stop within 50 ms when you press Stop, press Escape twice or take over, when a password field gets the
focus, and when the request changes or ends. `StopTimingTests` measures that in real time, with a list in place of
macOS, and the same for a press or a drag that is half done. It leaves out how long macOS takes to tell Maximus about a key
press, a busy main thread, and letters that the other app has already been given but not shown yet.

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

## Try the real parts by hand

Nothing here happens by itself, and no automated test covers it. Without a server, pictures and sound stay on this Mac. The buttons under
"Try each part" are there only while no server is connected, so choose "Not chosen" at "Maximus runs on" for this.

1. Run `scripts/build-core.sh`, then `scripts/make-app.sh --keep-permissions`, then `open dist/Maximus.app`.
2. In setup, press "Allow..." for Seeing (Screen Recording), Clicking (Accessibility) and Listening (Microphone). Refuse one first: setup should
   say what still works, and let you go on. macOS may ask you to reopen Maximus after Screen Recording.
3. Open Settings (Command+comma) and go to "This computer". All three permissions must say "Allowed".
4. Under "Try each part", press the buttons from top to bottom:
   - **Take pictures for 3 seconds:** a small picture of your screen appears, without Maximus's own windows. Hide an app in Settings and look
     again: that app must be missing.
   - **Listen for 5 seconds:** speak for five seconds. About 80,000 samples is right. With the download for speech, it says how many words your Mac understood.
   - **Name the control under my pointer:** put the pointer over a button in another app and wait three seconds. Check its name.
     Then try a browser's address bar, which should be called part of the browser itself, and a text field on a web page,
     which should not.
   - **Read the window in front:** click in a window of another app within three seconds. It reads that window as for an approval, and says how
     many parts there were, how long it took and whether it was read to its end. It presses nothing and shows nothing of what it read.
     Please try Mail, with the message list and with a new message, Finder with a large folder, and a browser with a long page. "Not read to
     its end" means that Maximus would leave steps there to you.
   - **Count the controls for 30 seconds:** use your apps as usual once it has begun. Twice a second at most, Maximus tries to list every control on
     the screen, and at the end it says how many lists were complete, how long one took and why the others were not. It shows only numbers: no
     names, no apps and no picture. Please press it once for each of these, and write down the line: Mail, Finder with a large folder, System
     Settings, a browser with a long page, a page with a film, a text editor, an app that is one large drawing (its lists must not be complete),
     and a sign-in page with a password field (0 complete). If hardly any list is complete, the names are of no use yet, and the reasons say why.
   - **Circle the control under my pointer:** the drawing appears around the control. Click through it, then remove it with its X.
   - **Press the control under my pointer:** start with something harmless, such as a tab. A button the core does not know must ask first.
   - **Type into a scratch document:** open TextEdit with a new, empty document. Press the button, then click in the document
     within three seconds. A sentence is typed 20 times. Then try it twice more:
     - After clicking in the document, click in Maximus's own field in the bar, still within the three seconds. The words must land in the
       document and none in the bar.
     - Click in the bar's field while it types. The typing must end at once, and the answer must not be "done".
5. Drag the bar to each top corner. It should settle there when you let go. Then, with a server that has a model, put the bar over a browser's address bar
   and ask for a page. Before the pointer gets there, the bar must move to another corner, and the click must reach the address bar. When the work is over, it
   must come back. If Maximus says that the step was refused, please report that with your version of macOS.
6. Hide an app in Settings and put its window over another one. "Name the control under my pointer" and "Press the control under
   my pointer" must say that you hid that app. Click in it and try "Type into a scratch document": nothing may be typed.
7. Check that you can always stop it: press Stop, press Escape twice, and move the mouse while it types.
8. Focus a password field, in an app and on a web page. The bar must say that it is neither looking nor listening.
9. The live view needs a server that has it. Connect to one, and choose "All the time while it is open" in Settings under Privacy.
   - The bar must say that your screen is being sent, and where to, before you ask for anything. Minimise it: a strip must say the same.
   - Press Pause. The purple dot or icon that macOS shows for screen recording must go away after a moment. Quit and open Maximus: it is still paused. Press Continue.
   - **Lock, with another app in front.** Ask for something that takes a while, such as "Write a long text about whales in TextEdit". Click in another app, so
     that Maximus is not the active one. Lock the Mac with Control+Command+Q while Maximus is working, and wait ten seconds with the display still on. Unlock it.
     The bar must say "The screen was locked or went to sleep, so Maximus stopped. Please ask again.", nothing may have been typed after the lock, and the
     live view must be back without a press. If it went on typing, please report that with your version of macOS: then neither way to notice the lock works there.
   - Do the same with the Apple menu > Sleep, once by letting the display turn off by itself, and once with the screen saver.
     After the screen saver, move the mouse: the bar must say within a few seconds that the screen is sent again.
   - **Screen saver.** Ask "What did you just see?" after it: the answer must not name it. Then try input that leaves it on, such as a volume key, and please report
     with your version of macOS if Maximus saw the screen saver after that. Do both once more with Maximus opened while it is on:
     quit Maximus, run `sleep 60; open dist/Maximus.app`, and start the screen saver before the minute is over.
   - Then run the `log show` command from "The live view". It should show nothing from Maximus.
   - Lock and unlock once more while nothing is asked for, then ask "What did you just see?". The answer must not name the lock screen.
   - Hide an app while nothing else moves on the screen, and ask what Maximus sees. It must not name that app.
   - Connect or remove a display, and ask what is on the screen. The bar may say "Trying again" for a few seconds, but must not stay paused.
   - Click in another app and press Option+Command+H, which hides all others. The bar must stay, and still say that your screen is sent.
   - Use the button in the menu bar with which macOS ends screen recording. Maximus must say so and stay paused, also after you quit and open it. If the
     bar says "Trying again" instead, please report that with your version of macOS.
10. The microphone, with a server that can hear:
   - Quit Maximus and open it. The bar must say "Mic on" without a press. Say something: it must be heard.
   - Press the microphone in the bar. The orange dot of macOS must go away. Quit and open Maximus: it is still off. Turn it on again.
   - Click in a password field, and lock the Mac: the orange dot must go away each time, and come back afterwards without a press.
   - With the hosted Maximus, wait more than five minutes and then say a short sentence. The bar must connect and hear all of it.
   - Leave it on for an hour in a room with music or people, and see how often the bar says "Connected" although nobody spoke to Maximus. Please report that.
11. A permission of an older copy. Allow Screen Recording, quit, build the app again and open it. If macOS refuses it now, setup must open at "Seeing" and
   tell you to remove Maximus with the minus button. Do that, allow it again and reopen Maximus: the page must say that it is allowed.
12. Take Screen Recording back in System Settings, open Maximus and type "What is on my screen?". Nothing may be sent, and the bar must say what is missing.
13. You can take the permissions back in System Settings, under Privacy & Security.

Also worth checking by hand: Control+Space next to your keyboard language shortcut, VoiceOver, and using everything
without a mouse.

## Known limits

- Only the main display is seen and used.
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
  in front, so they bring nothing forward. None of this was tried on a real Mac with real apps.
- An older server ignores the custom instructions, and the app cannot tell.
- After a lost connection in the middle of a task, a server with the live view cannot see whether the last step worked. It says so and ends the task. It does not
  repeat the step. A server with the live view deletes its pictures when a connection ends, so it has none from before the step to compare with.
- An answer without any step may not be shown: the server sends it before it names the task, and the core shows only answers for a task it knows.
- Speaking needs a server that turns sound into words. If it says that it cannot, the bar shows "No voice", and a press only turns that wish off and on. An older server
  does not say whether it can.
- If the server gives a request up, the bar says "Not finished" and names it. "Ask again" only puts your words back into the field, because some of the
  request may have been done already. If the server cannot tell whether a step worked, it says so, and the bar goes back to "Ready".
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

## Layout

| Folder | What it holds |
|---|---|
| `Sources/MaximusKit` | Messages, the session that carries out what the core says, the bar's words, settings |
| `Sources/MaximusRustCore`, `CMaximusCore` | The link to the Rust core |
| `Sources/MaximusSystem` | Real screen, microphone, Accessibility and input |
| `Sources/MaximusHearing` | Words recognised on this Mac, by a program that the app starts |
| `Sources/MaximusLink` | The connection to a server: address, token, what waits and what is dropped |
| `Sources/MaximusSignIn` | Signing in to the hosted Maximus: the key, the grants, the account |
| `Sources/MaximusSemafore` | The only code that names the client library. Built only with `MAXIMUS_CLIENT` |
| `Tests/MaximusDemo` | A made-up computer, a story and a scripted server, for the tests only |
| `Sources/MaximusUI`, `MaximusApp` | The windows, and the app itself |
| `Sources/MaximusSetup` | The first-time setup |
| `Sources/MaximusUpdate` | Looks for new versions, with Sparkle, and waits for the end of a task |
| `App`, `VERSION` | What goes into the app besides the program, and its version |
