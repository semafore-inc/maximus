"""What is remembered: digests of people, public keys of devices, and which device opened which session.

No names, no addresses, no words, no pictures. One process uses the file, and an operator's command beside it.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .proofs import Key
from .provider import Person

_TABLES = """
CREATE TABLE IF NOT EXISTS people (id TEXT PRIMARY KEY, contact TEXT, blocked INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS blocked_contacts (contact TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY, person TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE, key TEXT NOT NULL,
    created REAL NOT NULL, expires REAL NOT NULL, used REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY, device TEXT NOT NULL, person TEXT NOT NULL, begun REAL NOT NULL,
    counted REAL NOT NULL, given INTEGER NOT NULL, seen REAL, gone REAL);
CREATE TABLE IF NOT EXISTS grants (device TEXT NOT NULL, person TEXT NOT NULL, given REAL NOT NULL,
    claimed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS proofs (id TEXT PRIMARY KEY, until REAL NOT NULL);
CREATE INDEX IF NOT EXISTS proofs_until ON proofs (until);
CREATE TABLE IF NOT EXISTS last_start (one INTEGER PRIMARY KEY CHECK (one = 1), seconds REAL NOT NULL);
CREATE TABLE IF NOT EXISTS usage (
    person TEXT NOT NULL, day INTEGER NOT NULL, connected REAL NOT NULL, open REAL NOT NULL,
    starts INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (person, day));
"""
DAY = 86400
#: A grant opens a session within a minute. Then the app has a little time to say which.
GRANT = 120


@dataclass(frozen=True)
class Device:
    """A Mac that somebody has signed in on."""

    id: str
    person: str
    key: Key
    created: float
    expires: float
    used: float
    blocked: bool


@dataclass(frozen=True)
class Session:
    """An open session, as far as we know. ``welcome`` is false once its device or person was taken out."""

    id: str
    device: str
    person: str
    begun: float
    welcome: bool
    counted: float  #: Seconds of it that count as time with an open request so far.
    given: bool  #: The platform named it with the grant. Otherwise the device did, and nobody has checked that.
    seen: float | None  #: When it was first found open.
    gone: float | None  #: When it was found to be over.

    @property
    def is_void(self) -> bool:
        """Whether its grant opened nothing in time, and what it had cost was given back."""
        return self.seen is None and self.counted == 0


@dataclass(frozen=True)
class Used:
    """Seconds of one day."""

    connected: float = 0.0
    open: float = 0.0  #: With an open request.


class Store:
    """The file ``signin.db`` in a folder that lasts, and the key ``pepper`` for its digests beside it."""

    def __init__(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._pepper = _pepper(folder / "pepper")
        file = folder / "signin.db"
        os.close(os.open(file, os.O_CREAT | os.O_RDWR, 0o600))
        self._db = sqlite3.connect(file, isolation_level=None, timeout=5)
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA secure_delete = ON")
        self._db.executescript(_TABLES)

    def close(self) -> None:
        """Closes the file."""
        self._db.close()

    def digest(self, kind: str, *parts: str) -> str:
        """Stands for a person or an address. Without the pepper nobody can try out who it is."""
        text = json.dumps([kind, *parts]).encode()
        return hmac.new(self._pepper, text, hashlib.sha256).hexdigest()

    # People and devices

    def sign_in(self, person: Person, key: Key, *, now: float, days: float, most: int) -> bool:
        """Remembers a device. ``False`` if the person is blocked. The oldest device makes room for one too many."""
        name = self.digest("person", person.issuer, person.subject)
        contact = self.digest("contact", person.email) if person.email else None
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            if not self._meet(name, contact):
                return False
            self._db.execute(
                "INSERT INTO devices (id, person, key, created, expires, used) VALUES (?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (id) DO UPDATE SET person = excluded.person, created = excluded.created,"
                " expires = excluded.expires, used = excluded.used",
                (key.device, name, json.dumps(key.jwk), now, now + days * DAY, now),
            )
            self._db.execute(
                "DELETE FROM devices WHERE person = ?1 AND id NOT IN"
                " (SELECT id FROM devices WHERE person = ?1 ORDER BY created DESC, rowid DESC LIMIT ?2)",
                (name, most),
            )
        return True

    def _meet(self, name: str, contact: str | None) -> bool:
        """Remembers a person and their address. ``False`` if either is blocked.

        The address by which somebody is blocked stays, so that ``allow`` finds them. An address also stays when the
        provider sends none any more, so that ``block`` finds them.
        """
        known = self._db.execute("SELECT contact, blocked FROM people WHERE id = ?", (name,)).fetchone()
        before, blocked = known or (None, 0)
        for one in (before, contact):
            query = "SELECT 1 FROM blocked_contacts WHERE contact = ?"
            if not blocked and self._db.execute(query, (one,)).fetchone():
                contact, blocked = one, 1
        kept = before if known and known[1] else contact or before
        self._db.execute(
            "INSERT INTO people VALUES (?1, ?2, ?3) ON CONFLICT (id) DO UPDATE SET contact = ?2, blocked = ?3",
            (name, kept, blocked),
        )
        if blocked:
            self._db.execute("DELETE FROM devices WHERE person = ?", (name,))
        return not blocked

    def device(self, name: str) -> Device | None:
        """A device by its name."""
        found = self._db.execute(
            "SELECT id, person, key, created, expires, used FROM devices WHERE id = ?", (name,)
        ).fetchone()
        return self._device(found) if found else None

    def devices(self, person: str) -> list[Device]:
        """All devices of one person, the newest first."""
        rows = self._db.execute(
            "SELECT id, person, key, created, expires, used FROM devices WHERE person = ? ORDER BY created DESC",
            (person,),
        )
        return [self._device(row) for row in rows]

    def forget_device(self, name: str, person: str) -> bool:
        """Takes a device out, if it belongs to this person."""
        return self._db.execute("DELETE FROM devices WHERE id = ? AND person = ?", (name, person)).rowcount == 1

    def forget_person(self, person: str) -> None:
        """Forgets a person, except that they are blocked, if they are.

        What counts for the limits goes later, with ``tidy``. Otherwise this would be a way to get a new day.
        """
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.execute("DELETE FROM devices WHERE person = ?", (person,))
            self._db.execute("DELETE FROM people WHERE id = ? AND blocked = 0", (person,))

    def block(self, email: str, blocked: bool = True) -> int:
        """Shuts somebody out, also for later sign-ins, or lets them in again. Returns how many people it met."""
        contact = self.digest("contact", email.strip().lower())
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            if blocked:
                self._db.execute("INSERT OR IGNORE INTO blocked_contacts VALUES (?)", (contact,))
                self._db.execute(
                    "DELETE FROM devices WHERE person IN (SELECT id FROM people WHERE contact = ?)", (contact,)
                )
            else:
                self._db.execute("DELETE FROM blocked_contacts WHERE contact = ?", (contact,))
            return self._db.execute("UPDATE people SET blocked = ? WHERE contact = ?", (blocked, contact)).rowcount

    def _is_blocked(self, person: str) -> bool:
        return bool(
            self._db.execute(
                "SELECT 1 FROM people WHERE id = ? AND (blocked OR contact IN (SELECT contact FROM blocked_contacts))",
                (person,),
            ).fetchone()
        )

    def _device(self, row: tuple[str, str, str, float, float, float]) -> Device:
        key = json.loads(row[2])
        return Device(row[0], row[1], Key(key["x"], key["y"]), *row[3:], blocked=self._is_blocked(row[1]))

    # Signatures and grants

    def use_proof(self, name: str, until: float, now: float) -> bool:
        """Whether this signature is new. It is remembered for as long as it is valid."""
        self._db.execute("DELETE FROM proofs WHERE until < ?", (now,))  # quick, because of the index
        return self._db.execute("INSERT OR IGNORE INTO proofs VALUES (?, ?)", (name, until)).rowcount == 1

    def give_grant(self, device: Device, now: float) -> int:
        """Notes that a device gets a grant. Returns its number."""
        self._db.execute("UPDATE devices SET used = ? WHERE id = ?", (now, device.id))
        added = self._db.execute(
            "INSERT INTO grants (device, person, given) VALUES (?, ?, ?)", (device.id, device.person, now)
        )
        return int(added.lastrowid or 0)

    def no_grant(self, number: int) -> None:
        """This one never reached the device, so nobody will claim it. It still counts as an attempt."""
        self._db.execute("UPDATE grants SET claimed = 1 WHERE rowid = ?", (number,))

    def unclaimed(self, person: str, since: float) -> int:
        """How many grants of a person may have opened a session that we do not know of."""
        (count,) = self._db.execute(
            "SELECT count(*) FROM grants WHERE person = ? AND NOT claimed AND given > ?", (person, since)
        ).fetchone()
        return int(count)

    def grants(self, person: str, since: float) -> int:
        """How many grants a person got lately."""
        (count,) = self._db.execute(
            "SELECT count(*) FROM grants WHERE person = ? AND given > ?", (person, since)
        ).fetchone()
        return int(count)

    # Sessions

    def begin(self, session: str, device: Device, now: float, *, counted: float, given: bool = False) -> bool:
        """Notes whose session this is. ``counted`` seconds of it were counted with its grant.

        ``False`` if it is somebody else's, or if the device had no grant for it.
        """
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            owner = self._db.execute("SELECT device FROM sessions WHERE id = ?", (session,)).fetchone()
            if owner is not None:
                return bool(owner[0] == device.id)
            taken = self._db.execute(
                "UPDATE grants SET claimed = 1 WHERE rowid = (SELECT rowid FROM grants"
                " WHERE device = ? AND NOT claimed AND given > ? ORDER BY given LIMIT 1)",
                (device.id, now - GRANT),
            )
            if taken.rowcount != 1:
                return False
            self._db.execute(
                "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, NULL, NULL)",
                (session, device.id, device.person, now, counted, given),
            )
        return True

    def sessions(self, now: float) -> dict[str, Session]:
        """All sessions that we know of, by name."""
        rows = self._db.execute(
            "SELECT s.id, s.device, s.person, s.begun, d.id IS NOT NULL AND d.expires > ?,"
            " s.counted, s.given, s.seen, s.gone FROM sessions s"
            " LEFT JOIN devices d ON d.id = s.device ORDER BY s.begun, s.rowid",
            (now,),
        )
        found = (
            Session(name, device, person, begun, bool(welcome), counted, bool(given), seen, gone)
            for name, device, person, begun, welcome, counted, given, seen, gone in rows
        )
        return {session.id: session for session in found}

    def ended(self, names: set[str]) -> None:
        """Forgets sessions."""
        self._db.executemany("DELETE FROM sessions WHERE id = ?", [(name,) for name in names])

    def saw(self, session: str, now: float, *, live: bool) -> None:
        """Notes that a session was found open, or that it is over."""
        change = "seen = coalesce(seen, ?)" if live else "gone = coalesce(gone, ?)"
        self._db.execute(f"UPDATE sessions SET {change} WHERE id = ?", (now, session))  # noqa: S608 - our own words

    def count_open(self, session: Session, seconds: float, now: float) -> None:
        """Sets how much of a session counts as time with an open request. It can also become less."""
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.execute("UPDATE sessions SET counted = ? WHERE id = ?", (seconds, session.id))
            self.add_use(session.person, now, open=seconds - session.counted)

    def used(self, person: str, now: float) -> Used:
        """What a person has used today, in UTC."""
        found = self._db.execute(
            "SELECT connected, open FROM usage WHERE person = ? AND day = ?", (person, int(now // DAY))
        ).fetchone()
        return Used(*found) if found else Used()

    def add_use(self, person: str, now: float, *, connected: float = 0.0, open: float = 0.0) -> None:
        """Counts time. No day becomes less than nothing."""
        self._db.execute(
            "INSERT INTO usage (person, day, connected, open) VALUES (?1, ?2, max(0, ?3), max(0, ?4))"
            " ON CONFLICT (person, day)"
            " DO UPDATE SET connected = max(0, connected + ?3), open = max(0, open + ?4)",
            (person, int(now // DAY), connected, open),
        )

    def give_back(self, session: Session, *, connected: float) -> None:
        """What the grant of a session has cost. The session stays known, in case it opens after all."""
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.execute("UPDATE sessions SET counted = 0 WHERE id = ?", (session.id,))
            self.add_use(session.person, session.begun, connected=-connected, open=-session.counted)

    def begin_late(self, session: Session, now: float, *, counted: float) -> None:
        """A session opened after its cost was given back, because its grant had waited in line. It costs that again."""
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.execute("UPDATE sessions SET begun = ?, counted = ? WHERE id = ?", (now, counted, session.id))
            self.add_use(session.person, now, connected=counted, open=counted)

    def starts(self, person: str, now: float) -> int:
        """How often this person had the server started today."""
        query = "SELECT starts FROM usage WHERE person = ? AND day = ?"
        found = self._db.execute(query, (person, int(now // DAY))).fetchone()
        return int(found[0]) if found else 0

    def add_start(self, person: str, now: float) -> None:
        """Counts one."""
        self._db.execute(
            "INSERT INTO usage VALUES (?, ?, 0, 0, 1) ON CONFLICT (person, day) DO UPDATE SET starts = starts + 1",
            (person, int(now // DAY)),
        )

    def usual_start(self) -> float | None:
        """How long the last start of the server took, in seconds."""
        found = self._db.execute("SELECT seconds FROM last_start").fetchone()
        return float(found[0]) if found else None

    def note_start(self, seconds: float) -> None:
        """Remembers how long a start took."""
        self._db.execute("INSERT OR REPLACE INTO last_start VALUES (1, ?)", (max(1.0, seconds),))

    def tidy(self, now: float) -> None:
        """Forgets what does not count any more."""
        self._db.execute("DELETE FROM usage WHERE day < ?", (int(now // DAY) - 1,))
        self._db.execute("DELETE FROM grants WHERE given < ?", (now - 3600,))


def _pepper(file: Path) -> bytes:
    try:
        with open(os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as new:
            new.write(secrets.token_bytes(32))
    except FileExistsError:
        pass
    pepper = file.read_bytes()
    if len(pepper) != 32:
        raise ValueError("the file pepper is damaged")
    return pepper
