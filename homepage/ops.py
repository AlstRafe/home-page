"""``/_ops``: the VM's state for maintenance from outside (a Claude cloud session can reach only HTTPS).

Answers only a request with ``Authorization: Bearer <token>`` whose SHA-256 is ``TOKEN_SHA256``
(the token itself is kept outside the repository; this repository is public, the hash gives nothing
away: the token is 256 random bits). Anything else is the portal's ordinary 404, so the address says
nothing about itself. It only reads: what deploy/diag.py (root, every few minutes) last wrote to
``state/diag.json``, plus this server process's own memory right now. Nothing can be run through it.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from pathlib import Path

#: SHA-256 of the maintenance token (hex). Empty: /_ops is off.
TOKEN_SHA256 = "1c41565e47e657acb23b22d2e9b2bd84467b1fa3e44d7e4a3dee2242b4ecf11c"
#: Where deploy/diag.py writes (state/ beside the repositories, like owner.json).
DIAG = Path(__file__).resolve().parents[2] / "state" / "diag.json"
#: An answer at most this big (the journal parts are cut by diag.py already).
MAX_BYTES = 2 * 1024 * 1024


def allowed(environ) -> bool:
    """Whether the request carries the maintenance token."""
    expected = TOKEN_SHA256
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


def report() -> bytes:
    """The JSON answer: the last diag.json (and how old it is) and this process now."""
    diag = DIAG
    answer: dict = {"now": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "server": _process()}
    try:
        raw = diag.read_bytes()[:MAX_BYTES]
        answer["diag_age_seconds"] = round(time.time() - diag.stat().st_mtime)
        answer["diag"] = json.loads(raw)
    except (OSError, ValueError) as exc:
        answer["diag_error"] = f"{type(exc).__name__}: {exc}"
    return json.dumps(answer, ensure_ascii=False, indent=1).encode("utf-8")
