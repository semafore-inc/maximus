# Roadmap

Steps are in order and have no dates. A step is done when its checks pass.

| Step | What it delivers | Done when |
|---|---|---|
| 1. Mac app with scripted replies | Bar, overlay, capture, input, takeover, Stop and approvals | Safety tests pass against a deliberately hostile script |
| 2. Model test | One comparison of the candidate action models | One model meets both the speed and the success target |
| 3. Live loop | Voice, changed-area pictures, actions while speaking, background checks | Corrections and interruptions work from end to end |
| 4. First version | Setup, settings, installer, hosted and self-hosted server, then Windows | The checks below pass |
| 5. Second version | Full-duplex speech | It handles interruptions and side conversations better than a turn-based voice |

## Where it stands

Checked against the code. "Works" means that the code is there and has tests. One person has used the app and the server on a
real Mac with a hosted model, but not every row of this table was tried that way. Tests use made-up screens, speech and models.

| Feature | State | Where |
|---|---|---|
| Bar, drawings on the screen, approval card, settings | Works. The bar says one thing at a time | [`MaximusUI`](../mac/Sources/MaximusUI), [`BarWords.swift`](../mac/Sources/MaximusKit/BarWords.swift) |
| Setup | Works: Connect, Screen, Control and Voice. It names the service that gets the pictures, if the server says which | [`MaximusSetup`](../mac/Sources/MaximusSetup) |
| Safety rules and approvals on the device | Works | [`safety.rs`](../core/src/safety.rs), [`approval.rs`](../core/src/approval.rs) |
| Stop and takeover | Works | [`core/src/machine`](../core/src/machine), [`PersonWatcher.swift`](../mac/Sources/MaximusSystem/PersonWatcher.swift) |
| The server inside the app | Works: the app brings the server and a Python, starts it, ends it, and keeps the key for the model in the Keychain | [`MaximusServer`](../mac/Sources/MaximusServer) |
| Connection from the app to a server | Works when built with `MAXIMUS_CLIENT`. The client library is not published, so a default build has no connection | [`Package.swift`](../mac/Package.swift) |
| Live server | Works with a model: a hosted service, vLLM or a script. Settings choose the model. None is measured | [`models/`](../server/src/maximus_server/models) |
| Two loops in the server | The thin loop does the work. `MAXIMUS_LOOP=old` brings back the one before it. Which one does real tasks better is not measured yet | [`thin/`](../server/src/maximus_server/thin) |
| Speech to text on the Mac | Works on Apple silicon, in English, after the person downloads it | [`MaximusHearing`](../mac/Sources/MaximusHearing) |
| End of a spoken sentence | Works with speech on the Mac: the quiet that ends it depends on how the sentence ends, between 0.3 and 1.2 seconds. The times are guesses, not measured with real voices | [`Endpoint.swift`](../mac/Sources/MaximusKit/Endpoint.swift) |
| Spoken "stop" without the server | Works with speech on the Mac, while there is work, and only if nothing else is said with it. English | [`SpokenStop.swift`](../mac/Sources/MaximusKit/SpokenStop.swift) |
| Speech to text on the server | Works with a recogniser that you run and a newer Semafore than 0.1.1. With 0.1.1 the server starts without voice | [`speech.py`](../server/src/maximus_server/speech.py), [`__main__.py`](../server/src/maximus_server/__main__.py) |
| Spoken yes or no to an approval | Works with speech on the Mac. A spoken yes does not count while the Mac plays sound through anything but headphones | [`ShortAnswer.swift`](../mac/Sources/MaximusKit/ShortAnswer.swift), [`PlayedSound.swift`](../mac/Sources/MaximusKit/PlayedSound.swift) |
| Corrections, giving up, side talk, cut sentences | Works. The quick word rules are English. In other languages the model decides | [`hearing.py`](../server/src/maximus_server/hearing.py), [`rules.py`](../server/src/maximus_server/rules.py) |
| Show, do, help or watch | Works: the server holds each request to one of the four, and the bar says "Showing you where", "Your turn" or "Watching for". Watching needs the live view and stops after 30 minutes | [`guiding.py`](../server/src/maximus_server/guiding.py), [`watching.py`](../server/src/maximus_server/watching.py), [`RequestMode.swift`](../mac/Sources/MaximusKit/RequestMode.swift) |
| Short commands such as "scroll down" on the device | Works for a fixed list of English phrases, if nothing else is under way. The core judges the step as any other, and gives the words to the server if it cannot run at once | [`SimpleRequest.swift`](../mac/Sources/MaximusKit/SimpleRequest.swift), [`here.rs`](../core/src/machine/here.rs) |
| Starting before the sentence is over | Works for steps that change nothing, and for switches and a short list of buttons that one more click undoes, once their part of the sentence is over | [`harmless.py`](../server/src/maximus_server/harmless.py), [`clear.py`](../server/src/maximus_server/clear.py) |
| Does the step fit the request | Works: a step that goes beyond the words is held, and the person is asked. English. Asking the checking model as well is off by default | [`intent.py`](../server/src/maximus_server/intent.py) |
| No step twice by mistake | Works: a step that may have run is looked for before one more goes out, also if its request failed and the person goes on with it, and one that was turned down twice for the same reason is not sent again | [`effects.py`](../server/src/maximus_server/effects.py), [`unsettled.py`](../server/src/maximus_server/unsettled.py), [`results.py`](../server/src/maximus_server/results.py) |
| Unfinished requests | Works: the bar says what was done and what was not. Continue goes on, Show me where points, and Try again asks only for what is left | [`NotFinished.swift`](../mac/Sources/MaximusKit/NotFinished.swift), [`Trail.swift`](../mac/Sources/MaximusKit/Trail.swift) |
| Writing to Maximus while it works | Works: keys and text for other apps wait while the bar's field holds words | [`PersonPause.swift`](../mac/Sources/MaximusKit/PersonPause.swift) |
| Recovery from a stale click | Works: a spot that changed ends the step as `screen_moved`, and the model looks again | [`advance.rs`](../core/src/machine/advance.rs), [`results.py`](../server/src/maximus_server/results.py) |
| Outcome checks | Works: before a request is called done, and for steps that may not have run or would be repeated. Not every step | [`proof.py`](../server/src/maximus_server/proof.py) |
| Sending only changed areas | Works with a newer Semafore than 0.1.1 and a server that offers it | [`ServerConnection.swift`](../mac/Sources/MaximusLink/ServerConnection.swift), [`pictures.py`](../server/src/maximus_server/pictures.py) |
| 4 pictures a second | Works with a newer Semafore than 0.1.1. With 0.1.1, 1 a second | [`newer.py`](../server/src/maximus_server/newer.py) |
| Displays | One at a time: the one with the window in front or under the pointer. Steps and the cursor work on each. Not yet tried on a Mac with two displays | [`DisplayWatch.swift`](../mac/Sources/MaximusSystem/DisplayWatch.swift), [`ScreenCapture.swift`](../mac/Sources/MaximusSystem/ScreenCapture.swift), [`Live.swift`](../mac/Sources/MaximusSystem/Live.swift) |
| "Keep focus on your app" | Works for a plain click on a native button, checkbox, radio button, disclosure triangle or link. Web pages, keys and text are as before. Not tried app by app | [`QuietPress.swift`](../mac/Sources/MaximusSystem/QuietPress.swift) |
| A setting for the model's speed | Not built. The setting that did nothing is gone | |
| Messages without a second question | [Defined, but not in use](safety.md#messages-without-a-second-question). Every message asks | [`requested.rs`](../core/src/requested.rs) |
| Which versions run | Works: Settings > About, the server's log, and a command for your own server | [`revisions.py`](../server/src/maximus_server/revisions.py), [`deploy/revisions.py`](../server/deploy/revisions.py) |
| Where the person waited | Works: the server's log gives each request's waits by cause, in numbers only | [`waiting.py`](../server/src/maximus_server/waiting.py) |
| Latency benchmarks | The tools work with made-up models. No real model was measured | [`server/bench`](../server/bench/README.md) |
| Comparing models on the same recorded cases | The tool works with scripted models. No real model was compared | [`modeleval`](../server/bench/modeleval/README.md) |
| Signed download | Release scripts exist. No release is published | [`RELEASING.md`](../mac/RELEASING.md) |
| Hosted server | Code and sign-in service exist. [Its README](../server/deploy/README.md) says that nothing is deployed | [`server/deploy`](../server/deploy) |
| Spoken replies | Not built | |
| Windows app | Not built | |

### What is still open

- **The Swift client library.** Until it is published, nobody else can use the app.
  [What has to happen](../mac/RELEASING.md#when-the-client-library-is-published) is written down.
- **The two loops of the server.** The [comparison on real tasks](../server/bench/realtasks/README.md) has not been run. After it, one of them goes.
- **A comparison of real models.** The tool and the cases are there. Until it has run, nobody knows which model to use, or
  how fast and how good Maximus is.
- **The newer Semafore.** 4 pictures a second, changed areas and live words on the server need version 0.2.0, which is
  not on the package index. The lock files stay at 0.1.1 until it is
  ([how to see which one runs](../server/README.md#which-semafore-runs)). The Swift client comes with it.
- **The server's session** is still one object, built from a long chain of classes. Splitting it into parts that can be
  read and tested alone is not done.
- **[`Session.swift`](../mac/Sources/MaximusKit/Session.swift)** in the Mac app has more than 1,600 lines and does too many
  things. Splitting it is not done.
- **A real Mac.** Tests cannot reach the screen, the microphone, the permissions or other people's apps. The app's README
  lists [what to try by hand](../mac/docs/testing.md#try-the-real-parts-by-hand). The times that end a spoken sentence, silent
  presses in different apps, and calling off a drag need it most.

Of the checks below, the first and the third have tests in [`roadmap.rs`](../core/tests/roadmap.rs), which run the
core against a made-up app and server. The others have not been verified as met.

## Checks for the first version

- No input is sent after Stop in 1,000 trials.
- No consequential action happens without approval anywhere in the test suite.
- No consequential action is repeated across 200 forced disconnects.
- No picture is sent while Maximus is stopped or offline.
- Every journey can be completed by keyboard alone and with VoiceOver.
- Someone outside the project can start their own server using only the documentation.
- Spoken commands are tested with corrections, negation, side conversations and "this one" references.
