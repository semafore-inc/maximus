"""Passes saved sign-ins from one version to the next, with programs that are signed for real with throwaway keys.

Everything happens in a home folder of its own, with a login keychain of its own. The programs check that first."""

import os
import re
import unittest

from real import KEYS, MAC, RealTest, run

SERVICE = "example.maximus.handover-test"


class HandoverTest(RealTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.home = cls.folder / "home"
        (cls.home / "Library/Preferences").mkdir(parents=True)
        (cls.home / "Library/Keychains").mkdir()
        cls.environment = {**os.environ, "HOME": str(cls.home), "CFFIXED_USER_HOME": str(cls.home), "TEST_HOME": str(cls.home)}
        cls.real_list = run("security", "list-keychains").stdout
        login = cls.home / "Library/Keychains/login.keychain-db"
        cls.at_home("security", "create-keychain", "-p", "test", login)
        cls.at_home("security", "list-keychains", "-d", "user", "-s", login)
        cls.at_home("security", "default-keychain", "-d", "user", "-s", login)
        # With a second certificate, as somebody else would have.
        public = cls.mac / "App/ReleaseKeys.plist"
        public.write_text(re.sub(r"<string>.*</string>", "<string></string>", public.read_text()))
        assert cls.make_keys(cls.folder / "other-keys").returncode == 0
        cls.old = cls.program_of("old", cls.keys)
        cls.new = cls.program_of("new", cls.keys)
        cls.stranger = cls.program_of("stranger", cls.folder / "other-keys")

    @classmethod
    def at_home(cls, *args):
        done = run(*args, env=cls.environment)
        assert done.returncode == 0, done.stderr
        return done

    @classmethod
    def program_of(cls, version, keys):
        program = cls.folder / version
        source = cls.folder / f"{version}.swift"
        # Another text, so that the two builds differ.
        source.write_text(f'let version = "{version}"\n')
        done = run(
            "swiftc", "-swift-version", "6", "-parse-as-library", "-o", program, MAC / "Sources/MaximusUpdate/Handover.swift",
            MAC / "scripts/tests/small/secrets.swift", source)
        assert done.returncode == 0, done.stderr
        chain = cls.folder / f"{version}.keychain-db"
        cls.at_home("security", "create-keychain", "-p", "test", chain)
        cls.at_home("security", "unlock-keychain", "-p", "test", chain)
        before = re.findall(r'"(.*)"', cls.at_home("security", "list-keychains", "-d", "user").stdout)
        cls.at_home("security", "list-keychains", "-d", "user", "-s", *before, chain)
        cls.at_home(
            "security", "import", keys / KEYS[0], "-k", chain, "-P", (keys / KEYS[1]).read_text().strip(), "-T", "/usr/bin/codesign")
        cls.at_home("security", "set-key-partition-list", "-S", "apple-tool:,apple:", "-s", "-k", "test", chain)
        identity = re.search(r"\b[0-9A-F]{40}\b", cls.at_home("security", "find-identity", chain).stdout)[0]
        cls.at_home(
            "codesign", "--force", "--options", "runtime", "--timestamp=none", "--identifier", "example.maximus.handover", "--sign",
            identity, "--keychain", chain, program)
        cls.at_home("security", "list-keychains", "-d", "user", "-s", *before)
        return program

    def setUp(self):
        self.place = self.folder / "Handover" / self._testMethodName
        self.service = f"{SERVICE}.{self._testMethodName}"

    def ask(self, program, what, *accounts):
        done = run(program, what, self.service, self.place, *accounts, env=self.environment)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout.splitlines()

    def small(self):
        """The small keychains that are there now. macOS puts a hidden lock file next to each."""
        found = sorted(self.place.glob("*.keychain-db"))
        self.assertEqual(self.place.exists(), bool(found), "the folder goes with the last one")
        return found

    def keychains(self):
        return self.at_home("security", "list-keychains", "-d", "user").stdout

    def test_without_it_the_new_version_cannot_read_what_the_old_one_saved(self):
        """The reason for all of this. Outside of a test, macOS asks for the password of the Mac here."""
        self.assertEqual(self.ask(self.old, "save", "one"), ["0"])
        self.assertEqual(self.ask(self.old, "read", "one"), ["0 secret of one Label of one about one"])
        self.assertEqual(self.ask(self.new, "read", "one"), ["-25293 - - -"])

    def test_the_new_version_gets_everything_without_a_question(self):
        before = self.keychains()
        self.assertEqual(self.ask(self.old, "save", "one", "two"), ["0", "0"])
        self.assertEqual(self.ask(self.old, "give"), ["2"])
        self.assertEqual(self.keychains(), before, "the person's list of keychains stays as it was")
        [file] = self.small()
        self.assertEqual((self.place.stat().st_mode | file.stat().st_mode) & 0o077, 0)
        self.assertNotIn(b"secret of", file.read_bytes())
        self.assertEqual(self.ask(self.new, "take"), ["2"])
        self.assertEqual(
            self.ask(self.new, "read", "one", "two"), ["0 secret of one Label of one about one", "0 secret of two Label of two about two"])
        self.assertEqual(self.small(), [], "nothing is left")
        self.assertEqual(self.ask(self.old, "read", "one"), ["-25293 - - -"], "it belongs to the new version now")
        self.assertEqual(self.keychains(), before)
        # And so on, with the version after that.
        self.assertEqual(self.ask(self.new, "give"), ["2"])

    def test_an_app_of_somebody_else_gets_nothing(self):
        self.ask(self.old, "save", "one")
        self.ask(self.old, "give")
        self.assertEqual(self.ask(self.stranger, "take"), ["0"])
        self.assertEqual(self.ask(self.stranger, "read", "one"), ["-25300 - - -"])
        self.assertEqual(self.ask(self.new, "take"), ["1"], "and it takes nothing away from the real one")

    def test_nothing_saved_leaves_no_file(self):
        self.assertEqual(self.ask(self.old, "give"), ["0"])
        self.assertEqual(self.small(), [])
        self.assertEqual(self.ask(self.new, "take"), ["0"])

    def test_what_could_not_be_saved_stays_for_the_next_start(self):
        self.ask(self.old, "save", "one", "two")
        self.ask(self.old, "give")
        # An entry in the way that the new version may not even read.
        self.assertEqual(self.ask(self.stranger, "save", "one"), ["0"])
        self.assertEqual(self.ask(self.new, "take"), ["1"])
        self.assertEqual(len(self.small()), 1)
        self.assertEqual(self.ask(self.new, "read", "one", "two"), ["-25293 - - -", "0 secret of two Label of two about two"])
        self.assertEqual(self.ask(self.new, "take"), ["0"])
        self.assertEqual(len(self.small()), 1)
        self.assertEqual(self.ask(self.new, "give"), ["1"], "another update passes on the rest")
        self.assertEqual(len(self.small()), 2)
        self.assertEqual(self.ask(self.stranger, "delete", "one"), ["0"])
        self.assertEqual(self.ask(self.new, "take"), ["2"])
        self.assertEqual(self.small(), [])
        self.assertEqual(self.ask(self.new, "read", "one", "two"), ["0 secret of one Label of one about one", "0 secret of two Label of two about two"])

    def test_what_the_person_removed_never_comes_back(self):
        self.ask(self.old, "save", "one", "two")
        self.ask(self.old, "give")
        self.ask(self.stranger, "save", "one")
        self.assertEqual(self.ask(self.new, "take"), ["1"])
        self.assertEqual(self.ask(self.new, "delete", "two"), ["0"], "the person signs out")
        self.assertEqual(self.ask(self.new, "take"), ["0"])
        self.assertEqual(self.ask(self.new, "read", "two"), ["-25300 - - -"])

    def test_if_the_new_version_never_comes_the_old_one_takes_everything_back(self):
        self.ask(self.old, "save", "one")
        self.ask(self.old, "give")
        self.assertEqual(self.ask(self.old, "take"), ["1"])
        self.assertEqual(self.ask(self.old, "read", "one"), ["0 secret of one Label of one about one"])

    def test_once_the_small_keychain_is_locked_the_person_signs_in_again(self):
        self.ask(self.old, "save", "one")
        self.ask(self.old, "give")
        self.at_home("security", "lock-keychain", *self.small())
        self.assertEqual(self.ask(self.new, "take"), ["0"])
        self.assertEqual(self.small(), [])
        self.assertEqual(self.ask(self.new, "read", "one"), ["-25300 - - -"], "nothing is in the way of a new entry")

    def test_the_keychains_of_this_mac_stay_as_they_are(self):
        self.assertEqual(run("security", "list-keychains").stdout, self.real_list)


if __name__ == "__main__":
    unittest.main()
