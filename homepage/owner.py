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

A cookie may carry the tag of the account's device it was given to (homepage/accounts.py: an owner's
account signs in with its ID and password): signing that device out puts the tag in ``REVOKED`` beside ``FILE``,
which every site's process reads. What happened when, from where and on what device is kept there too.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import hmac
import ipaddress
import json
import math
import os
import re
import secrets
import sys
import threading
import time
from collections import deque
from pathlib import Path

FILE = Path(__file__).resolve().parents[2] / "state" / "owner.json"
#: The tags of the devices signed out one by one: {tag: when}, kept as long as their cookies could last.
REVOKED = "owner-revoked.json"
#: The visitor's address, as homepage.server.Public found it (never a header a visitor can send).
CLIENT_KEY = "homepage.address"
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


def scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=64 * 1024 * 1024, dklen=32)


def write(password: str, path: Path = FILE) -> None:
    """Sets the owner's password (and a new cookie key, which signs every device out)."""
    if len(password) < SHORTEST:
        raise ValueError(f"パスワードは {SHORTEST} 文字以上にしてください。")
    salt = secrets.token_bytes(16)
    data = {
        "scrypt": {**SCRYPT, "salt": _b64(salt), "hash": _b64(scrypt(password, salt, **SCRYPT))},
        "key": _b64(secrets.token_bytes(32)),
    }
    _put(path, json.dumps(data))


class Owner:
    """The owner's password and cookies, read from ``path`` (again whenever the file changes)."""

    def __init__(self, path: Path = FILE):
        self.path = Path(path)
        self._stamp: tuple | None = None
        self._data: dict | None = None
        self._revoked: tuple[tuple | None, frozenset[str]] = (None, frozenset())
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
                right = hmac.compare_digest(scrypt(password[:1024], data["salt"], **data["cost"]), data["hash"])
            finally:
                self._trying.release()
        finally:
            self._queue.release()
        if right:
            return "ok"
        with self._lock:
            self._failures.append(now)
        return "wrong"

    def _sign(self, key: bytes, issued: str) -> str:
        return _b64(hmac.new(key, f"owner {issued}".encode(), hashlib.sha256).digest())

    def mark(self) -> str:
        """A name for the password set now ("" without one): accounts made the owner's carry it, and a new
        password makes it another."""
        data = self._read()
        return _b64(hmac.new(data["key"], b"owner account", hashlib.sha256).digest())[:22] if data else ""

    def cookie(self, now: float | None = None, tag: str = "") -> tuple[str, str]:
        """The Set-Cookie header that makes this device the owner's (``tag``: an account's device)."""
        data = self._read()
        if data is None:
            raise RuntimeError("no password is set")
        issued = str(int(time.time() if now is None else now)) + (f"-{tag}" if tag else "")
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
        issued, _, signature = read_cookie(raw, COOKIE).partition(".")
        when, _, tag = issued.partition("-")
        if not (when.isascii() and when.isdecimal()) or not issued.isascii():
            return 0
        now = time.time() if now is None else now
        if not -60 <= now - int(when) <= SECONDS:
            return 0
        if not hmac.compare_digest(signature.encode(), self._sign(data["key"], issued).encode()):
            return 0
        return 0 if tag and tag in self.revoked() else int(when)

    def revoked(self) -> frozenset[str]:
        """The tags signed out (read again whenever the file changes)."""
        path = self.path.with_name(REVOKED)
        try:
            info = path.stat()
        except OSError:
            return frozenset()
        stamp = (info.st_ino, info.st_mtime_ns, info.st_size)
        if stamp != self._revoked[0]:
            self._revoked = stamp, frozenset(_revoked(path))
        return self._revoked[1]

    def revoke(self, tags, now: float | None = None) -> None:
        now = time.time() if now is None else now
        path = self.path.with_name(REVOKED)
        with self._lock:
            kept = {tag: at for tag, at in _revoked(path).items() if now - at <= SECONDS}
            kept.update(dict.fromkeys(tags, int(now)))
            _put(path, json.dumps(kept))


def _put(path: Path, text: str) -> None:
    """A whole new file in one step, for the server's account only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_name(path.name + ".new")
    descriptor = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        file.write(text)
    os.replace(staged, path)


def _revoked(path: Path) -> dict[str, int]:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        return {str(tag): int(at) for tag, at in found.items()}
    except OSError, ValueError, TypeError, AttributeError:
        return {}


def read_cookie(raw: str, name: str) -> str:
    """One cookie of a Cookie header, by hand: SimpleCookie drops every cookie after one it cannot parse (a site's
    own may be such)."""
    return next((part.strip()[len(name) + 1 :] for part in raw.split(";") if part.strip().startswith(name + "=")), "")


def without_cookie(raw: str, *names: str) -> str:
    """The Cookie header without the owner's cookie, or those of ``names`` (the sites never need to see them)."""
    starts = tuple(name + "=" for name in names or (COOKIE,))
    return "; ".join(part.strip() for part in raw.split(";") if part.strip() and not part.strip().startswith(starts))


# -- who and where, for the history ---------------------------------------------------------------------------


def address(environ) -> str:
    """The visitor's IP address, whole. Behind Caddy (or Funnel) the connection comes from this machine, and the
    last entry of X-Forwarded-For is the address the proxy saw; a header from anywhere else is not believed."""
    peer = environ.get("REMOTE_ADDR", "")
    if peer in ("127.0.0.1", "::1", ""):
        said = environ.get("HTTP_X_FORWARDED_FOR", "").split(",")[-1].strip()
        try:
            return str(ipaddress.ip_address(said.strip("[]")))
        except ValueError:
            return peer
    return peer


def client(environ) -> str:
    """``address``, as Public put it aside before the forwarding headers came off."""
    return environ.get(CLIENT_KEY) or address(environ)


#: What a page asks browsers for (Accept-CH), to name the device: Chrome and Edge keep the real versions and the
#: phone's model out of the User-Agent, which says Windows 10 on Windows 11 and Android 10 on every phone.
HINTS = "Sec-CH-UA-Full-Version-List, Sec-CH-UA-Platform-Version, Sec-CH-UA-Model"
_BRANDS = ("Microsoft Edge", "Opera", "Brave", "Vivaldi", "Samsung Internet", "Google Chrome", "Chromium")
_AGENTS = (
    (r"EdgA?(?:iOS)?/([\d.]+)", "Edge"),
    (r"OPR/([\d.]+)", "Opera"),
    (r"SamsungBrowser/([\d.]+)", "Samsung Internet"),
    (r"(?:Firefox|FxiOS)/([\d.]+)", "Firefox"),
    (r"\bLine/([\d.]+)", "LINE"),
    (r"(?:Chrome|CriOS)/([\d.]+)", "Chrome"),
    (r"Version/([\d.]+).*Safari/", "Safari"),
)


def _short(version: str) -> str:
    """ "150.0.7339.80" -> "150", "18.1.1" -> "18.1.1": the zeros at the end say nothing."""
    return re.sub(r"(\.0)+$", "", version.strip())


def device(environ) -> str:
    """The browser and system, with their versions: 「Chrome 150.0.7339.80 / Windows 11」, 「Safari 26.1 / iPhone
    (iOS 26.1)」. From the client hints where the browser sends them, else from the User-Agent."""
    agent = environ.get("HTTP_USER_AGENT", "")
    named = dict(re.findall(r'"([^"]+)";v="([\d.]+)"', environ.get("HTTP_SEC_CH_UA_FULL_VERSION_LIST", "")))
    browser = next((f"{name.removeprefix('Google ')} {_short(named[name])}" for name in _BRANDS if name in named), "")
    if " Hangar/" in agent:  # the PC app's window (homepage/desktop.py Account)
        browser = "Hangar"
    if not browser:
        for pattern, name in _AGENTS:
            found = re.search(pattern, agent)
            if found:
                browser = f"{name} {_short(found.group(1))}"
                break
    system = _system(environ, agent)
    return " / ".join(part for part in (browser or agent[:40], system) if part)[:120] or "?"


def _system(environ, agent: str) -> str:
    hinted = lambda name: environ.get(f"HTTP_SEC_CH_UA_{name}", "").strip().strip('"')  # noqa: E731
    system, version, model = hinted("PLATFORM"), _short(hinted("PLATFORM_VERSION")), hinted("MODEL")
    if system == "Windows" and version:
        return "Windows 11" if int(version.split(".")[0] or 0) >= 13 else "Windows 10"
    if system in ("Android", "macOS") and version:
        return f"{system} {version}" + (f" ({model[:40]})" if model else "")
    found = re.search(r"(iPhone|iPad).*? OS ([\d_]+)", agent)
    if found:
        return f"{found.group(1)} (iOS {found.group(2).replace('_', '.')})"
    if "Windows NT 10.0" in agent:
        return "Windows 10 / 11"  # the User-Agent says the same on both
    found = re.search(r"Android ([\d.]+)", agent)
    if found:
        return "Android" if found.group(1) == "10" else f"Android {found.group(1)}"
    return next(
        (name for key, name in (("Mac OS", "Mac"), ("CrOS", "ChromeOS"), ("Linux", "Linux")) if key in agent), ""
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
