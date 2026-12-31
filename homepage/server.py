"""The server of this PC's sites: ``python -m homepage.server`` (launcher.py runs it and keeps it running).

It listens on one port (sites.toml ``[server]``): on this PC's Tailscale and LAN addresses and on
loopback, where Tailscale Funnel (or Caddy, setup.sh --direct) hands the public name's requests over
(``listen = "network"``), or on loopback only (``listen = "local"``). It serves the portal with the
folder sites and the Python sites of sites.toml, answers only to this PC's own names and the public
names, and marks requests under a public name (``*.ts.net``, and ``[server] public``: テスト公開)
https, with HSTS, kept out of search results and flagged for the sites (``homepage.visitor``), unless
they come from a device the owner signed in on (``/owner``, homepage.owner: ``homepage.owner``). With
``[server] moved_to`` set, page requests under the other public names are sent on to that one.

A Python site is a folder put on ``sys.path`` and a factory named by ``entry`` ("module:function"),
called once at the start as ``factory(mount=..., host={...})``; it returns a dict with ``app`` (WSGI)
and optionally name, subtitle, description, preview, find, disallow, legacy and version (see homepage.App).

Supervised (``HOME_SUPERVISED=1``, set by launcher.py) the server restarts itself (exit code 75, after
answering the requests in flight) when what it loaded changed: the Home Page code, the ``[server]``
settings or the Python sites in sites.toml, a Python site's version (News Site writes its VERSION file
when it is deployed), or a network address that came up after the start. On the VM it starts its successor
itself and answers until that one is ready (homepage/handover.py).
"""

from __future__ import annotations

import argparse
import functools
import gc
import hashlib
import http.client
import importlib
import ipaddress
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import tomllib
import traceback
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from homepage import (
    ACCOUNT_KEY,
    ACCOUNT_PATHS,
    CONFIG,
    FRONT_SECONDS,
    HOME,
    MOUNT,
    OWNER_KEY,
    PACKAGE,
    PREVIEW_ROUND_SECONDS,
    VISITOR_KEY,
    App,
    StaticFiles,
    accounts,
    build,
    common,
    handover,
    i18n,
    ops,
    packed,
    pages,
    push,
    site_folder,
    split,
    status,
    warm,
    web,
)
from homepage import owner as owner_login
from homepage.owner import Owner, without_cookie
from homepage.ownerpage import HISTORY_SHOWN, done, owner_page
from homepage.pictures import Pictures
from homepage.previews import Previews

RESTART_EXIT_CODE = 75
#: The cookies no site gets to see: who signed in is this server's business.
SECRET_COOKIES = (owner_login.COOKIE, accounts.COOKIE)
POLL_SECONDS = 15.0
#: New code of the Home Page starts every process again: the main server at once, then the sites' own processes this many
#: polls (half a minute) apart. All four at once kept each of them closed for up to half a minute on the VM's eighth of a CPU.
TURN_ROUNDS = 2
#: Every this many polls (about a minute), look for a network address that came up.
NETWORK_POLL_ROUNDS = 4
THREADS = 16
#: What deploy/setup.sh writes once the packages of every requirements.txt are in place: a checksum of them all.
PACKAGES = ops.STATE / "requirements"
#: A library of the system's in /proc/self/maps whose file is not the one there is now.
REPLACED = re.compile(r" /(?:usr/)?lib/\S+ \(deleted\)$", re.M)
#: How long a restart waits for the requests being answered.
DRAIN_SECONDS = 20.0
#: A server that handed over: how long its last connections may take to ask for something, and how long it stays for the
#: answers it still owes (nobody waits for its end).
LAST_SECONDS, STAY_SECONDS = 1.0, 60.0
#: How long a successor waits for a site's own preparations (``ready`` of its factory).
READY_SECONDS = 150.0
FUNNEL_SUFFIX = ".ts.net"
#: The size at most of what /owner is sent, and how long its test ping may take.
FORM_BYTES, PING_SECONDS = 4096, 8.0
TAILSCALE = ipaddress.ip_network("100.64.0.0/10")
LOOPBACK = "127.0.0.1"


@dataclass
class Settings:
    port: int = 5000
    listen: str = "network"
    hosts: tuple = ()
    python_sites: list = field(default_factory=list)
    #: Public names this machine serves itself (setup.sh --direct: its DuckDNS name), besides Funnel's.
    public: tuple = ()
    #: The public name the sites live at now: page requests under the others are sent there.
    moved_to: str = ""


def _names(value) -> tuple:
    if not isinstance(value, list):
        return ()
    return tuple(dict.fromkeys(host_without_port(item) for item in value if isinstance(item, str) and item.strip()))


def valid_port(value) -> bool:
    """A TCP port sites.toml may name (``true`` is no number, though Python counts it as 1)."""
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 65535


def read_settings(config: Path = CONFIG) -> Settings:
    """sites.toml's ``[server]`` and its Python sites (read at the start; a change restarts the server)."""
    try:
        data = tomllib.loads(config.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        print(f"sites.toml を読めませんでした（{exc}）。既定の設定で起動します。", flush=True)
        return Settings()
    server = data.get("server", {}) if isinstance(data.get("server"), dict) else {}
    port = server.get("port", 5000)
    listen = server.get("listen", "network")
    if not valid_port(port):
        print("[server] port は 1〜65535 の整数です。5000 で起動します。", flush=True)
        port = 5000
    if listen not in ("network", "local"):
        print('[server] listen は "network" か "local" です。"network" で起動します。', flush=True)
        listen = "network"
    hosts = _names(server.get("hosts", []))
    public = _names(server.get("public", []))
    moved_to = server.get("moved_to", "")
    moved_to = host_without_port(moved_to) if isinstance(moved_to, str) else ""
    if moved_to and moved_to not in public:
        print(f"[server] moved_to（{moved_to}）が public にありません。転送しません。", flush=True)
        moved_to = ""
    sites = data.get("site", [])
    python_sites = (
        [entry for entry in sites if isinstance(entry, dict) and "python" in entry] if isinstance(sites, list) else []
    )
    return Settings(port, listen, hosts, python_sites, public, moved_to)


def settings_stamp(config: Path = CONFIG) -> str | None:
    """What of sites.toml the running server depends on (``[server]`` and where the Python sites are),
    or None while the file cannot be read (a half-written file restarts nothing)."""
    try:
        return _depends_on(config.read_bytes())
    except OSError:
        return None


@functools.lru_cache(maxsize=4)  # looked at every few seconds, and reading TOML is slow
def _depends_on(toml: bytes) -> str | None:
    try:
        data = tomllib.loads(toml.decode("utf-8"))
    except UnicodeDecodeError, tomllib.TOMLDecodeError:
        return None
    sites = data.get("site") if isinstance(data.get("site"), list) else []
    picked = [
        data.get("server"),
        [
            [entry.get(key) for key in ("mount", "python", "repo", "entry")]
            for entry in sites
            if isinstance(entry, dict) and "python" in entry
        ],
    ]
    return hashlib.sha256(json.dumps(picked, default=str, sort_keys=True).encode()).hexdigest()


def code_stamp(package: Path = PACKAGE) -> tuple:
    """The Home Page code as it is now: its files' names, times and sizes."""

    def entry(file: Path) -> tuple:
        info = file.stat()
        return str(file.relative_to(package)), info.st_mtime_ns, info.st_size

    try:
        return tuple(sorted(entry(file) for file in package.rglob("*.py") if "__pycache__" not in file.parts))
    except OSError:
        return ()


def packages_stamp() -> str:
    """Which packages are installed on the VM; "" where nobody says (the PC: launcher.py sees to them)."""
    try:
        return PACKAGES.read_text(encoding="utf-8").strip()
    except OSError, UnicodeDecodeError:
        return ""


def libraries_replaced(maps: Path = Path("/proc/self/maps")) -> bool:
    """Whether Ubuntu has updated a library this process runs with: a security update counts from the next start on.
    Ubuntu itself would restart all the servers at once for it, whatever the hour (deploy/tune.sh keeps it from that)."""
    try:
        return bool(REPLACED.search(maps.read_text(encoding="utf-8", errors="replace")))
    except OSError:  # Windows
        return False


# -- this PC's addresses and names ------------------------------------------------------------------


def tailscale() -> tuple[str | None, str | None]:
    """This PC's Tailscale IPv4 address and name (``haruxera.tail1234.ts.net``) right now, or None."""
    program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    candidates = [
        shutil.which("tailscale.exe"),
        shutil.which("tailscale"),
        os.path.join(program_files, "Tailscale", "tailscale.exe"),
    ]
    executable = next((item for item in candidates if item and os.path.isfile(item)), None)
    if executable:
        extra = {"creationflags": 0x08000000} if os.name == "nt" else {}  # CREATE_NO_WINDOW
        try:
            status = (
                json.loads(
                    subprocess.run(
                        [executable, "status", "--json"], capture_output=True, text=True, timeout=4, check=True, **extra
                    ).stdout
                ).get("Self")
                or {}
            )
            address = next((item for item in status.get("TailscaleIPs") or [] if _tailscale_ip(item)), None)
            if address:
                return address, (str(status.get("DNSName") or "").rstrip(".").lower() or None)
        except OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError:
            pass
    try:
        for result in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            if _tailscale_ip(result[4][0]):
                return result[4][0], None
    except OSError:
        pass
    return None, None


def _tailscale_ip(value: object) -> bool:
    try:
        address = ipaddress.ip_address(str(value))
    except ValueError:
        return False
    return address.version == 4 and address in TAILSCALE


def lan_address() -> str | None:
    """This PC's private LAN IPv4 address right now (the one Windows would route out of), or None."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))  # no packet is sent: this only asks the routing table
            address = ipaddress.ip_address(probe.getsockname()[0])
    except OSError, ValueError:
        return None
    if address.is_private and not address.is_loopback and address not in TAILSCALE:
        return str(address)
    return None


def addresses(settings: Settings, found=None) -> list[str]:
    """Where to listen: loopback first, then Tailscale's and the LAN's address (``listen = "network"``)."""
    if settings.listen == "local":
        return [LOOPBACK]
    ts_address = (found or tailscale())[0]
    return list(dict.fromkeys(item for item in (LOOPBACK, ts_address, lan_address()) if item))


def host_without_port(raw: str) -> str:
    """``example:5000`` -> ``example``; ``[::1]:5000`` and ``[::1]`` -> ``::1``."""
    raw = raw.strip().lower()
    if raw.startswith("["):
        return raw[1 : raw.find("]")] if "]" in raw else raw
    if raw.count(":") == 1:
        raw = raw.split(":", 1)[0]
    return raw.rstrip(".")


class Hosts:
    """The names this server answers to: this PC's own (loopback, its addresses, its computer and
    Tailscale names, ``[server] hosts``), and the public names (``*.ts.net`` and ``public``, テスト公開).
    Only the own names are the owner's: they are what the sites are told to trust (``names``)."""

    def __init__(self, names, public=()):
        self.names = frozenset({"localhost", "127.0.0.1", "::1", *(name.lower() for name in names if name)})
        self.public = frozenset(host_without_port(name) for name in public if name) - self.names

    def allowed(self, host: str) -> bool:
        return host_without_port(host) in self.names or self.visitor(host)

    def visitor(self, host: str) -> bool:
        host = host_without_port(host)
        return host in self.public or host.endswith(FUNNEL_SUFFIX)


class Guard:
    """WSGI around everything: a request that raises (a bug in the portal or a site) gets the 500 page in
    the visitor's language instead of the server's bare English text, and the traceback goes to the log
    (the VM's journal) with the address, as before."""

    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        began, before = time.monotonic(), ops.used()
        seen = {"status": ""}

        def start(status, headers, exc_info=None):
            seen["status"] = status
            return start_response(status, headers, exc_info)

        try:
            return self.app(environ, start)
        except Exception as exc:
            address = environ.get("SCRIPT_NAME", "") + environ.get("PATH_INFO", "")
            print(
                f"{environ.get('REQUEST_METHOD', 'GET')} {address!r} で例外が起きました:", file=sys.stderr, flush=True
            )
            traceback.print_exc()
            ops.TALLY.error(environ, exc)
            return pages.server_error(environ, start, "500", sys.exc_info())
        finally:
            after = ops.used()
            ops.TALLY.add(environ, time.monotonic() - began, seen["status"], after[0] - before[0], after[1] - before[1])


class Public:
    """WSGI around everything: requests under a public name came through a TLS proxy (Funnel or Caddy),
    so they are https (share previews need absolute https URLs), the sites are told they are a visitor's
    (``VISITOR_KEY``), and their answers say: https only from now on, and no search-engine listing (a
    test, for the people sent the link).

    ``moved_to`` (``[server] moved_to``): the public name the sites live at now. A page asked for under
    another public name (the old Funnel address in links people have) is sent there, the same path;
    other methods are answered where they are (the relay's clients would not follow with their token).
    The redirect is temporary (307), so going back to the old name needs no cache to expire.

    ``owner`` (homepage.owner.Owner): a request with the owner's cookie is the owner's (``OWNER_KEY``),
    with everything, as on the owner's own names; ``/owner`` is where a device signs in and out.
    The cookie is taken off the requests the sites get: they need only the flag. So is an account's
    (``who``, homepage.accounts.Reader): a site that keeps something of each person asks ``ACCOUNT_KEY``."""

    HEADERS = (("Strict-Transport-Security", "max-age=31536000"), ("X-Robots-Tag", "noindex"))

    #: What a proxy says of the visitor. Only ``address`` reads it; nothing after this sees it.
    FORWARDED = ("FORWARDED", *(f"X_FORWARDED_{name}" for name in ("FOR", "BY", "HOST", "PORT", "PROTO")))

    def __init__(
        self, app, visitor, moved_to: str = "", owner: Owner | None = None, store=None, overview=None, who=None
    ):
        self.app, self.visitor, self.moved_to = app, visitor, host_without_port(moved_to)
        self.owner, self.who = owner, who
        #: The accounts and the history (homepage.accounts.Store); the main server's only.
        self.store = store
        #: What the owner's page says of the sites and the machine (homepage.Portal.overview)
        self.overview = overview or (lambda environ: {})
        #: /owner with the parts every page has (the search, the text size), as the sites have theirs from ``app``
        self.door = common.Layer(self._sign_in, keep=False)

    def __call__(self, environ, start_response):
        said = {f"HTTP_{name}" for name in self.FORWARDED}
        environ = {
            **{name: value for name, value in environ.items() if name not in said},
            owner_login.CLIENT_KEY: owner_login.address(environ),
        }
        host = environ.get("HTTP_HOST", "")
        if not self.visitor(host):
            return self.app(environ, start_response)
        if (
            self.moved_to
            and host_without_port(host) != self.moved_to
            and environ.get("REQUEST_METHOD", "GET") in ("GET", "HEAD")
        ):
            path = quote(environ.get("SCRIPT_NAME", "") + environ.get("PATH_INFO", ""), safe="/;=,", encoding="latin-1")
            query = environ.get("QUERY_STRING", "")
            location = f"https://{self.moved_to}{path or '/'}" + (f"?{query}" if query else "")
            start_response(
                "307 Temporary Redirect",
                [("Location", location), ("Content-Length", "0"), ("Cache-Control", "no-store"), *self.HEADERS],
            )
            return [b""]

        def start(status, headers, exc_info=None):
            return start_response(status, [*headers, *self.HEADERS], exc_info)

        signed_in = self.owner is not None and self.owner.signed_in(environ)
        environ = dict(environ, **{"wsgi.url_scheme": "https", VISITOR_KEY: not signed_in, OWNER_KEY: signed_in})
        if environ.get("SCRIPT_NAME", "") + environ.get("PATH_INFO", "") in ("/owner", "/owner/"):
            return self.door(environ, start)
        if "HTTP_COOKIE" in environ:
            token = accounts.cookie_value(environ)
            if token and self.who is not None:
                environ[ACCOUNT_KEY] = accounts.Who(self.who, token)
            hidden = (owner_login.COOKIE,) if environ.get("PATH_INFO") in ACCOUNT_PATHS else SECRET_COOKIES
            environ["HTTP_COOKIE"] = without_cookie(environ["HTTP_COOKIE"], *hidden)
        return self.app(environ, start)

    def _sign_in(self, environ, start_response):
        """``/owner``: the login, and the owner's page on a device that is signed in (GET); a password or one of that
        page's buttons (POST)."""
        method = environ.get("REQUEST_METHOD", "GET")
        if method in ("GET", "HEAD"):
            asked = i18n.asked(environ)
            if asked:  # ?lang=ko, as on every other page (homepage.Portal)
                return web.redirect(
                    start_response, "/owner", dict(environ, QUERY_STRING=asked[1]), [i18n.set_cookie(asked[0], True)]
                )
            if environ.get("PATH_INFO", "").endswith("/"):
                return web.redirect(start_response, "/owner", environ)
            return self._owner_page(environ, start_response)
        if method != "POST":
            return _answer(start_response, "405 Method Not Allowed", [("Allow", "GET, HEAD, POST")])
        # Only this page may send it (a page elsewhere cannot sign a device in or out).
        origin = environ.get("HTTP_ORIGIN")
        if environ.get("HTTP_SEC_FETCH_SITE", "same-origin") not in ("same-origin", "none") or (
            origin is not None and origin != f"https://{environ.get('HTTP_HOST', '')}"
        ):
            return self._owner_page(environ, start_response, "refused")
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= FORM_BYTES:
            return self._owner_page(environ, start_response, "refused")
        form = parse_qs(environ["wsgi.input"].read(length).decode("utf-8", "replace")) if length else {}
        do = (form.get("do") or [""])[0]
        if self.owner is None or not self.owner.ready:
            return self._owner_page(environ, start_response, "off")
        if do == "logout":
            if environ[OWNER_KEY]:
                self._record("logout", environ)
            return _answer(start_response, "303 See Other", [("Location", "/owner"), Owner.forget()])
        if do and not environ[OWNER_KEY]:  # the page was open when its sign-in ended (a new password): no wrong try
            return self._owner_page(environ, start_response, "expired")
        if do:
            return self._do(do, form, environ, start_response)
        result = self.owner.login((form.get("password") or [""])[0])
        self._record("login" if result == "ok" else result, environ)  # 知らない試行も履歴に残る
        if result != "ok":
            return self._owner_page(environ, start_response, result)
        return _answer(start_response, "303 See Other", [("Location", "/owner"), self.owner.cookie()])

    def _do(self, do: str, form: dict, environ, start_response):
        """A button of the owner's page: does it and goes back to the page, which says what came of it."""
        target = self.owner.path.with_name("heartbeat-url")
        if do == "ops-token":  # 保守用の合言葉（homepage/ops.py）: 使用中のものは、新しいものが使われるまで止まらない
            ops.new_token()
            said, action = "token", do
        elif do == "ops-token-end":
            ops.end_tokens()
            said, action = "token-end", do
        elif do == "heartbeat":  # 死活通知の URL (deploy/diag.py が 5 分ごとに送る)
            typed = (form.get("url") or [""])[0].strip()
            url = ping_url(typed)
            if not url:
                return self._owner_page(environ, start_response, "bad-url", typed=typed)
            target.write_text(url + "\n", encoding="utf-8")
            target.chmod(0o600)
            said, action = "saved" if ping(url) else "saved-lost", do
        elif do == "heartbeat-test" and target.is_file():
            said, action = "tested" if ping(target.read_text(encoding="utf-8").strip()) else "tested-lost", ""
        elif do == "heartbeat-off":
            target.unlink(missing_ok=True)
            said, action = "off", do
        else:
            return _answer(start_response, "303 See Other", [("Location", "/owner")])
        if action:
            self._record(action, environ)
        return _answer(start_response, "303 See Other", [("Location", done(said))])

    def _record(self, action: str, environ) -> None:
        if self.store is not None:
            self.store.record(action, environ, name="" if action in accounts.REFUSED else "owner")

    def _owner_page(self, environ, start_response, problem: str = "", typed: str = ""):
        """What /owner shows: the owner's page, the login, or that no password is set."""
        owner = self.owner if self.owner is not None and self.owner.ready else None
        if owner is None or not environ[OWNER_KEY]:
            wait = owner.wait() if owner is not None and problem == "busy" else 0
            return owner_page(environ, start_response, "form" if owner else "off", problem, wait=wait)
        store = self.store
        return owner_page(
            environ,
            start_response,
            "in",
            problem,
            history=store.log(limit=HISTORY_SHOWN) if store is not None else (),
            heartbeat=owner_heartbeat(owner.path.with_name("heartbeat-url")),
            typed=typed,
            since=owner.since(environ),
            overview=self.overview(environ),
            users=(store.count(), store.open) if store is not None else None,
        )


def as_visitor(app, who=None):
    """``--visitor``: everyone is a visitor, on this PC's own names too (what the public name shows, for a look at it
    while working on a site)."""

    def seen(environ, start_response):
        environ = {**environ, VISITOR_KEY: True, OWNER_KEY: False}
        token = accounts.cookie_value(environ)
        if token and who is not None:
            environ[ACCOUNT_KEY] = accounts.Who(who, token)
        return app(environ, start_response)

    return seen


def owner_heartbeat(path: Path) -> dict:
    """死活通知: the host of the saved URL ("" when none) and what diag.py's last ping got ("" when it sent none to it)."""
    try:
        url, saved = path.read_text(encoding="utf-8").strip(), path.stat().st_mtime
    except OSError:
        return {"host": "", "last": ""}
    checked = ops.last_check()
    last = checked["heartbeat"] if checked and checked["at"] > saved else ""
    return {"host": url.split("://", 1)[-1].split("/", 1)[0], "last": last}


def ping_url(typed: str) -> str:
    """The address the owner typed for 死活通知, whole (``hc-ping.com/…`` gets its https://), or "" when it is none."""
    url = typed if "://" in typed else f"https://{typed}"
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
    except ValueError:
        return ""
    good = parts.scheme == "https" and "." in host.strip(".") and len(url) <= 300 and url.isascii()
    return url if good and not any(char.isspace() for char in url) else ""


def ping(url: str) -> bool:
    """One signal to 死活通知 now, so that a mistake in the address is seen at once: whether it was taken."""
    request = urllib.request.Request(url, data=b"", method="POST", headers={"User-Agent": "sites-owner"})
    try:
        with urllib.request.urlopen(request, timeout=PING_SECONDS) as answer:
            return 200 <= answer.status < 300
    except OSError, ValueError, http.client.HTTPException:
        return False


def _answer(start_response, status: str, headers=()):
    start_response(status, [("Content-Length", "0"), ("Cache-Control", "no-store"), *headers])
    return [b""]


# -- Python sites --------------------------------------------------------------------------------------


def load_python_sites(entries: list, base: Path, host: dict) -> tuple[list[App], list[str]]:
    """Each ``python = ...`` site of sites.toml, as an App (or a note for the owner on why it is missing)."""
    apps: list[App] = []
    notes: list[str] = []
    for entry in entries:
        mount = str(entry.get("mount", ""))
        folder = site_folder(base, entry)
        target = str(entry.get("entry", ""))
        try:
            if not MOUNT.fullmatch(mount):
                raise ValueError("mount は /news のような、/ と英小文字・数字・ハイフンの名前です")
            if not folder.is_dir():
                beside = f"。{entry['repo']} を隣に clone しても出ます" if isinstance(entry.get("repo"), str) else ""
                raise ValueError(f"フォルダ {folder} がありません{beside}")
            if ":" not in target:
                raise ValueError('entry は "モジュール:関数" の形です')
            if str(folder) not in sys.path:
                sys.path.insert(0, str(folder))
            made = _factory(target)(mount=mount, host=host)
            if not isinstance(made, dict) or not callable(made.get("app")):
                raise ValueError(f"{target} が app を返しませんでした")
        except Exception as exc:  # one broken site never keeps the others down
            note = f"{mount} を読み込めませんでした（{exc}）。直したらサーバーを再起動してください。"
            print(note, flush=True)
            notes.append(note)
            continue
        legacy = made.get("legacy")
        apps.append(
            App(
                mount,
                mount,
                made["app"],
                str(made.get("name") or entry.get("name") or mount.strip("/")),
                str(made.get("subtitle") or ""),
                str(made.get("description") or ""),
                preview=made.get("preview"),
                find=made.get("find"),
                disallow=tuple(made.get("disallow") or ()),
                legacy=tuple(legacy) if legacy is not None else None,
                version=made.get("version"),
                ready=made.get("ready"),
                folder=folder,
            )
        )
    return apps, notes


def _factory(target: str):
    module_name, _, name = target.partition(":")
    return getattr(importlib.import_module(module_name), name)


def site_heads(entries: list, base: Path) -> dict[str, str]:
    """The commit checked out for each Python site (its mount -> commit, "" when it is no git clone)."""
    return {str(entry.get("mount", "")): status.git_head(site_folder(base, entry))[0] for entry in entries}


def moved(entries: list, base: Path, heads: dict[str, str]) -> list[str]:
    """The sites whose checked-out commit is no longer the one in ``heads``."""
    return sorted(mount for mount, head in site_heads(entries, base).items() if head != heads[mount])


def _version(app: App) -> str:
    try:
        return str(app.version() or "") if app.version else ""
    except Exception:  # a broken version() is no new version
        return ""


# -- serving --------------------------------------------------------------------------------------------


def settle() -> None:
    """After the start: what is loaded by now stays, so the garbage collector need not walk through it again
    (News Site holds a million objects: a stop of a tenth of a second or more each time)."""
    gc.collect()
    gc.freeze()


def _bindable(host: str, port: int) -> bool:
    """Whether waitress could listen there. Like waitress, ignore connections the last run closed
    (TIME_WAIT, a minute on Linux): without SO_REUSEADDR every restart failed "port in use" for that
    minute and the sites were down (2026-11-28). Not on Windows, where it would let us share a live port."""
    family = socket.AF_INET6 if ipaddress.ip_address(host).version == 6 else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_STREAM) as probe:
            if os.name != "nt":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind((host, port))
        return True
    except OSError:
        return False


def _listen_spec(hosts: list[str], port: int) -> str:
    return " ".join(f"[{h}]:{port}" if ipaddress.ip_address(h).version == 6 else f"{h}:{port}" for h in hosts)


def _sockets(hosts: list[str], port: int, taken) -> list[socket.socket]:
    """The listening sockets ``taken`` over, for where this server is to listen. An address that came up since gets one
    of its own, one that is gone is closed."""
    found = {sock.getsockname()[:2]: sock for sock in taken}
    kept = []
    for host in hosts:
        sock = found.pop((host, port), None)
        if sock is None and _bindable(host, port):
            family = socket.AF_INET6 if ipaddress.ip_address(host).version == 6 else socket.AF_INET
            sock = socket.create_server((host, port), family=family)
        if sock is not None:
            kept.append(sock)
    for sock in found.values():
        sock.close()
    if not kept:
        raise OSError(f"ポート {port} で待ち受けられません。")
    return kept


def serve(
    app,
    hosts: list[str],
    port: int,
    *,
    supervised: bool,
    reason=None,
    poll_seconds: float = POLL_SECONDS,
    drain_seconds: float = DRAIN_SECONDS,
    taken=(),
    started=None,
) -> int:
    """Serve until stopped (0) or, supervised, until ``reason(round)`` names a reason to restart (75).

    ``taken``: the listening sockets of the server this one takes over from (homepage/handover.py). ``started()`` is
    called when it listens. Where it can hand over, a restart waits until the successor answers, and one that does not
    get that far leaves this server as it is.

    A restart first stops taking connections, lets the requests being answered finish (at most
    ``drain_seconds``), then closes the rest (idle keep-alive connections: Caddy and Funnel open new
    ones) and returns. Each listener's trigger, which a finished request pulls to have its answer
    sent, stays open until then: waitress's own listener close() shuts it too, and the answers in
    flight were never sent (Errno 9), so the old server kept its connections, and the port stayed
    closed, until every client gave up (9 minutes on 2026-11-03)."""
    from waitress import wasyncore
    from waitress.channel import HTTPChannel
    from waitress.server import BaseWSGIServer, create_server

    if taken:
        where = {"sockets": _sockets(hosts, port, taken)}
    else:
        if not _bindable(LOOPBACK, port) and LOOPBACK in hosts:
            raise OSError(f"ポート {port} はこのPCでほかのプログラムが使っています（もう起動していませんか）。")
        hosts = [item for item in hosts if item == LOOPBACK or _bindable(item, port)]
        where = {"listen": _listen_spec(hosts, port)}
    # Caddy and Funnel say the visitor's address in X-Forwarded-For. waitress takes that header off by itself (every
    # entry of the owner's history said 127.0.0.1): Public reads it, only from this machine, and takes it off.
    server = create_server(app, threads=THREADS, ident="HomePage", clear_untrusted_proxy_headers=False, **where)
    single = isinstance(server, BaseWSGIServer)
    everything = server._map if single else server.map  # listeners, their triggers, the connections
    listeners = (
        [server]
        if single
        else list({id(item): item for item in everything.values() if isinstance(item, BaseWSGIServer)}.values())
    )
    restarting = threading.Event()

    def stop_taking() -> None:  # on the loop thread, like every change to the connections
        for listener in listeners:
            wasyncore.dispatcher.close(listener)  # the socket only: not BaseWSGIServer.close(), which shuts the trigger

    def busy() -> bool:
        return any(
            item.requests or item.total_outbufs_len
            for item in list(everything.values())
            if isinstance(item, HTTPChannel)
        )

    def finish() -> None:  # on the loop thread: an empty map ends the loop
        wasyncore.close_all(everything)

    def watch() -> None:
        rounds, failed, until = 0, "", 0.0
        handing_over = handover.possible()
        while not restarting.wait(poll_seconds):
            rounds += 1
            why = reason(rounds) if reason else None
            if not why or (why == failed and time.monotonic() < until):
                continue
            if handing_over:
                print(f"{why}。次の版を用意します（できるまで、この版が答えます）。", flush=True)
                if not handover.start([listener.socket for listener in listeners]):
                    failed, until = why, time.monotonic() + handover.RETRY_SECONDS
                    print("次の版を用意できませんでした。この版のまま続けます。", file=sys.stderr, flush=True)
                    continue
                print("次の版に交代しました。処理中の要求を終えてから終わります。", flush=True)
            else:
                print(f"{why}。処理中の要求を終えてから再起動します。", flush=True)
            restarting.set()
            listeners[0].trigger.pull_trigger(stop_taking)
            if handing_over:
                handover.end_soon(RESTART_EXIT_CODE, STAY_SECONDS + 30)
                time.sleep(LAST_SECONDS)  # a connection taken a moment ago has yet to say what it wants
            until = time.monotonic() + (STAY_SECONDS if handing_over else drain_seconds)
            while time.monotonic() < until and busy():
                time.sleep(0.05)
            listeners[0].trigger.pull_trigger(finish)
            return

    if supervised:
        threading.Thread(target=watch, name="restart-watch", daemon=True).start()
    for address in _listen_spec(hosts, port).split():
        print(f"サイト一覧: http://{address}/ （終了は Ctrl+C）", flush=True)
    if started is not None:
        started()
    try:
        server.run()
    except KeyboardInterrupt:
        return 0
    finally:
        server.task_dispatcher.shutdown()
    return RESTART_EXIT_CODE if restarting.is_set() else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m homepage.server")
    parser.add_argument("--config", type=Path, default=CONFIG, help="sites.toml の場所")
    parser.add_argument("--port", type=int, help="[server] port の代わり")
    parser.add_argument("--local", action="store_true", help="このPC（127.0.0.1）だけで待ち受ける")
    parser.add_argument("--visitor", action="store_true", help="このPCで開いても、訪問者に見える画面を出す")
    args = parser.parse_args(argv)
    taken = handover.taken()
    config = args.config.resolve()
    settings = read_settings(config)
    if args.port:
        settings.port = args.port
    if args.local:
        settings.listen = "local"
    if os.environ.get("HOME_PORT", "").isdigit():  # a site's own process (homepage/split.py)
        settings.port = int(os.environ["HOME_PORT"])
    # On the VM each Python site runs in a process of its own (homepage/split.py): HOME_ONLY in a site's,
    # HOME_SPLIT ("/news=5001 /val=5002") in the main one. Without them (the PC), one process as before.
    only = os.environ.get("HOME_ONLY", "").rstrip("/")
    separate = {} if only else split.parse(os.environ.get("HOME_SPLIT"))
    found = tailscale() if settings.listen == "network" else (None, None)
    hosts = addresses(settings, found)
    names = Hosts([*hosts, found[1], socket.gethostname(), *settings.hosts], settings.public)
    if only:  # the main server hands this site's requests over on loopback (Caddy too): no other address
        hosts = [LOOPBACK]
    host = {
        "port": settings.port,
        "addresses": hosts,
        "names": sorted(names.names),
        "urls": [f"http://{item}:{settings.port}/" for item in hosts],
    }
    local = [
        entry
        for entry in settings.python_sites
        if (str(entry.get("mount", "")) == only if only else str(entry.get("mount", "")) not in separate)
    ]
    # Read before the sites are imported: a deploy that lands while they are (one push of several repositories
    # restarts this process for the first while update.sh is still at the next) leaves some modules old and
    # some new, and a version read only afterwards would call that mix the newest one.
    heads = site_heads(local, config.parent)
    apps, notes = load_python_sites(local, config.parent, host)
    mixed = moved(local, config.parent, heads)
    missing = [entry for entry in local if str(entry.get("mount", "")) not in {app.mount for app in apps}]
    if taken and only and not apps:  # the version that answers now has its site
        return 1
    secret = split.key() if only or separate else ""
    for entry in settings.python_sites:
        mount = str(entry.get("mount", ""))
        if mount in separate:
            remote = split.Remote(mount, separate[mount], site_folder(config.parent, entry), secret)
            apps.append(remote.app_entry(str(entry.get("name") or "")))
    portal = build(
        apps,
        allowed_hosts=names.allowed,
        visitor_hosts=names.visitor,
        config=config,
        notes=notes,
        previews=None if only else Previews(config.parent / "instance" / "previews.json"),
    )
    if not only:  # a site's own process: the main server asks for its previews
        portal.warm(every=PREVIEW_ROUND_SECONDS)
    listing = split.listing_stamp(separate)
    started = {"settings": settings_stamp(config), **{app.mount: _version(app) for app in apps}}
    code, packages = code_stamp(), packages_stamp()

    def changed(shared: bool = True) -> str | None:
        """Why the code that runs is not the code there is now, or None. ``shared=False``: apart from what every process
        runs: the Home Page's own, the packages and Ubuntu's libraries."""
        if shared and code_stamp() != code:
            return f"Home Page のコードが変わりました（{status.git_head(HOME)[0][:7]}）"
        if shared and packages_stamp() not in ("", packages):
            return "パッケージが新しくなりました"
        if shared and libraries_replaced():
            return "Ubuntu のライブラリが新しくなりました"
        stamp = settings_stamp(config)
        if not (args.port or args.local) and stamp is not None and stamp != started["settings"]:
            return "sites.toml のサーバー設定か Python サイトの指定が変わりました"
        if mixed:
            return f"読み込みの途中で {'・'.join(mixed)} が更新されました"
        again = moved(missing, config.parent, heads)  # a site that did not load: another try with its next commit
        if again:
            return f"読み込めなかった {'・'.join(again)} が更新されました"
        for app in apps:
            now = _version(app)
            if now and now != started[app.mount]:
                return f"{app.name} が更新されました（{now}）"
        if separate and split.listing_stamp(separate) != listing:
            return "別のプロセスのサイトの名前や説明が変わりました"
        return None

    looked: list = [-math.inf, "", False]  # when, at which commit, and what was seen

    def pending() -> bool:
        """Whether new code waits for the restart. Pages ask for it: looked at again when the commit moved, or after a
        while (all of ``changed`` for every page was half of the list's work)."""
        head, now = status.git_head(HOME)[0], time.monotonic()
        if head != looked[1] or now - looked[0] >= POLL_SECONDS:
            looked[:] = now, head, changed() is not None
        return looked[2]

    portal.restart_pending = pending

    mine = code, packages, False
    last = [mine, 0]  # the newest code, packages and libraries seen, and the round that saw them first
    mounts = [str(entry.get("mount", "")) for entry in settings.python_sites]
    turn = 1 + TURN_ROUNDS * (mounts.index(only) + 1 if only in mounts else 0)

    def reason(rounds: int) -> str | None:
        newest = code_stamp(), packages_stamp(), libraries_replaced()
        if newest not in (mine, last[0]):
            last[:] = newest, rounds  # files are still being written: restart once a round has seen them unchanged
            return None
        why = changed(shared=rounds - last[1] >= turn)
        if why:
            return why
        # a site's own process listens on loopback only: a new address is nothing to it
        if settings.listen == "network" and not only and rounds % NETWORK_POLL_ROUNDS == 0:
            new = next(
                (item for item in addresses(settings) if item not in hosts and _bindable(item, settings.port)), None
            )
            if new:
                return f"新しいアドレス {new} が使えるようになりました"
        return None

    # 全サイト共通の部品（homepage/common.py）: どのプロセスでも、どのページにも同じに
    layered = common.Layer(portal)
    login = Owner()
    people = login.path.with_name(accounts.FILE.name)
    who = accounts.Reader(people)
    if args.visitor:
        layered = as_visitor(layered, who)
    if not only:  # the accounts are the main server's; a site's own process only asks whose cookie it is
        portal.accounts = accounts.Store(people, login, names=True)
    app = Public(layered, names.visitor, settings.moved_to, login, portal.accounts, portal.overview, who)
    from_main = split.FromMain(app, layered, apps, secret) if only else None
    app = Guard(from_main or app)

    def started_answering() -> None:
        if only:
            for site in apps:
                split.write_info(site)  # the version the list says is live
        else:  # 新しいリリースノートの行を、通知を選んだ端末へ（homepage/push.py）
            push.watch(portal.release_lines)
        handover.ready()

    if os.environ.get("HOME_SUPERVISED") == "1":  # the VM and launcher.py: not tests, not a quick run by hand
        gc.callbacks.append(ops.PAUSES)
        packed.folder = config.parent / "instance" / "packed"
        portal.front_seconds = FRONT_SECONDS
        portal.pictures = Pictures()
        StaticFiles.LOOK_SECONDS = 2.0
        away = tuple(site.mount + "/" for site in portal.sites if hasattr(site.app, "ops"))  # in their own process
        tops = [] if only else ["/"]
        tops += [f"{site.mount}/" for site in portal.sites if not f"{site.mount}/".startswith(away)]
        others = [] if only else ["/changes", "/status"]
        host = settings.moved_to or next(iter(settings.public), "")
        shown = from_main.shown.values if from_main is not None else tuple
        warmer = warm.Warmer(layered, host, tops, others, lambda path: not path.startswith(away), shown)
        if taken:  # what the first visitors would wait for, while the version before this one still answers
            broken = [path for path in warmer.first() if path in tops]
            if broken:
                print(f"{'・'.join(broken)} が開けないので、この版は使いません。", file=sys.stderr, flush=True)
                return 1
            until = time.monotonic() + READY_SECONDS
            for site in apps:
                if site.ready is not None:
                    site.ready(max(0.0, until - time.monotonic()))
            if from_main is not None:  # the list asks for them next, and the first takes a second or two
                for lang in i18n.LANGS:
                    from_main.preview(lang)
            settle()
        warmer.start(ready=settle, first=not taken)
    try:
        return serve(
            app,
            hosts,
            settings.port,
            supervised=os.environ.get("HOME_SUPERVISED") == "1",
            reason=reason,
            taken=taken,
            started=started_answering,
        )
    except OSError as exc:
        print(f"起動できませんでした: {exc}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
