# Testing the Mac app

What the tests cover, how to run them against a real server, and what only a person can try.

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

## Test it against the real server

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
