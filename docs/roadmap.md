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

Checked against the code. "Works" means that the code is there, not that it was tried with a real model or a real
voice. Tests use made-up screens, speech and models.

| Feature | State | Where |
|---|---|---|
| Bar, drawings on the screen, approval card, setup, settings | Works | [`MaximusUI`](../mac/Sources/MaximusUI), [`MaximusSetup`](../mac/Sources/MaximusSetup) |
| Safety rules and approvals on the device | Works | [`safety.rs`](../core/src/safety.rs), [`approval.rs`](../core/src/approval.rs) |
| Stop and takeover | Works | [`core/src/machine`](../core/src/machine), [`PersonWatcher.swift`](../mac/Sources/MaximusSystem/PersonWatcher.swift) |
| Connection from the app to a server | Works when built with `MAXIMUS_CLIENT`. The client library is not published, so a default build has no connection | [`Package.swift`](../mac/Package.swift) |
| Live server | Works with a model: vLLM, a hosted service or a script. No model is chosen or measured | [`models/`](../server/src/maximus_server/models) |
| Speech to text on the Mac | Works on Apple silicon, in English, after the person downloads it | [`MaximusHearing`](../mac/Sources/MaximusHearing) |
| Speech to text on the server | Works with a recogniser that you run and a newer Semafore than 0.1.1. With 0.1.1 the server starts without voice | [`speech.py`](../server/src/maximus_server/speech.py), [`__main__.py`](../server/src/maximus_server/__main__.py) |
| Spoken yes or no to an approval | Works with speech on the Mac. A spoken yes does not count while the Mac plays sound through anything but headphones | [`ShortAnswer.swift`](../mac/Sources/MaximusKit/ShortAnswer.swift), [`PlayedSound.swift`](../mac/Sources/MaximusKit/PlayedSound.swift) |
| Corrections, giving up, side talk, cut sentences | Works. The quick word rules are English. In other languages the model decides | [`hearing.py`](../server/src/maximus_server/hearing.py), [`rules.py`](../server/src/maximus_server/rules.py) |
| Recovery from a stale click | Works: a spot that changed ends the step as `screen_moved`, and the model looks again | [`advance.rs`](../core/src/machine/advance.rs), [`results.py`](../server/src/maximus_server/results.py) |
| Outcome checks | Works: before a request is called done, and for steps that may not have run or would be repeated. Not every step | [`proof.py`](../server/src/maximus_server/proof.py) |
| Sending only changed areas | Works with a newer Semafore than 0.1.1 and a server that offers it | [`ServerConnection.swift`](../mac/Sources/MaximusLink/ServerConnection.swift), [`pictures.py`](../server/src/maximus_server/pictures.py) |
| 4 pictures a second | Works with a newer Semafore than 0.1.1. With 0.1.1, 1 a second | [`newer.py`](../server/src/maximus_server/newer.py) |
| Displays | Only the main display | [`ScreenCapture.swift`](../mac/Sources/MaximusSystem/ScreenCapture.swift), [`Live.swift`](../mac/Sources/MaximusSystem/Live.swift) |
| "Model speed" and "Keep focus on your app" | Only saved. They do nothing | [`Settings.swift`](../mac/Sources/MaximusKit/Settings.swift) |
| Exact commands such as "scroll down" handled on the device | Not built | |
| Latency benchmarks | The tools work with made-up models. No real model was measured | [`server/bench`](../server/bench/README.md) |
| Signed download | Release scripts exist. No release is published | [`RELEASING.md`](../mac/RELEASING.md) |
| Hosted server | Code and sign-in service exist. [Its README](../server/deploy/README.md) says that nothing is deployed | [`server/deploy`](../server/deploy) |
| Spoken replies | Not built | |
| Windows app | Not built | |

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
