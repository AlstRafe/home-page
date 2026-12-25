"""Compressed answers, kept: what is sent again is not compressed again.

On the VM's eighth of a CPU, compressing costs more than making most pages: CoreLab's scripts (2.8 MB in one file)
took four seconds at their smallest size, and the first visitor after every restart waited for it (2026-12-25).

- ``small``: what is sent many times (a file, a bundle). The first answer gets it packed fast (a quarter larger). The
  smallest size is made in the background, a slice at a time, and stays in ``folder`` (the server's
  ``instance/packed/``) under the body's digest, so that the next start only reads it.
- ``kept``: a folder site's page, packed once per change, in memory only (it differs by the name it is asked under).
- ``Recent``: what both keep things in, and homepage/common.py the pages it just sent.

Standard library only.
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
import zlib
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path

from homepage import web

#: Where the smallest copies stay over a restart (homepage/server.py sets it); None: in memory only.
folder: Path | None = None
#: A copy nobody asked for in this long is deleted: its file changed since.
OLD_SECONDS = 60 * 86400.0
#: The background packs this much at a time, then rests this many times as long as it took: the VM's allowance (50 ms of
#: CPU in every 100) is shared with whoever is asking for a page now.
SLICE = 64 * 1024
REST = 3.0
#: Bytes of the digest at the end of a copy: a file cut short by a power failure is made again, never sent.
CHECK = 16


class Recent:
    """The values put in last, at most ``limit`` bytes of them: the one not used for longest goes first."""

    def __init__(self, limit: int) -> None:
        self.limit, self.size = limit, 0
        self._kept: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            found = self._kept.get(key)
            if found is None:
                return None
            self._kept.move_to_end(key)
            return found[0]

    def put(self, key, value, size: int) -> None:
        with self._lock:
            before = self._kept.pop(key, None)
            if before is not None:
                self.size -= before[1]
            if size > self.limit:
                return
            self._kept[key] = (value, size)
            self.size += size
            while self.size > self.limit:
                self.size -= self._kept.popitem(last=False)[1][1]

    def __len__(self) -> int:
        return len(self._kept)


_files = Recent(12 * 1024 * 1024)
_pages = Recent(2 * 1024 * 1024)
_lock = threading.Lock()
_waiting: dict[tuple, tuple] = {}  # (name, how) -> (what it was made from, the body): to be packed small
_worker: threading.Thread | None = None


def digest(body: bytes) -> str:
    return hashlib.blake2b(body, digest_size=16).hexdigest()


def small(name, made_from, make: Callable[[], bytes], how: str) -> bytes:
    """What ``make()`` returns, packed ``how`` (web.packing). ``name`` says which file it is, ``made_from`` what it was
    made from (its files' times and sizes): it is made again only when that changed."""
    if not how:
        return make()
    kept = _files.get((name, how))
    if kept is not None and kept[0] == made_from:
        return kept[1]
    body = make()
    found = _load(body, how)
    if found is None:
        found = web.pack(body, how, "fast")
        _pack_later(name, made_from, body, how)
    _files.put((name, how), (made_from, found), len(found))
    return found


def kept(name, made_from, make: Callable[[], bytes], how: str) -> bytes:
    """As ``small``, for a page: packed at once, and only this process keeps it."""
    found = _pages.get((name, how))
    if found is None or found[0] != made_from:
        found = (made_from, web.pack(make(), how))
        _pages.put((name, how), found, len(found[1]))
    return found[1]


def finish(seconds: float = 30.0) -> bool:
    """Waits until the background has packed everything (the tests)."""
    worker = _worker
    if worker is not None:
        worker.join(seconds)
    return worker is None or not worker.is_alive()


def _pack_later(name, made_from, body: bytes, how: str) -> None:
    global _worker
    with _lock:
        _waiting[(name, how)] = (made_from, body)
        if _worker is None:
            _worker = threading.Thread(target=_work, name="packing", daemon=True)
            _worker.start()


def _work() -> None:
    global _worker
    while True:
        with _lock:
            if not _waiting:
                _worker = None
                return
            (name, how), (made_from, body) = _waiting.popitem()
        packed = _smallest(body, how)
        _save(body, how, packed)
        current = _files.get((name, how))
        if current is not None and current[0] == made_from:
            _files.put((name, how), (made_from, packed), len(packed))


def _smallest(body: bytes, how: str) -> bytes:
    """``body`` at its smallest, in slices with rests between them."""
    if how == "zstd":
        packer = web.zstd.ZstdCompressor(level=web.LEVELS["small"][how])
        packer.set_pledged_input_size(len(body))
    else:
        packer = zlib.compressobj(web.LEVELS["small"][how], zlib.DEFLATED, 16 + zlib.MAX_WBITS)  # with gzip's header
    parts = []
    for start in range(0, len(body), SLICE):
        began = time.monotonic()
        parts.append(packer.compress(body[start : start + SLICE]))
        time.sleep(REST * (time.monotonic() - began))
    parts.append(packer.flush())
    return b"".join(parts)


def _file(body: bytes, how: str) -> Path | None:
    return folder / f"{digest(body)}.{how}" if folder is not None else None


def _load(body: bytes, how: str) -> bytes | None:
    """The copy an earlier run made, or None."""
    file = _file(body, how)
    if file is None:
        return None
    try:
        data = file.read_bytes()
        if hashlib.blake2b(data[:-CHECK], digest_size=CHECK).digest() != data[-CHECK:]:
            return None
        os.utime(file)  # still in use
    except OSError:
        return None
    return data[:-CHECK]


def _save(body: bytes, how: str, packed: bytes) -> None:
    file = _file(body, how)
    if file is None:
        return
    part = file.with_name(f"{file.name}.{os.getpid()}.part")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(packed + hashlib.blake2b(packed, digest_size=CHECK).digest())
        os.replace(part, file)
        for old in file.parent.iterdir():
            if time.time() - old.stat().st_mtime > OLD_SECONDS:
                old.unlink()
    except OSError:  # a full or read-only disk: only the next start makes it again
        return
