"""Which model hears the whole sentence, and how its files get here. Nothing is downloaded: ``curl`` is made up."""

import hashlib
import io
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from maximus_server.settings import SecondHearing

SCRIPTS = Path(__file__).parents[1] / "voice-on-mac"
SERVER = "llama-b13742/bin/llama-server"
NEEDED = {"nano": [SERVER, "cohere", "mmproj-cohere"], "qwen": [SERVER, "Qwen", "mmproj-Qwen"], "parakeet": ["parakeet"]}  # fmt: skip


def sh(script, *more):
    return subprocess.run(
        ["/bin/sh", "-euc", script, "sh", *more], capture_output=True, text=True, check=True
    )


def pins():
    script = f'. "{SCRIPTS}/more-files.sh"; for name in $pinned; do eval "echo \\"\\$$name\\""; done'
    return [line.split() for line in sh(script).stdout.splitlines()]


def named(start):
    return next((pin[0] for pin in pins() if pin[0].startswith(start)), start)


def choose(folder, wanted=""):
    files = "; ".join(f'. "{SCRIPTS}/{name}.sh"' for name in ("files", "more-files", "choose"))
    done = sh(f'folder=$1; {files}; choose "$2"', folder, wanted)
    return done.stdout.strip(), done.stderr


def put(folder, name):
    for file in NEEDED[name]:
        path = folder / (file if file == SERVER else named(file))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n")
        path.chmod(0o755)


def test_every_file_is_pinned_to_one_version():
    assert len(pins()) == 7
    for name, size, checksum, address in pins():
        assert int(size) > 1_000_000
        assert re.fullmatch(r"[0-9a-f]{64}", checksum)
        assert address.startswith(("https://github.com/", "https://huggingface.co/"))
        assert address.endswith(f"/{name}")
        assert re.search(r"/resolve/[0-9a-f]{40}/|/releases/download/[bv][0-9.]+/", address)


def test_without_a_download_the_same_model_hears_it_again(tmp_path):
    assert choose(tmp_path) == ("nemotron-twice", "")


def test_the_better_one_is_used_once_it_is_there(tmp_path):
    put(tmp_path, "nano")
    assert choose(tmp_path)[0] == "nano"
    assert choose(tmp_path, "nemotron")[0] == "nemotron"


@pytest.mark.parametrize("name", NEEDED)
def test_one_that_is_chosen_but_not_there_is_told(name, tmp_path):
    chosen, told = choose(tmp_path, name)
    assert chosen == "nemotron-twice"
    assert f"get.sh {name}" in told
    put(tmp_path, name)
    assert choose(tmp_path, name) == (name, "")


def test_an_unknown_name(tmp_path):
    chosen, told = choose(tmp_path, "whisper")
    assert chosen == "nemotron-twice"
    assert "MAXIMUS_VOICE" in told


SETTINGS = 'second 2> /dev/null; env | grep "^MAXIMUS_SPEECH_" | sort'


@pytest.mark.parametrize(
    ("name", "wanted"),
    [
        ("nemotron", []),
        ("nemotron-twice", ["SECOND=same", f"WORDS_FILE={SCRIPTS}/words.txt"]),
        (
            "parakeet",
            ["SECOND=nemo", f"SECOND_PROGRAM={SCRIPTS}/parakeet.sh", f"WORDS_FILE={SCRIPTS}/words.txt"],
        ),
        (
            "qwen",
            [
                "SECOND=llama",
                "SECOND_MS=1500",
                f"SECOND_PROGRAM={SCRIPTS}/qwen.sh",
                f"WORDS_FILE={SCRIPTS}/words.txt",
            ],
        ),
    ],
)
def test_the_choice_becomes_settings_that_the_server_takes(name, wanted, tmp_path, monkeypatch):
    monkeypatch.setenv("MAXIMUS_VOICE", name)
    monkeypatch.setenv("MAXIMUS_SPEECH_SECOND_PROGRAM", "/an/older/one")
    if name in NEEDED:
        put(tmp_path, name)
    files = "; ".join(f'. "{SCRIPTS}/{part}.sh"' for part in ("files", "more-files", "choose"))
    told = sh(f"folder=$1; here=$2; {files}; {SETTINGS} || true", str(tmp_path), str(SCRIPTS.parent)).stdout
    assert told.splitlines() == [f"MAXIMUS_SPEECH_{line}" for line in wanted]
    env = dict(line.split("=", 1) for line in told.splitlines())
    second = SecondHearing.from_env(env)
    assert (second.kind if second else None) == (wanted[0].partition("=")[2] if wanted else None)


# ---- the download

CURL = """#!/bin/sh
while [ "$1" != -o ]; do shift; done
file=$2
for address; do :; done
cp "$SOURCE/${address##*/}" "$file" && printf 200
"""


@pytest.fixture
def get(tmp_path):
    """Runs ``get.sh`` with small files in the place of the real ones."""
    scripts, source, folder = tmp_path / "scripts", tmp_path / "source", tmp_path / "a folder"
    shutil.copytree(SCRIPTS, scripts)
    source.mkdir()
    text = (scripts / "more-files.sh").read_text()
    for name, size, checksum, _ in pins():
        whole = _archive(name) if ".tar." in name else name.encode()
        (source / name).write_bytes(whole)
        right = hashlib.sha256(whole).hexdigest()
        text = text.replace(checksum, right).replace(f" {size} ", f" {len(whole)} ")
    (scripts / "more-files.sh").write_text(text)
    (tmp_path / "curl").write_text(CURL)
    (tmp_path / "curl").chmod(0o755)

    def run(*names, break_it=None, free=None):
        if break_it:
            (source / break_it).write_bytes(b"something else")
        if free is not None:
            (tmp_path / "df").write_text(f"#!/bin/sh\necho Filesystem\necho /dev/x 1 1 {free} 1% /\n")
            (tmp_path / "df").chmod(0o755)
        env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "SOURCE": str(source), "HOME": str(tmp_path)}
        env = {**env, "MAXIMUS_VOICE_FOLDER": str(folder)}
        command = ["/bin/sh", str(scripts / "get.sh"), *names]
        done = subprocess.run(command, env=env, capture_output=True, text=True)
        return done.returncode, done.stdout + done.stderr, folder

    return run


def _archive(name):
    inside = "llama-b13742/llama-server" if name.startswith("llama") else "itn_configs/en/grammar.far"
    file = io.BytesIO()
    with tarfile.open(fileobj=file, mode=f"w:{name.rsplit('.', 1)[1]}") as archive:
        about = tarfile.TarInfo(inside)
        about.size, about.mode = 10, 0o755
        archive.addfile(about, io.BytesIO(b"#!/bin/sh\n"))
    return file.getvalue()


def test_without_a_name_it_only_says_what_there_is(get):
    code, told, folder = get()
    assert code == 0
    for name in ("nano", "qwen", "parakeet", "numbers", "huggingface.co", "github.com"):
        assert name in told
    assert not folder.exists()


def test_what_it_gets_can_be_chosen(get):
    code, told, folder = get("nano")
    assert code == 0, told
    assert choose(folder)[0] == "nano"
    for name in ("cohere", "mmproj-cohere"):
        assert (folder / named(name)).read_text() == named(name)
    assert not list(folder.glob("*.part"))
    assert not list(folder.glob("unpacking.*"))
    assert "is there" in get("nano")[1]  # again changes nothing


def test_the_grammar_for_numbers(get):
    code, told, folder = get("numbers")
    assert code == 0, told
    assert (folder / "itn_configs/en/grammar.far").exists()


def test_half_of_an_older_try_is_told_and_not_called_whole(get):
    folder = get()[2]
    (folder / "itn_configs").mkdir(parents=True)
    code, told, _ = get("numbers")
    assert code != 0
    assert "itn_configs" in told
    assert "Everything" not in told


def test_a_file_that_somebody_changed_is_not_kept(get):
    code, told, folder = get("nano", break_it=named("cohere"))
    assert code != 0
    assert "not the file that its maker published" in told
    assert "Everything" not in told
    assert not (folder / named("cohere")).exists()


def test_nothing_is_begun_without_room_for_all_of_it(get):
    code, told, folder = get("qwen", free=1000)
    assert code != 0
    assert "free" in told
    assert not folder.exists()


def test_an_unknown_name_gets_nothing(get):
    code, _, folder = get("whisper")
    assert code != 0
    assert not folder.exists()


# ---- the start


@pytest.mark.parametrize("name", NEEDED)
def test_each_program_listens_only_here_and_asks_for_its_key(name, tmp_path):
    put(tmp_path, name)
    program = SERVER if name != "parakeet" else sh(f'. "{SCRIPTS}/files.sh"; echo "$program"').stdout.strip()
    server = tmp_path / program
    server.parent.mkdir(parents=True, exist_ok=True)
    server.write_text('#!/bin/sh\necho "$@"\necho "key=${LLAMA_API_KEY:-$NEMO_SPEECH_HTTP_API_KEY}"\n')
    server.chmod(0o755)
    env = {"PATH": "/usr/bin:/bin", "PORT": "5123", "MAXIMUS_SPEECH_KEY": "a-key"}
    env = {**env, "MAXIMUS_VOICE_FOLDER": str(tmp_path)}
    script = str(SCRIPTS / f"{name}.sh")
    done = subprocess.run(["/bin/sh", script], env=env, capture_output=True, text=True, check=True)
    asked, key = done.stdout.splitlines()
    assert "--host 127.0.0.1 --port 5123" in asked
    assert "--no-ui" in asked
    assert key == "key=a-key"
    assert "a-key" not in asked  # a list of programs would show it


def test_all_scripts_can_be_read_by_sh():
    parts = {"files.sh", "more-files.sh", "choose.sh", "llama.sh"}
    for script in [*SCRIPTS.glob("*.sh"), SCRIPTS.parent / "voice-on-mac.sh"]:
        subprocess.run(["/bin/sh", "-n", str(script)], check=True)
        assert script.name in parts or script.stat().st_mode & 0o100, f"{script.name} cannot be started"
