"""Runs "release.sh build" with small programs in place of the compiled ones, and looks at what the app says about its source."""

import os
import plistlib
import shutil
import unittest

from real import FRAMEWORK, MAC, RealTest, run


class BuildTest(RealTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        place = cls.mac / FRAMEWORK.relative_to(MAC)
        place.parent.mkdir(parents=True)
        run("ditto", FRAMEWORK, place, check=True)
        cls.put_server(cls.mac / ".server")
        (cls.mac / "scripts/build-server.sh").write_text("#!/bin/sh\n")
        (cls.mac / "scripts/licences.py").write_text('#!/bin/sh\necho none > "$1"\n')
        (cls.mac / "scripts/build-core.sh").write_text("#!/bin/sh\n")
        shutil.copy(MAC / ".gitignore", cls.mac)
        cls.publish()
        cls.tools = cls.folder / "tools"
        for kind in ("arm64", "x86_64"):
            (cls.tools / kind).mkdir(parents=True)
            shutil.copy(cls.folder / f"small-{kind}", cls.tools / kind / "Maximus")
        (cls.tools / "swift").write_text(
            f'#!/bin/sh\n[ -z "$CHANGE" ] || echo changed >> "$CHANGE"\ncase "$*" in\n'
            f'  *arm64*--show-bin-path*) echo "{cls.tools}/arm64" ;;\n  *--show-bin-path*) echo "{cls.tools}/x86_64" ;;\nesac\n')
        (cls.tools / "swift").chmod(0o755)

    def build(self, **more):
        self.out = self.folder / self._testMethodName
        environment = {k: v for k, v in os.environ.items() if not k.startswith("MAXIMUS_")}
        environment |= {"PATH": f"{self.tools}:{os.environ['PATH']}", "MAXIMUS_RELEASE_FOLDER": str(self.out), "CHANGE": "", **more}
        return run("sh", self.mac / "scripts/release.sh", "build", env=environment)

    def noted(self):
        return plistlib.loads((self.out / "Maximus.app/Contents/Info.plist").read_bytes()).get("MaximusCommit")

    def test_a_clean_build_names_its_commit_and_becomes_a_release(self):
        done = self.build(MAXIMUS_REQUIRE_SIGNED="1")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.noted(), self.git("rev-parse", "HEAD"))
        done = self.finish(self.out)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_build_with_changes_names_none(self):
        extra = self.mac / "App/new.txt"
        extra.write_text("")
        self.addCleanup(extra.unlink)
        done = self.build()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIsNone(self.noted())
        self.assertIn("App/new.txt", done.stdout)
        done = self.build(MAXIMUS_REQUIRE_SIGNED="1")
        self.assertNotEqual(done.returncode, 0, "before anybody has to approve anything")

    def test_a_change_during_the_build_counts_too(self):
        file = self.mac / "App/Maximus.entitlements"
        before = file.read_text()
        self.addCleanup(file.write_text, before)
        done = self.build(CHANGE=str(file))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIsNone(self.noted())


if __name__ == "__main__":
    unittest.main()
