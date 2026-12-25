# Signing in

A person signs in once in the browser. From then on the Mac proves who it is with a key that it made itself, and gets a
grant for each session. **The app contains no secret, there is no shared token, and access can be taken away within
seconds.** Our side is built and tested with a made-up identity provider. The app's side is not built yet.

```
 Mac                       Sign-in service              Identity provider       Semafore
  │  makes a key pair            │                             │                    │
  │── browser: sign in ─────────────────────────────────────>  │                    │
  │ <──────────── code ─────────────────────────────────────── │                    │
  │── code, public key ───────>  │── code ──────────────────>  │                    │
  │ <─────────── device ──────── │ <──────── who it is ─────── │                    │
  │                              │                                                  │
  │── "connect", signed ──────>  │── one grant, please ──────────────────────────>  │
  │ <─ grant, for 60 seconds ─── │ <─────────────────────────────────────────────── │
  │══ opens the session with the grant ═══════════════════════════════════════════> │
  │── "this session is mine" ─>  │── who is here? end those who may not ─────────>  │
```

## Signing in, step by step

1. **The app makes a key pair** on the curve P-256, in the Secure Enclave where there is one. It cannot be copied from
   there. The [thumbprint](https://www.rfc-editor.org/rfc/rfc7638) of the public key is the name of the device.
2. **It asks `GET /v1/sign-in`** for the address of the identity provider, the client, the redirect address and the
   scope. The app is shipped only with the address of our service.
3. **It opens the browser** with OpenID Connect and PKCE. It adds a random `state`, the `code_challenge`, and the name
   of the device as `nonce`. The provider signs that `nonce`, so a stolen code cannot be used with another key.
4. **It sends `POST /v1/devices`** with `code`, `verifier` and `key` (the public key as a JWK with `kty`, `crv`, `x`,
   `y`). The service redeems the code, checks the signed answer, and looks whether the address may use this server. The
   app never sees a token of the identity provider.

## Opening a session

1. **`POST /v1/connect`** returns `url`, `grant`, `expires_at`, `max_duration_s` and `session`. If there is no place
   yet, it returns no grant but [`starting`, `full` or `cannot_start`](#all-requests), and the app asks again.
2. **The app opens `url`** with `Authorization: Bearer <grant>`. A grant works once, within a minute.
3. **If `session` was `null`**, the app reads the name of the session from the header `X-Semaphore-Session-ID` of the
   answer and sends it with `POST /v1/sessions` as `{"session": "..."}`. An older Semafore does not say which session a
   grant opens, so the app has to. A session that nobody claims within 30 seconds is ended.
4. **After an end**, the app starts again at 1. Close code 1008 with `max_duration` is normal after an hour. For the
   contract's `resume` see [SHAPE.md](SHAPE.md#a-deployment).

## All requests

Each request except `GET /v1/sign-in` carries `Authorization: Bearer <JWT>`, signed by the device with ES256:

| | |
|---|---|
| Header `kid` | The name of the device |
| `aud` | The address of the service |
| `act` | Method and path, such as `POST /v1/connect` |
| `iat`, `exp` | At most 120 seconds apart |
| `jti` | 16 to 64 random characters of base64url. Each works once |

| Request | Answer in `data` |
|---|---|
| `GET /v1/sign-in` | What the app needs for the browser |
| `POST /v1/devices` | `device`, `expires_at` |
| `POST /v1/connect` | A grant |
| `POST /v1/sessions` | Nothing. The session belongs to this device |
| `GET /v1/devices` | The person's devices: `device`, `this`, `since`, `used` |
| `DELETE /v1/devices/{device}` | Nothing. That device is out, and its session ends at once |
| `DELETE /v1/me` | Nothing. The person is forgotten, and their sessions end at once |

Answers look like `{"ok": true, "data": {...}, "error": null}`. If `ok` is false, `error` is one of:

| `error` | What the app does |
|---|---|
| `sign_in_again` | Shows the sign-in |
| `sign_in_failed`, `not_invited`, `blocked` | Says so |
| `daily_limit` | Says that the time for today is used up |
| `too_fast`, `try_again` | Waits, and tries again |
| `starting`, `full`, `cannot_start` | Says so, and asks again after `ask_again_s`. These come with `data`, and [the contract](../../contract/README.md#before-a-session-is-open) says what is in it |
| `wrong_time` | Says that the clock of the Mac is wrong |
| `bad_proof`, `used_before`, `bad_request`, `bad_key`, `too_large`, `no_such_session`, `no_such_device` | A mistake in the app |

## What ends when

| | Ends after |
|---|---|
| A signature | 2 minutes at most, and after one use |
| A grant | 60 seconds, or one use |
| A session | An hour (`MAXIMUS_LIMIT_SESSION_SECONDS`). The app then connects again by itself |
| A device | 30 days (`MAXIMUS_LIMIT_DAYS`). Then the person signs in again |

**Taking access away.** A person removes a device, or everything, in the app. The operator runs
`python3 -m maximus_signin block someone@example.com` where the service runs. The next request is refused, and open
sessions end within about 10 seconds. Taking somebody off `MAXIMUS_SIGNIN_ALLOW` alone counts only from their next
sign-in, so block them too. If the service itself is down, a session ends after an hour at the latest, and nobody can
open a new one.

**Limits for each person**

- One session at once, where a new one ends the oldest (`MAXIMUS_LIMIT_SESSIONS`), and 5 devices
  (`MAXIMUS_LIMIT_DEVICES`).
- 240 minutes a day in UTC with an open request (`MAXIMUS_LIMIT_MINUTES_A_DAY`), and 720 minutes connected
  (`MAXIMUS_LIMIT_CONNECTED_MINUTES_A_DAY`), with or without work. Both end in `daily_limit`. Both can be `off`. These
  values are for a server that others use. **Whoever hosts it for themselves can switch off the limit on connected
  time.**
- 24 starts of the server a day (`MAXIMUS_LIMIT_STARTS_A_DAY`, or `off`), because each costs money, also if no session
  follows. This ends in `daily_limit` too. A machine of your own starts by itself, so nothing is counted there.
- Each grant costs at least 40 seconds of both, because a session can last that long before the service knows whose it
  is. What was too much of the first is given back once the server reports about the session.
- **A try that opened no session costs nothing.** The 40 seconds are given back after about a minute and a half, if the
  platform says that the session never began. If it opens later after all, because the grant has waited in line, it
  costs them again. An older Semafore does not name the session, so there they stay used.
- 12 grants a minute, 3 at once that nobody has claimed yet, and 60 questions a minute, also those that get no grant.
  So after a failure the app should wait longer each time, up to a minute.

**The server says how long requests were open, never the Mac.** A server of your own is asked. On Semafore the server
cannot call anybody, so it writes a line with names of sessions and seconds to its output every 10 seconds, and the
service reads that with a key of its own. Time that no report covers counts as open: when the output cannot be read,
when a copy has crashed, or when the live server cannot tell. A late report corrects it.

If the service cannot see the open sessions for a minute, it gives no grants, because no limit would hold then.

## If something is stolen

| What | What a thief can do |
|---|---|
| The app | Nothing |
| A grant from the network | Open one session within a minute, if faster than the Mac. It ends after 30 seconds, because nobody can claim it |
| A signed request | Nothing. It was used, or it expires within minutes |
| The code from the browser | Nothing without the verifier and the key of the Mac |
| An unlocked Mac | What its owner can do, until the device is removed |
| The database | See digests and public keys. Neither opens anything |
| The service's keys for Semafore | Open sessions, list them and end them, for this one app. Replace the keys |

## Running the service

It is a small container without a GPU: `docker build -f deploy/Dockerfile --target signin server`. It needs an address
with encryption, a folder that lasts (`/data`), and **only one copy may run**. It cannot run on Semafore itself, where
every address needs a grant and no folder lasts. Any host for small containers will do. It takes little: a request at a
sign-in, two for each session, and one look at the open sessions every 10 seconds. While the server starts, it holds one
connection to the gateway.

It allows 10 sign-ins a minute from one address, and 60 from all together. Behind a proxy it needs
`FORWARDED_ALLOW_IPS`, the address of that proxy. Without it, everybody seems to come from the proxy.

| Setting | Meaning |
|---|---|
| `MAXIMUS_SIGNIN_URL` | Its own address, as the app knows it |
| `MAXIMUS_SIGNIN_ALLOW` | Addresses, `@domains`, or `anyone`, with commas between them. The identity provider must have checked the address, or nobody could block it |
| `MAXIMUS_SIGNIN_DATA` | The folder that lasts. Default: `/data` |
| `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_REDIRECT_URI` | The identity provider. Register the app as a public or native client with PKCE |
| `OIDC_CLIENT_SECRET_FILE` | Only if the provider insists on a secret. It stays in the service |
| `MAXIMUS_SIGNIN_PLATFORM` | `semafore` or `own` |
| `SEMAFORE_API`, `SEMAFORE_GATEWAY`, `SEMAFORE_ORG`, `SEMAFORE_APP` | For `semafore`: the two addresses, the organization and the app |
| `SEMAFORE_KEYS` | For `semafore`: a folder with four keys, in the files `mint` (`sessions:mint`), `list` (`apps:read`), `end` (`sessions:end`) and `logs` (`logs:read`), each for this app only. Without `logs`, all connected time counts as open |
| `MAXIMUS_START_MINUTES` | How long the server takes to start, until the service has seen it once. Default: 12 |
| `MAXIMUS_SERVER_URL`, `MAXIMUS_GRANT_PRIVATE_FILE` | For `own`: the address of the server, and the private key whose public half is its `MAXIMUS_GRANT_KEY` |

**The keys for Semafore expire after 30 days at most.** The service reads the files at each use, so put new keys there
before that. **Every session of the app must come through this service.** Others are ended after 30 seconds.
