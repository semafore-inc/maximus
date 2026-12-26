"""Makes the app for this Mac twice with make-app.sh, for real, with a small program in place of Maximus."""

import os
import re
import shutil
import stat
import unittest

from real import FRAMEWORK, MAC, RealTest, run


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
        (cls.mac / "scripts/licences.py").write_text('#!/bin/sh\necho none > "$1"\n')
        cls.tools = cls.folder / "tools"
        cls.tools.mkdir()
        (cls.tools / "swift").write_text(f'#!/bin/sh\ncase "$*" in *--show-bin-path*) echo "{cls.tools}" ;; esac\n')
        (cls.tools / "swift").chmod(0o755)

    def make(self, version, *options):
        """Another version is another program for macOS."""
        shutil.copy(self.program, self.tools / "Maximus")
        (self.mac / "VERSION").write_text(version + "\n")
        environment = {**os.environ, "PATH": f"{self.tools}:{os.environ['PATH']}", "MAXIMUS_LOCAL_SIGNING": str(self.local)}
        return run(self.mac / "scripts/make-app.sh", *options, env=environment)

    def start(self):
        self.clear_log()
        done = run(self.app / "Contents/MacOS/Maximus", "--only-start")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.log()), 1)

    def setUp(self):
        shutil.rmtree(self.local, ignore_errors=True)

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
        self.assertEqual(run("security", "list-keychains").stdout, self.lists)
        released = re.search(r"<key>CertificateSHA1</key><string>(.*)</string>", (self.mac / "App/ReleaseKeys.plist").read_text())[1]
        self.assertNotIn(released.lower(), self.requirement(self.app))

    def test_a_broken_certificate_is_not_replaced_without_a_word(self):
        self.assertEqual(self.make("1.0.0", "--keep-permissions").returncode, 0)
        (self.local / "signing.p12").write_text("nonsense")
        done = self.make("1.0.0")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(f"Delete the folder {self.local}", done.stderr)
        self.assertEqual((self.local / "signing.p12").read_text(), "nonsense")


if __name__ == "__main__":
    unittest.main()
