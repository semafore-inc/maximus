"""Whether a program that the server started has the other end of a connection.

NeMo-Speech.cpp shares its port (``SO_REUSEPORT``). So another program of the same person can listen there as
well, and may get the new connections, with the sound in them. Only the system knows who really has one.
"""

from __future__ import annotations

import ctypes
import socket
import struct
import sys
from collections.abc import Iterator
from functools import cache
from pathlib import Path

HERE = socket.inet_aton("127.0.0.1")


def holds(group: int, port: int, ours: int) -> bool:
    """Whether a process of this group has the end at ``port`` of a connection from our port ``ours``.

    Both are on 127.0.0.1. ``False`` also where nobody can tell, because then it may be anybody.
    """
    if sys.platform == "darwin":
        return _on_a_mac(group, port, ours)
    return _on_linux(group, port, ours) if sys.platform == "linux" else False


# ---- Linux


def _on_linux(group: int, port: int, ours: int, proc: Path = Path("/proc")) -> bool:
    address = f"{int.from_bytes(HERE, sys.byteorder):08X}"
    ends = [f"{address}:{port:04X}", f"{address}:{ours:04X}", "01"]  # 01 is an open connection
    rows = (row.split() for row in (proc / "net/tcp").read_text().splitlines()[1:])
    wanted = {f"socket:[{row[9]}]" for row in rows if row[1:4] == ends}
    return bool(wanted) and any(link in wanted for link in _links(group, proc))


def _links(group: int, proc: Path) -> Iterator[str]:
    """What the open files of the group are."""
    for process in proc.iterdir():
        try:
            # The name before the last bracket can hold anything. After it: state, parent, group.
            if not process.name.isdigit():
                continue
            if (process / "stat").read_text().rpartition(")")[2].split()[2] == str(group):
                yield from [str(file.readlink()) for file in (process / "fd").iterdir()]
        except OSError:
            continue  # it has just ended


# ---- macOS. The numbers are from <sys/proc_info.h>.

_FILES, _FILE_BYTES, _IS_SOCKET = 1, 8, 2
_SOCKET, _SOCKET_BYTES, _IS_TCP, _IS_OPEN = 3, 792, 2, 4
#: Where these are in ``struct socket_fdinfo``.
_KIND, _THEIR_PORT, _OWN_PORT, _THEIR_ADDRESS, _STATE = 256, 264, 268, 308, 344


@cache
def _system() -> ctypes.CDLL:
    return ctypes.CDLL(None)


def _on_a_mac(group: int, port: int, ours: int) -> bool:
    pids = (ctypes.c_int * 64)()
    _system().proc_listpgrppids(group, pids, ctypes.sizeof(pids))
    return any(_has(pid, port, ours) for pid in pids if pid > 0)


def _has(pid: int, port: int, ours: int) -> bool:
    files = ctypes.create_string_buffer(_FILE_BYTES * 1024)
    size = _system().proc_pidinfo(pid, _FILES, ctypes.c_uint64(0), files, len(files))
    about = ctypes.create_string_buffer(_SOCKET_BYTES)
    for number, kind in struct.iter_unpack("=iI", files.raw[: max(0, size) // _FILE_BYTES * _FILE_BYTES]):
        if kind != _IS_SOCKET:
            continue
        if _system().proc_pidfdinfo(pid, number, _SOCKET, about, _SOCKET_BYTES) != _SOCKET_BYTES:
            continue
        found = tuple(struct.unpack_from("=i", about, at)[0] for at in (_KIND, _STATE))
        ports = tuple(struct.unpack_from("!H", about, at)[0] for at in (_OWN_PORT, _THEIR_PORT))
        if found == (_IS_TCP, _IS_OPEN) and ports == (port, ours) and about.raw[_THEIR_ADDRESS:][:4] == HERE:
            return True
    return False
