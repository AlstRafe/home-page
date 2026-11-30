"""``/_ops``: the VM's state for maintenance from outside (a Claude cloud session can reach only HTTPS).

Answers only a request with ``Authorization: Bearer <token>`` whose SHA-256 is in ``TOKEN_FILE``.
The owner makes the token on /owner (signed in): it is shown once and only its hash is kept on the
VM, so the token is in no repository and passes through no chat. Anything else is the portal's
ordinary 404, so the address says nothing about itself. It only reads: what deploy/diag.py (root, every few minutes) last wrote to
``state/diag.json``, plus this server process's own memory right now. Nothing can be run through it.
"""

from __future__ import annotations

import gc
import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time
from collections import Counter
from pathlib import Path

STATE = Path(__file__).resolve().parents[2] / "state"
#: SHA-256 of the maintenance token (hex), beside owner.json. No file: /_ops is off.
TOKEN_FILE = STATE / "ops-token.sha256"
#: Where deploy/diag.py writes.
DIAG = STATE / "diag.json"
#: An answer at most this big (the journal parts are cut by diag.py already).
MAX_BYTES = 2 * 1024 * 1024


def _expected() -> str:
    try:
        return TOKEN_FILE.read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        return ""


def new_token() -> str:
    """A new maintenance token (the old one stops working). Only its hash is written."""
    token = secrets.token_urlsafe(32)
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    part = TOKEN_FILE.with_suffix(".part")
    part.write_text(hashlib.sha256(token.encode()).hexdigest() + "\n", encoding="ascii")
    os.chmod(part, 0o600)
    part.replace(TOKEN_FILE)
    return token


def allowed(environ) -> bool:
    """Whether the request carries the maintenance token."""
    expected = _expected()
    header = environ.get("HTTP_AUTHORIZATION", "")
    if not expected or not header.startswith("Bearer "):
        return False
    given = hashlib.sha256(header[7:].strip().encode("utf-8", "replace")).hexdigest()
    return hmac.compare_digest(given, expected)


def _process() -> dict:
    """This server's own memory and threads (/proc/self/status; empty where there is no /proc)."""
    found: dict = {"pid": os.getpid()}
    try:
        for line in Path("/proc/self/status").read_text(encoding="ascii", errors="replace").splitlines():
            key, _, value = line.partition(":")
            if key in ("VmRSS", "VmHWM", "VmSwap", "VmSize", "Threads"):
                found[key] = value.strip()
    except OSError:
        pass
    return found


#: Packages whose module-level containers ``memory()`` measures (the sites' own code).
OWN_PACKAGES = ("homepage", "newsreader", "valtracker", "corelab")


def memory() -> dict:
    """What this process holds, to find what grows (``/_ops?memory=1``; a few seconds of CPU):
    live objects by type, Python's own allocator in use, and the biggest module-level containers
    of the sites' code (caches). RSS far above ``allocated`` means freed memory not returned."""
    gc.collect()
    objects = gc.get_objects()
    types = Counter(type(item).__name__ for item in objects)
    containers = []
    for name, module in list(sys.modules.items()):
        if not name.startswith(OWN_PACKAGES):
            continue
        for attribute, value in list(vars(module).items()):
            if isinstance(value, (dict, list, set, tuple)) and not attribute.startswith("__"):
                try:
                    size = len(value)
                except TypeError:
                    continue
                if size >= 50:
                    containers.append((size, f"{name}.{attribute}"))
    containers.sort(reverse=True)
    found = {
        "gc_objects": len(objects),
        "allocated_blocks": sys.getallocatedblocks(),
        "types": dict(types.most_common(25)),
        "containers": {label: size for size, label in containers[:30]},
        "threads": sorted(thread.name for thread in threading.enumerate()),
    }
    del objects
    return found


def report(with_memory: bool = False) -> bytes:
    """The JSON answer: the last diag.json (and how old it is) and this process now."""
    diag = DIAG
    answer: dict = {"now": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "server": _process()}
    if with_memory:
        answer["memory"] = memory()
    try:
        raw = diag.read_bytes()[:MAX_BYTES]
        answer["diag_age_seconds"] = round(time.time() - diag.stat().st_mtime)
        answer["diag"] = json.loads(raw)
    except (OSError, ValueError) as exc:
        answer["diag_error"] = f"{type(exc).__name__}: {exc}"
    return json.dumps(answer, ensure_ascii=False, indent=1).encode("utf-8")
