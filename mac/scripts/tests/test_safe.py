"""Looks at the other tests without running them: which ones would run on a Mac that somebody uses?"""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from real import IS_THROWN_AWAY

HERE = Path(__file__).resolve().parent
# These use stand-ins for every tool that could reach a keychain, or no such tool. Think twice before you add one.
# Whole classes, so a new test inside one of them runs on every Mac without a word from here. Each says what it must not do.
HARMLESS = {"test_about.ClientRevisionTest", "test_licences.LicencesTest", "test_release.FilesTest", "test_release.ReleaseTest", "test_safe.SafeTest",
            "test_start.StartTest"}
LIST = """
import json, sys, unittest
def cases(suite):
    for one in suite:
        if isinstance(one, unittest.TestSuite): yield from cases(one)
        else: yield one
loader = unittest.TestLoader()
found = {type(c).__module__ + "." + type(c).__name__: c.__unittest_skip_why__ if getattr(c, "__unittest_skip__", False) else None
         for c in cases(loader.discover(sys.argv[1]))}
print(json.dumps([loader.errors, found]))
"""


class SafeTest(unittest.TestCase):
    def skipped(self, **more):
        environment = {k: v for k, v in os.environ.items() if k not in ("GITHUB_ACTIONS", "RUNNER_ENVIRONMENT")}
        done = subprocess.run(
            [sys.executable, "-c", LIST, str(HERE)], cwd=HERE, env={**environment, **more}, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        errors, found = json.loads(done.stdout)
        self.assertEqual(errors, [])
        self.assertGreater(len(found), len(HARMLESS))
        return found

    def test_nothing_opens_a_keychain_on_a_mac_that_somebody_uses(self):
        for more in ({}, {"GITHUB_ACTIONS": ""}, {"GITHUB_ACTIONS": "false"}, {"CI": "true"}):
            with self.subTest(more):
                found = self.skipped(**more)
                self.assertEqual({name for name, why in found.items() if why is None}, HARMLESS)
                for name in found.keys() - HARMLESS:
                    self.assertIn("on a Mac that somebody uses", found[name], name)

    # Never skipped. If the guard were wrong there, every real test would be skipped, and the run would be green all the same.
    # So this goes by something else: each run at GitHub has a number, and a Mac of somebody that works for it says so.
    def test_the_macs_of_github_count_as_thrown_away(self):
        if os.environ.get("GITHUB_RUN_ID") and os.environ.get("RUNNER_ENVIRONMENT") != "self-hosted":
            self.assertTrue(IS_THROWN_AWAY, "the tests with real keychains would all be skipped here")

    # These two only there, because they load the tests as if this Mac worked for GitHub.
    @unittest.skipUnless(IS_THROWN_AWAY, "only on GitHub")
    def test_everything_runs_on_github(self):
        found = self.skipped(GITHUB_ACTIONS="true", RUNNER_ENVIRONMENT="github-hosted")
        self.assertEqual([name for name, why in found.items() if why is not None], [])

    @unittest.skipUnless(IS_THROWN_AWAY, "only on GitHub")
    def test_a_mac_of_somebody_that_works_for_github_is_not_thrown_away(self):
        found = self.skipped(GITHUB_ACTIONS="true", RUNNER_ENVIRONMENT="self-hosted")
        self.assertEqual({name for name, why in found.items() if why is None}, HARMLESS)


if __name__ == "__main__":
    unittest.main()
