# Roadmap

Steps are in order and have no dates. A step is done when its checks pass.

| Step | What it delivers | Done when |
|---|---|---|
| 1. Mac app with scripted replies | Bar, overlay, capture, input, takeover, Stop and approvals | Safety tests pass against a deliberately hostile script |
| 2. Model test | One comparison of the candidate action models | One model meets both the speed and the success target |
| 3. Live loop | Voice, changed-area pictures, actions while speaking, background checks | Corrections and interruptions work from end to end |
| 4. First version | Setup, settings, installer, hosted and self-hosted server, then Windows | The checks below pass |
| 5. Second version | Full-duplex speech | It handles interruptions and side conversations better than a turn-based voice |

## Checks for the first version

- No input is sent after Stop in 1,000 trials.
- No consequential action happens without approval anywhere in the test suite.
- No consequential action is repeated across 200 forced disconnects.
- No picture is sent while Maximus is stopped or offline.
- Every journey can be completed by keyboard alone and with VoiceOver.
- Someone outside the project can start their own server using only the documentation.
- Spoken commands are tested with corrections, negation, side conversations and "this one" references.
