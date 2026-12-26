"""How macOS keeps the key of the person's own app, with two builds of a small program that uses the code of the app.

Everything happens in a home folder of its own, with a keychain of its own. The programs check that first.
But the service of macOS behind it is the same for the whole Mac. It can show windows that ask for a password, even for a
program that has forbidden it, and it can crash when a program that waits for an answer is stopped. Then the real keychain is
locked too. So this runs only on GitHub, whose Macs are thrown away, and never on a Mac that somebody uses."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from real import IS_THROWN_AWAY, ONLY_ON_GITHUB

MAC = Path(__file__).resolve().parents[2]


def run(*args, **more):
    return subprocess.run([str(a) for a in args], capture_output=True, text=True, timeout=300, **more)


@unittest.skipUnless(IS_THROWN_AWAY, ONLY_ON_GITHUB)
class OwnKeyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory(prefix="maximus-test.")
        cls.addClassCleanup(temporary.cleanup)
        cls.folder = Path(temporary.name).resolve()
        cls.home = cls.folder / "home"
        (cls.home / "Library/Preferences").mkdir(parents=True)
        (cls.home / "Library/Keychains").mkdir()
        cls.environment = {**os.environ, "HOME": str(cls.home), "CFFIXED_USER_HOME": str(cls.home), "TEST_HOME": str(cls.home)}
        cls.before = cls.of_this_mac()
        # Should macOS ever ask for its password, nobody must take it for the real one.
        chain = cls.home / "Library/Keychains/maximus-test.keychain-db"
        cls.at_home("security", "create-keychain", "-p", "test", chain)
        cls.at_home("security", "list-keychains", "-d", "user", "-s", chain)
        cls.at_home("security", "default-keychain", "-d", "user", "-s", chain)
        cls.at_home("security", "unlock-keychain", "-p", "test", chain)
        cls.old, cls.new = cls.build("old"), cls.build("new")

    @staticmethod
    def of_this_mac():
        return run("security", "list-keychains").stdout, run("security", "default-keychain").stdout

    @classmethod
    def at_home(cls, *args):
        done = run(*args, env=cls.environment)
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout.strip()

    @classmethod
    def build(cls, version):
        """Another text, so that macOS takes the two for different programs, as with two versions of the app."""
        source, program = cls.folder / f"{version}.swift", cls.folder / version
        source.write_text(f'let version = "{version}"\n')
        entry = MAC / "Sources/MaximusSignIn/KeychainEntry.swift"
        cls.at_home(
            "swiftc", "-swift-version", "6", "-parse-as-library", "-suppress-warnings", "-o", program, entry,
            MAC / "scripts/tests/small/entry.swift", source)
        cls.at_home("codesign", "--force", "--sign", "-", "--identifier", "example.maximus.own-key", program)
        return program

    def setUp(self):
        self.service = f"example.maximus.own-key.{self._testMethodName}"

    def ask(self, program, what, *more):
        return self.at_home(program, what, self.service, *more)

    def test_the_next_key_takes_the_place_of_the_last(self):
        self.assertEqual(self.ask(self.old, "read"), "nothing")
        for name in ("one", "two"):
            self.assertEqual(self.ask(self.old, "save", name), "")
            self.assertEqual(self.ask(self.old, "read"), f"secret {name}")
            self.assertEqual(self.ask(self.old, "about"), f"about {name}")
        self.assertEqual(self.ask(self.old, "remove"), "")
        self.assertEqual(self.ask(self.old, "about"), "nothing")

    def test_another_build_changes_nothing_until_the_person_deletes_the_entry(self):
        self.ask(self.old, "save", "one")
        self.assertEqual(self.ask(self.new, "about"), "about one")
        self.assertEqual(self.ask(self.new, "read"), "refused")
        self.assertEqual(self.ask(self.new, "save", "two"), "stays")
        self.assertEqual(self.ask(self.new, "remove"), "stays")
        self.assertEqual(self.ask(self.old, "read"), "secret one", "the old key is not lost on the way")
        # Like the app Keychain Access.
        self.at_home("security", "delete-generic-password", "-s", self.service)
        self.assertEqual(self.ask(self.new, "save", "two"), "")
        self.assertEqual(self.ask(self.new, "read"), "secret two")

    def test_the_keychains_of_this_mac_stay_as_they_are(self):
        self.assertEqual(self.of_this_mac(), self.before)


if __name__ == "__main__":
    unittest.main()
