"""Makes releases for real, for the tests: with throwaway keys, a small app in place of Maximus, and a copy of the scripts.

The keychains, the permissions and the settings of this Mac are not touched, and nothing leaves it."""

import os
import plistlib
import shutil
import subprocess
import tempfile
import time
import unittest
import uuid
from pathlib import Path

MAC = Path(__file__).resolve().parents[2]
SPARKLE = MAC / ".build/artifacts/sparkle/Sparkle"
FRAMEWORK = SPARKLE / "Sparkle.xcframework/macos-arm64_x86_64/Sparkle.framework"
KEYS = ("signing.p12", "signing-password.txt", "update-key.txt")


def run(*args, **more):
    return subprocess.run([str(a) for a in args], capture_output=True, text=True, timeout=180, **more)


# The service of macOS behind every keychain is the same for the whole Mac, also for a throwaway keychain in a home folder of
# its own. It can show windows that ask for a password, even for a program that has forbidden it. If a program that waits for
# an answer is stopped, the service can crash, and then the person's own keychain is locked too.
# GitHub's own Macs are thrown away after each run. A Mac of somebody that works for GitHub is not one of them.
IS_THROWN_AWAY = os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
ONLY_ON_GITHUB = "may make keychains, so it runs only on GitHub (GITHUB_ACTIONS=true) and never on a Mac that somebody uses"


@unittest.skipUnless(IS_THROWN_AWAY, ONLY_ON_GITHUB)
class RealTest(unittest.TestCase):
    """`self.mac` is a copy of what a release needs. The app in it has a name that nothing else on this Mac uses."""

    repository = "http://127.0.0.1:1"

    @classmethod
    def setUpClass(cls):
        if not FRAMEWORK.exists():
            missing = "Sparkle is missing. Run this in mac/ first: swift package resolve"
            if os.environ.get("CI"):
                raise RuntimeError(missing)
            raise unittest.SkipTest(missing)
        temporary = tempfile.TemporaryDirectory(prefix="maximus-test.")
        cls.addClassCleanup(temporary.cleanup)
        cls.folder = Path(temporary.name).resolve()
        cls.name = f"inc.semafore.maximus.test-{uuid.uuid4().hex[:12]}"
        cls.addClassCleanup(cls.forget)
        cls.program = cls.folder / "small"
        programs = []
        for kind in ("arm64", "x86_64"):
            programs.append(cls.folder / f"small-{kind}")
            done = run(
                "swiftc", "-swift-version", "5", "-target", f"{kind}-apple-macosx14.0", "-F", FRAMEWORK.parent, "-framework", "Sparkle",
                "-Xlinker", "-rpath", "-Xlinker", "@executable_path/../Frameworks", "-o", programs[-1], MAC / "scripts/tests/small/main.swift")
            assert done.returncode == 0, done.stderr
        run("lipo", "-create", *programs, "-output", cls.program, check=True)
        cls.mac = cls.folder / "repository/mac"
        cls.copy_scripts()
        cls.keys = cls.folder / "keys"
        done = cls.make_keys(cls.keys)
        assert done.returncode == 0, done.stderr

    @classmethod
    def forget(cls):
        """Removes what Sparkle and macOS keep for the made-up app, once Sparkle's helpers have ended."""
        until = time.monotonic() + 20
        while time.monotonic() < until and run("pgrep", "-f", cls.name).stdout + run("pgrep", "-f", cls.folder).stdout:
            time.sleep(0.2)
        run("defaults", "delete", cls.name)
        library = Path.home() / "Library"
        for place in ("Caches", "HTTPStorages"):
            shutil.rmtree(library / place / cls.name, ignore_errors=True)
        (library / f"Preferences/{cls.name}.plist").unlink(missing_ok=True)

    @classmethod
    def copy_scripts(cls):
        cls.mac.mkdir(parents=True)
        shutil.copytree(MAC / "scripts", cls.mac / "scripts")
        shutil.copytree(MAC / "App", cls.mac / "App")
        # Nothing in the real file may stop the test from making keys of its own.
        (cls.mac / "App/ReleaseKeys.plist").write_text(
            '<plist version="1.0"><dict>\n<key>CertificateSHA1</key><string></string>\n<key>UpdatePublicKey</key><string></string>\n</dict></plist>\n')
        sign = cls.mac / "scripts/release/sign.sh"
        changed = sign.read_text().replace("inc.semafore.maximus", cls.name)
        assert changed.count(cls.name) == 1
        sign.write_text(changed)
        script = cls.mac / "scripts/release.sh"
        text = script.read_text()
        assert text.count('origin="https://github.com/semafore-inc/maximus.git"') == 1
        script.write_text(text.replace('origin="https://github.com/semafore-inc/maximus.git"', f'origin="{cls.folder / "origin"}"'))
        assert 'repository="https://github.com/semafore-inc/maximus"' in script.read_text()
        script.write_text(script.read_text().replace('repository="https://github.com/semafore-inc/maximus"', f'repository="{cls.repository}"'))
        plist = cls.mac / "App/Info.plist"
        info = plistlib.loads(plist.read_bytes())
        info.update(LSUIElement=True, NSAppTransportSecurity={"NSAllowsLocalNetworking": True}, TestLog=str(cls.folder / "log.txt"))
        plist.write_bytes(plistlib.dumps(info))
        # A repository of its own, with a "GitHub" in the next folder.
        origin = cls.folder / "origin"
        run("git", "init", "-q", "--bare", origin, check=True)
        run("git", "init", "-q", "-b", "main", cls.mac.parent, check=True)
        shutil.copy(MAC.parent / ".gitignore", cls.mac.parent)
        (cls.mac / "VERSION").write_text("1.0.0\n")
        cls.publish()

    @classmethod
    def put_server(cls, folder):
        """What build-server.sh would make, with small programs in place of Python and one of its libraries."""
        for kind in ("arm64", "x86_64"):
            for part in ("bin/python3.13", "lib/python3.13/lib-dynload/_json.cpython-313-darwin.so"):
                place = folder / kind / part
                place.parent.mkdir(parents=True)
                shutil.copy(cls.folder / f"small-{kind}", place)

    @classmethod
    def git(cls, *args):
        done = run(
            "git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
            *args, cwd=cls.mac.parent)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    @classmethod
    def publish(cls):
        """Commits everything, and puts it on the main branch of the made-up GitHub."""
        cls.git("add", "-A")
        cls.git("commit", "-q", "--allow-empty", "-m", "test")
        cls.git("push", "-q", cls.folder / "origin", "HEAD:main")

    @classmethod
    def make_keys(cls, folder):
        return run(cls.mac / "scripts/release/keys.sh", "make", folder)

    def release(self, version, keys=None, changes=None):
        """Runs the real script, and returns the folder with its results and what it said."""
        out, app = self.built(version)
        return out, self.finish(out, keys, changes)

    def built(self, version):
        """What "release.sh build" leaves, with the small program in it."""
        out = self.folder / f"release-{uuid.uuid4().hex[:8]}"
        app = out / "Maximus.app"
        (app / "Contents/MacOS").mkdir(parents=True)
        shutil.copy(self.program, app / "Contents/MacOS/Maximus")
        self.put_server(app / "Contents/Resources/Server")
        run("ditto", FRAMEWORK, app / "Contents/Frameworks/Sparkle.framework", check=True)
        for services in ("XPCServices", "Versions/B/XPCServices"):
            path = app / "Contents/Frameworks/Sparkle.framework" / services
            path.unlink() if path.is_symlink() else shutil.rmtree(path)
        (self.mac / "VERSION").write_text(version + "\n")
        self.publish()
        info = plistlib.loads((self.mac / "App/Info.plist").read_bytes())
        (app / "Contents/Info.plist").write_bytes(plistlib.dumps({**info, "CFBundleShortVersionString": version, "MaximusCommit": self.git("rev-parse", "HEAD")}))
        return out, app

    def finish(self, out, keys=None, changes=None):
        environment = {k: v for k, v in os.environ.items() if not k.startswith("MAXIMUS_")}
        environment |= {
            "MAXIMUS_RELEASE_FOLDER": str(out), "MAXIMUS_SPARKLE_TOOLS": str(SPARKLE / "bin"), "MAXIMUS_REQUIRE_SIGNED": "1",
            "MAXIMUS_KEYS": str(keys or self.keys), **(changes or {})}
        return run("sh", self.mac / "scripts/release.sh", "finish", env=environment)

    def app_from(self, image, to):
        """Takes the app out of the image, as a person does."""
        disk = self.folder / f"disk-{uuid.uuid4().hex[:8]}"
        # macOS sometimes still holds an image for a moment after it was made.
        until = time.monotonic() + 30
        while (done := run("hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", disk, image)).returncode:
            if time.monotonic() > until:
                raise RuntimeError(f"the image cannot be opened: {done.stderr}")
            time.sleep(0.5)
        try:
            run("ditto", disk / "Maximus.app", to, check=True)
            return sorted(p.name for p in disk.iterdir() if not p.name.startswith("."))
        finally:
            run("hdiutil", "detach", disk)

    def requirement(self, app):
        return run("codesign", "-d", "-r-", app).stdout.split("designated => ")[1].strip()

    def log(self):
        return (self.folder / "log.txt").read_text().splitlines()

    def clear_log(self):
        (self.folder / "log.txt").write_text("")
