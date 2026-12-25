"""The pages visitors open first, kept ready: the server opens them itself, as a browser does.

Right after its start it opens them in every language, with their scripts and styles in both encodings, so that the
first visitor does not pay for imports, templates, caches and compression. After that it opens the tops again every
minute: a small site's last visitor was hours ago, and what a page needs was put away to the disk meanwhile (on the VM
the list then took 0.3 s instead of 0.02, 2026-12-25). The pictures on them are opened with them, which leaves them in
memory (homepage/pictures.py): from the disk, a page's twenty took longer than the page.

It calls the app itself, not over the network: no request is counted, and no listener is needed. So a new version does
all of the first round before it takes over from the one that runs (homepage/handover.py).
"""

from __future__ import annotations

import gzip
import html
import io
import re
import sys
import threading
import time
from collections.abc import Callable, Iterable
from urllib.parse import urljoin

from homepage import OWNER_KEY, VISITOR_KEY, i18n, web

#: How long after the start (the listener is up by then), and how often after that.
DELAY, EVERY = 3.0, 60.0
#: Every so many rounds, the other languages too.
ALL_LANGUAGES = 10
AGENT = "sites-warmup"  # homepage/ops.py OWN_AGENTS
#: What browsers send: Chrome, Edge and Firefox, then Safari.
ENCODINGS = ("gzip, deflate, br, zstd", "gzip, deflate, br")
#: What a page loads under an address that names its content: kept by browsers for a year, compressed once here.
ASSET = re.compile(rb'(?:src|href)="([^"\s]+(?:\?v=[^"\s]+|/_bundle/[^"\s]+|(?<=_bundle/)[^"\s]+))"')
TEXT = (".css", ".js", ".svg", ".json")
PICTURE = re.compile(rb'<img\b[^>]*?\ssrc="(/[^"\s]+)"')
#: How many pictures one round opens, and how long it takes over them, at most: one that its site has yet to make (it
#: usually has it: News Site's collector, VAL Tracker's media) costs up to a second.
PICTURES, PICTURE_SECONDS = 80, 10.0


class Warmer:
    """``app``: what Public hands its requests to (homepage/server.py), ``host``: the name visitors use ("" for none),
    ``tops``: the pages kept ready, ``others``: opened at the start only, ``own(path)``: whether this process answers it,
    ``shown()``: the addresses of this process's pictures on another one's pages (a site's on the list).
    Only the list is opened as the owner too: a site may ask others for something when the owner comes (VAL Tracker)."""

    def __init__(
        self,
        app,
        host: str,
        tops: list[str],
        others=(),
        own: Callable[[str], bool] = lambda path: True,
        shown: Callable[[], Iterable[str]] = lambda: (),
    ):
        self.app, self.host, self.tops, self.others, self.own = app, host, list(tops), list(others), own
        self.shown = shown
        self._assets: set[str] = set()
        #: The pictures on the pages of this round, in their order.
        self._pictures: dict[str, None] = {}
        #: Pages that raised or answered 5xx, and what they said first.
        self._failed: dict[str, str] = {}

    def open(self, address: str, lang: str = i18n.DEFAULT, encoding: str = "", owner: bool = False):
        """(status, headers, body) of ``address`` as a visitor's browser asks for it, or the signed-in owner's."""
        path, _, query = address.partition("?")
        environ = {
            "REQUEST_METHOD": "GET",
            "SCRIPT_NAME": "",
            "PATH_INFO": path,
            "QUERY_STRING": query,
            "SERVER_NAME": self.host or "localhost",
            "SERVER_PORT": "443" if self.host else "80",
            "SERVER_PROTOCOL": "HTTP/1.1",
            "REMOTE_ADDR": "127.0.0.1",
            "HTTP_HOST": self.host or "localhost",
            "HTTP_USER_AGENT": AGENT,
            "HTTP_ACCEPT": "text/html,application/xhtml+xml,*/*;q=0.8" if "." not in path else "*/*",
            "HTTP_ACCEPT_LANGUAGE": lang,
            "HTTP_ACCEPT_ENCODING": encoding,
            "wsgi.version": (1, 0),
            "wsgi.url_scheme": "https" if self.host else "http",
            "wsgi.input": io.BytesIO(),
            "wsgi.errors": sys.stderr,
            "wsgi.multithread": True,
            "wsgi.multiprocess": False,
            "wsgi.run_once": False,
        }
        if self.host:
            environ.update({VISITOR_KEY: not owner, OWNER_KEY: owner})
        seen: dict = {}

        def start_response(status, headers, exc_info=None):
            seen["status"], seen["headers"] = int(status[:3]), {name.lower(): value for name, value in headers}
            return lambda data: None

        answer = self.app(environ, start_response)
        try:
            body = b"".join(answer)
        finally:
            close = getattr(answer, "close", None)
            if close:
                close()
        return seen["status"], seen["headers"], body

    def page(self, path: str, lang: str = i18n.DEFAULT, encoding: str = ENCODINGS[0], owner: bool = False) -> None:
        """Opens a page, and what it loads that was not opened yet; then rests as long as that took, for whoever
        asks for a page meanwhile."""
        began = time.monotonic()
        try:
            status, headers, body = self.open(path, lang, encoding, owner)
            if status >= 500:
                self._failed.setdefault(path, f"HTTP {status}")
            if status == 200 and "text/html" in headers.get("content-type", ""):
                self._load(path, _plain(body, headers.get("content-encoding", "")))
        except Exception as exc:  # what fails for a visitor too is the watchdog's business: said once
            if path not in self._failed:
                self._failed[path] = repr(exc)
                print(f"ウォームアップで {path} を開けませんでした: {exc!r}", file=sys.stderr, flush=True)
        time.sleep(min(time.monotonic() - began, 1.0))

    def _load(self, path: str, body: bytes) -> None:
        named = {urljoin(path, html.unescape(name.decode("latin-1"))) for name in ASSET.findall(body)}
        for address in sorted(named - self._assets):
            if address.startswith("/") and self.own(address):
                text = address.partition("?")[0].endswith(TEXT)
                for encoding in ENCODINGS if text else ENCODINGS[:1]:
                    self.open(address, encoding=encoding)
        self._assets |= named
        self._pictures |= dict.fromkeys(html.unescape(name.decode("latin-1")) for name in PICTURE.findall(body))

    def pictures(self) -> None:
        """Opens the pictures of this round's pages, with a rest after each as after a page."""
        until = time.monotonic() + PICTURE_SECONDS
        for address in [a for a in {**self._pictures, **dict.fromkeys(self.shown())} if self.own(a)][:PICTURES]:
            began = time.monotonic()
            if began >= until:
                return
            try:
                self.open(address)
            except Exception:  # a visitor's browser shows the page without it
                pass
            time.sleep(min(time.monotonic() - began, 1.0))

    def first(self) -> list[str]:
        """Everything once, in every language; the pages that failed."""
        began = time.monotonic()
        for path in [*self.tops, *self.others]:
            for lang in i18n.LANGS:
                self.page(path, lang)
        self.again()
        count, seconds = len(self.tops) + len(self.others), time.monotonic() - began
        print(f"ウォームアップ: {count} ページ × {len(i18n.LANGS)} 言語（{seconds:.1f} 秒）", flush=True)
        return list(self._failed)

    def again(self, everything: bool = False) -> None:
        """The tops once more, and their pictures."""
        self._pictures = {}
        for path in self.tops:
            for encoding in ENCODINGS:
                self.page(path, encoding=encoding)
                if path == "/" and self.host:
                    self.page(path, encoding=encoding, owner=True)
            for lang in i18n.LANGS if everything else ():
                self.page(path, lang)
        self.pictures()

    def start(
        self, ready: Callable[[], None] | None = None, first: bool = True, delay: float = DELAY, every: float = EVERY
    ):
        """In the background. ``first``: with the first round, and ``ready`` is called after it; False when it was done
        before the start (a server that takes over from another: homepage/handover.py)."""

        def run() -> None:
            if first:
                time.sleep(delay)
                self.first()
                if ready is not None:
                    ready()
            rounds = 0
            while True:
                time.sleep(every)
                rounds += 1
                self.again(everything=rounds % ALL_LANGUAGES == 0)

        thread = threading.Thread(target=run, name="warm-up", daemon=True)
        thread.start()
        return thread


def _plain(body: bytes, encoding: str) -> bytes:
    if encoding == "zstd":
        return web.zstd.decompress(body)
    return gzip.decompress(body) if encoding == "gzip" else body
