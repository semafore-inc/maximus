"""Makes the app for this Mac twice with make-app.sh, for real, with a small program in place of Maximus."""

import os
import re
import shutil
import stat
import unittest

from real import FRAMEWORK, MAC, RealTest, run

SIGNALS = ["INT", "TERM", "HUP", "QUIT", "PIPE"]


class LocalTest(RealTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.lists = run("security", "list-keychains").stdout
        cls.app = cls.mac / "dist/Maximus.app"
        cls.local = cls.folder / "Application Support/Local signing"
        (cls.mac / ".core").mkdir()
        (cls.mac / ".core/libmaximus_core.a").touch()
        place = cls.mac / FRAMEWORK.relative_to(MAC)
        place.parent.mkdir(parents=True)
        run("ditto", FRAMEWORK, place, check=True)
        cls.put_server(cls.mac / ".server")
        (cls.mac / "scripts/build-server.sh").write_text("#!/bin/sh\n")
        (cls.mac / "scripts/licences.py").write_text('#!/bin/sh\necho none > "$1"\n')
        cls.tools = cls.folder / "tools"
        cls.tools.mkdir()
        (cls.tools / "swift").write_text(f'#!/bin/sh\ncase "$*" in *--show-bin-path*) echo "{cls.tools}" ;; esac\n')
        (cls.tools / "swift").chmod(0o755)

    def make(self, version, *options, **more):
        """Another version is another program for macOS."""
        shutil.copy(self.program, self.tools / "Maximus")
        (self.mac / "VERSION").write_text(version + "\n")
        environment = {**os.environ, "PATH": f"{self.tools}:{os.environ['PATH']}", "MAXIMUS_LOCAL_SIGNING": str(self.local), "TMPDIR": str(self.temporary)}
        # In a group of its own, so that an interruption reaches only this, but all of this, as Control-C does.
        return run(self.mac / "scripts/make-app.sh", *options, env={**environment, **more}, start_new_session=True)

    def start(self):
        self.clear_log()
        done = run(self.app / "Contents/MacOS/Maximus", "--only-start")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.log()), 1)

    def interrupt_at(self, tool, signal, when="*"):
        """Puts a program before the real one that first sends a signal to everything that this run started."""
        place = self.tools / tool
        real = shutil.which(tool)
        place.write_text(f'#!/bin/sh\ncase "$*" in {when}) echo "{signal}" >> "{self.sent}"; kill -{signal} 0; sleep 1 ;; esac\nexec {real} "$@"\n')
        place.chmod(0o755)
        self.addCleanup(place.unlink)

    def setUp(self):
        shutil.rmtree(self.local.parent, ignore_errors=True)
        self.temporary = self.folder / "temporary"
        shutil.rmtree(self.temporary, ignore_errors=True)
        self.temporary.mkdir()
        self.sent = self.folder / "sent.txt"
        self.sent.unlink(missing_ok=True)

    def assert_nothing_is_left(self):
        self.assertEqual(list(self.temporary.iterdir()), [])
        self.assertEqual(run("security", "list-keychains").stdout, self.lists)

    def test_an_interruption_while_the_certificate_is_made_leaves_nothing(self):
        for signal in SIGNALS:
            with self.subTest(signal):
                self.interrupt_at("shasum", signal)
                done = self.make("1.0.0", "--keep-permissions")
                self.assertEqual(self.sent.read_text().split()[-1], signal)
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertFalse(self.app.exists())
                self.assertEqual(list(self.local.parent.iterdir()), [], "no private key stays")
                self.assert_nothing_is_left()
                self.doCleanups()

    def test_an_interruption_before_the_keychain_leaves_nothing(self):
        for signal in SIGNALS:
            with self.subTest(signal):
                self.interrupt_at("base64", signal)
                done = self.make("1.0.0", "--keep-permissions")
                self.assertEqual(self.sent.read_text().split()[-1], signal)
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertFalse(self.app.exists(), "half signed, it would be another app to macOS")
                self.assertIn("Run this again", done.stderr)
                self.assertEqual([p.name for p in self.local.parent.iterdir()], ["Local signing"], "this one is complete")
                self.assert_nothing_is_left()
                self.doCleanups()

    def test_with_the_keychain_open_nothing_can_interrupt_it(self):
        for tool, when, signals in (
            ("security", "find-identity*", ["INT"]), ("security", "delete-keychain*", ["INT"]), ("codesign", "*Autoupdate", SIGNALS),
            ("codesign", "*Maximus.app", ["INT"]),
        ):
            for signal in signals:
                with self.subTest(tool=tool, when=when, signal=signal):
                    self.sent.unlink(missing_ok=True)
                    self.interrupt_at(tool, signal, when)
                    done = self.make("1.0.0", "--keep-permissions")
                    self.assertTrue(self.sent.exists())
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.start()
                    self.assert_nothing_is_left()
                    self.doCleanups()

    def test_a_keychain_that_was_locked_in_between_makes_no_question(self):
        """As when macOS restarts its service. codesign would wait for an answer here, and this test would never end."""
        real = shutil.which("security")
        (self.tools / "security").write_text(
            f'#!/bin/sh\n{real} "$@" || exit $?\n'
            f'case "$1" in find-identity) for last; do :; done; {real} lock-keychain "$last"; echo locked >> "{self.sent}" ;; esac\n')
        (self.tools / "security").chmod(0o755)
        self.addCleanup((self.tools / "security").unlink)
        done = self.make("1.0.0", "--keep-permissions")
        self.assertEqual(self.sent.read_text(), "locked\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.start()

    def test_after_the_next_build_it_is_the_same_app_to_macos(self):
        done = self.make("1.0.0", "--keep-permissions")
        self.assertEqual(done.returncode, 0, done.stderr)
        first = self.requirement(self.app)
        self.assertRegex(first, r'^identifier "?inc.semafore.maximus.dev"? and certificate leaf = H"[0-9a-f]{40}"$')
        self.start()
        done = self.make("1.1.0")
        self.assertEqual(done.returncode, 0, "without the option too: " + done.stderr)
        self.assertEqual(self.requirement(self.app), first)
        self.assertIn("macOS keeps", done.stdout)
        self.start()

    def test_nothing_is_made_unasked(self):
        done = self.make("1.0.0")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(self.local.exists())
        self.assertIn("cdhash", self.requirement(self.app))
        self.assertIn("--keep-permissions", done.stdout, "it says how to keep them")
        self.assertNotEqual(self.make("1.0.0", "--keep").returncode, 0)

    def test_it_needs_no_release_key_and_changes_no_keychain(self):
        done = self.make("1.0.0", "--keep-permissions")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(sorted(p.name for p in self.local.iterdir()), ["signing-password.txt", "signing.p12"])
        self.assertEqual(stat.S_IMODE(self.local.stat().st_mode), 0o700)
        for file in self.local.iterdir():
            self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)
        self.assertNotIn((self.local / "signing-password.txt").read_text().strip(), done.stdout + done.stderr)
        self.assert_nothing_is_left()
        released = re.search(r"<key>CertificateSHA1</key><string>(.*)</string>", (self.mac / "App/ReleaseKeys.plist").read_text())[1]
        self.assertNotIn(released.lower(), self.requirement(self.app))

    def test_a_broken_certificate_is_not_replaced_without_a_word(self):
        self.assertEqual(self.make("1.0.0", "--keep-permissions").returncode, 0)
        (self.local / "signing.p12").write_text("nonsense")
        done = self.make("1.0.0")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(f"Delete the folder {self.local}", done.stderr)
        self.assertEqual((self.local / "signing.p12").read_text(), "nonsense")
        self.assert_nothing_is_left()


if __name__ == "__main__":
    unittest.main()
