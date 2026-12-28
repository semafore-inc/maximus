# Releasing Maximus for Mac

How the app that people download is made, what it may do, and what somebody has to set up once.

People download the disk image from our website. Maximus is not in the App Store, and we are not in the Apple Developer Program. So Apple has not checked
the app, and macOS blocks it the first time. The image and the download page say so, and say what to do. See "What this way cannot do".

**What has been tried for real,** by the tests, with throwaway keys and a small app: signing two versions, the update from one to the other with Sparkle, and refusing changed or
wrongly signed ones. **What a person still has to try once** is under "Try before the first release".

## Make an image

| Command | What it does |
|---|---|
| `scripts/release.sh build` | Builds for Apple silicon and Intel. Refuses to run with keys |
| `MAXIMUS_KEYS=<folder> scripts/release.sh finish` | Signs what was built, and puts everything for a release into `dist/release/` |
| `scripts/release.sh` | Both steps without keys, for a trial copy |
| `scripts/release/keys.sh make <new folder>` | Makes the two keys. Once and never again |
| `python3 -m unittest discover scripts/tests` | Tests the scripts with stand-ins for the tools of macOS. Everything with real signatures, updates and keychains runs only on GitHub, see below |

**Tests with real signatures or keychains run only on GitHub,** where `GITHUB_ACTIONS` is `true` and the Macs are thrown away. Elsewhere they skip themselves and say why. They use a keychain and a home folder of their own, but the service of macOS behind them is the
same for the whole Mac. It can show windows that ask for a password, and it can crash if a program that waits for an answer is stopped, which locks your own keychain too. So never set `GITHUB_ACTIONS` yourself. Push a branch and run the workflow `release` on it
instead: `gh workflow run release.yml --ref <branch>`. `scripts/tests/test_safe.py` holds the list of the tests that may run elsewhere.

It needs Rust for both kinds of Mac, once: `rustup target add aarch64-apple-darwin x86_64-apple-darwin`.

A release is these four files:

| File | What it is |
|---|---|
| `Maximus-<version>.dmg` | What people download. It holds the app, a link to the Applications folder and `Read me first.txt` |
| `Maximus-<version>.dmg.sha256` | Its checksum |
| `appcast.xml` | The signed list from which installed copies learn of the version |
| `download.html` | The page for the website, from `App/download.html`, with this version and its checksum. The image itself stays on GitHub |

**Without keys** the image is called `Maximus-<version>-trial.dmg`, and the script says that it is not for sharing. With only some of the keys the script stops and names the missing ones.

**A release comes from `main`.** With keys, the script refuses changes that are not in a commit, a commit that is not on `main` on GitHub (it asks there), a tag for this version on another commit, and an app that was built from another commit. The app names its commit as
`MaximusCommit` in its `Info.plist`. The script cannot check the folder of the client library in that way, so look at it yourself.

**The hosted Maximus** is offered only if `MaximusSignInAddress` in `App/Info.plist` holds the address of its sign-in service. It is empty now. A release takes it only from that
file, says which one it is, and stops if `MAXIMUS_SIGN_IN_ADDRESS` is still set in the shell. See [A Maximus that somebody hosts](docs/hosted.md).

**The connection to a server** comes from the client library. Name its folder in `MAXIMUS_CLIENT`, as [README.md](README.md) says. A release
without it is refused, because it could do nothing for people. A trial copy is still made, and the script says what is missing.
The library is linked into the program and has no file of its own to sign. If that ever changes, the script stops and names the new file.

### When the client library is published

Nobody outside can use Maximus before this has happened. **In the repository of semafore-sdk,** somebody who may publish there:

1. Publishes version 0.2.0 of the Python package `semafore` on PyPI, with files for macOS on Apple silicon (`macosx_11_0_arm64`) **and** Intel
   (`macosx_11_0_x86_64` or older), and for Linux, where the tests run.
2. Puts the Swift part into the public repository `semafore-inc/semafore-sdk`, with `Package.swift` in its root and the product `SemaforeClient`.
3. Pushes the tag `0.2.0` or `v0.2.0` there. SwiftPM finds the version through it.

**Then here,** in one pull request:

1. In `Package.swift`, `let publishedClient: Version? = "0.2.0"`. Run `swift package resolve`, and commit `Package.resolved` with it.
2. In `../server`, write the four lock files again. [Which semafore runs](../server/README.md#which-semafore-runs) has the commands, and
   `tests/test_which_runtime.py` says what is left to change, one failure at a time.
3. Run `scripts/licences.py /tmp/licences.txt`. If it stops at the client library, read its licence and add the checksum as the script says.
4. In `../README.md`, remove the box at the top and the section "The client library". Run `./start.sh` in a fresh clone, without any variable.

Only the Swift part is needed for the app to work. With semafore 0.1.1 the server takes one picture a second in place of four, and the app sends whole ones.

**Until the library is published, the GitHub workflow cannot make a release:** for a tag, its first job stops with that message. A release made on your own Mac works, with
`MAXIMUS_CLIENT` for `build` and `MAXIMUS_KEYS` for `finish`.

The version is in one place, the file `VERSION`. It must go up with every release.

`Licences.txt` in the app is made anew by `scripts/licences.py` on every build, from what is really in it: the Rust packages, the Rust
standard library, Sparkle, the client library, Python and the packages of the server. A part without a licence text, or with a licence that is not on the list in that file, stops the build.

## Set up once

1. **Make the keys:** `scripts/release/keys.sh make <new folder>`, best with a folder on an encrypted USB stick, so that they are never on the Mac itself. It makes a certificate of our own and the key for
   updates, and writes their public halves into `App/ReleaseKeys.plist`.
2. **Copy the folder to a second encrypted stick,** and keep it in another place. Nobody can make the same keys again. See "If a key is lost or stolen".
3. **Commit `App/ReleaseKeys.plist`.** From then on, the script refuses a release with any other keys.
4. **To release on GitHub:** `scripts/release/keys.sh github <folder>`. It makes the environment `release`, puts the keys into it, and sets it up so that only a
   tag `v*` can ask for them and only after your yes. It needs `gh`, signed in as an administrator of the repository.

If more than one person can push to the repository, also protect the tags `v*` with a ruleset, and let a second person approve.

## Release

1. Raise `VERSION` in a pull request and merge it.
2. On GitHub: `git tag v<version>` on that commit of `main`, `git push origin v<version>`, and approve the job `sign`. The workflow leaves a **draft** release. On your own Mac: run
   `scripts/release.sh build` while the USB stick with the keys is not connected. Then connect it, run `MAXIMUS_KEYS=<folder> scripts/release.sh finish`. Its last line says how to
   make the tag on the right commit. Push the tag, and make the draft with
   `gh release create v<version> --draft --verify-tag --title "Maximus <version>" dist/release/Maximus-<version>.dmg* dist/release/appcast.xml dist/release/download.html`.
3. Try it: download the image from the draft with a browser, and open it as `Read me first.txt` says.
4. Publish the draft, and leave "Set as the latest release" on. From then on, people are offered the update. Never publish it without `appcast.xml`, and
   never as a pre-release if people should get it.
5. Put `download.html` on the website.

## Try before the first release

The tests cannot press the buttons of macOS, and must not give permissions on somebody's Mac. So a person does this once, with two versions, on a Mac or a user account that never had
Maximus:

1. Download version 1 with a browser and open it. macOS must stop it, and "Open Anyway" must be in System Settings. If macOS says "damaged" instead, stop: something is wrong with the signature.
2. Allow Screen Recording, Accessibility and the microphone in setup, and sign in or save a token.
3. Publish version 2 in a test repository (change `repository` in `scripts/release.sh` on a branch), and update from the menu.
4. Maximus must open by itself, without a new warning. All three permissions must still work, and nobody may have to sign in again.

## What the app may do

It has two entitlements:

| Entitlement | Why |
|---|---|
| `com.apple.security.device.audio-input` | The hardened runtime otherwise blocks the microphone, and people can talk to Maximus. macOS still asks each person |
| `com.apple.security.cs.disable-library-validation` | macOS otherwise loads only libraries of the same Apple team, and we have none, so Sparkle could not be loaded. A stricter rule of our own takes its place: `sign.sh` writes into the signature that the app loads only what belongs to macOS and this one build of Sparkle |

The hardened runtime and that rule matter more here than for most apps: whatever gets into Maximus can use its permissions. The tests try both ways in, a library that is pushed in from outside and one that
takes Sparkle's place. The rule has one price: on Apple silicon, the app does not start if somebody ticks "Open using Rosetta" for it. There is no reason to.

Seeing the screen, clicking and typing need no entitlement. The person allows them in System Settings. These are left out on purpose:

- **App sandbox.** An app in it may not click or type in other apps, which is what Maximus is for.
- **Other exceptions to the hardened runtime**, such as unsigned memory or debugging. Nothing in Maximus needs them.
- **Apple Events, camera, contacts, calendars, location.** Maximus does not use them.

macOS shows our own words for the microphone and for the local network. For Screen Recording and Accessibility it has no place for them, so
setup explains both before macOS asks.

| Permission | Our words |
|---|---|
| Microphone | "So that you can talk to Maximus. It listens only while the bar says “Mic on”. What you say goes only to the server that you chose." |
| Local network | "So that Maximus can reach your own server, if you choose one on your home or office network." |
| Screen Recording | In setup: "To help, Maximus has to see the buttons and text in your apps. It looks only while it works on something you asked for." |
| Accessibility | In setup: "This lets Maximus press buttons and type for you, and read the name of a button before it presses it." |

## Updates

Two ways were compared, with the documentation of [Sparkle](https://sparkle-project.org/documentation/) 2.11:

| | Sparkle | Only saying that there is a new version |
|---|---|---|
| Who gets a fix for a security hole | Nearly everybody, with one press | Those who download, drag and replace it by hand |
| Who checks the new version | The app checks our signature before anything changes | Only the person, who has to find the right page and compare the checksum |
| New code in the app | A well-known framework with a program that installs | A small request |
| What can go wrong | Whoever has the update key and can publish a release can send an update to everybody | People stay on an old version, or land on a false page |

**We use Sparkle.** Maximus can see the screen and type, so an old version with a known hole is the greater danger. It is set up tightly:

- **Always signed.** The list of versions and the image carry our own signature (EdDSA). Sparkle needs nothing from Apple for that. The image is checked before it is even opened, and
  a changed one, or one that somebody else signed, is refused. By default, Sparkle would take a list without our signature 20 days after it saw the first one. We have switched that off
  (`SUSignedFeedFailureExpirationInterval` is 0). The tests try all of this with the real Sparkle.
- **An old list is still a signed list.** Whoever can change the files of our releases on GitHub could put an older list back. Maximus never installs an older version, but it would say that there is nothing new, and so
  hide an update that closes a security hole. Nothing in the app notices this. After such a release, look from outside whether `releases/latest/download/appcast.xml` names it, and announce it in another place too.
- **One key decides.** Without an Apple team, only the update key counts. Sparkle could accept a new key if Apple vouched for us, and we have switched that off, because nobody does.
  Somebody who can only change files on GitHub cannot send out an update. Somebody who can push a `v*` tag *and* approve the job can, which is why a second person should approve.
- **Never in the middle of a task.** No update is shown or installed while Maximus listens, works, waits for a yes or is paused. It waits until nothing has
  happened for five seconds, so while the microphone stays on, updates wait too. While the connection is lost, for two minutes, because the task may go on.
- **Never by itself.** Every update waits for a press. Setup says that Maximus looks once a day, and where, and it can be turned off there.
- **Nothing about the person** is sent. Sparkle's system profile is off. GitHub sees the request, as for any download.
- **No warning again.** Sparkle has checked the new version, so macOS does not ask for "Open Anyway" after an update.
- Trial copies have another name (`inc.semafore.maximus.dev`), hold no key and never look for updates.

## What stays after an update

**The permissions.** macOS remembers Screen Recording, Accessibility and the microphone for the app's *designated requirement*. Without any certificate, that is the exact build, so every update would ask
again. With our own certificate it is the name `inc.semafore.maximus` and that certificate, so it is the same for every version. The release script stops if a signature says anything else, and the tests compare two versions. macOS does not have to trust
the certificate for this. That macOS really keeps the permissions has to be tried once by hand, see above.

**The saved sign-ins.** The keychain is stricter: without an Apple team, it ties each entry to the exact build. So during an update from the menu, the old version passes its entries to the new one (`Handover.swift`).
Not everything can be passed on:

- Somebody who replaces the app **by hand** with a new image is asked for the password of the Mac, once for each saved entry. "Always Allow" ends that until the next version. If Maximus then cannot change or remove
  an entry, delete the entries that begin with "Maximus" in Keychain Access and sign in again.
- Somebody who **quits** Maximus while a downloaded update waits gets the new version too, but it does not start at once, so nothing can be passed on. macOS then asks as above.
- If the new version cannot save an entry, a copy of only that one stays for its next start, but only until macOS locks it after some minutes.
- If the new version does not start within a few minutes, because the Mac restarts or the last step of the update fails, the person signs in again.
- On a Mac without a Secure Enclave, the key for the hosted Maximus cannot be read out, so it cannot be passed on. macOS asks there after each update.

## Where the keys go

The private halves are in the folder that `keys.sh` made, in your copy of it, and, if you want, in the environment `release` on GitHub. Nowhere else. **Building runs code from others,** such as the build scripts of
Rust packages, and on your own Mac that code can read every file that you can. So the script does not build while it has keys, and the folder should be on a USB stick that is not connected then. Do not leave a copy on the Mac.
**This does not make your own Mac safe.** Bad code in a build could leave a program running that waits for the stick, or change Sparkle's tools in `.build`, which `finish` uses. On GitHub neither is possible, because the job with the keys runs on
another machine and fetches the tools again. So make releases there once the client library is published. Until then, the safest way is a second Mac: build on one, copy `dist/release/Maximus.app` to the same place in a fresh checkout of the same commit on the
other, get Sparkle's tools there with the two commands under "Get Sparkle's tools" in `release.yml`, and connect the stick only to that one.

Passwords and the update key go to other tools through standard input, and never into arguments, which everybody on a computer can read. `security` takes the certificate only as a file. That file and a keychain for this one
release lie in a private, temporary folder, which is deleted at the end, also after an error. Your own keychains and their settings are not touched.

On GitHub, the job that builds runs code from others and gets no keys. The job with the keys builds nothing, takes only the app from the first job, and
gives it its description and its rights from the source again. The job that may write to the repository has no keys.

## If a key is lost or stolen

| What | What happens, and what to do |
|---|---|
| The certificate is **lost** | Updates still work, but the new certificate makes Maximus another app to macOS. Everybody gives the three permissions once more and signs in once more. Replace it as below, and say so in the release |
| The certificate is **stolen** | Somebody can make a program that macOS takes for Maximus. If a person opens it on a Mac where Maximus has its permissions, it can see the screen and type without asking. Nobody can revoke a certificate of our own, not even Apple. Release with a new one at once, as below, tell people, and ask them to remove the old "Maximus" in Privacy & Security under all three permissions |
| The update key is **lost** | Installed copies can never be updated again. People have to download the app by hand. With the same certificate, they keep their permissions |
| The update key is **stolen** | Together with the right to publish on GitHub, it is enough to send an update to everybody. First make sure that nobody else can publish. Then release once more with the old key, and with the new public key in the app. Whoever installs that version is safe again and gets the next ones. Whoever skips it has to download the app by hand. Such a false update would not have the permissions, unless the certificate was stolen too |
| **Both** are lost | People download the app again and give the permissions again |

**To replace one key,** empty its entry in `App/ReleaseKeys.plist` and run `keys.sh make <new folder>` again. It makes only the missing one, and says what to copy from the old folder. While both entries are filled it refuses, so that
nobody replaces a key by accident. Then run `keys.sh github` again, if you release there.

A stolen update key needs one step more: that one release is signed with the old key, while the app in it already names the new one. The script refuses that on purpose, so it needs a change that somebody else reads.

## What this way cannot do

Without the Apple Developer Program:

- **Everybody gets a warning the first time,** and needs System Settings to get past it. Some people will stop there, and they are not wrong: Apple warns that this is a common way for a Mac to be infected.
- **Apple has not looked for malware,** and cannot block a false Maximus for us or revoke our certificate.
- **Macs of companies and schools** can forbid such apps altogether. Then "Open Anyway" is missing, and only the people who look after the Mac can change that.
- **No App Store and no TestFlight.** Maximus could not be in the App Store anyway, because apps there may not click and type in others.
- **Not in the official collection of Homebrew,** which takes only apps that macOS opens without a warning.
- **No features that need a profile from Apple,** such as iCloud, push messages, Sign in with Apple, or a keychain that several apps share.
- **Saved sign-ins** need the detour above.
- **Sparkle checks less about itself.** With an Apple team, its installer also checks which app is talking to it. The signature of the update is checked in any case.

If this changes one day: with a certificate from Apple, macOS takes Maximus for another app once, and everybody gives the permissions once more.
