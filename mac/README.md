# Maximus for Mac

The bar, the drawings on the screen, the approval card, setup, settings and a practice window. There is no server or
model yet: a script plays the server in the practice window.

## Requirements

- **macOS 14 or later.** The app uses Observation and pie marks in Swift Charts, and both need macOS 14. It has only been run on macOS 26.
- **Xcode 26 or its command line tools.** The package needs Swift 6. It is tested with Swift 6.3.
- **Rust.** The safety core is written in it, and nothing here builds without that core.
- **Python 3**, which comes with those tools, for the licence texts in the app.

## Build, test and watch

Run these in `mac/`, the first one first. Without the core, `swift test` stops and says so.

| Command | What it does |
|---|---|
| `scripts/build-core.sh [core folder]` | Builds the Rust core from `../core`, or from another checkout. Run it again when the core changes |
| `swift test` | All tests |
| `swift run Maximus` | Opens the app: setup the first time, then the practice window |
| `swift run Maximus --autoplay` | Plays the whole story in about a minute, answers for the person, and quits |
| `swift run Maximus --autoplay --snapshots <folder>` | The same, and saves pictures of its own windows |
| `swift run Maximus --render --snapshots <folder>` | Draws every bar state, setup page, settings and practice scene without showing a window |
| `scripts/make-app.sh` | Makes `dist/Maximus.app`, not signed by a developer and not for sharing |
| `scripts/release.sh` | Makes the disk image that people download. [RELEASING.md](RELEASING.md) says how, and which keys it needs |

Tests and demo runs use a made-up screen, microphone and mouse. They cannot turn on the real ones, and pictures are
drawn by the windows themselves, so the screen is never read.

## One core, two computers

The Rust core in `../core` decides everything, in the practice window, the tests and the real mode alike. What differs is
the computer behind it:

| | Practice window and tests | The real mode |
|---|---|---|
| Screen, microphone, controls | Made up | Yours, within the permissions macOS gives |
| Clicks and keys | Change the made-up window only | Go to your apps |
| Turned on by | Default | You, in Settings |

Sending real input needs a `RealInputPermit`. Only `Live.swift` can make one, and only when that setting is on. The
practice window's code cannot even name the type, because it does not depend on `MaximusSystem`.

`scripts/build-core.sh` also notes where the contract's examples for that core are, and the tests replay those.

## What the app may do

One entitlement, `com.apple.security.device.audio-input`: without it, macOS blocks the microphone in a signed app, and people could not talk to
Maximus. Seeing the screen and clicking need no entitlement, only the person's yes in System Settings. [RELEASING.md](RELEASING.md) lists the words
that people see, and what is left out on purpose.

## Setup

Setup opens the first time, and again from the Maximus menu under "Set up again...". It explains each permission before macOS asks, notices by itself when one
is given, and offers to open Maximus again where macOS needs that. It then comes back to the same page. If a permission that was given is taken back, setup opens at that page
the next time you come to Maximus. Everything can be left out. `Sources/MaximusSetup` knows nothing about the rest of the app: it reaches it through the
protocol `SetupHost`, and the tests put a made-up one in its place.

Keys: Tab moves between everything, the space bar presses, Return continues, and Command+[ goes back.

## What the tests cover

They run on made-up controls, pictures and events, and reach about 82% of the lines (`swift test --enable-code-coverage`).
That does not count `Sources/MaximusApp`, which only a demo run uses. What is left, and why:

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

Nothing here happens by itself, and no automated test covers it. Pictures and sound stay on this Mac.

1. Run `scripts/build-core.sh`, then `scripts/make-app.sh`, then `open dist/Maximus.app`.
2. In setup, press "Allow..." for Seeing (Screen Recording), Clicking (Accessibility) and Listening (Microphone). Refuse one first: setup should
   say what still works, and let you go on. macOS may ask you to reopen Maximus after Screen Recording.
3. Open Settings (Command+comma), go to "This computer", and turn on "Use my real screen, microphone and input".
4. Under "Try each part", press the buttons from top to bottom:
   - **Take pictures for 3 seconds:** a small picture of your screen appears, without Maximus's own windows. Hide an app in Settings and look
     again: that app must be missing.
   - **Listen for 5 seconds:** speak for five seconds. About 80,000 samples is right.
   - **Name the control under my pointer:** put the pointer over a button in another app and wait three seconds. Check its name.
     Then try a browser's address bar, which should be called part of the browser itself, and a text field on a web page,
     which should not.
   - **Read the window in front:** click in a window of another app within three seconds. It reads that window as for an approval, and says how
     many parts there were, how long it took and whether it was read to its end. It presses nothing and shows nothing of what it read.
     Please try Mail, with the message list and with a new message, Finder with a large folder, and a browser with a long page. "Not read to
     its end" means that Maximus would leave steps there to you.
   - **Circle the control under my pointer:** the drawing appears around the control. Click through it, then remove it with its X.
   - **Press the control under my pointer:** start with something harmless, such as a tab. A button the core does not know must ask first.
   - **Type into a scratch document:** open TextEdit with a new, empty document. Press the button, then click in the document
     within three seconds. A sentence is typed 20 times. Then try it twice more:
     - After clicking in the document, click in Maximus's own field in the bar, still within the three seconds. The words must land in the
       document and none in the bar.
     - Click in the bar's field while it types. The typing must end at once, and the answer must not be "done".
5. Drag the bar to each top corner. It should settle there when you let go.
6. Hide an app in Settings and put its window over another one. "Name the control under my pointer" and "Press the control under
   my pointer" must say that you hid that app. Click in it and try "Type into a scratch document": nothing may be typed.
7. Check that you can always stop it: press Stop, press Escape twice, and move the mouse while it types.
8. Focus a password field, in an app and on a web page. The bar must say that it is neither looking nor listening.
9. Turn the setting off again when you are done. You can take the permissions back in System Settings, under Privacy &
   Security.

Also worth checking by hand: Control+Space next to your keyboard language shortcut, VoiceOver, and using everything
without a mouse.

## Known limits

- Only the main display is seen and used.
- There is no server, so asking for something in the real mode gets one fixed answer.
- Where it runs, model speed, keep focus and custom instructions are saved but do nothing yet.
- An approval lists the window's selected rows, fields, choices and all its text, as far as the app tells macOS about them. It says that it
  can miss others: a colour or a picture without a name, for example, is not noticed. A text that is too long for the card is cut, and the card says at the top how much is missing. It also gets a code made
  from the whole text, so any change asks again.
- If a window cannot be read to its end, Maximus asks nothing: a step that needs a yes is left to you, and the bar says why. That happens when
  an app does not answer, when reading takes longer than two seconds, as on a very large page, and while a password is being typed.
- For a drag, only the window where it starts is read. Of the place where it ends, the card shows the control and the app.
- A control without a window, such as an icon in the Dock or on the desktop, still asks. The card then says that what it would affect could
  not be read. For a menu, the card shows the window that the app has in front, and says that the menu may be about something else.
- An app can use the same button again for another item. The card therefore begins with the words of the row that a button is in, or of the
  nearest group that has words. If neither is there, find the name further down on the card. A change of any word in the window asks again.
- A tick box or radio button that does not tell its state is listed as "State not told". Look at it in the window yourself.
- If a step changes after each of three yeses, it is left to you as well.
- If a window changes at every look for ten looks in a row, such as a page with a running clock or an app that builds its controls anew all
  the time, nobody could read and answer the card. Maximus then leaves the step to you and says so.
- After a password, Maximus looks and listens again once the app in front answers that no password field has the keyboard. With an app that
  never answers, it stays paused until you switch to another one.
- If you type in the bar at the moment Maximus begins to type, the bar loses the keyboard and your next letters go to the other
  app. That counts as taking over, so Maximus stops.
- Maximus only types while its own windows do not have the keyboard. With Settings or the practice window in front, it does not type.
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
- Scrolling, dragging and shortcuts in real apps cannot be tried by hand yet, because "Try each part" has no
  button for them. They have only been tested without sending anything.
- macOS ties permissions to one exact build, so it may ask again after a rebuild.
- One action can type at most 20,000 characters. The core refuses more.

## Layout

| Folder | What it holds |
|---|---|
| `Sources/MaximusKit` | Messages, the session that carries out what the core says, the bar's words, settings |
| `Sources/MaximusRustCore`, `CMaximusCore` | The link to the Rust core |
| `Sources/MaximusSystem` | Real screen, microphone, Accessibility and input |
| `Sources/MaximusDemo` | The practice world, the story and the scripted server |
| `Sources/MaximusUI`, `MaximusApp` | The windows, and the app itself |
| `Sources/MaximusSetup` | The first-time setup |
| `Sources/MaximusUpdate` | Looks for new versions, with Sparkle, and waits for the end of a task |
| `App`, `VERSION` | What goes into the app besides the program, and its version |

## For a real server

A type that conforms to `ServerLink` takes the place of `TryOutLink` in `Live.swift`. It must also do what `TryOutLink` does with
`session.onPassword`: set it, and drop there the last picture and any sound that was not sent yet. The session calls it at the
moment a password field gets the keyboard.
