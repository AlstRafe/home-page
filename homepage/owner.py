"""持ち主のログイン: the owner gets every site with everything under the public names too, from any
device, without Tailscale.

Under a public name every request is a visitor's (homepage.server.Public), unless it carries the
owner's cookie, which ``/owner`` gives for the password set on the server with
``sudo bash deploy/setup.sh --owner`` (``python -m homepage.owner``). The password is kept as an
scrypt hash, with the key the cookies are signed with, in ``FILE`` (``state/owner.json`` beside the
Home Page folder, readable by the server's account only). A new password comes with a new key, so
setting one signs every device out. Without the file there is no login: the public names are
visitors' only, as before.

Wrong passwords are limited for everyone together (``LIMITS``), so a password cannot be found by
trying, however many addresses the tries come from, and only one try is checked at a time (scrypt
is made to be slow), so tries cannot keep the small server busy either: a few wait for their turn (a login
button pressed twice), more are refused.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import hmac
import json
import math
import os
import secrets
import sys
import threading
import time
from collections import deque
from itertools import islice
from pathlib import Path

FILE = Path(__file__).resolve().parents[2] / "state" / "owner.json"
#: 持ち主の操作履歴 (ログイン・失敗・ログアウト・保守用の合言葉・死活通知): one JSON line each, the newest HISTORY_KEPT
#: kept. /owner shows the newest HISTORY_SHOWN to the signed-in owner, so a sign-in the owner did not make is seen.
HISTORY = FILE.with_name("owner-history.jsonl")
HISTORY_KEPT, HISTORY_SHOWN = 200, 20
#: Operations that count up in one line while they repeat, and what has to be the same for it.
REFUSED, SAME = ("wrong", "busy"), ("do", "from", "device")
COOKIE = "__Host-owner"
#: How long a device stays signed in (the longest browsers keep a cookie).
SECONDS = 400 * 24 * 3600
#: At most this many wrong passwords in so many seconds, for all comers together.
LIMITS = ((60, 5), (3600, 20))
SHORTEST = 10
#: So many tries wait for the one being checked, and so long (seconds).
WAITING, PATIENCE = 2, 10.0
SCRYPT = {"n": 2**14, "r": 8, "p": 1}


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _hash(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=64 * 1024 * 1024, dklen=32)


def write(password: str, path: Path = FILE) -> None:
    """Sets the owner's password (and a new cookie key, which signs every device out)."""
    if len(password) < SHORTEST:
        raise ValueError(f"パスワードは {SHORTEST} 文字以上にしてください。")
    salt = secrets.token_bytes(16)
    data = {
        "scrypt": {**SCRYPT, "salt": _b64(salt), "hash": _b64(_hash(password, salt, **SCRYPT))},
        "key": _b64(secrets.token_bytes(32)),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_name(path.name + ".new")
    descriptor = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        json.dump(data, file)
    os.replace(staged, path)


class Owner:
    """The owner's password and cookies, read from ``path`` (again whenever the file changes)."""

    def __init__(self, path: Path = FILE):
        self.path = Path(path)
        self._stamp: tuple | None = None
        self._data: dict | None = None
        self._failures: deque[float] = deque()
        self._lock = threading.Lock()
        self._trying = threading.Lock()
        self._queue = threading.BoundedSemaphore(1 + WAITING)

    def _read(self) -> dict | None:
        try:
            info = self.path.stat()
        except OSError:
            return None
        # write() puts a new file in place, so its file number changes even when Windows gives it the old time
        # (the clock there moves in steps of about 15 ms) and a password of the same length gives the same size.
        stamp = (info.st_ino, info.st_mtime_ns, info.st_size)
        if stamp != self._stamp:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                found = raw["scrypt"]
                data = {
                    "salt": _unb64(found["salt"]),
                    "hash": _unb64(found["hash"]),
                    "cost": {key: int(found[key]) for key in ("n", "r", "p")},
                    "key": _unb64(raw["key"]),
                }
                if len(data["key"]) < 32 or not data["hash"]:
                    raise ValueError("too short")
            except OSError, ValueError, KeyError, TypeError, AttributeError:
                data = None
            self._stamp, self._data = stamp, data
        return self._data

    @property
    def ready(self) -> bool:
        """Whether a password is set (else there is no login)."""
        return self._read() is not None

    def wait(self, now: float | None = None) -> int:
        """Seconds until a password is looked at again after too many wrong ones, 0: right now."""
        now = time.time() if now is None else now
        with self._lock:
            while self._failures and now - self._failures[0] >= LIMITS[-1][0]:
                self._failures.popleft()
            waits = [0]
            for span, most in LIMITS:
                lately = [at for at in self._failures if now - at < span]
                if len(lately) >= most:  # until so many of them are old that one more fits
                    waits.append(math.ceil(lately[len(lately) - most] + span - now))
        return max(waits)

    def login(self, password: str, now: float | None = None) -> str:
        """The result of a try: "ok", "wrong", "busy" (too many wrong lately, or several being checked), "off"."""
        data = self._read()
        if data is None:
            return "off"
        now = time.time() if now is None else now
        if self.wait(now):
            return "busy"
        if not self._queue.acquire(blocking=False):
            return "busy"
        try:
            if not self._trying.acquire(timeout=PATIENCE):
                return "busy"
            try:
                right = hmac.compare_digest(_hash(password[:1024], data["salt"], **data["cost"]), data["hash"])
            finally:
                self._trying.release()
        finally:
            self._queue.release()
        if right:
            return "ok"
        with self._lock:
            self._failures.append(now)
        return "wrong"

    def _sign(self, key: bytes, issued: int) -> str:
        return _b64(hmac.new(key, f"owner {issued}".encode(), hashlib.sha256).digest())

    def cookie(self, now: float | None = None) -> tuple[str, str]:
        """The Set-Cookie header that makes this device the owner's."""
        data = self._read()
        if data is None:
            raise RuntimeError("no password is set")
        issued = int(time.time() if now is None else now)
        value = f"{issued}.{self._sign(data['key'], issued)}"
        return "Set-Cookie", f"{COOKIE}={value}; Path=/; Max-Age={SECONDS}; Secure; HttpOnly; SameSite=Lax"

    @staticmethod
    def forget() -> tuple[str, str]:
        return "Set-Cookie", f"{COOKIE}=; Path=/; Max-Age=0; Secure; HttpOnly; SameSite=Lax"

    def signed_in(self, environ, now: float | None = None) -> bool:
        """Whether this request carries a cookie this server gave (for the password set now)."""
        return self.since(environ, now) > 0

    def since(self, environ, now: float | None = None) -> int:
        """When this device signed in (seconds since 1970), 0 when it is not."""
        raw = environ.get("HTTP_COOKIE", "")
        if COOKIE not in raw:
            return 0
        data = self._read()
        if data is None:
            return 0
        # Read by hand: SimpleCookie drops every cookie after one it cannot parse (a site's own may be such).
        value = next(
            (part.strip()[len(COOKIE) + 1 :] for part in raw.split(";") if part.strip().startswith(COOKIE + "=")), ""
        )
        issued, _, signature = value.partition(".")
        if not issued.isdecimal():
            return 0
        now = time.time() if now is None else now
        if not -60 <= now - int(issued) <= SECONDS:
            return 0
        return int(issued) if hmac.compare_digest(signature, self._sign(data["key"], int(issued))) else 0


_history_lock = threading.Lock()


def _client(environ) -> str:
    """The visitor's address as Caddy saw it (X-Forwarded-For's last entry), the last part hidden:
    enough to tell home from elsewhere, not a full address in a file."""
    raw = environ.get("HTTP_X_FORWARDED_FOR", "").split(",")[-1].strip() or environ.get("REMOTE_ADDR", "")
    if raw.count(".") == 3:
        return raw.rsplit(".", 1)[0] + ".x"
    if ":" in raw:
        return ":".join(raw.split(":")[:3]) + ":…"
    return raw[:40]


def _device(agent: str) -> str:
    """A short name of the browser and system from the User-Agent (no version numbers)."""
    system = next(
        (
            name
            for key, name in (
                ("Android", "Android"),
                ("iPhone", "iPhone"),
                ("iPad", "iPad"),
                ("Windows", "Windows"),
                ("Mac OS", "Mac"),
                ("Linux", "Linux"),
            )
            if key in agent
        ),
        "?",
    )
    browser = next(
        (
            name
            for key, name in (
                *((edge, "Edge") for edge in ("Edg/", "EdgA/", "EdgiOS/")),
                *((firefox, "Firefox") for firefox in ("Firefox/", "FxiOS/")),
                *((chrome, "Chrome") for chrome in ("Chrome/", "CriOS/")),
                ("Safari/", "Safari"),
            )
            if key in agent
        ),
        agent[:20] or "?",
    )
    return f"{browser} / {system}" if system != "?" else browser


def record(action: str, environ, path: Path | None = None, now: float | None = None) -> None:
    """Adds one operation to the history (homepage/ownerpage.py HISTORY_WORDS). The same refused try again and again
    is one line with a count: whoever keeps guessing cannot push the owner's own sign-ins out of the list."""
    path = HISTORY if path is None else path
    item = {
        "at": int(time.time() if now is None else now),
        "do": action,
        "from": _client(environ),
        "device": _device(environ.get("HTTP_USER_AGENT", "")),
    }
    with _history_lock:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
            before = _item(lines[-1]) if lines and action in REFUSED else None
            if before and [before[key] for key in SAME] == [item[key] for key in SAME]:
                item["times"] = before["times"] + 1
                lines.pop()
            part = path.with_name(path.name + ".new")
            descriptor = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                file.write("\n".join([*lines[-(HISTORY_KEPT - 1) :], json.dumps(item, ensure_ascii=False)]) + "\n")
            os.replace(part, path)
        except OSError:
            pass  # 履歴が書けなくてもログインそのものは止めない


def _item(raw: str) -> dict | None:
    """One line of the history, or None when it cannot be read."""
    try:
        item = json.loads(raw)
        return {
            "at": int(item["at"]),
            "do": str(item["do"]),
            "from": str(item.get("from", "")),
            "device": str(item.get("device", "")).removesuffix(" / ?"),
            "times": max(1, int(item.get("times", 1))),
        }
    except ValueError, KeyError, TypeError, AttributeError:
        return None


def history(limit: int = HISTORY_SHOWN, path: Path | None = None) -> list[dict]:
    """The newest ``limit`` operations, newest first."""
    path = HISTORY if path is None else path
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return list(islice(filter(None, map(_item, reversed(lines))), limit))


def without_cookie(raw: str) -> str:
    """The Cookie header without the owner's cookie (the sites never need to see it)."""
    return "; ".join(
        part.strip() for part in raw.split(";") if part.strip() and not part.strip().startswith(COOKIE + "=")
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m homepage.owner", description="持ち主のログインのパスワード")
    parser.add_argument("--stdin", action="store_true", help="パスワードを標準入力の1行目から読む（setup.sh --owner）")
    parser.add_argument("--off", action="store_true", help="ログインをやめる（パスワードを消す）")
    parser.add_argument("--file", type=Path, default=FILE, help=f"置き場所（既定: {FILE}）")
    args = parser.parse_args(argv)
    if args.off:
        args.file.unlink(missing_ok=True)
        print("持ち主のログインをやめました。公開の名前では、だれでも訪問者として表示されます。")
        return 0
    if args.stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("新しいパスワード: ")
        if getpass.getpass("もう一度: ") != password:
            print("2回の入力が違います。", file=sys.stderr)
            return 2
    try:
        write(password, args.file)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    print("パスワードを決めました。今までログインしていた端末は、ログアウトされます。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
