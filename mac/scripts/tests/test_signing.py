"""Signs two versions of a small app for real, with throwaway keys, and looks at what macOS makes of them."""

import base64
import os
import plistlib
import re
import shutil
import stat
import subprocess
import unittest
import uuid

from real import KEYS, MAC, RealTest, run

INTRUDER = '#include <stdio.h>\n__attribute__((constructor)) static void start(void) { puts("INTRUDER"); }\n'


class SigningTest(RealTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        self = cls()
        cls.lists = run("security", "list-keychains").stdout
        cls.apps = []
        for version in ("1.0.0", "1.1.0"):
            out, done = self.release(version)
            assert done.returncode == 0, done.stdout + done.stderr
            cls.apps.append(cls.folder / version / "Maximus.app")
            cls.apps[-1].parent.mkdir()
            cls.inside = self.app_from(out / f"Maximus-{version}.dmg", cls.apps[-1])
        (cls.folder / "intruder.c").write_text(INTRUDER)
        cls.intruder = cls.folder / "intruder.dylib"
        run("clang", "-arch", "arm64", "-arch", "x86_64", "-dynamiclib", "-o", cls.intruder, cls.folder / "intruder.c", check=True)
        run("codesign", "--force", "--sign", "-", cls.intruder, check=True)

    def start(self, app, **environment):
        self.clear_log()
        return run(app / "Contents/MacOS/Maximus", "--only-start", env={**os.environ, **environment})

    def test_both_versions_are_the_same_app_to_macos(self):
        """macOS keeps a permission with this requirement, and gives it to whatever meets it."""
        old, new = self.apps
        self.assertEqual(self.requirement(old), self.requirement(new))
        self.assertRegex(self.requirement(old), rf'^identifier "?{self.name}"? and certificate leaf = H"[0-9a-f]{{40}}"$')
        self.assertEqual(run("codesign", "--verify", "--strict", "--deep", f"-R={self.requirement(old)}", new).returncode, 0)

    def test_a_copy_without_our_certificate_is_another_app(self):
        other = self.folder / "other/Maximus.app"
        shutil.copytree(self.apps[0], other, symlinks=True)
        run("codesign", "--force", "--sign", "-", other, check=True)
        self.assertNotEqual(run("codesign", "--verify", f"-R={self.requirement(self.apps[0])}", other).returncode, 0)

    def test_the_image_holds_the_app_and_the_instructions(self):
        self.assertEqual(self.inside, ["Applications", "Maximus.app", "Read me first.txt"])

    def test_the_app_starts(self):
        for app in self.apps:
            done = self.start(app)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertTrue(self.log()[0].startswith("started 1."))

    def test_no_other_program_can_put_its_code_into_the_app(self):
        done = self.start(self.apps[0], DYLD_INSERT_LIBRARIES=str(self.intruder))
        self.assertNotIn("INTRUDER", done.stdout)
        if done.returncode == 0:
            self.assertEqual(len(self.log()), 1, "macOS ignored the library, and the app started as usual")
        else:
            # Where macOS's own protection is off, as on GitHub's Macs, our rule still stops it, and the app with it.
            self.assertIn("violates process", done.stderr)
            self.assertEqual(self.log(), [])

    def test_another_library_in_place_of_sparkle_is_not_loaded(self):
        app = self.folder / "changed/Maximus.app"
        shutil.copytree(self.apps[0], app, symlinks=True)
        shutil.copy(self.intruder, app / "Contents/Frameworks/Sparkle.framework/Versions/B/Sparkle")
        done = self.start(app)
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn("INTRUDER", done.stdout)
        self.assertIn("constraint", done.stderr.replace("contraint", "constraint"))
        self.assertEqual(self.log(), [])

    def test_the_keychains_of_this_mac_are_the_same_as_before(self):
        self.assertEqual(run("security", "list-keychains").stdout, self.lists)

    def test_the_keys_are_kept_well(self):
        self.assertEqual(sorted(p.name for p in self.keys.iterdir()), sorted(KEYS), "nothing else is left there")
        self.assertEqual(stat.S_IMODE(self.keys.stat().st_mode), 0o700)
        for name in KEYS:
            self.assertEqual(stat.S_IMODE((self.keys / name).stat().st_mode), 0o600)

    def test_keys_are_made_once(self):
        before = (self.mac / "App/ReleaseKeys.plist").read_bytes()
        done = self.make_keys(self.folder / "more-keys")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("there are keys already", done.stderr)
        self.assertFalse((self.folder / "more-keys").exists())
        self.assertEqual((self.mac / "App/ReleaseKeys.plist").read_bytes(), before)

    def without(self, *names):
        """Takes these public halves out of the list until the end of the test."""
        public = self.mac / "App/ReleaseKeys.plist"
        before = public.read_text()
        self.addCleanup(public.write_text, before)
        text = before
        for name in names:
            text = re.sub(rf"(<key>{name}</key><string>)[^<]*", r"\1", text)
        public.write_text(text)
        return public, before

    def test_keys_never_go_into_a_repository(self):
        self.without("CertificateSHA1", "UpdatePublicKey")
        clone = self.folder / "another clone"
        run("git", "init", "-q", clone, check=True)
        done = self.make_keys(clone / "keys")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("in a git repository", done.stderr)
        self.assertFalse((clone / "keys").exists())
        for name in (*KEYS, "signing.key", "signing.pem"):
            self.assertEqual(run("git", "check-ignore", "-q", name, cwd=MAC).returncode, 0, f"git must never take {name}")

    def test_a_failure_leaves_no_key_behind(self):
        public, _ = self.without("CertificateSHA1", "UpdatePublicKey")
        empty = public.read_text()
        tools = self.folder / "broken-tools"
        tools.mkdir()
        (tools / "swift").write_text("#!/bin/sh\nexit 1\n")
        (tools / "swift").chmod(0o755)
        folder = self.folder / "half-made"
        done = run(self.mac / "scripts/release/keys.sh", "make", folder, env={**os.environ, "PATH": f"{tools}:{os.environ['PATH']}"})
        self.assertNotEqual(done.returncode, 0)
        self.assertFalse(folder.exists())
        self.assertEqual(public.read_text(), empty)

    def test_one_lost_key_is_replaced_without_the_other(self):
        for lost, stays, made in (
            ("CertificateSHA1", "UpdatePublicKey", KEYS[:2]), ("UpdatePublicKey", "CertificateSHA1", KEYS[2:]),
        ):
            with self.subTest(lost):
                public, before = self.without(lost)
                folder = self.folder / f"new-{lost}"
                done = self.make_keys(folder)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted(made))
                self.assertIn("from the old folder", done.stdout)
                old, new = plistlib.loads(before.encode()), plistlib.loads(public.read_bytes())
                self.assertEqual(new[stays], old[stays])
                self.assertNotEqual(new[lost], old[lost])
                self.assertTrue(new[lost])
                public.write_text(before)

    def give_to_github(self, is_there=False, reviewers=1, allowed="tag v*"):
        """With a stand-in for GitHub's program. Returns what happened, the arguments and what was sent to it."""
        tools = self.folder / f"gh-{self._testMethodName}-{uuid.uuid4().hex[:6]}"
        tools.mkdir()
        if is_there:
            (tools / "gh.made").touch()
        gh = tools / "gh"
        gh.write_text(f"""#!/bin/sh
printf '%s\\n' "$*" >> "$0.args"
case "$*" in
  "api user"*) echo 42 ;;
  *"--method PUT"*) cat >> "$0.in"; touch "$0.made" ;;
  *"--method POST"*) ;;
  "secret set"*) cat >> "$0.in"; echo >> "$0.in" ;;
  *deployment-branch-policies*) echo '{allowed}' ;;
  *required_reviewers*) echo {reviewers} ;;
  *) [ -e "$0.made" ] ;;
esac
""")
        gh.chmod(0o755)
        done = run(
            self.mac / "scripts/release/keys.sh", "github", self.keys, env={**os.environ, "PATH": f"{tools}:{os.environ['PATH']}"},
            stdin=subprocess.DEVNULL)
        sent = tools / "gh.in"
        return done, (tools / "gh.args").read_text(), sent.read_text() if sent.exists() else ""

    def test_the_keys_reach_github_through_standard_input_only(self):
        done, arguments, sent = self.give_to_github()
        self.assertEqual(done.returncode, 0, done.stderr)
        for name in ("MAXIMUS_SIGNING_P12", "MAXIMUS_SIGNING_PASSWORD", "MAXIMUS_UPDATE_KEY"):
            self.assertIn(f"secret set {name} --env release --repo semafore-inc/maximus", arguments)
        for secret in (
            base64.b64encode((self.keys / KEYS[0]).read_bytes()).decode(), (self.keys / KEYS[1]).read_text().strip(),
            (self.keys / KEYS[2]).read_text().strip(),
        ):
            self.assertIn(secret, sent)
            self.assertNotIn(secret, arguments + done.stdout + done.stderr)
        self.assertIn('"reviewers":[{"type":"User","id":42}]', sent, "every use of the keys waits for a person")

    def test_no_key_goes_to_an_environment_without_protection(self):
        """GitHub makes one as soon as a workflow names it."""
        for open_door in ({"reviewers": 0}, {"allowed": ""}, {"allowed": "branch main,tag v*"}):
            for is_there in (True, False):
                with self.subTest(open_door, is_there=is_there):
                    done, arguments, _ = self.give_to_github(is_there, **open_door)
                    self.assertNotEqual(done.returncode, 0)
                    self.assertIn("No key was sent", done.stderr)
                    self.assertNotIn("secret set", arguments)

    def test_a_release_comes_from_main_and_from_the_build_of_that_commit(self):
        out, _ = self.built("1.3.0")
        extra = self.mac / "App/new.txt"
        extra.write_text("not in a commit")
        self.addCleanup(extra.unlink, missing_ok=True)
        self.assertIn("not in a commit", self.finish(out).stderr)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "not pushed")
        self.assertIn("is not on the branch main", self.finish(out).stderr)
        self.publish()
        self.assertIn("the app was built from", self.finish(out).stderr)
        out, done = self.release("1.3.0")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"git tag v1.3.0 {self.git('rev-parse', 'HEAD')}", done.stdout)
        self.git("tag", "v1.3.0", "HEAD~1")
        self.assertIn("the tag v1.3.0 is on", self.finish(out).stderr)

    def test_changes_that_git_was_told_to_hide_are_found(self):
        out, _ = self.built("1.5.0")
        secret = self.mac / "Sources/hidden.swift"
        secret.parent.mkdir(exist_ok=True)
        secret.write_text("")
        self.addCleanup(secret.unlink)
        exclude = self.mac.parent / ".git/info/exclude"
        before = exclude.read_text()
        exclude.write_text("hidden.swift\n")
        self.assertIn("hidden.swift", self.finish(out).stderr)
        exclude.write_text(before + "Sources/\n")
        self.git("update-index", "--skip-worktree", "mac/App/Info.plist")
        self.addCleanup(self.git, "update-index", "--no-skip-worktree", "mac/App/Info.plist")
        self.assertIn("S mac/App/Info.plist", self.finish(out).stderr)

    def test_a_release_never_signs_in_without_encryption(self):
        plist = self.mac / "App/Info.plist"
        before = plist.read_bytes()
        self.addCleanup(plist.write_bytes, before)
        plist.write_bytes(plistlib.dumps({**plistlib.loads(before), "MaximusSignInAddress": "http://127.0.0.1:8770"}))
        _, done = self.release("1.4.0")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("must be encrypted", done.stderr)

    def test_a_release_with_other_keys_is_refused(self):
        public = self.mac / "App/ReleaseKeys.plist"
        before = public.read_text()
        self.addCleanup(public.write_text, before)
        public.write_text(re.sub(r"<string>.*</string>", "<string></string>", before))
        self.assertEqual(self.make_keys(self.folder / "other-keys").returncode, 0)
        public.write_text(before)
        mixed = self.folder / "mixed-keys"
        shutil.copytree(self.keys, mixed)
        for name in KEYS[:2]:
            shutil.copy(self.folder / "other-keys" / name, mixed / name)
        for keys, words in ((self.folder / "other-keys", "MAXIMUS_UPDATE_KEY does not belong"), (mixed, "MAXIMUS_SIGNING_P12 must hold")):
            with self.subTest(words):
                out, done = self.release("1.2.0", keys=keys)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(words, done.stderr)
                self.assertEqual([p.name for p in out.iterdir()], ["Maximus.app"])


if __name__ == "__main__":
    unittest.main()
