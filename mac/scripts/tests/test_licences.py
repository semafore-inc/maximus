"""The licence notices that go into the app. Uses made-up crates in a temporary folder."""

import importlib.util
import tempfile
import unittest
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

    def test_a_swift_package_with_a_licence_nobody_looked_at_stops_the_build(self):
        (Path(self.folder) / "LICENSE").write_text("Proprietary. All rights reserved.")
        with self.assertRaises(licences.Problem):
            licences.package_notice("semafore-sdk", Path(self.folder))

    def test_a_swift_package_brings_its_licence_and_notice(self):
        (Path(self.folder) / "LICENSE").write_text("                                 Apache License\n                           Version 2.0, January 2004")
        (Path(self.folder) / "NOTICE").write_text("Copyright of somebody")
        part = licences.package_notice("semafore-sdk", Path(self.folder))
        self.assertIn("Apache License", part)
        self.assertIn("Copyright of somebody", part)

    def test_every_swift_package_is_found_however_deep(self):
        tree = {"name": "Maximus", "path": "/m", "dependencies": [
            {"name": "A", "path": "/a", "dependencies": [{"name": "B", "path": "/b", "dependencies": []}]},
            {"name": "B", "path": "/b", "dependencies": []},
        ]}
        self.assertEqual(licences.swift_packages(tree), [("A", "/a"), ("B", "/b")])


if __name__ == "__main__":
    unittest.main()
