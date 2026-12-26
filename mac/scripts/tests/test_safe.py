"""Looks at the other tests without running them: which ones would run on a Mac that somebody uses?"""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
# These use stand-ins for every tool that could reach a keychain, or no such tool. Think twice before you add one.
HARMLESS = {"FilesTest", "LicencesTest", "ReleaseTest", "SafeTest"}
LIST = """
import json, sys, unittest
def cases(suite):
    for one in suite:
        if isinstance(one, unittest.TestSuite): yield from cases(one)
        else: yield one
loader = unittest.TestLoader()
found = {type(c).__name__: c.__unittest_skip_why__ if getattr(c, "__unittest_skip__", False) else None
         for c in cases(loader.discover(sys.argv[1]))}
print(json.dumps([loader.errors, found]))
"""


class SafeTest(unittest.TestCase):
    def skipped(self, **more):
        environment = {k: v for k, v in os.environ.items() if k != "GITHUB_ACTIONS"}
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

    def test_everything_runs_on_github(self):
        self.assertEqual([name for name, why in self.skipped(GITHUB_ACTIONS="true").items() if why is not None], [])


if __name__ == "__main__":
    unittest.main()
