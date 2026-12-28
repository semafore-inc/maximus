# A Maximus that somebody hosts

> **Nobody offers this today.** The app has the code for it, and shows nothing of it while `MaximusSignInAddress` in
> `App/Info.plist` is empty. Most people never need this page: the app runs its own server.

Somebody can run Maximus for people who do not want a server of their own. The app then signs in at the service that
[`server/deploy/SIGN_IN.md`](../../server/deploy/SIGN_IN.md) describes. `MaximusSignInAddress` in `App/Info.plist` holds its address. **While that is empty, the app offers no sign-in**, neither in setup nor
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
  connects only because it runs, except for [the live view](behaviour.md#the-live-view), which keeps it connected until you pause it. `Staying.swift` has the rule. Other servers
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
- **Settings** shows the Macs that are signed in, removes them, signs out, and deletes everything at the service. Signing out works without the
  service too. Deleting does not, so the key stays until it has worked.

The tests start the real service with a made-up identity provider, both only on this Mac. They never open a sign-in page and never touch the
Keychain. They need the folder `server/deploy` of a checkout that has the service, and a Python with what it needs:

```bash
export MAXIMUS_SIGNIN_SOURCE=/path/to/server/deploy
export MAXIMUS_SERVER_PYTHON=/path/to/python
swift test --filter MaximusSignInTests
```
