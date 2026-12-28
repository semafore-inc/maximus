#!/usr/bin/env python3
"""Writes the licence notices of everything that Maximus includes.

    scripts/licences.py <output file> [<folder of a server in the app>...]

It asks cargo and SwiftPM what is really included, so the list cannot fall behind. A licence that is not on the list below,
or a text that is missing, stops the build.
"""

import hashlib
import html
import json
import re
import subprocess
import sys
from pathlib import Path

MAC = Path(__file__).resolve().parent.parent
CORE = MAC.parent / "core"
TARGETS = ("aarch64-apple-darwin", "x86_64-apple-darwin")
# All of these allow use in an app under Apache-2.0 if the notice comes along. The first one that fits is used.
ALLOWED = ("MIT", "Apache-2.0", "BSD-3-Clause", "BSD-2-Clause", "ISC", "Zlib", "Unlicense", "Unicode-3.0")
FILES = {"MIT": "LICENSE-MIT", "Apache-2.0": "LICENSE-APACHE", "Unlicense": "UNLICENSE"}
NOTICES = ("NOTICE", "NOTICE.txt", "NOTICE.md")
PLAIN = ("LICENSE", "LICENSE.txt", "LICENSE.md", "LICENCE", "COPYING")
# Swift packages do not name their licence, so somebody has to read it. These texts were read. A changed one has to be read again,
# and then its SHA-256 goes here.
LOOKED_AT = {
    "389a4e4e9a32f059775b13a06e25a591445ba229d2838d26dd3e7c0c45127cfe": "Sparkle: MIT, and MIT, BSD and zlib for what it includes",
    "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30": "The client library: Apache-2.0",
}
# What Python packages may say about themselves, and what has to be written next to it.
PYTHON_PACKAGES = {
    "MIT": "", "BSD-3-Clause": "", "Apache-2.0": "", "PSF-2.0": "",
    "MPL-2.0": "Used unchanged. Its source code is at https://pypi.org/project/{name}/{version}/#files",
}
# The texts of Python itself and of what is built into it, from the project whose Python the app carries. See build-server.sh.
PYTHON_TEXTS = Path(__file__).resolve().parent / "python-licences"
LINE = "=" * 78


class Problem(Exception):
    pass


def choose(expression):
    """One allowed licence out of `A OR B`. Anything with AND needs a person to look at it."""
    options = [o.strip(" ()") for o in re.split(r"\s+OR\s+|/", expression or "")]
    for licence in ALLOWED:
        if licence in options:
            return licence
    raise Problem(f"nobody has looked at this licence yet: {expression or 'none given'}")


def included(metadata):
    """The packages that are linked in, without those for tests and for building."""
    links = {
        node["id"]: [d["pkg"] for d in node["deps"] if any(k["kind"] is None for k in d["dep_kinds"])]
        for node in metadata["resolve"]["nodes"]
    }
    root = metadata["resolve"]["root"]
    seen, queue = set(), [root]
    while queue:
        package = queue.pop()
        if package not in seen:
            seen.add(package)
            queue.extend(links[package])
    return sorted((p for p in metadata["packages"] if p["id"] in seen - {root}), key=lambda p: (p["name"], p["version"]))


def section(title, text):
    return f"{LINE}\n{title}\n{LINE}\n\n{text.strip()}\n"


def read_first(folder, names):
    for name in names:
        if (folder / name).is_file():
            return (folder / name).read_text(encoding="utf-8", errors="replace")
    return None


def notice(package):
    folder = Path(package["manifest_path"]).parent
    title = f"{package['name']} {package['version']}"
    try:
        licence = choose(package["license"])
    except Problem as problem:
        raise Problem(f"{title}: {problem}") from None
    text = read_first(folder, [FILES[licence], *PLAIN] if licence in FILES else PLAIN)
    if text is None:
        raise Problem(f"{title} has no licence text")
    extra = read_first(folder, NOTICES)
    return section(f"{title} ({licence})", text + (f"\n\n{extra}" if extra else ""))


def swift_packages(tree):
    found = {}
    queue = list(tree["dependencies"])
    while queue:
        package = queue.pop(0)
        found[package["name"]] = package["path"]
        queue.extend(package["dependencies"])
    return sorted(found.items())


def package_notice(name, folder):
    text = read_first(folder, PLAIN)
    if text is None:
        raise Problem(f"{name} has no licence text")
    if hashlib.sha256(text.encode()).hexdigest() not in LOOKED_AT:
        raise Problem(f"{name}: nobody has looked at this licence yet. Read it, and add it to LOOKED_AT in scripts/licences.py")
    extra = read_first(folder, NOTICES)
    return section(name, text + (f"\n\n{extra}" if extra else ""))


def python_package(folder):
    """The notice of one installed package, from the folder that ends in .dist-info."""
    # After the first empty line comes a description, where anything can be written.
    head = (folder / "METADATA").read_text(encoding="utf-8").split("\n\n", 1)[0]
    facts = dict(re.findall(r"^(Name|Version|License|License-Expression): (.+)$", head, re.M))
    title = f"{facts['Name']} {facts['Version']}"
    licence = facts.get("License-Expression") or facts.get("License")
    if licence not in PYTHON_PACKAGES:
        raise Problem(f"{title}: nobody has looked at this licence yet: {licence or 'none given'}")
    texts = [p.read_text(encoding="utf-8") for p in sorted((folder / "licenses").rglob("*")) if p.is_file()]
    if not texts:
        raise Problem(f"{title} has no licence text")
    note = PYTHON_PACKAGES[licence].format(name=facts["Name"], version=facts["Version"])
    return section(f"{title} ({licence})", "\n\n".join(([note] if note else []) + texts))


def python_parts(servers):
    """Everything in the servers of the app. Both kinds of Mac get the same, so each part is named once."""
    if not servers:
        return []
    packages = {}
    for server in servers:
        found = sorted(Path(server).glob("lib/python3.*/site-packages/*.dist-info"))
        if not found:
            raise Problem(f"there is no server in {server}")
        packages.update({folder.name: folder for folder in found})
    texts = sorted(PYTHON_TEXTS.glob("*.txt"), key=lambda p: (p.stem != "cpython", p.stem))
    return [
        *(section("Python" if p.stem == "cpython" else f"{p.stem}, a part of Python", p.read_text(encoding="utf-8")) for p in texts),
        *(python_package(packages[name]) for name in sorted(packages, key=str.lower)),
    ]


def rust_library():
    root = run("rustc", "--print", "sysroot").strip()
    page = Path(root) / "share/doc/rust/COPYRIGHT-library.html"
    if not page.is_file():
        raise Problem("this copy of Rust does not bring the notices of its standard library")
    text = html.unescape(re.sub(r"<[^>]*>", "", page.read_text(encoding="utf-8")))
    return section("The Rust standard library", re.sub(r"\n\s*\n\s*\n+", "\n\n", text))


def run(*command, cwd=MAC):
    done = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    if done.returncode:
        raise Problem(f"{' '.join(command[:2])} failed:\n{done.stderr.strip()}")
    return done.stdout


def everything(servers=()):
    crates = {}
    for target in TARGETS:
        metadata = json.loads(run(
            "cargo", "metadata", "--locked", "--format-version", "1", "--filter-platform", target, cwd=CORE))
        crates.update({p["id"]: p for p in included(metadata)})
    packages = swift_packages(json.loads(run("swift", "package", "show-dependencies", "--format", "json")))
    ours = (MAC.parent / "LICENSE").read_text(encoding="utf-8")
    return "\n".join([
        "Maximus is open source, under the Apache License 2.0. It includes the work of others, listed after it.\n",
        section("Maximus (Apache-2.0)", ours),
        *(package_notice(name, Path(folder)) for name, folder in packages),
        *(notice(p) for p in sorted(crates.values(), key=lambda p: (p["name"], p["version"]))),
        rust_library(),
        *python_parts(servers),
    ])


def main(arguments):
    if not arguments:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        Path(arguments[0]).write_text(everything(arguments[1:]), encoding="utf-8")
    except Problem as problem:
        print(f"Licences: {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
