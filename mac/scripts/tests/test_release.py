"""How the release script signs, checks and packs. Apple's tools are replaced by a stand-in that notes how it was called, so
nothing is signed or put in a keychain here. test_signing.py does the same for real, with throwaway keys."""

import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

MAC = Path(__file__).resolve().parents[2]
VERSION = (MAC / "VERSION").read_text().strip()
CERTIFICATE = "A" * 40
COMMIT = "c" * 40
UPDATE_KEY = "cHVibGljLWtleQ=="
SECRETS = {
    "MAXIMUS_SIGNING_P12": "UDEyLVNFQ1JFVC1DRVJUSUZJQ0FURQ==",
    "MAXIMUS_SIGNING_PASSWORD": 'pass "word" \\ $HOME `id`',
    "MAXIMUS_UPDATE_KEY": "VVBEQVRFLVNFQ1JFVA==",
}
FRAMEWORK = "Contents/Frameworks/Sparkle.framework/Versions/B"
CONNECTION = b"$s14SemaforeClient12AgentSessionC"
SERVERS = [f"Contents/Resources/Server/{kind}" for kind in ("arm64", "x86_64")]
PYTHON = "bin/python3.13"
LIBRARIES = ("lib/python3.13/lib-dynload/_json.cpython-313-darwin.so", "lib/python3.13/site-packages/semafore/_native.abi3.so")
SERVER_PARTS = [f"{server}/{part}" for server in SERVERS for part in (PYTHON, *LIBRARIES)]
PARTS = ["Contents/MacOS/Maximus", f"{FRAMEWORK}/Sparkle", f"{FRAMEWORK}/Autoupdate", f"{FRAMEWORK}/Updater.app/Contents/MacOS/Updater"]

# Notes the call and what came in, and answers as the real tool would.
STAND_IN = f"#!{sys.executable} -I\n" + r'''import json, os, shutil, sys
from pathlib import Path
me, args = Path(sys.argv[0]).name, sys.argv[1:]
folder = Path(sys.argv[0]).parent
reads = args[:1] == ["-i"] or me == "swift" or "--ed-key-file" in args
said = sys.stdin.read() if reads else ""
leaked = [k for k in os.environ if k.startswith("MAXIMUS_") and ("KEY" in k or "SIGNING" in k) and k != "MAXIMUS_RELEASE_KEYS_FILE"]
with open(folder / "calls.jsonl", "a") as log:
    print(json.dumps({"tool": me, "args": args, "stdin": said, "environment": leaked, "home": os.environ.get("HOME")}), file=log)
if me in ("cargo", "rustup", "rustc"):
    sys.exit(1)
if (folder / f"fail-{me}-{args[0] if args else ''}").exists():
    print("made-up failure", file=sys.stderr); sys.exit(1)
if me == "git":
    if "status" in args: print((folder / "changes").read_text(), end="")
    elif "fetch" in args: sys.exit(1 if (folder / "offline").exists() else 0)
    elif "rev-parse" in args: print((folder / "commit").read_text())
    elif "merge-base" in args: sys.exit(0 if (folder / "on-main").exists() else 1)
elif me == "security" and args[0] == "find-identity":
    print('  1) ' + (folder / "certificate").read_text() + ' "Made up" (CSSMERR_TP_NOT_TRUSTED)\n     1 identities found')
elif me == "codesign" and "-r-" in args:
    print('designated => ' + (folder / "requirement").read_text())
elif me == "codesign" and "-dvvv" in args:
    print("CDHash=" + "ab" * 20, file=sys.stderr)
elif me == "codesign" and "--library-constraint" in args:
    shutil.copyfile(args[args.index("--library-constraint") + 1], folder / "libraries.plist")
elif me == "swift":
    print((folder / "public").read_text())
elif me == "hdiutil":
    busy = folder / "busy"
    if busy.exists() and int(busy.read_text()) > 0:
        busy.write_text(str(int(busy.read_text()) - 1))
        if "-quiet" not in args: print("hdiutil: create failed - Resource busy", file=sys.stderr)
        sys.exit(1)
    source = Path(args[args.index("-srcfolder") + 1])
    kept = folder / "image"
    shutil.rmtree(kept, ignore_errors=True); shutil.copytree(source, kept, symlinks=True)
    Path(args[-1]).write_text("disk image")
elif me == "generate_appcast":
    Path(args[args.index("-o") + 1]).write_text('<rss sparkle:edSignature="x"><!-- sparkle-signatures: edSignature: x -->')
'''


class ReleaseTest(unittest.TestCase):
    # Runs on the Macs of people too. No test here may start a real tool that can reach a keychain, such as security or codesign.
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        self.tools, self.out, self.temporary = (self.folder / n for n in ("tools", "out", "tmp"))
        for folder in (self.tools, self.out, self.temporary):
            folder.mkdir()
        for name in ("security", "codesign", "xcrun", "swift", "hdiutil", "sleep", "generate_appcast", "sign_update", "spctl", "cargo", "rustup", "rustc", "git"):
            (self.tools / name).write_text(STAND_IN)
            (self.tools / name).chmod(0o755)
        (self.tools / "certificate").write_text(CERTIFICATE)
        (self.tools / "public").write_text(UPDATE_KEY)
        (self.tools / "requirement").write_text(f'identifier "inc.semafore.maximus" and certificate leaf = H"{CERTIFICATE.lower()}"')
        (self.tools / "changes").write_text("")
        (self.tools / "commit").write_text(COMMIT)
        (self.tools / "on-main").touch()
        self.keys = self.folder / "ReleaseKeys.plist"
        self.keys.write_bytes(plistlib.dumps({"CertificateSHA1": CERTIFICATE, "UpdatePublicKey": UPDATE_KEY}))
        self.app = self.out / "Maximus.app"
        # Small real programs, because the script looks at what kind of file each one is.
        for part in PARTS + SERVER_PARTS:
            place = self.app / part
            place.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile("/usr/bin/true", place)
            place.chmod(0o755)
        # What the compiler writes into a program that has the client library.
        with open(self.app / PARTS[0], "ab") as program:
            program.write(b"\0" + CONNECTION + b"\0")
        info = plistlib.loads((MAC / "App/Info.plist").read_bytes())
        info.update(CFBundleShortVersionString=VERSION, CFBundleVersion=VERSION, MaximusCommit=COMMIT)
        (self.app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))

    def finish(self, secrets=(), command="finish", **more):
        environment = {
            "PATH": f"{self.tools}:/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(self.folder), "TMPDIR": str(self.temporary),
            "MAXIMUS_RELEASE_FOLDER": str(self.out), "MAXIMUS_SPARKLE_TOOLS": str(self.tools),
            "MAXIMUS_RELEASE_KEYS_FILE": str(self.keys), **dict(secrets), **more,
        }
        done = subprocess.run(
            ["sh", str(MAC / "scripts/release.sh"), command], env=environment, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=60)
        self.said = done.stdout + done.stderr
        return done.returncode

    def calls(self, tool=None):
        log = self.tools / "calls.jsonl"
        all_calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        return [c for c in all_calls if tool in (None, c["tool"])]

    def results(self):
        return sorted(p.name for p in self.out.iterdir() if p.name != "Maximus.app")

    def info(self):
        return plistlib.loads((self.tools / "image/Maximus.app/Contents/Info.plist").read_bytes())

    def test_without_keys_it_makes_a_trial_copy_and_says_so(self):
        self.assertEqual(self.finish(), 0, self.said)
        name = f"Maximus-{VERSION}-trial.dmg"
        self.assertEqual(self.results(), [name, f"{name}.sha256"])
        self.assertIn("TRIAL COPY", self.said)
        self.assertEqual({c["tool"] for c in self.calls()}, {"codesign", "hdiutil"})
        self.assertNotIn("created:", self.said)
        for call in self.calls("codesign"):
            if "--sign" in call["args"]:
                self.assertEqual(call["args"][call["args"].index("--sign") + 1], "-")
        info = self.info()
        self.assertEqual(info["CFBundleIdentifier"], "inc.semafore.maximus.dev")
        self.assertNotIn("SUFeedURL", info, "a trial copy never looks for updates")
        self.assertTrue(os.path.islink(self.tools / "image/Applications"))

    def test_some_keys_are_not_enough(self):
        for name in SECRETS:
            with self.subTest(name):
                self.assertNotEqual(self.finish({k: v for k, v in SECRETS.items() if k != name}), 0)
                self.assertIn(name, self.said)
                self.assertEqual(self.results(), [])
                self.assertEqual(self.calls(), [])

    def test_a_release_must_be_signed(self):
        self.assertNotEqual(self.finish(MAXIMUS_REQUIRE_SIGNED="1"), 0)
        self.assertEqual(self.results(), [])

    def test_a_disk_that_is_busy_for_a_moment_ends_no_release(self):
        """macOS says that now and then, above all on GitHub's Macs."""
        (self.tools / "busy").write_text("2")
        self.assertEqual(self.finish(), 0, self.said)
        self.assertEqual(len(self.calls("hdiutil")), 3)
        self.assertIn(f"Maximus-{VERSION}-trial.dmg", self.results())

    def test_an_image_that_cannot_be_made_says_why(self):
        (self.tools / "busy").write_text("99")
        self.assertNotEqual(self.finish(), 0)
        self.assertIn("Resource busy", self.said)
        self.assertEqual(len(self.calls("hdiutil")), 5)
        self.assertEqual(self.results(), [])

    def test_a_release_needs_nothing_from_apple(self):
        self.assertEqual(self.finish(SECRETS), 0, self.said)
        self.assertEqual({c["tool"] for c in self.calls()}, {"git", "codesign", "security", "swift", "hdiutil", "generate_appcast"})
        for file in [MAC / "scripts/release.sh", *(MAC / "scripts/release").iterdir(), MAC.parent / ".github/workflows/release.yml"]:
            for word in ("notarytool", "stapler", "Developer ID", "MAXIMUS_NOTARY", "MAXIMUS_CERTIFICATE"):
                self.assertNotIn(word, file.read_text(), file.name)

    def test_signed_and_packed(self):
        self.assertEqual(self.finish(SECRETS), 0, self.said)
        name = f"Maximus-{VERSION}.dmg"
        self.assertEqual(self.results(), [name, f"{name}.sha256", "appcast.xml", "download.html"])
        subprocess.run(["shasum", "-a", "256", "-c", f"{name}.sha256"], cwd=self.out, check=True, capture_output=True)
        info = self.info()
        self.assertEqual(info["CFBundleIdentifier"], "inc.semafore.maximus")
        self.assertEqual(info["SUPublicEDKey"], UPDATE_KEY)
        self.assertTrue(info["SUFeedURL"].startswith("https://"))
        for key in ("SUVerifyUpdateBeforeExtraction", "SURequireSignedFeed", "SURequireFeedBundleIdentifier", "SUEnableAutomaticChecks"):
            self.assertIs(info[key], True, key)
        for key in ("SUAllowsAutomaticUpdates", "SUAllowsPackageUpdates", "SUEnableSystemProfiling", "SUAllowsKeyRotationBeforeExtraction"):
            self.assertIs(info[key], False, key)
        self.assertEqual(info["SUSignedFeedFailureExpirationInterval"], 0, "a list without our signature is never good, however often it comes")
        self.assertEqual(info["MaximusCommit"], COMMIT, "everybody can see what it was made from")

    def test_from_the_inside_out_and_hardened(self):
        """Without the hardened runtime, any program could put its code into Maximus and use its permissions."""
        for secrets in ((), SECRETS):
            with self.subTest(secrets=bool(secrets)):
                (self.tools / "calls.jsonl").unlink(missing_ok=True)
                self.assertEqual(self.finish(secrets), 0, self.said)
                signed = [c["args"] for c in self.calls("codesign") if "--sign" in c["args"]]
                programs, signed = signed[:len(SERVER_PARTS)], signed[len(SERVER_PARTS):]
                self.assertEqual({a[-1].split("Maximus.app/")[1] for a in programs}, set(SERVER_PARTS))
                for args in programs:
                    self.assertEqual(args[args.index("--options") + 1], "runtime")
                    rights = args[args.index("--entitlements") + 1] if "--entitlements" in args else None
                    self.assertEqual(rights, str(MAC / "App/Python.entitlements") if args[-1].endswith(PYTHON) else None)
                self.assertEqual([Path(a[-1]).name for a in signed], ["Autoupdate", "Updater.app", "Sparkle.framework", "Maximus.app"])
                for args in signed:
                    self.assertNotIn("--deep", args)
                    self.assertEqual(args[args.index("--options") + 1], "runtime")
                    self.assertEqual("--entitlements" in args, args[-1].endswith("Maximus.app"))
                    self.assertEqual("--library-constraint" in args, args[-1].endswith("Maximus.app"))
                rule = plistlib.loads((self.tools / "libraries.plist").read_bytes())
                self.assertEqual(rule, {"$or": {"validation-category": 1, "cdhash": {"$in": [b"\xab" * 20] * 2}}})

    def test_the_keychains_of_this_mac_stay_as_they_are(self):
        self.assertEqual(self.finish(SECRETS), 0, self.said)
        for call in self.calls("security"):
            self.assertTrue(Path(call["home"]).is_relative_to(self.temporary), "the list of keychains is in the home folder")

    def test_instructions_are_in_the_image_and_on_the_page(self):
        self.assertEqual(self.finish(SECRETS), 0, self.said)
        name = f"Maximus-{VERSION}.dmg"
        page = (self.out / "download.html").read_text()
        sum = (self.out / f"{name}.sha256").read_text().split()[0]
        self.assertIn(sum, page)
        self.assertIn(f"/releases/download/v{VERSION}/{name}", page)
        for text in (page, (self.tools / "image/Read me first.txt").read_text()):
            for words in ("Open Anyway", "Apple has not checked", "support.apple.com/en-us/102445", "shasum -a 256"):
                self.assertIn(words, text)
            for never in ("xattr", "spctl", "master-disable", "quarantine", "sudo"):
                self.assertNotIn(never, text)
        self.assertNotRegex(page, r"<script|<link|src=|@import|url\(", "it loads nothing from anywhere")

    def test_another_certificate_is_refused(self):
        (self.tools / "certificate").write_text("B" * 40)
        self.assertNotEqual(self.finish(SECRETS), 0)
        self.assertIn("ReleaseKeys.plist", self.said)
        self.assertEqual(self.results(), [])

    def test_a_release_before_there_are_keys_says_what_to_do(self):
        self.keys.write_bytes(plistlib.dumps({"CertificateSHA1": "", "UpdatePublicKey": ""}))
        self.assertNotEqual(self.finish(SECRETS), 0)
        self.assertIn("keys.sh make", self.said)
        self.assertEqual({c["tool"] for c in self.calls()}, {"git"}, "before a key is used")

    def test_no_secret_is_ever_visible(self):
        self.assertEqual(self.finish(SECRETS), 0, self.said)
        needles = [s for s in SECRETS.values()] + ["P12-SECRET-CERTIFICATE", 'pass \\"word\\"']
        for call in self.calls():
            words = " ".join(call["args"])
            for needle in needles:
                self.assertNotIn(needle, words, f"{call['tool']}: everybody on the computer can read this")
            self.assertEqual(call["environment"], [], f"{call['tool']} has no need for the keys")
        for needle in needles:
            self.assertNotIn(needle, self.said)
        self.assertEqual(list(self.temporary.iterdir()), [], "nothing is left behind")

    def test_what_builds_the_app_never_sees_a_key(self):
        """Building runs code from others. The stand-in for cargo fails at once, so nothing is really built."""
        for command in ("build", "all"):
            with self.subTest(command):
                self.assertNotEqual(self.finish(SECRETS, command=command), 0)
                self.assertIn("Put them away", self.said)
                self.assertEqual(self.calls(), [])
                self.assertNotEqual(self.finish(command=command), 0)
                self.assertTrue([c for c in self.calls() if c["tool"] in ("cargo", "rustup", "rustc")], self.said)
                (self.tools / "calls.jsonl").unlink()

    def test_only_a_clean_commit_of_main_becomes_a_release(self):
        def dirty(): (self.tools / "changes").write_text(" M mac/App/Info.plist\n")
        def elsewhere(): (self.tools / "on-main").unlink()
        def older(): (self.tools / "commit").write_text("d" * 40)
        def offline(): (self.tools / "offline").touch()
        for spoil, words in ((dirty, "not in a commit"), (elsewhere, "is not on the branch main"), (older, "built from " + COMMIT), (offline, "GitHub does not say")):
            with self.subTest(words):
                self.setUp()
                spoil()
                self.assertNotEqual(self.finish(SECRETS), 0)
                self.assertIn(words, self.said)
                self.assertEqual(self.results(), [])
                self.assertEqual({c["tool"] for c in self.calls()}, {"git"}, "before a key is used")
                self.assertEqual(self.finish(), 0, "a trial copy may have changes: " + self.said)

    def test_a_build_with_changes_says_so_and_never_becomes_a_release(self):
        info = plistlib.loads((self.app / "Contents/Info.plist").read_bytes())
        del info["MaximusCommit"]
        (self.app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
        self.assertNotEqual(self.finish(SECRETS), 0)
        self.assertIn("built from changes that are in no commit", self.said)

    def test_everybody_on_the_mac_can_open_it(self):
        (self.app / "Contents/MacOS/Maximus").chmod(0o700)
        self.assertEqual(self.finish(), 0, self.said)
        for path in (self.tools / "image/Maximus.app").rglob("*"):
            wanted = 0o555 if path.is_dir() or path.name == "Maximus" else 0o444
            self.assertEqual(path.stat().st_mode & wanted, wanted, path)

    def test_settings_come_from_the_source_and_not_from_the_built_app(self):
        info = plistlib.loads((self.app / "Contents/Info.plist").read_bytes())
        info.update(SUDefaultsDomain="com.example", LSEnvironment={"DYLD_INSERT_LIBRARIES": "x"})
        (self.app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
        self.assertEqual(self.finish(SECRETS), 0, self.said)
        self.assertNotIn("SUDefaultsDomain", self.info())
        self.assertNotIn("LSEnvironment", self.info())
        self.assertEqual(self.info()["CFBundleVersion"], VERSION)

    def test_the_sign_in_address_is_empty_unless_it_is_set(self):
        self.assertEqual(self.finish(), 0, self.said)
        self.assertEqual(self.info()["MaximusSignInAddress"], "")
        self.assertEqual(self.finish(MAXIMUS_SIGN_IN_ADDRESS="https://sign-in.example.com"), 0, self.said)
        self.assertEqual(self.info()["MaximusSignInAddress"], "https://sign-in.example.com")

    def test_a_sign_in_address_that_the_app_would_not_use_stops_the_release(self):
        for wrong in (
            "sign-in.example.com", "http://sign-in.example.com", "https://a.example/path", "https://me@a.example", "https://a.example\nx",
            "http://127.0.0.1.example.com:1",
        ):
            with self.subTest(wrong):
                self.assertNotEqual(self.finish(MAXIMUS_SIGN_IN_ADDRESS=wrong), 0)
                self.assertIn("MAXIMUS_SIGN_IN_ADDRESS must be like", self.said)
                self.assertEqual(self.results(), [])

    def test_a_forgotten_sign_in_address_never_gets_into_a_release(self):
        for left in ("http://127.0.0.1:8770", "https://sign-in.example.com"):
            with self.subTest(left):
                self.assertNotEqual(self.finish(SECRETS, MAXIMUS_SIGN_IN_ADDRESS=left), 0)
                self.assertIn(f"MAXIMUS_SIGN_IN_ADDRESS is set to {left}", self.said)
                self.assertEqual(self.results(), [])
                self.assertEqual(self.calls(), [], "before a key is used")
        self.assertEqual(self.finish(SECRETS), 0, self.said)
        self.assertIn("offers no hosted Maximus", self.said)

    def test_the_temporary_keychain_goes_away_after_a_failure_too(self):
        (self.tools / "requirement").write_text('cdhash H"0000"')
        self.assertNotEqual(self.finish(SECRETS), 0)
        self.assertTrue([c for c in self.calls("security") if "delete-keychain" in " ".join(c["args"])])
        self.assertEqual(list(self.temporary.iterdir()), [])
        self.assertEqual(self.results(), [])

    def test_a_signature_that_would_lose_the_permissions_is_refused(self):
        (self.tools / "requirement").write_text('cdhash H"0000"')
        self.assertNotEqual(self.finish(SECRETS), 0)
        self.assertIn("permissions", self.said)
        self.assertEqual(self.results(), [])

    def without_connection(self):
        shutil.copyfile("/usr/bin/true", self.app / PARTS[0])

    def test_a_release_without_a_connection_is_refused(self):
        self.without_connection()
        self.assertNotEqual(self.finish(SECRETS), 0)
        self.assertIn("built without a connection to a server", self.said)
        self.assertIn("MAXIMUS_CLIENT", self.said, "it says what to do")
        self.assertEqual(self.results(), [])
        self.assertEqual({c["tool"] for c in self.calls()}, {"git"}, "before a key is used")

    def test_a_trial_copy_without_a_connection_says_so(self):
        self.without_connection()
        self.assertEqual(self.finish(), 0, self.said)
        self.assertIn("cannot connect to a server", self.said)

    def test_a_trial_copy_with_a_connection_does_not_warn(self):
        self.assertEqual(self.finish(), 0, self.said)
        self.assertNotIn("cannot connect to a server", self.said)

    def test_two_update_keys_that_do_not_belong_together_are_refused(self):
        (self.tools / "public").write_text("YW5vdGhlcg==")
        self.assertNotEqual(self.finish(SECRETS), 0)
        self.assertIn("MAXIMUS_UPDATE_KEY does not belong", self.said)
        self.assertEqual(self.results(), [])

    def test_a_library_in_a_file_of_its_own_is_refused(self):
        """The client library is part of the program. If that changes, somebody has to look at how it is signed."""
        place = self.app / "Contents/Frameworks/SemaforeClient.framework/Versions/A/SemaforeClient"
        place.parent.mkdir(parents=True)
        shutil.copyfile("/usr/bin/true", place)
        self.assertNotEqual(self.finish(SECRETS), 0)
        self.assertIn("SemaforeClient.framework", self.said)
        self.assertEqual(self.results(), [])

    def test_a_program_that_does_not_belong_there_is_refused(self):
        shutil.copyfile("/usr/bin/true", self.app / "Contents/Resources-extra")
        self.assertNotEqual(self.finish(SECRETS), 0)
        self.assertIn("Resources-extra", self.said)
        self.assertEqual(self.results(), [])

    def test_an_unknown_program_in_the_server_is_refused(self):
        for name in ("bin/python3.13-extra", "lib/python3.13/lib-dynload/x.dylib", "lib/python3.13/site-packages/new/x.cpython-313-darwin.so"):
            with self.subTest(name):
                place = self.app / SERVERS[0] / name
                place.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile("/usr/bin/true", place)
                self.assertNotEqual(self.finish(SECRETS), 0)
                self.assertIn(name, self.said)
                self.assertEqual(self.results(), [])
                place.unlink()

    def test_an_app_without_its_server_is_refused(self):
        shutil.rmtree(self.app / SERVERS[1])
        self.assertNotEqual(self.finish(SECRETS), 0)
        self.assertIn("the server for x86_64 is missing", self.said)
        self.assertEqual(self.results(), [])

    def test_the_python_in_the_app_gets_no_right_of_the_app(self):
        rights = plistlib.loads((MAC / "App/Python.entitlements").read_bytes())
        self.assertEqual(rights, {"com.apple.security.cs.disable-library-validation": True})

    def test_a_name_that_hides_a_program_is_refused(self):
        for name in ("Contents/MacOS/Maximus:extra", "Contents/MacOS/a\nb"):
            with self.subTest(name):
                shutil.copyfile("/usr/bin/true", self.app / name)
                self.assertNotEqual(self.finish(SECRETS), 0)
                self.assertEqual(self.results(), [])
                (self.app / name).unlink()

    def test_the_tag_and_the_version_must_agree(self):
        self.assertNotEqual(self.finish(MAXIMUS_TAG="v9.9.9"), 0)
        self.assertEqual(self.results(), [])
        self.assertEqual(self.finish(MAXIMUS_TAG=f"v{VERSION}"), 0, self.said)


class FilesTest(unittest.TestCase):
    # Runs on the Macs of people too. No test here may start a real tool that can reach a keychain, such as security or codesign.
    def test_there_is_one_version(self):
        self.assertRegex(VERSION, r"^\d+\.\d+\.\d+$")
        self.assertEqual(plistlib.loads((MAC / "App/Info.plist").read_bytes())["CFBundleVersion"], "0", "filled in by the build")

    def test_the_app_asks_for_the_microphone_only(self):
        entitlements = plistlib.loads((MAC / "App/Maximus.entitlements").read_bytes())
        # The second one gives the app nothing. A stricter rule takes its place, see sign.sh.
        self.assertEqual(entitlements, {
            "com.apple.security.device.audio-input": True, "com.apple.security.cs.disable-library-validation": True})

    def test_the_public_key_belongs_to_the_private_one(self):
        # The first example of RFC 8032, so no real key.
        private = "nWGxne/9WmC6hEr0kuwsxERJxWl7MmkZcDusAxyuf2A="
        done = subprocess.run(
            ["swift", str(MAC / "scripts/release/public-key.swift")], input=private, capture_output=True, text=True)
        self.assertEqual(done.stdout.strip(), "11qYAYKxCrfVS/7TyWQHOg7hcvPapiMlrwIaaPcHURo=", done.stderr)

    def test_the_workflow_gives_the_keys_to_one_step_only(self):
        text = (MAC.parent / ".github/workflows/release.yml").read_text()
        for name in SECRETS:
            self.assertEqual(text.count(f"secrets.{name}"), 1, name)
        self.assertNotIn("pull_request_target", text)
        self.assertNotIn("tar -C dist/release", text.split("  sign:")[1], "only the app itself comes from the build job")
        for action in re.findall(r"uses: (\S+)", text):
            self.assertRegex(action, r"@[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
