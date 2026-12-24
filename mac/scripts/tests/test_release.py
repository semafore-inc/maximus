"""How the release script signs, checks and packs. Apple's tools are replaced by a stand-in that notes how it was called, so
nothing is signed, sent or put in a keychain here."""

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
SECRETS = {
    "MAXIMUS_CERTIFICATE_P12": "UDEyLVNFQ1JFVC1DRVJUSUZJQ0FURQ==",
    "MAXIMUS_CERTIFICATE_PASSWORD": 'pass "word" \\ $HOME `id`',
    "MAXIMUS_NOTARY_KEY": "-----BEGIN PRIVATE KEY-----\nNOTARYSECRET\n-----END PRIVATE KEY-----",
    "MAXIMUS_UPDATE_KEY": "VVBEQVRFLVNFQ1JFVA==",
}
NAMES = {
    "MAXIMUS_NOTARY_KEY_ID": "ABCDE12345", "MAXIMUS_NOTARY_ISSUER": "00000000-0000-0000-0000-000000000000",
    "MAXIMUS_UPDATE_PUBLIC_KEY": "cHVibGljLWtleQ==",
}
FRAMEWORK = "Contents/Frameworks/Sparkle.framework/Versions/B"
CONNECTION = b"$s14SemaforeClient12AgentSessionC"
PARTS = ["Contents/MacOS/Maximus", f"{FRAMEWORK}/Sparkle", f"{FRAMEWORK}/Autoupdate", f"{FRAMEWORK}/Updater.app/Contents/MacOS/Updater"]

# Notes the call and what came in, and answers as the real tool would.
STAND_IN = f"#!{sys.executable} -I\n" + r'''import json, os, shutil, sys
from pathlib import Path
me, args = Path(sys.argv[0]).name, sys.argv[1:]
folder = Path(sys.argv[0]).parent
reads = args[:1] == ["-i"] or me == "swift" or "--ed-key-file" in args
said = sys.stdin.read() if reads else ""
leaked = [k for k in os.environ if k.startswith("MAXIMUS_") and ("KEY" in k or "CERT" in k)]
with open(folder / "calls.jsonl", "a") as log:
    print(json.dumps({"tool": me, "args": args, "stdin": said, "environment": leaked}), file=log)
if me in ("cargo", "rustup", "rustc"):
    sys.exit(1)
if (folder / f"fail-{me}-{args[0] if args else ''}").exists():
    print("made-up failure", file=sys.stderr); sys.exit(1)
if me == "security" and args[0] == "find-identity":
    print('  1) ' + 'A' * 40 + ' "Developer ID Application: Example (TEAM123456)"\n     1 valid identities found')
elif me == "codesign" and "-r-" in args:
    print('designated => ' + (folder / "requirement").read_text(), file=sys.stderr)
elif me == "xcrun" and args[:2] == ["notarytool", "submit"]:
    print(json.dumps({"id": "11111111-1111-1111-1111-111111111111", "status": (folder / "status").read_text()}))
elif me == "swift":
    print((folder / "public").read_text())
elif me == "hdiutil":
    source = Path(args[args.index("-srcfolder") + 1])
    kept = folder / "image"
    shutil.rmtree(kept, ignore_errors=True); shutil.copytree(source, kept, symlinks=True)
    Path(args[-1]).write_text("disk image")
elif me == "generate_appcast":
    Path(args[args.index("-o") + 1]).write_text('<rss sparkle:edSignature="x"><!-- sparkle-signatures: edSignature: x -->')
'''


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        self.tools, self.out, self.temporary = (self.folder / n for n in ("tools", "out", "tmp"))
        for folder in (self.tools, self.out, self.temporary):
            folder.mkdir()
        for name in ("security", "codesign", "xcrun", "swift", "hdiutil", "generate_appcast", "sign_update", "spctl", "cargo", "rustup", "rustc"):
            (self.tools / name).write_text(STAND_IN)
            (self.tools / name).chmod(0o755)
        (self.tools / "status").write_text("Accepted")
        (self.tools / "public").write_text(NAMES["MAXIMUS_UPDATE_PUBLIC_KEY"])
        (self.tools / "requirement").write_text(
            'identifier "inc.semafore.maximus" and anchor apple generic and certificate leaf[subject.OU] = TEAM123456')
        self.app = self.out / "Maximus.app"
        # Small real programs, because the script looks at what kind of file each one is.
        for part in PARTS:
            place = self.app / part
            place.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile("/usr/bin/true", place)
            place.chmod(0o755)
        # What the compiler writes into a program that has the client library.
        with open(self.app / PARTS[0], "ab") as program:
            program.write(b"\0" + CONNECTION + b"\0")
        info = plistlib.loads((MAC / "App/Info.plist").read_bytes())
        info.update(CFBundleShortVersionString=VERSION, CFBundleVersion=VERSION)
        (self.app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))

    def finish(self, secrets=(), command="finish", **more):
        environment = {
            "PATH": f"{self.tools}:/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(self.folder), "TMPDIR": str(self.temporary),
            "MAXIMUS_RELEASE_FOLDER": str(self.out), "MAXIMUS_SPARKLE_TOOLS": str(self.tools), **dict(secrets), **more,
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

    @property
    def everything(self):
        return {**SECRETS, **NAMES}

    def test_without_keys_it_makes_an_unsigned_image_and_says_so(self):
        self.assertEqual(self.finish(), 0, self.said)
        name = f"Maximus-{VERSION}-unsigned.dmg"
        self.assertEqual(self.results(), [name, f"{name}.sha256"])
        self.assertIn("NOT SIGNED", self.said)
        self.assertEqual({c["tool"] for c in self.calls()}, {"codesign", "hdiutil"})
        for call in self.calls("codesign"):
            if "--sign" in call["args"]:
                self.assertEqual(call["args"][call["args"].index("--sign") + 1], "-")
        info = self.info()
        self.assertEqual(info["CFBundleIdentifier"], "inc.semafore.maximus.dev")
        self.assertNotIn("SUFeedURL", info, "an unsigned copy never looks for updates")
        self.assertTrue(os.path.islink(self.tools / "image/Applications"))

    def test_some_keys_are_not_enough(self):
        for name in self.everything:
            with self.subTest(name):
                self.assertNotEqual(self.finish({k: v for k, v in self.everything.items() if k != name}), 0)
                self.assertIn(name, self.said)
                self.assertEqual(self.results(), [])
                self.assertEqual(self.calls(), [])

    def test_a_release_must_be_signed(self):
        self.assertNotEqual(self.finish(MAXIMUS_REQUIRE_SIGNED="1"), 0)
        self.assertEqual(self.results(), [])

    def test_signed_notarised_stapled_and_packed(self):
        self.assertEqual(self.finish(self.everything), 0, self.said)
        name = f"Maximus-{VERSION}.dmg"
        self.assertEqual(self.results(), [name, f"{name}.sha256", "appcast.xml"])
        subprocess.run(["shasum", "-a", "256", "-c", f"{name}.sha256"], cwd=self.out, check=True, capture_output=True)
        info = self.info()
        self.assertEqual(info["CFBundleIdentifier"], "inc.semafore.maximus")
        self.assertEqual(info["SUPublicEDKey"], NAMES["MAXIMUS_UPDATE_PUBLIC_KEY"])
        self.assertTrue(info["SUFeedURL"].startswith("https://"))
        for key in ("SUVerifyUpdateBeforeExtraction", "SURequireSignedFeed", "SURequireFeedBundleIdentifier", "SUEnableAutomaticChecks"):
            self.assertIs(info[key], True, key)
        for key in ("SUAllowsAutomaticUpdates", "SUAllowsPackageUpdates", "SUEnableSystemProfiling"):
            self.assertIs(info[key], False, key)

        signed = [c["args"] for c in self.calls("codesign") if "--sign" in c["args"]]
        self.assertEqual(
            [Path(a[-1]).name for a in signed], ["Autoupdate", "Updater.app", "Sparkle.framework", "Maximus.app", name],
            "from the inside out")
        for args in signed:
            self.assertIn("--timestamp", args)
            self.assertNotIn("--deep", args)
            self.assertEqual("--entitlements" in args, args[-1].endswith("Maximus.app"))
        for args in signed[:-1]:
            self.assertEqual(args[args.index("--options") + 1], "runtime")

        steps = [" ".join(c["args"][:2]) for c in self.calls("xcrun")]
        self.assertEqual(steps, [
            "notarytool store-credentials", "notarytool submit", "stapler staple", "stapler validate", "notarytool submit",
            "stapler staple", "stapler validate",
        ])

    def test_no_secret_is_ever_visible(self):
        self.assertEqual(self.finish(self.everything), 0, self.said)
        needles = [s for s in SECRETS.values()] + ["P12-SECRET-CERTIFICATE", "NOTARYSECRET", 'pass \\"word\\"']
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
                self.assertNotEqual(self.finish(self.everything, command=command), 0)
                self.assertTrue([c for c in self.calls() if c["tool"] in ("cargo", "rustup", "rustc")], self.said)
                self.assertEqual([c for c in self.calls() if c["environment"]], [])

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
        self.assertEqual(self.finish(self.everything), 0, self.said)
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

    def test_a_signed_release_never_signs_in_without_encryption(self):
        self.assertNotEqual(self.finish(self.everything, MAXIMUS_SIGN_IN_ADDRESS="http://127.0.0.1:8770"), 0)
        self.assertIn("encrypted", self.said)
        self.assertEqual(self.results(), [])

    def test_the_temporary_keychain_goes_away_after_a_failure_too(self):
        (self.tools / "fail-xcrun-stapler").touch()
        self.assertNotEqual(self.finish(self.everything), 0)
        self.assertTrue([c for c in self.calls("security") if "delete-keychain" in " ".join(c["args"])])
        self.assertEqual(list(self.temporary.iterdir()), [])
        self.assertEqual(self.results(), [])

    def test_what_apple_turns_down_is_not_packed(self):
        (self.tools / "status").write_text("Invalid")
        self.assertNotEqual(self.finish(self.everything), 0)
        self.assertEqual(self.results(), [])
        self.assertTrue([c for c in self.calls("xcrun") if c["args"][:2] == ["notarytool", "log"]])

    def test_a_signature_that_would_lose_the_permissions_is_refused(self):
        (self.tools / "requirement").write_text('cdhash H"0000"')
        self.assertNotEqual(self.finish(self.everything), 0)
        self.assertIn("permissions", self.said)
        self.assertEqual(self.results(), [])

    def without_connection(self):
        shutil.copyfile("/usr/bin/true", self.app / PARTS[0])

    def test_a_release_without_a_connection_is_refused(self):
        self.without_connection()
        self.assertNotEqual(self.finish(self.everything), 0)
        self.assertIn("built without a connection to a server", self.said)
        self.assertIn("MAXIMUS_CLIENT", self.said, "it says what to do")
        self.assertEqual(self.results(), [])
        self.assertEqual(self.calls(), [], "before a key is used")

    def test_an_unsigned_image_without_a_connection_says_so(self):
        self.without_connection()
        self.assertEqual(self.finish(), 0, self.said)
        self.assertIn("cannot connect to a server", self.said)

    def test_an_unsigned_image_with_a_connection_does_not_warn(self):
        self.assertEqual(self.finish(), 0, self.said)
        self.assertNotIn("cannot connect to a server", self.said)

    def test_two_update_keys_that_do_not_belong_together_are_refused(self):
        (self.tools / "public").write_text("YW5vdGhlcg==")
        self.assertNotEqual(self.finish(self.everything), 0)
        self.assertIn("MAXIMUS_UPDATE_PUBLIC_KEY", self.said)
        self.assertEqual(self.results(), [])

    def test_a_library_in_a_file_of_its_own_is_refused(self):
        """The client library is part of the program. If that changes, somebody has to look at how it is signed."""
        place = self.app / "Contents/Frameworks/SemaforeClient.framework/Versions/A/SemaforeClient"
        place.parent.mkdir(parents=True)
        shutil.copyfile("/usr/bin/true", place)
        self.assertNotEqual(self.finish(self.everything), 0)
        self.assertIn("SemaforeClient.framework", self.said)
        self.assertEqual(self.results(), [])

    def test_a_program_that_does_not_belong_there_is_refused(self):
        shutil.copyfile("/usr/bin/true", self.app / "Contents/Resources-extra")
        self.assertNotEqual(self.finish(self.everything), 0)
        self.assertIn("Resources-extra", self.said)
        self.assertEqual(self.results(), [])

    def test_a_name_that_hides_a_program_is_refused(self):
        for name in ("Contents/MacOS/Maximus:extra", "Contents/MacOS/a\nb"):
            with self.subTest(name):
                shutil.copyfile("/usr/bin/true", self.app / name)
                self.assertNotEqual(self.finish(self.everything), 0)
                self.assertEqual(self.results(), [])
                (self.app / name).unlink()

    def test_the_tag_and_the_version_must_agree(self):
        self.assertNotEqual(self.finish(MAXIMUS_TAG="v9.9.9"), 0)
        self.assertEqual(self.results(), [])
        self.assertEqual(self.finish(MAXIMUS_TAG=f"v{VERSION}"), 0, self.said)


class FilesTest(unittest.TestCase):
    def test_there_is_one_version(self):
        self.assertRegex(VERSION, r"^\d+\.\d+\.\d+$")
        self.assertEqual(plistlib.loads((MAC / "App/Info.plist").read_bytes())["CFBundleVersion"], "0", "filled in by the build")

    def test_the_app_asks_for_the_microphone_only(self):
        entitlements = plistlib.loads((MAC / "App/Maximus.entitlements").read_bytes())
        self.assertEqual(entitlements, {"com.apple.security.device.audio-input": True})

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
