"""Each Python site in a process of its own (the VM: ``HOME_SPLIT`` and ``HOME_ONLY``, set by the systemd units).

One process served everything on the VM's eighth of a CPU, so VAL Tracker's heavy work (its counts, its
collector) held Python's lock while the list and News Site waited, and every VAL deploy restarted all
the sites (a minute of 502s). Now:

- the main server (``HOME_SPLIT="/news=5001 /val=5002"``) serves the list, the folder sites and its
  own addresses, and loads none of those sites: each is a ``Remote`` that hands its requests to the
  site's process (which Caddy normally reaches directly) and asks it for the card's preview;
- a site's server (``HOME_ONLY=/val``, ``--port 5002``) loads that one site, listens on loopback only,
  and restarts by itself when its code changes, as the main server does.

The main server's requests carry a shared key (``instance/split.key``, made on first use, the sites
account's only) with the visitor/owner flags it decided: a site's process trusts the flags only with the
key, so a visitor cannot send them through Caddy. ``instance/split/<mount>.json`` is what a site's
process loaded (name, texts, disallow, legacy, commit): the main server lists it with that.
Standard library only; on the PC none of this runs (one process, as before).
"""

from __future__ import annotations

import hmac
import http.client
import json
import os
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qsl, quote

from homepage import ACCOUNT_KEY, HOME, OWNER_KEY, VISITOR_KEY, App, ops, pages, status, web

FOLDER = HOME / "instance"
KEY = FOLDER / "split.key"
INFO = FOLDER / "split"
#: The headers the main server adds (the key, and "visitor,owner" as 0/1, with ",account" when there is one).
KEY_HEADER, FLAGS_HEADER = "X-Home-Split", "X-Home-Flags"
#: How long a request waits for a site's process that is starting again (Caddy waits as long).
WAIT_SECONDS = 90.0
TIMEOUT = 120.0
#: Hop-by-hop headers, never passed on.
HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)
CHUNK = 64 * 1024


def parse(spec: str | None) -> dict[str, int]:
    """``"/news=5001 /val=5002"`` -> {"/news": 5001, "/val": 5002} (what is not of that form is left out)."""
    found: dict[str, int] = {}
    for part in (spec or "").split():
        mount, _, port = part.partition("=")
        if mount.startswith("/") and port.isdigit() and 0 < int(port) < 65536:
            found[mount.rstrip("/")] = int(port)
    return found


def key(path: Path = KEY) -> str:
    """The shared key, made once (only the sites account reads it)."""
    try:
        return path.read_text(encoding="ascii").strip()
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    made = secrets.token_urlsafe(32)
    try:
        handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:  # the other process made it first
        return path.read_text(encoding="ascii").strip()
    with os.fdopen(handle, "w", encoding="ascii") as file:
        file.write(made)
    return made


def _info_path(mount: str, folder: Path = INFO) -> Path:
    return folder / (mount.strip("/") + ".json")


def write_info(app: App, folder: Path = INFO) -> None:
    """A site's process: what it loaded, for the main server's list."""
    commit, changed = status.git_head(app.folder) if app.folder else ("", None)
    info = {
        "name": app.name,
        "subtitle": app.subtitle,
        "description": app.description,
        "disallow": list(app.disallow),
        "legacy": list(app.legacy) if app.legacy is not None else None,
        "preview": app.preview is not None,
        "find": app.find is not None,
        "commit": commit,
        "changed": changed.isoformat() if changed else None,
    }
    folder.mkdir(parents=True, exist_ok=True)
    path = _info_path(app.mount, folder)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    part.replace(path)


def read_info(mount: str, folder: Path = INFO) -> dict:
    try:
        value = json.loads(web.read(_info_path(mount, folder)))  # from the disk only when it changed
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def listing_stamp(mounts, folder: Path = INFO) -> str:
    """What of the sites' info the main server's list depends on (not the commit: that is read live)."""
    picked = {}
    for mount in sorted(mounts):
        info = read_info(mount, folder)
        picked[mount] = [
            info.get(name) for name in ("name", "subtitle", "description", "disallow", "legacy", "preview", "find")
        ]
    return json.dumps(picked, sort_keys=True)


class Remote:
    """The main server's stand-in for a site served by its own process on ``port``."""

    def __init__(self, mount: str, port: int, folder: Path | None, secret: str, *, info_folder: Path = INFO):
        self.mount, self.port, self.folder, self.secret = mount, port, folder, secret
        self.info_folder = info_folder

    def app_entry(self, name: str = "") -> App:
        info = read_info(self.mount, self.info_folder)
        legacy = info.get("legacy")
        return App(
            self.mount,
            self.mount,
            self,
            str(info.get("name") or name or self.mount.strip("/")),
            str(info.get("subtitle") or ""),
            str(info.get("description") or ""),
            preview=self.preview if info.get("preview") else None,
            find=self.find if info.get("find") else None,
            disallow=tuple(str(item) for item in info.get("disallow") or ()),
            legacy=tuple(str(item) for item in legacy) if isinstance(legacy, list) else None,
            folder=self.folder,
            commit=self.commit,
        )

    def commit(self) -> tuple[str, object]:
        """The commit the site's process runs (it wrote it when it started)."""
        info = read_info(self.mount, self.info_folder)
        return str(info.get("commit") or ""), info.get("changed")

    def preview(self, lang: str) -> dict:
        status_line, _, body = self._ask("GET", f"/_home/preview?lang={quote(lang)}", {}, None, wait=10.0)
        if status_line != 200:  # the list keeps what the site had before
            raise ValueError(f"HTTP {status_line}")
        return json.loads(body)

    def find(self, words: str, lang: str) -> list:
        """What the site has for these words (homepage/find.py); a process that is restarting has nothing now."""
        target = f"/_home/find?lang={quote(lang)}&q={quote(words, safe='')}"
        status_line, _, body = self._ask("GET", target, {}, None, wait=0.5)
        return json.loads(body) if status_line == 200 else []

    def ops(self, query: str) -> bytes:
        """The site's process on itself (``/_ops?site=...``: memory, profile, requests)."""
        status_line, _, body = self._ask("GET", f"/_home/ops?{query}", {}, None, wait=10.0)
        if status_line != 200:
            raise ValueError(f"HTTP {status_line}")
        return body

    def _connect(self, wait: float) -> http.client.HTTPConnection:
        until = time.monotonic() + wait
        while True:
            connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=TIMEOUT)
            try:
                connection.connect()
                return connection
            except OSError:
                connection.close()
                if time.monotonic() >= until:
                    raise
                time.sleep(0.25)

    def _ask(self, method: str, target: str, headers: dict, body, wait: float = WAIT_SECONDS):
        connection = self._connect(wait)
        try:
            connection.request(method, target, body=body, headers={**headers, KEY_HEADER: self.secret})
            answer = connection.getresponse()
            return answer.status, answer.getheaders(), answer.read()
        finally:
            connection.close()

    def __call__(self, environ, start_response):
        target = quote(
            environ.get("SCRIPT_NAME", "") + environ.get("PATH_INFO", ""), safe="/;=,:@!$&'()*+~", encoding="latin-1"
        )
        if environ.get("QUERY_STRING"):
            target += "?" + environ["QUERY_STRING"]
        headers = {
            name[5:].replace("_", "-").title(): value
            for name, value in environ.items()
            if name.startswith("HTTP_") and name[5:].replace("_", "-").lower() not in HOP
        }
        for name in ("CONTENT_TYPE", "CONTENT_LENGTH"):
            if environ.get(name):
                headers[name.replace("_", "-").title()] = environ[name]
        headers.pop(KEY_HEADER, None)
        if VISITOR_KEY in environ:  # a public name: the flags the main server decided (the owner cookie is gone)
            headers[FLAGS_HEADER] = f"{int(bool(environ[VISITOR_KEY]))},{int(bool(environ.get(OWNER_KEY)))}"
            account = environ[ACCOUNT_KEY]() if ACCOUNT_KEY in environ else ""
            if account:
                headers[FLAGS_HEADER] += f",{account}"
        else:
            headers.pop(FLAGS_HEADER, None)
        length = int(environ.get("CONTENT_LENGTH") or 0) if str(environ.get("CONTENT_LENGTH") or "0").isdigit() else 0
        body = environ["wsgi.input"].read(length) if length else None
        try:
            connection = self._connect(WAIT_SECONDS)
            connection.request(
                environ.get("REQUEST_METHOD", "GET"), target, body=body, headers={**headers, KEY_HEADER: self.secret}
            )
            answer = connection.getresponse()
        except OSError, http.client.HTTPException:
            return pages.server_error(environ, start_response, "503")  # its process is restarting
        start_response(
            f"{answer.status} {answer.reason}",
            [(name, value) for name, value in answer.getheaders() if name.lower() not in HOP],
        )

        def stream():
            try:
                while chunk := answer.read(CHUNK):
                    yield chunk
            finally:
                connection.close()

        return stream()


class FromMain:
    """A site's process: requests from the main server (with the key) get the flags it decided, and
    ``/_home/preview`` (the card's preview) and ``/_home/find`` (the search over every site); every other request
    goes through ``public`` as usual."""

    def __init__(self, public, portal, apps: list[App], secret: str):
        self.public, self.portal, self.secret = public, portal, secret
        self.apps = apps
        #: The address of the picture the list shows with the card, by language: kept ready (homepage/warm.py).
        self.shown: dict[str, str] = {}

    def __call__(self, environ, start_response):
        given = environ.pop("HTTP_" + KEY_HEADER.upper().replace("-", "_"), "")
        flags = environ.pop("HTTP_" + FLAGS_HEADER.upper().replace("-", "_"), "")
        if not given or not hmac.compare_digest(given.encode(), self.secret.encode()):
            return self.public(environ, start_response)
        if environ.get("PATH_INFO") == "/_home/preview":
            return self._preview(environ, start_response)
        if environ.get("PATH_INFO") == "/_home/find":
            return self._find(environ, start_response)
        if environ.get("PATH_INFO") == "/_home/ops":  # the main server checked the maintenance token
            asked = ops.asked(environ.get("QUERY_STRING", ""))
            body = ops.report(with_memory=asked["memory"], profile_seconds=asked["profile"], with_diag=False)
            start_response("200 OK", [("Content-Type", "application/json"), ("Content-Length", str(len(body)))])
            return [body]
        if flags:
            visitor, owner, account = [*flags.split(","), "", ""][:3]
            environ = dict(
                environ, **{"wsgi.url_scheme": "https", VISITOR_KEY: visitor == "1", OWNER_KEY: owner == "1"}
            )
            if account:
                environ[ACCOUNT_KEY] = lambda: account
        return self.portal(environ, start_response)

    def _preview(self, environ, start_response):
        lang = dict(item.split("=", 1) for item in environ.get("QUERY_STRING", "").split("&") if "=" in item).get(
            "lang", "ja"
        )
        return self._json(start_response, self.preview(lang))

    def preview(self, lang: str) -> dict:
        """What the site has now, for its card on the list."""
        for app in self.apps:
            if app.preview is not None:
                try:
                    found = app.preview(lang)
                except TypeError:
                    found = app.preview()
                except Exception:  # a preview never breaks the list
                    return {}
                if isinstance(found, dict) and found.get("image"):
                    self.shown[lang] = f"{app.mount}{found['image']}"
                return found
        return {}

    def _find(self, environ, start_response):
        asked = dict(parse_qsl(environ.get("QUERY_STRING", "")))
        found: list = []
        for app in self.apps:
            if app.find is not None:
                try:
                    found = list(app.find(asked.get("q", ""), asked.get("lang", "ja")))
                except Exception:  # one site's search never breaks the page
                    found = []
                break
        return self._json(start_response, found)

    @staticmethod
    def _json(start_response, value):
        body = json.dumps(value, ensure_ascii=False, default=list).encode("utf-8")
        start_response("200 OK", [("Content-Type", "application/json"), ("Content-Length", str(len(body)))])
        return [body]
