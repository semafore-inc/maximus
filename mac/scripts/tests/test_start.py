"""The one command from source, start.sh, with stand-ins for every tool. Nothing is built or opened here."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
NOTED = 'echo "$(basename "$0") $*" >> "$NOTES"\n'


class StartTest(unittest.TestCase):
    # Runs on the Macs of people too. No test here may start a real tool that can reach a keychain, such as security or codesign.
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        # A folder with a space, as people have them.
        self.root, self.tools = self.folder / "my code", self.folder / "tools"
        for folder in (self.root / "mac/scripts", self.root / "core", self.tools, self.folder / "rust/share/doc/rust"):
            folder.mkdir(parents=True)
        shutil.copy(ROOT / "start.sh", self.root)
        shutil.copy(ROOT / "core/Cargo.toml", self.root / "core")
        shutil.copy(ROOT / "mac/Package.swift", self.root / "mac")
        (self.folder / "rust/share/doc/rust/COPYRIGHT-library.html").touch()
        self.notes = self.folder / "notes"
        self.notes.touch()
        self.tool("uname", "echo Darwin")
        self.tool("sw_vers", "echo 26.2")
        self.tool("xcode-select", "echo /tools")
        self.tool("swift", 'echo "Apple Swift version 6.2.3 (swiftlang)"')
        self.tool("cargo", 'echo "cargo 1.90.0 (abc 2026-01-01)"')
        self.tool("rustc", f'echo "{self.folder}/rust"')
        self.tool("df", "printf 'Filesystem 1M-blocks Used Available\\n/dev/disk 9 9 90000\\n'")
        self.tool("pgrep", "exit 1")
        self.tool("open", NOTED)
        for name in ("build-core.sh", "make-app.sh"):
            self.script(name, NOTED)

    def tool(self, name, text):
        self.write(self.tools / name, text)

    def script(self, name, text):
        self.write(self.root / "mac/scripts" / name, text)

    def write(self, place, text):
        place.write_text("#!/bin/sh\n" + text + "\n")
        place.chmod(0o755)

    def start(self, *options, **more):
        environment = {"PATH": f"{self.tools}:/usr/bin:/bin", "HOME": str(self.folder), "NOTES": str(self.notes), **more}
        done = subprocess.run([str(self.root / "start.sh"), *options], env=environment, capture_output=True, text=True, timeout=30)
        self.said = done.stdout + done.stderr
        return done.returncode

    def done(self):
        return self.notes.read_text().splitlines()

    def test_one_command_builds_and_opens_the_app(self):
        self.assertEqual(self.start(), 0, self.said)
        self.assertEqual(self.done(), ["build-core.sh ", "make-app.sh --keep-permissions", f"open {self.root}/mac/dist/Maximus.app"])

    def test_checking_builds_nothing_and_building_opens_nothing(self):
        self.assertEqual(self.start("--check"), 0, self.said)
        self.assertEqual(self.done(), [])
        self.assertEqual(self.start("--build"), 0, self.said)
        self.assertEqual(len(self.done()), 2)

    def test_everything_that_is_missing_is_named_at_once(self):
        self.tool("sw_vers", "echo 13.6.1")
        self.tool("xcode-select", "exit 2")
        self.tool("swift", NOTED)
        (self.tools / "cargo").unlink()
        self.tool("df", "printf 'x\\n/dev/disk 9 9 900\\n'")
        self.assertEqual(self.start(), 1)
        for words in ("macOS 14 or newer. This Mac has 13.6.1", "xcode-select --install", "https://rustup.rs", "3 GB of free space"):
            self.assertIn(words, self.said)
        self.assertEqual(self.done(), [], "nothing is built, and no window of macOS opens")

    def test_old_tools_are_named_with_their_version(self):
        self.tool("swift", 'echo "Apple Swift version 5.10 (swiftlang)"')
        self.tool("cargo", 'echo "cargo 1.9.0"')
        self.assertEqual(self.start("--check"), 1)
        self.assertIn("You have 5.10", self.said)
        self.assertIn("You have 1.9.0", self.said, "1.9 is older than 1.88")

    def test_a_rust_without_its_licence_texts_is_not_enough(self):
        shutil.rmtree(self.folder / "rust/share")
        self.assertEqual(self.start("--check"), 1)
        self.assertIn("without its licence texts", self.said)

    def test_a_missing_client_library_is_said_before_the_build(self):
        self.assertEqual(self.start("--check"), 0)
        self.assertIn("CANNOT DO ANYTHING YET", self.said)
        package = self.root / "mac/Package.swift"
        text = package.read_text()
        self.assertIn("let publishedClient: Version? = nil\n", text)
        package.write_text(text.replace("let publishedClient: Version? = nil", 'let publishedClient: Version? = "0.2.0"'))
        self.assertEqual(self.start("--check"), 0)
        self.assertNotIn("CANNOT", self.said)

    def test_a_folder_for_the_client_library_must_hold_one(self):
        self.assertEqual(self.start("--check", MAXIMUS_CLIENT=str(self.folder)), 1)
        self.assertEqual(self.start("--check", MAXIMUS_CLIENT=str(self.root / "mac")), 0, self.said)
        self.assertNotIn("CANNOT", self.said)

    def test_an_app_that_runs_is_not_replaced(self):
        self.tool("pgrep", "exit 0")
        self.assertEqual(self.start(), 1)
        self.assertIn("Quit it first", self.said)
        self.assertEqual(self.done(), [])

    def test_a_failed_build_shows_why_and_opens_nothing(self):
        self.script("make-app.sh", 'echo "error: made-up reason" >&2; exit 1')
        self.assertEqual(self.start(), 1)
        self.assertIn("error: made-up reason", self.said)
        self.assertIn("start.log", self.said)
        self.assertEqual(self.done(), ["build-core.sh "])

    def test_on_another_system_it_says_so(self):
        self.tool("uname", "echo Linux")
        self.assertEqual(self.start(), 1)
        self.assertIn("this is no Mac", self.said)

    def test_an_unknown_option_builds_nothing(self):
        self.assertEqual(self.start("--fast"), 2)
        self.assertEqual(self.done(), [])


if __name__ == "__main__":
    unittest.main()
