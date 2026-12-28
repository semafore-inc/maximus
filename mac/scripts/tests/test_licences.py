"""The licence notices that go into the app. Uses made-up crates in a temporary folder."""

import hashlib
import importlib.util
import tempfile
import unittest
import unittest.mock
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "licences.py"
spec = importlib.util.spec_from_file_location("licences", SCRIPT)
licences = importlib.util.module_from_spec(spec)
spec.loader.exec_module(licences)


def crate(folder, name, licence="MIT OR Apache-2.0", files=("LICENSE-MIT",)):
    place = Path(folder) / name
    place.mkdir()
    for file in files:
        (place / file).write_text(f"{file} of {name}\n")
    return {"id": name, "name": name, "version": "1.0.0", "license": licence, "manifest_path": str(place / "Cargo.toml")}


def metadata(packages, links):
    """`links` is {from: [(to, kind)]}. The first package is the core itself."""
    return {
        "packages": packages,
        "resolve": {
            "root": packages[0]["id"],
            "nodes": [
                {"id": p["id"], "deps": [
                    {"pkg": to, "dep_kinds": [{"kind": kind}]} for to, kind in links.get(p["id"], [])
                ]} for p in packages
            ],
        },
    }


class LicencesTest(unittest.TestCase):
    # Runs on the Macs of people too. No test here may start a real tool that can reach a keychain, such as security or codesign.
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = temporary.name

    def test_only_what_ends_up_in_the_app_is_named(self):
        packages = [crate(self.folder, n) for n in ("core", "used", "deeper", "for-tests", "for-building")]
        found = licences.included(metadata(packages, {
            "core": [("used", None), ("for-tests", "dev"), ("for-building", "build")], "used": [("deeper", None)],
        }))
        self.assertEqual([p["name"] for p in found], ["deeper", "used"])

    def test_the_text_of_the_chosen_licence_and_any_notice_are_kept(self):
        part = licences.notice(crate(self.folder, "a", files=("LICENSE-MIT", "LICENSE-APACHE", "NOTICE")))
        self.assertIn("LICENSE-MIT of a", part)
        self.assertIn("NOTICE of a", part)
        self.assertNotIn("LICENSE-APACHE of a", part)

    def test_one_file_called_license_is_enough(self):
        self.assertIn("LICENSE of a", licences.notice(crate(self.folder, "a", "MIT", ("LICENSE",))))

    def test_a_licence_nobody_looked_at_stops_the_build(self):
        for licence in ("GPL-3.0", "MIT AND GPL-3.0", None, ""):
            with self.subTest(licence), self.assertRaises(licences.Problem):
                licences.choose(licence)
        self.assertEqual(licences.choose("MIT/Apache-2.0"), "MIT")
        self.assertEqual(licences.choose("Unlicense OR MIT"), "MIT")
        self.assertEqual(licences.choose("GPL-3.0 OR Apache-2.0"), "Apache-2.0")

    def test_a_missing_text_stops_the_build(self):
        with self.assertRaises(licences.Problem):
            licences.notice(crate(self.folder, "a", files=("README.md",)))
        with self.assertRaises(licences.Problem):
            licences.package_notice("Sparkle", Path(self.folder))

    def test_a_swift_package_needs_a_text_that_somebody_looked_at(self):
        folder = Path(self.folder)
        (folder / "LICENSE").write_text("Permission is granted")
        (folder / "NOTICE").write_text("Copyright of somebody")
        known = hashlib.sha256(b"Permission is granted").hexdigest()
        with unittest.mock.patch.dict(licences.LOOKED_AT, {known: "made up"}):
            part = licences.package_notice("a", folder)
            self.assertIn("Permission is granted", part)
            self.assertIn("Copyright of somebody", part)
            (folder / "LICENSE").write_text("Permission is granted, but not for selling it")
            with self.assertRaisesRegex(licences.Problem, "nobody has looked at this licence"):
                licences.package_notice("a", folder)

    def test_every_swift_package_is_found_however_deep(self):
        tree = {"name": "Maximus", "path": "/m", "dependencies": [
            {"name": "A", "path": "/a", "dependencies": [{"name": "B", "path": "/b", "dependencies": []}]},
            {"name": "B", "path": "/b", "dependencies": []},
        ]}
        self.assertEqual(licences.swift_packages(tree), [("A", "/a"), ("B", "/b")])

    def python_server(self, licence="License-Expression: MIT", text="LICENSE"):
        package = Path(self.folder) / "server/lib/python3.13/site-packages/small-1.0.dist-info"
        (package / "licenses").mkdir(parents=True)
        (package / "METADATA").write_text(f"Name: small\nVersion: 1.0\n{licence}\n\nLicense: words of its description\n")
        if text:
            (package / "licenses" / text).write_text("Permission of small")
        return Path(self.folder) / "server"

    def test_python_and_its_packages_are_named_once_for_both_kinds_of_mac(self):
        server = self.python_server()
        parts = "\n".join(licences.python_parts([server, server]))
        self.assertEqual(parts.count("Permission of small"), 1)
        self.assertIn("PYTHON SOFTWARE FOUNDATION LICENSE", parts)
        self.assertIn("openssl-3, a part of Python", parts)
        self.assertEqual(licences.python_parts([]), [])

    def test_a_package_under_mozillas_licence_says_where_its_source_is(self):
        self.assertIn("https://pypi.org/project/small/1.0/#files", licences.python_parts([self.python_server("License: MPL-2.0")])[-1])

    def test_a_python_package_that_nobody_looked_at_stops_the_build(self):
        with self.assertRaisesRegex(licences.Problem, "nobody has looked"):
            licences.python_parts([self.python_server("License: GPL-3.0")])

    def test_a_python_package_without_a_text_stops_the_build(self):
        with self.assertRaisesRegex(licences.Problem, "no licence text"):
            licences.python_parts([self.python_server(text=None)])

    def test_a_folder_without_a_server_stops_the_build(self):
        with self.assertRaisesRegex(licences.Problem, "no server"):
            licences.python_parts([self.folder])


if __name__ == "__main__":
    unittest.main()
