# Maximus for Mac

The bar, the drawings on the screen, the approval card, setup, settings and a practice window. There is no server or
model yet: a script plays the server in the practice window.

## Requirements

- **macOS 14 or later.** The app uses Observation and pie marks in Swift Charts, and both need macOS 14. It has only been run on macOS 26.
- **Xcode 26 or its command line tools.** The package needs Swift 6. It is tested with Swift 6.3.
- Rust, only if you link the safety core.

## Build, test and watch

Run these in `mac/`.

| Command | What it does |
|---|---|
| `swift test` | All tests, with the stand-in core |
| `swift run Maximus` | Opens the app: setup the first time, then the practice window |
| `swift run Maximus --autoplay` | Plays the whole story in about a minute, answers for the person, and quits |
| `swift run Maximus --autoplay --snapshots <folder>` | The same, and saves pictures of its own windows |
| `swift run Maximus --render --snapshots <folder>` | Draws every bar state, setup page and settings without showing a window |
| `scripts/build-core.sh [core folder]` | Builds the Rust core from `../core`, or from another checkout |
| `MAXIMUS_RUST_CORE=1 swift test` | All tests, also with the Rust core |
| `scripts/make-app.sh` | Makes `dist/Maximus.app`, not signed by a developer and not for sharing |

Tests and demo runs use a made-up screen, microphone and mouse. They cannot turn on the real ones, and pictures are
drawn by the windows themselves, so the screen is never read.

## Two cores

| | Stand-in (`MaximusStandIn`, Swift) | Rust core (`../core`) |
|---|---|---|
| Used for | The practice window and tests | The real computer, and tests |
| Contract examples | All but six stricter ones, named in `FixtureTests.swift` | All |
| Can reach real input | No | Yes, once the person turns it on |

`RealInput` needs a `RealInputPermit`, and only `RustCore` can make one. A build without the Rust core therefore cannot
send a real click, whatever its settings say.

## Try the real parts by hand

Nothing here happens by itself, and no automated test covers it. Pictures and sound stay on this Mac.

1. Run `scripts/build-core.sh`, then `scripts/make-app.sh`, then `open dist/Maximus.app`.
2. In setup, choose "Ask macOS now" for Screen Recording, Accessibility and Microphone. Refuse one first: setup should
   say what still works, and let you go on. macOS may ask you to reopen Maximus after Screen Recording.
3. Open Settings (Command+comma), go to "This computer", and turn on "Use my real screen, microphone and input".
4. Under "Try each part", press the buttons from top to bottom:
   - **Take pictures for 3 seconds:** a small picture of your screen appears, without Maximus's own windows. Hide an app in Settings and look
     again: that app must be missing.
   - **Listen for 5 seconds:** speak for five seconds. About 80,000 samples is right.
   - **Name the control under my pointer:** put the pointer over a button in another app and wait three seconds. Check its name.
     Then try a browser's address bar, which should be called part of the browser itself, and a text field on a web page,
     which should not.
   - **Circle the control under my pointer:** the drawing appears around the control. Click through it, then remove it with its X.
   - **Press the control under my pointer:** start with something harmless, such as a tab. A button the core does not know must ask first.
5. Drag the bar to each top corner. It should settle there when you let go.
6. Check that you can always stop it: press Stop, press Escape twice, and move the mouse while it works.
7. Focus a password field. The bar must say that it is neither looking nor listening.
8. Turn the setting off again when you are done. You can take the permissions back in System Settings, under Privacy &
   Security.

Also worth checking by hand: Control+Space next to your keyboard language shortcut, VoiceOver, and using everything
without a mouse.

## Known limits

- Only the main display is seen and used.
- There is no server, so asking for something in the real mode gets one fixed answer.
- Where it runs, model speed, keep focus and custom instructions are saved but do nothing yet.
- An approval lists the fields, addresses and file names in the window, and says that it can miss others. Some apps show
  a recipient or an amount in a way that Maximus cannot tell apart from other words. If any part of the window could
  not be read, the list is left out and the approval says so.
- Only apps in the Applications folders can be opened, and never scripts or workflows that were saved as apps. This
  cannot be tried by hand yet either.
- In a browser whose toolbar cannot be recognised, the address bar counts as part of the page, so Maximus asks more often.
- If the safety core fails inside, everything ends and the bar offers Restart, which makes a new core and a new connection.
- A shortcut is only pressed if one key on your keyboard layout gives that letter.
- Text size is chosen in Settings. It does not follow the text size in System Settings.
- Escape twice in another app is only noticed with the Accessibility permission. Stop in the bar always works.
- Scrolling, dragging, typing and shortcuts in real apps cannot be tried by hand yet, because "Try each part" has no
  button for them. They have only been tested without sending anything.
- One unit of scrolling is one thousandth of the display. The contract does not say what a unit is.
- macOS ties permissions to one exact build, so it may ask again after a rebuild.
- The practice story is written for the stand-in. With the Rust core it asks more often, and the script does not wait
  for those questions.

## Layout

| Folder | What it holds |
|---|---|
| `Sources/MaximusKit` | Messages, the session that carries out what the core says, the bar's words, settings |
| `Sources/MaximusStandIn` | The stand-in core |
| `Sources/MaximusRustCore`, `CMaximusCore` | The link to the Rust core |
| `Sources/MaximusSystem` | Real screen, microphone, Accessibility and input |
| `Sources/MaximusDemo` | The practice world, the story and the scripted server |
| `Sources/MaximusUI`, `MaximusApp` | The windows, and the app itself |
