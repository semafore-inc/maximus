"""The description of the app names the client library that it was built with, for the About section of the settings."""

import os
import plistlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

MAC = Path(__file__).resolve().parents[2]


class ClientRevisionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.client = self.folder / "client"
        self.client.mkdir()

    def git(self, *words):
        quiet = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        return subprocess.run(["git", "-C", self.client, *quiet, *words], capture_output=True, text=True, check=True).stdout.strip()

    def describe(self, again=False, **more):
        app = self.folder / "Maximus.app"
        if not again:
            shutil.rmtree(app, ignore_errors=True)
        (app / "Contents").mkdir(parents=True, exist_ok=True)
        environment = {k: v for k, v in os.environ.items() if not k.startswith("MAXIMUS_")} | more
        script = f'here="{MAC}"; . "$here/scripts/release/describe.sh"; describe "{app}"'
        done = subprocess.run(["sh", "-euc", script], capture_output=True, text=True, env=environment)
        self.assertEqual(done.returncode, 0, done.stderr)
        return plistlib.loads((app / "Contents/Info.plist").read_bytes()).get("MaximusClient")

    def test_a_build_without_the_client_names_none(self):
        self.assertIsNone(self.describe())

    def test_a_client_that_git_does_not_know_names_none(self):
        self.assertIsNone(self.describe(MAXIMUS_CLIENT=str(self.client), GIT_CEILING_DIRECTORIES=str(self.folder)))

    def test_the_commit_of_the_client_is_written_down(self):
        self.git("init", "--quiet")
        (self.client / "Package.swift").write_text("// one\n")
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", "one")
        commit = self.git("rev-parse", "HEAD")
        named = self.describe(MAXIMUS_CLIENT=str(self.client))
        self.assertEqual(named, commit[:12])
        (self.client / "Package.swift").write_text("// two\n")
        self.assertEqual(self.describe(MAXIMUS_CLIENT=str(self.client)), commit[:12] + "+changes")

    def test_an_app_that_is_described_again_keeps_the_client_that_it_was_built_with(self):
        self.git("init", "--quiet")
        (self.client / "Package.swift").write_text("// one\n")
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", "one")
        built = self.describe(MAXIMUS_CLIENT=str(self.client))
        self.assertEqual(self.describe(again=True), built, "packing sets no MAXIMUS_CLIENT")
        self.git("commit", "--quiet", "--allow-empty", "-m", "two")
        self.assertEqual(self.describe(again=True, MAXIMUS_CLIENT=str(self.client)), built, "the folder has moved on since")


if __name__ == "__main__":
    unittest.main()
