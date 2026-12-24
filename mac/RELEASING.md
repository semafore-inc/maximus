# Releasing Maximus for Mac

How the app that people download is made, what it may do, and what somebody has to set up once.

**Not tried yet:** signing with a real certificate, notarising, stapling and the GitHub workflow. They need accounts that do
not exist yet. The tests replace Apple's tools with stand-ins. What has been tried for real is the unsigned image.

## Make an image

| Command | What it does |
|---|---|
| `scripts/release.sh` | Builds for Apple silicon and Intel and makes `dist/release/Maximus-<version>.dmg` with a checksum |
| `scripts/release.sh build` | Only builds. Needs no keys |
| `scripts/release.sh finish` | Only signs, notarises and packs what was built |
| `python3 -m unittest discover scripts/tests` | Tests the scripts, with stand-ins for Apple's tools |

It needs Rust for both kinds of Mac, once: `rustup target add aarch64-apple-darwin x86_64-apple-darwin`.

**Without keys** the image is called `Maximus-<version>-unsigned.dmg` and the script says that it is not signed. It is for your own
Mac. With only some of the keys the script stops and names the missing ones.

**The hosted Maximus** is offered only if `MaximusSignInAddress` in `App/Info.plist` holds the address of its sign-in service. It is empty now. Read "The hosted
Maximus" in [README.md](README.md) before you fill it in: with a service that runs on Semafore, sessions do not last yet.

**The connection to a server** comes from the client library. Name its folder in `MAXIMUS_CLIENT`, as [README.md](README.md) says. A signed release
without it is refused, because people could only practise with it. An unsigned image is still made, and the script says what is missing.
The library is linked into the program and has no file of its own to sign. If that ever changes, the script stops and names the new file.

**Until the library is published, the GitHub workflow cannot make a release:** for a tag, its first job stops with that message. After that, put a versioned
dependency into `Package.swift` in place of the variable.

The version is in one place, the file `VERSION`. It must go up with every release.

`Licences.txt` in the app is made anew by `scripts/licences.py` on every build, from what is really in it: the Rust packages, the Rust
standard library, Sparkle and the client library. A part without a licence text, or with a licence that is not on the list in that file, stops the build.

## Set up once

1. **Join the [Apple Developer Program](https://developer.apple.com/programs/)**, as the organisation that publishes Maximus. The team
   cannot change later: macOS ties the permissions that people give to it.
2. **Make a Developer ID Application certificate.** The account holder does this, in Xcode under Settings, Accounts, Manage Certificates.
   Then export it with its private key from Keychain Access as a `.p12` file with a long, random password.
3. **Make an App Store Connect API key** for notarising, under Users and Access, Integrations, Team Keys, with the role Developer.
   Download the `.p8` file (this works only once), and note the key ID and the issuer ID.
4. **Make the key for updates.** Run `swift package resolve` in `mac/` and then `.build/artifacts/sparkle/Sparkle/bin/generate_keys --account maximus`. It
   puts the private key into your keychain and shows the public one. `generate_keys --account maximus -x <file>` writes the private key to a file.
   Choose a place outside the repository, and keep a copy offline. **This key alone is enough to send people an update**, so guard it like the certificate. See
   "If a key is lost or stolen".
5. **Make the environment `release` on GitHub**, under Settings, Environments. Require a review by a second person ("Prevent self-review"), allow only tags that match `v*`, and
   put these into it, not into the repository's general secrets:

   | Secret | What goes in |
   |---|---|
   | `MAXIMUS_CERTIFICATE_P12` | The `.p12` file as base64: `base64 -i <file> \| pbcopy` |
   | `MAXIMUS_CERTIFICATE_PASSWORD` | Its password |
   | `MAXIMUS_NOTARY_KEY` | The text of the `.p8` file |
   | `MAXIMUS_UPDATE_KEY` | The private key for updates |

   | Variable, not secret | What goes in |
   |---|---|
   | `MAXIMUS_NOTARY_KEY_ID` | The key ID |
   | `MAXIMUS_NOTARY_ISSUER` | The issuer ID |
   | `MAXIMUS_UPDATE_PUBLIC_KEY` | The public key for updates |

6. **Protect the tags `v*`** with a ruleset, so that only the people who release can make, move or delete them.
7. Delete the exported files, and clear the clipboard.

## Release

1. Make sure that the workflow has the client library (see above). Raise `VERSION` in a pull request and merge it.
2. Tag that commit on `main`: `git tag v<version>`, then `git push origin v<version>`.
3. Approve the `sign` job on GitHub. The workflow leaves a **draft** release with the image, its checksum and `appcast.xml`.
4. Download the image from the draft and try it: does it open without a warning, on a Mac that never had Maximus? Does an older version
   update to it (see below) and keep its permissions?
5. Publish the draft, and leave "Set as the latest release" on. From then on, people are offered the update. Never publish it without `appcast.xml`, and
   never as a pre-release if people should get it.

To try an update before anybody gets it, use a test repository: change `repository` in `scripts/release.sh` on a branch, and publish two versions there.

## What the app may do

It has one entitlement:

| Entitlement | Why |
|---|---|
| `com.apple.security.device.audio-input` | The hardened runtime otherwise blocks the microphone, and people can talk to Maximus. macOS still asks each person |

Seeing the screen, clicking and typing need no entitlement. The person allows them in System Settings. These are left out on purpose:

- **App sandbox.** An app in it may not click or type in other apps, which is what Maximus is for.
- **Exceptions to the hardened runtime**, such as loading code from other developers, unsigned memory or debugging. Nothing in Maximus needs them.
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
| Who checks the new version | The app checks our signature before anything changes | macOS checks Apple's. The person has to find the right page |
| New code in the app | A well-known framework with a program that installs | A small request |
| What can go wrong | Whoever has the update key or the certificate, and can publish a release, can send an update to everybody | People stay on an old version, or land on a false page |

**We use Sparkle.** Maximus can see the screen and type, so an old version with a known hole is the greater danger. It is set up tightly:

- **Always signed.** The list of versions and the image carry our own signature (EdDSA), and the app Apple's. The image is checked before it is even opened, and
  a changed one is refused.
- **What the signatures do not do.** Sparkle 2.11 accepts a new version if *one* of the two is right, so that a lost key can be replaced: our own signature, or an image signed with
  the same Apple team. The list of versions is held to our own signature for 20 days after it first fails, and then only the image counts. So each of the two keys has to be guarded as if it were the only one.
  Somebody who can only change files on GitHub cannot send out an update. Somebody who can push a `v*` tag *and* approve the job can, which is why a second person should approve.
- **Never in the middle of a task.** No update is shown or installed while Maximus listens, works, waits for a yes or is paused. It waits until nothing has
  happened for five seconds, so while the microphone stays on, updates wait too. While the connection is lost, for two minutes, because the task may go on.
- **Never by itself.** Every update waits for a press. Setup says that Maximus looks once a day, and where, and it can be turned off there.
- **Nothing about the person** is sent. Sparkle's system profile is off. GitHub sees the request, as for any download.
- **The permissions stay.** macOS remembers them for the app's name (`inc.semafore.maximus`) together with the team in the certificate. Sparkle replaces the
  app in its place, and the release script stops if the signature does not name both. This has to be tried once with two signed versions.
- Copies that are not signed have another name (`inc.semafore.maximus.dev`), hold no key and never look for updates.

## Where the keys go

They come from the environment only. The script takes them out of it before it starts any other program, so that none inherits them. Passwords and the update key go to
Apple's and Sparkle's tools through standard input, and never into arguments, which everybody on a computer can read. Two tools
take a key only as a file: `security` for the certificate and `notarytool` for its key. Each file lies in a private, temporary folder for that one command. The temporary
keychain and that folder are deleted at the end, also after an error.

On GitHub, the job that builds runs code from others and gets no keys. The job with the keys builds nothing, takes only the app from the first job, and
gives it its description and its rights from the source again. The job that may write to the repository has no keys.

## If a key is lost or stolen

| What | What to do |
|---|---|
| The update key is **lost** | Make a new one and release soon, signed with the same Apple team. Installed copies refuse the list for 20 days, and then accept the new key |
| The update key is **stolen** | It is enough to send out an update, together with the right to publish on GitHub. First make sure that nobody else can publish there, then make a new key and release as above |
| The certificate is **stolen** | It is enough as well, after those 20 days, and it can sign other programs in our name at once. Revoke it in the Apple account. Copies signed with it may stop opening, so have a new version ready and tell people |
| The notary key is stolen | Revoke it in App Store Connect and make a new one. It cannot sign anything |
| **Both** the update key and the certificate are lost | A new certificate of the same team is enough. If the team is gone too, people have to download the app again, and give the permissions again |
