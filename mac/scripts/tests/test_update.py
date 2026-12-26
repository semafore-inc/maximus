"""Updates a small app with the real Sparkle, from a server on this Mac: once as it should be, and with changed files."""

import functools
import http.server
import re
import shutil
import threading
import time
import unittest

from real import KEYS, SPARKLE, RealTest, run


class Quiet(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path):
        # GitHub's addresses, such as /releases/download/v1.1.0/Maximus-1.1.0.dmg.
        return str(self.server.folder / path.split("?")[0].rsplit("/", 1)[-1])

    def log_message(self, *_):
        pass


class UpdateTest(RealTest):
    @classmethod
    def setUpClass(cls):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
        cls.repository = f"http://127.0.0.1:{server.server_port}"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.shutdown)
        super().setUpClass()
        self = cls()
        cls.server = server
        cls.old, done = self.release("1.0.0")
        assert done.returncode == 0, done.stdout + done.stderr
        cls.new, done = self.release("1.1.0")
        assert done.returncode == 0, done.stdout + done.stderr

    def setUp(self):
        self.clear_log()
        self.app = self.folder / self._testMethodName / "Maximus.app"
        self.app.parent.mkdir()
        self.app_from(self.old / "Maximus-1.0.0.dmg", self.app)
        self.before = self.requirement(self.app)
        self.served = self.app.parent / "served"
        shutil.copytree(self.new, self.served, ignore=shutil.ignore_patterns("Maximus.app"))
        self.server.folder = self.served
        self.image, self.feed = self.served / "Maximus-1.1.0.dmg", self.served / "appcast.xml"

    def version(self):
        return run("plutil", "-extract", "CFBundleVersion", "raw", self.app / "Contents/Info.plist").stdout.strip()

    def update(self):
        """Starts the old version, and waits until it or the new one has ended by itself."""
        run(self.app / "Contents/MacOS/Maximus")
        if not any(line.startswith("refused") for line in self.log()):
            until = time.monotonic() + 60
            while time.monotonic() < until and "nothing new" not in self.log():
                time.sleep(0.2)

    def assert_refused(self, words):
        self.update()
        self.assertEqual(self.version(), "1.0.0", self.log())
        self.assertRegex(self.log()[-1], f"^refused .*{words}")
        self.assertEqual(run("codesign", "--verify", "--strict", "--deep", self.app).returncode, 0)

    def test_the_new_version_takes_the_place_of_the_old_one(self):
        self.update()
        self.assertEqual(self.version(), "1.1.0", self.log())
        self.assertEqual(
            [line.replace(" 14SemaforeClient", "") for line in self.log()],
            ["started 1.0.0", "found 1.1.0", "downloaded", "started 1.1.0", "nothing new"])
        self.assertEqual(self.requirement(self.app), self.before, "so macOS keeps the permissions")
        self.assertEqual(run("codesign", "--verify", "--strict", "--deep", f"-R={self.before}", self.app).returncode, 0)

    def test_an_image_that_somebody_changed_is_refused(self):
        content = bytearray(self.image.read_bytes())
        content[len(content) // 2] ^= 1
        self.image.write_bytes(content)
        self.assert_refused("signature")

    def test_a_list_that_somebody_changed_is_refused(self):
        self.feed.write_text(self.feed.read_text().replace("1.1.0</title>", "9.9.9</title>"))
        self.assert_refused("sign")

    def test_a_list_without_our_signature_is_refused_after_weeks_too(self):
        """Sparkle would otherwise take it 20 days after the first one, and only look at the image from then on."""
        run("defaults", "write", self.name, "SUInitialFailedFeedSigningValidationDate", "-date", "2020-01-01 00:00:00 +0000", check=True)
        self.addCleanup(run, "defaults", "delete", self.name, "SUInitialFailedFeedSigningValidationDate")
        self.feed.write_text(re.sub(r"(?s)<!-- sparkle-signatures:.*?-->\s*", "", self.feed.read_text()))
        self.assert_refused("sign")
        self.assertNotIn("found 1.1.0", self.log())

    def signed_with(self, keys):
        """Signs the image and the list again, as somebody could who has these keys and may publish."""
        key = (keys / KEYS[2]).read_text()
        tool = SPARKLE / "bin/sign_update"
        signature = run(tool, "--ed-key-file", "-", "-p", self.image, input=key, check=True).stdout.strip()
        # The old signature of the list is at its end.
        text = re.sub(r"(?s)<!-- sparkle-signatures:.*?-->\\s*", "", self.feed.read_text())
        self.feed.write_text(re.sub(r'sparkle:edSignature="[^"]*"', f'sparkle:edSignature="{signature}"', text))
        return functools.partial(run, tool, "--ed-key-file", "-", self.feed, check=True)

    def other_keys(self):
        public = self.mac / "App/ReleaseKeys.plist"
        before = public.read_text()
        self.addCleanup(public.write_text, before)
        public.write_text(re.sub(r"<string>.*</string>", "<string></string>", before))
        folder = self.app.parent / "other-keys"
        self.assertEqual(self.make_keys(folder).returncode, 0)
        return folder

    def test_an_image_that_somebody_else_signed_is_refused(self):
        """The list carries our signature, so only the one of the image is wrong."""
        sign_list = self.signed_with(self.other_keys())
        sign_list(input=(self.keys / KEYS[2]).read_text())
        self.assert_refused("signature")
        self.assertIn("found 1.1.0", self.log(), "the list itself was fine")

    def test_a_list_and_an_image_that_somebody_else_signed_are_refused(self):
        other = self.other_keys()
        self.signed_with(other)(input=(other / KEYS[2]).read_text())
        self.assert_refused("sign")


if __name__ == "__main__":
    unittest.main()
