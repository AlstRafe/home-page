"""Home Page: the front page of this PC's sites. "/" lists them; each site lives under its own path.

What the page lists comes from ``sites.toml`` in the Home Page folder. Edits to it, and to the
page's HTML and CSS, show on the next request, without restarting the server.

A site is either a folder of static files (``folder = ...`` in sites.toml, served by
``homepage.static.StaticFiles``) or a Python web app (``python = ...``, ``entry = ...``) that the
server (homepage.server) loads at its start and hands over as an ``App``. ``python -m homepage``
serves the folder sites alone (and, with ``--demo``, a stand-in News Site), for trying out a change.

Every page is shown in the visitor's language (homepage.i18n: Japanese, Korean, British English,
Traditional Chinese); sites.toml's texts are Japanese, with ``[ko]``, ``[en-GB]``, ``[zh-TW]`` tables
(and ``[site.ko]`` ... under a ``[[site]]``) for the other languages.

Besides the index the portal answers ``/search`` (every site's content in one page, homepage/find.py; with
``site=``, a card's search box, on to that site's own search),
``/version.json`` (which commit of each site is live), ``/portal.webmanifest`` (the list as an app on a
phone's home screen) and its own files (FILES).
"""

from __future__ import annotations

import difflib
import html
import inspect
import json
import math
import re
import threading
import time
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, quote

from homepage import appbuild, crawlers, find, health, i18n, notes, ops, status, survey, web
from homepage import changes as release
from homepage.pages import PAPER, THEME_HASH, THEME_SCRIPT, not_found, page_links, send, stencil, theme_button
from homepage.phrases import mark
from homepage.pictures import Pictures
from homepage.previews import Previews
from homepage.static import StaticFiles
from homepage.status import JST
from homepage.web import PACKAGE

__all__ = [
    "CONFIG",
    "JST",
    "MOUNT",
    "OWNER_KEY",
    "PACKAGE",
    "THEME_HASH",
    "THEME_SCRIPT",
    "VISITOR_KEY",
    "App",
    "Portal",
    "Site",
    "StaticFiles",
    "build",
    "site_folder",
]

HOME = PACKAGE.parent
CONFIG = HOME / "sites.toml"
MOUNT = re.compile(r"/[a-z0-9][a-z0-9-]*")
#: A card's search address in its site (``search = "/search?q={q}"``): printable ASCII, the words go in {q}.
SEARCH = re.compile(r"/[!#$%&'()*+,\-./0-9:;=?@A-Z\[\]_a-z{}~]*")
#: What a language table may say (sites.toml ``[ko]`` and so on, and ``[site.ko]`` under a site).
PAGE_TEXTS = ("title", "headline", "lead", "about")
SITE_TEXTS = (
    "name",
    "subtitle",
    "description",
    "app_description",
    "open",
    "search_hint",
    "called",
    "links",
    "owner_links",
)
#: What a site's bay on the list looks like (sites.toml ``bay``, floor.css): a front page, a terminal, a match
#: broadcast, a tape label, or plain.
BAYS = ("plain", "paper", "console", "arena", "label")
#: Files of this package served as they are: address -> (file, type).
FILES = {
    # The index asks for it at its version (?v=); sent gzipped to browsers that take it.
    "/portal.css": ("portal.css", "text/css; charset=utf-8"),
    # The list's own: the bays, the name in stencil letters (Big Shoulders Stencil, OFL) and today's tasks
    "/floor.css": ("floor.css", "text/css; charset=utf-8"),
    "/ownerpage.css": ("ownerpage.css", "text/css; charset=utf-8"),
    "/floor.js": ("floor.js", "text/javascript; charset=utf-8"),
    "/fonts/stencil.woff2": ("fonts/stencil.woff2", "font/woff2"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
    # The icon a phone puts on its home screen (iPhones also ask for it at this address by themselves).
    "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
    # The picture shown with a link to the list (LINE, X, Slack, KakaoTalk ...): 1200 x 630.
    "/og.png": ("og.png", "image/png"),
    # The app icons of the manifest (Android): plain, and with room around it for any mask shape.
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
    "/icon-maskable.png": ("icon-maskable.png", "image/png"),
    # 診断のまとめ（/survey, homepage/survey.py）
    **{f"/{name}": (name, "text/javascript; charset=utf-8") for name in survey.SCRIPTS},
    f"/{survey.STYLE}": (survey.STYLE, "text/css; charset=utf-8"),
}
#: The portal's own addresses: no site may be mounted over them (/owner: 持ち主のログイン, homepage.owner).
OWN = (
    "/",
    *FILES,
    "/robots.txt",
    "/owner",
    "/search",
    "/changes",
    "/changes.atom",
    "/changes.json",
    "/app",
    "/app/latest",
    "/hangar",
    "/status",
    "/status.json",
    "/version.json",
    "/portal.webmanifest",
    "/_ops",
    "/_ops/backup",
    "/sitemap.xml",
    # 全サイト共通の部品（homepage/common.py）: 設定ページ、横断検索のサイト一覧、通知
    "/settings",
    "/survey",
    # アカウント（homepage/accountpages.py。/owner そのものは homepage.server.Public）
    "/account",
    "/account/data.json",
    "/_account/sync",
    "/owner/users",
    "/owner/log",
    "/_common/sites.json",
    "/_common/find.json",
    "/_common/now.json",
    "/push/key",
    "/push/subscribe",
    "/push/unsubscribe",
    "/push/test",
)
ACCOUNT_PATHS = tuple(path for path in OWN if "account" in path or path.startswith("/owner/"))
#: Set by the server (homepage.server.Public) in the WSGI environ of a request under a public name:
#: VISITOR_KEY True for a visitor's, OWNER_KEY True for the owner's signed-in device. No request can
#: set them, unlike a header; the sites read them (News Site's public.py).
VISITOR_KEY = "homepage.visitor"
OWNER_KEY = "homepage.owner"
#: The same way, for a site that keeps something of each person (VAL Tracker's stars for skins): called, it says the
#: number of the account this device is signed in to, "" for none (homepage.accounts.Who). An account changes nothing of
#: what a visitor may do. Keep a keyed hash of the number, not the number.
ACCOUNT_KEY = "homepage.account"
#: Only in the PC app (homepage.desktop.Served): a WSGI application that takes a request to the public server, with this
#: window's account. For what a site keeps of everyone together (VAL Tracker's stars and crosshairs): a copy inside the
#: app would be one that nobody else sees.
PUBLIC_KEY = "homepage.public"
#: How often sites.toml is looked at (it is re-read only when it changed).
CHECK_SECONDS = 1.0
#: How long a Python site's preview is shown before it is made again (in the background).
PREVIEW_SECONDS = 60.0
#: ...and when a site did not answer, until it is asked again.
PREVIEW_AGAIN_SECONDS = 5.0
#: How often the server makes them again when nobody comes (Portal.warm), so that no visitor sees one much older.
PREVIEW_ROUND_SECONDS = 600.0
#: The server keeps the list as it was sent (Portal._front) for this long, and never sends an older one than the second.
FRONT_SECONDS, FRONT_OLDEST_SECONDS = 10.0, 120.0
#: ...for at most this many kinds of visitor (language, owner or not, name).
FRONTS = 64
#: How many lines of the sites' release notes (changes.json, homepage/notes.py) the opening shows
CHANGES_SHOWN = 5
#: ...and at most this many of them from one site, so that one busy site does not fill the box.
CHANGES_PER_SITE = 1


@dataclass
class App:
    """A site the server provides: the WSGI ``app`` at ``mount``, listed with these texts unless
    sites.toml says otherwise. ``preview(lang)`` (or ``preview()``) returns what the site has now:
    ``{"title": str, "note": str, "items": [(text, path relative to the site)]}`` (title: the heading
    over the items, "新着" when left out; note: how fresh they are). ``disallow``: paths under the
    mount crawlers should not call. ``legacy``: this site also answers the addresses it had before
    the portal: unknown GET paths are redirected under its mount, paths starting with one of these
    prefixes (and requests that are not GET/HEAD) go to it unchanged. ``version()``: what the
    site's code is now; the server restarts into new code when it changes. ``ready(seconds)``: waits at most
    that long until the site has made what its first visitors ask for (before it takes over from the version
    that runs: homepage/handover.py). ``folder``: where its code is (its git commit is the version
    /version.json and the owner's box show)."""

    key: str
    mount: str
    app: Callable
    name: str
    subtitle: str = ""
    description: str = ""
    preview: Callable | None = None
    #: ``find(words, lang)``: what the site has for these words, [(title, path in the site, a few words)] (homepage/find.py).
    find: Callable | None = None
    disallow: tuple = ()
    legacy: tuple | None = None
    version: Callable | None = None
    ready: Callable | None = None
    folder: Path | None = None
    #: () -> (commit, when): the commit live now, when the site runs in a process of its own (split.Remote).
    commit: Callable | None = None


@dataclass
class Site:
    """One entry of the list, as sites.toml (and the server's App) define it."""

    mount: str
    name: str
    app: Callable
    subtitle: str = ""
    description: str = ""
    #: What it is inside the PC app, where that differs (Y2 Converter takes YouTube links there).
    app_description: str = ""
    #: The name of its repository on GitHub (sites.toml ``repo``).
    repo: str = ""
    #: What its bay on the list looks like (BAYS).
    bay: str = "plain"
    #: Its picture (PNG, 180×180) for the menu of the list's icon on a home screen: a path in the site.
    icon: str = ""
    open_label: str = ""
    listed: bool = True
    public: bool = True
    preview: Callable | None = None
    files: StaticFiles | None = None
    #: The card's search box: an address in the site with {q} for the words, and the box's hint.
    search: str = ""
    search_hint: str = ""
    #: The search over every site (homepage/find.py): what this site has for some words, the form of the words
    #: it takes as they are (a Riot ID, a YouTube link), and whether its search box takes no others.
    find: Callable | None = None
    takes: re.Pattern | None = None
    takes_only: bool = False
    #: Other words people look for the site by, commas between them ("ニュース, 新聞").
    called: str = ""
    #: The card's shortcuts: (text, path in the site), and the pages only the owner has (homepage/ownerpage.py).
    links: tuple = ()
    owner_links: tuple = ()
    #: lang -> {"name": ..., "subtitle": ..., "description": ..., "tags": (...), "open": ..., ...} from sites.toml.
    texts: dict = field(default_factory=dict)
    #: Seconds a preview is shown before it is made again (0: made for every request).
    keep: float = 0.0
    #: The previews as last made, over a restart (homepage/previews.py): with them no visitor waits for a site.
    saved: Previews | None = field(default=None, repr=False, compare=False)
    #: The folder of the site's code (a git clone on the VM), for its version.
    folder: Path | None = None
    _kept: dict = field(default_factory=dict, repr=False, compare=False)
    _making: set = field(default_factory=set, repr=False, compare=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def say(self, lang: str, key: str):
        """This site's ``key`` in ``lang``: sites.toml's translation, else its Japanese."""
        default = {
            "name": self.name,
            "subtitle": self.subtitle,
            "description": self.description,
            "app_description": self.app_description,
            "open": self.open_label,
            "search_hint": self.search_hint,
            "called": self.called,
        }[key]
        return self.texts.get(lang, {}).get(key, default)

    def shortcuts(self, lang: str, key: str = "links") -> list[tuple[str, str]]:
        """The card's shortcuts in ``lang`` (sites.toml ``[site.ko] links`` names them in the same order), or the
        owner's (``owner_links``)."""
        links = getattr(self, key)
        names = self.texts.get(lang, {}).get(key) or [text for text, _ in links]
        return [(name, path) for name, (_, path) in zip(names, links)]

    def now(self, lang: str = i18n.DEFAULT) -> dict:
        """The site's preview, or {} when it has none or it failed (the index never fails because of it).

        With ``keep`` (a Python site's preview reads its database), a preview is made once and shown
        for that many seconds; after that the next visitor still gets it at once while a new one is
        made in the background, so the index never waits for it again. With ``saved``, it does not wait
        for the first one either: it shows the one from before the restart."""
        if not self.preview:
            return {}
        if not self.keep:
            return self._make(lang)
        before = self._before(lang)
        if before is None:
            return self._make(lang)
        if self._due(lang):
            threading.Thread(target=self._make, args=(lang,), name=f"preview {self.mount} {lang}", daemon=True).start()
        return before

    def prepare(self, lang: str) -> None:
        """Makes the preview now, unless there is a fresh one or it is being made."""
        if self.preview and self.keep and self._due(lang):
            self._make(lang)

    def _before(self, lang: str) -> dict | None:
        """The preview there is: the one made last, or ``saved`` ({} without one); None when it has to be waited for."""
        if lang not in self._kept and self.saved:
            self._kept.setdefault(lang, (-math.inf, _clean_preview(self.saved.get(self.mount, lang))))
        return self._kept[lang][1] if lang in self._kept else None

    def _due(self, lang: str) -> bool:
        """Whether a new preview has to be made; the caller that gets True makes it (``_make``)."""
        with self._lock:
            kept = self._kept.get(lang)
            if lang in self._making or (kept and time.monotonic() - kept[0] < self.keep):
                return False
            self._making.add(lang)
            return True

    def _make(self, lang: str) -> dict:
        try:
            made = self.preview(lang) if _takes_an_argument(self.preview) else self.preview()  # type: ignore[misc]
            value, at = _clean_preview(made), time.monotonic()
        except Exception:  # a site's preview never breaks the index: another try soon
            value, at = {}, time.monotonic() - self.keep + PREVIEW_AGAIN_SECONDS
        if self.keep:
            if not (value.get("items") or value.get("image")):
                # No answer, or nothing yet (VAL Tracker counts for minutes after a restart): what it had before
                value = self._before(lang) or value
            elif self.saved:
                self.saved.put(self.mount, lang, value)
            self._kept[lang] = (at, value)
            with self._lock:
                self._making.discard(lang)
        return value

    def updated(self) -> datetime | None:
        return self.files.newest() if self.files else None


class Portal:
    """WSGI: "/" is the index, ``/<site>/...`` goes to that site."""

    def __init__(
        self,
        apps=(),
        allowed_hosts=None,
        visitor_hosts=None,
        config: Path = CONFIG,
        notes=(),
        previews=None,
        desktop=False,
        code="",
    ):
        self.apps = {item.key: item for item in apps}
        #: The list inside the PC app (homepage/desktop.py): without what only a browser or the server's owner has use
        #: for, with the app's own words where they differ.
        self.desktop = desktop
        #: Where the sites' code is ("https://github.com/<owner>/"), for a build without the clones' .git.
        self.code = code
        #: The Python sites' previews over a restart (homepage/previews.py), or None: the first visitor waits for them.
        self.previews: Previews | None = previews
        #: The visitors' accounts (homepage.accounts.Store), or None: this server keeps none (a site's own process,
        #: the PC app). Set by the server.
        self.accounts = None
        #: Each Python site's robots.txt rules (full paths), kept for crawlers (homepage/crawlers.py).
        self.disallow = {item.mount: [item.mount + part for part in item.disallow] for item in apps if item.disallow}
        #: What the server could not do at its start (a Python site that failed to load), for the owner.
        self.notes = list(notes)
        #: callable(host) -> bool for the portal's own pages and the folder sites, or None for any.
        self.allowed_hosts = allowed_hosts
        #: callable(host) -> bool: names the public reaches (テスト公開). Visitors see neither the
        #: owner's notes nor the sites marked ``public = false``.
        self.visitor_hosts = visitor_hosts
        self.config = Path(config)
        #: Notes the deploy scripts leave for the owner (``*.txt``): on the VM, the deploy key a repository
        #: that cannot be cloned yet needs on GitHub (setup.sh), so it can be done from a phone.
        self.owner_notes = self.config.parent / "instance" / "owner-notes"
        #: What runs: when, the Home Page commit and the Python sites' (they change only with a restart).
        self.started = datetime.now(JST)
        self.commit = status.git_head(HOME)
        self.app_commits = {item.mount: status.git_head(item.folder) for item in apps if item.folder}
        self.live_commits = {item.mount: item.commit for item in apps if item.commit}
        #: Seconds the list is sent as it was last made (0: made for every request); the server sets it.
        self.front_seconds = 0.0
        self._fronts: dict[tuple, tuple[float, tuple, bytes]] = {}
        self._front_looked: tuple[float, tuple] = (-math.inf, ())
        #: The Python sites' pictures, sent again from memory (homepage/pictures.py), or None; the server sets it.
        self.pictures: Pictures | None = None
        #: callable() -> bool, set by the server: new Home Page code is waiting for its restart.
        self.restart_pending: Callable[[], bool] | None = None
        self._lock = threading.Lock()
        self._checked = 0.0
        self._stamp: tuple | None = None  # None: not read yet
        self.settings: dict = {}
        #: lang -> the page's texts in that language (sites.toml [ko] ...).
        self.page_texts: dict = {}
        self.sites: list[Site] = []
        self.problems: list[str] = []
        self.refresh()

    # -- sites.toml ---------------------------------------------------------------------------

    def refresh(self) -> None:
        """Re-read sites.toml when it changed. A broken file keeps the last good list (the owner sees why)."""
        now = time.monotonic()
        if self._stamp is not None and now - self._checked < CHECK_SECONDS:
            return
        with self._lock:
            self._checked = now
            stamp = web.stamp(self.config)
            if stamp == self._stamp:
                return
            first = self._stamp is None
            self._stamp = stamp
            try:
                data = tomllib.loads(self.config.read_text(encoding="utf-8")) if stamp else {}
            except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
                self.problems = [
                    *self.notes,
                    f"sites.toml を読めませんでした（{exc}）。直すまでは前の内容で表示しています。",
                ]
                if first:
                    self.settings, self.sites = {}, self._sites({})[0]
                return
            self.settings = data
            self.sites, self.problems = self._sites(data)
            try:
                self.page_texts = _translations(data, PAGE_TEXTS)
            except ValueError as exc:
                self.page_texts = {}
                self.problems.insert(0, f"sites.toml の言語の表: {exc}")
            self.problems[:0] = self.notes
            if not stamp:
                self.problems.insert(0, f"{self.config} がありません。サーバーが用意するサイトだけを表示しています。")

    def warm(self, every: float | None = None) -> threading.Thread:
        """Makes the Python sites' previews in every language in the background, one after the other, so that
        the first visitors after the server starts do not wait for them; and again ``every`` so many seconds:
        a visitor gets the kept one, and on a quiet night the last visit was hours ago."""

        def run() -> None:
            while True:
                for site in list(self.sites):
                    for lang in i18n.LANGS:
                        site.prepare(lang)
                if every is None:
                    return
                time.sleep(every)

        thread = threading.Thread(target=run, name="preview warm-up", daemon=True)
        thread.start()
        return thread

    def _sites(self, data: dict) -> tuple[list[Site], list[str]]:
        sites: list[Site] = []
        problems: list[str] = []
        used: set[str] = set()
        entries = data.get("site", [])
        if not isinstance(entries, list):
            entries, problems = [], ["[[site]] の書き方が違います。"]
        for number, entry in enumerate(entries, 1):
            try:
                site = self._site(entry)
            except ValueError as exc:
                problems.append(f"{number} 番目のサイト: {exc}")
                continue
            if site is None:
                continue
            if site.mount in used or site.mount in OWN or any(site.mount.startswith(m + "/") for m in used):
                problems.append(f"{number} 番目のサイト: {site.mount} はほかと重なっています。")
                continue
            used.add(site.mount)
            sites.append(site)
        for item in self.apps.values():  # an app sites.toml does not mention is still served (and listed)
            if item.mount not in used:
                used.add(item.mount)
                sites.append(
                    Site(
                        item.mount,
                        item.name,
                        item.app,
                        item.subtitle,
                        item.description,
                        preview=item.preview,
                        find=item.find,
                        keep=PREVIEW_SECONDS,
                        saved=self.previews,
                        folder=item.folder,
                    )
                )
        return sites, problems

    def _site(self, entry) -> Site | None:
        if not isinstance(entry, dict):
            raise ValueError("書き方が違います。")
        text = {
            key: _text(entry, key)
            for key in (
                "name",
                "subtitle",
                "description",
                "app_description",
                "open",
                "preview",
                "search",
                "search_hint",
                "called",
                "find",
                "takes",
            )
        }
        bay = _text(entry, "bay") or "plain"
        if bay not in BAYS:
            raise ValueError(f"bay は {' / '.join(BAYS)} のどれかです。")
        icon = _text(entry, "icon")
        if icon and not (ALIAS.fullmatch(icon) and icon.endswith(".png")):
            raise ValueError('icon はサイトの中の PNG（180×180）です（例: "/apple-touch-icon.png"）。')
        if text["search"] and (not SEARCH.fullmatch(text["search"]) or text["search"].count("{q}") != 1):
            raise ValueError('search はサイトの中のアドレスで、言葉の入る {q} を 1 つ含みます（例: "/search?q={q}"）。')
        try:
            takes = re.compile(text["takes"]) if text["takes"] else None
        except re.error as exc:
            raise ValueError(f"takes は正規表現です（{exc}）。") from exc
        links = {key: _links(entry.get(key, []), key) for key in ("links", "owner_links")}
        texts = _translations(entry, SITE_TEXTS)
        for lang, said in texts.items():
            for key, pairs in links.items():
                if key in said and len(said[key]) != len(pairs):
                    raise ValueError(
                        f"[{lang}] の {key} は、{key} と同じ数の名前を同じ順に並べます（{len(pairs)} 個）。"
                    )
        common = {
            "bay": bay,
            "icon": icon,
            "open_label": text["open"],
            "app_description": text["app_description"],
            "repo": _text(entry, "repo"),
            "listed": _flag(entry, "listed"),
            "public": _flag(entry, "public"),
            "search": text["search"],
            "search_hint": text["search_hint"],
            "takes": takes,
            "takes_only": _flag(entry, "takes_only", False),
            "called": text["called"],
            **links,
            "texts": texts,
        }
        if "app" in entry or "python" in entry:
            item = self.apps.get(_text(entry, "app") or _text(entry, "mount"))
            if item is None:  # not loaded (the server's note says why) or not provided (python -m homepage)
                return None
            return Site(
                item.mount,
                text["name"] or item.name,
                item.app,
                text["subtitle"] or item.subtitle,
                text["description"] or item.description,
                preview=item.preview,
                find=item.find,
                keep=PREVIEW_SECONDS,
                saved=self.previews,
                folder=item.folder or (site_folder(self.config.parent, entry) if self.desktop else None),
                **common,
            )
        mount, folder = _text(entry, "mount"), _text(entry, "folder")
        if not MOUNT.fullmatch(mount):
            raise ValueError("mount は /infra のような、/ と英小文字・数字・ハイフンの名前です。")
        if not folder:
            raise ValueError("folder（配信するフォルダ）か app がありません。")
        if mount in {item.mount for item in self.apps.values()}:
            raise ValueError(f"{mount} はサーバーが用意するサイトが使っています。")
        if not text["name"]:
            raise ValueError("name（表示名）がありません。")
        root = site_folder(self.config.parent, entry, "folder")
        if not (root / "index.html").is_file():
            raise ValueError(f"{root} に index.html がありません（このPCにないサイトは表示しません）。")
        inside = {}
        for name, example in (("preview", "portal.json"), ("find", "find.json")):
            if not text[name]:
                continue
            inside[name] = (root / text[name]).resolve()
            if inside[name].suffix.lower() != ".json" or not inside[name].is_relative_to(root):
                raise ValueError(f'{name} はそのフォルダの中の .json ファイルです（例: "{example}"）。')
        preview = found = None
        if "preview" in inside:
            preview = lambda lang: _preview_file(inside["preview"], lang)
        if "find" in inside:
            found = lambda asked, lang: find.in_file(inside["find"], asked, lang)
        aliases = entry.get("aliases", {})
        if not isinstance(aliases, dict) or not all(
            isinstance(value, str) and ALIAS.fullmatch(key) and ALIAS_TARGET.fullmatch(value)
            for key, value in aliases.items()
        ):
            raise ValueError('aliases は {"/changes" = "/#/changes"} の形です（どちらもサイトの中のアドレス）。')
        files = StaticFiles(root, self.allowed_hosts, home_link=_text(entry, "home_link") != "own", aliases=aliases)
        return Site(
            mount,
            text["name"],
            files,
            text["subtitle"],
            text["description"],
            files=files,
            preview=preview,
            find=found,
            folder=root,
            **common,
        )

    # -- requests -----------------------------------------------------------------------------

    def __call__(self, environ, start_response):
        self.refresh()
        path = environ.get("PATH_INFO", "") or "/"
        method = environ.get("REQUEST_METHOD", "GET")
        visitor = self._visitor(environ)
        outer = environ.get("SCRIPT_NAME", "")
        asked = i18n.asked(environ)
        if asked and i18n.SUBSCRIBED.search(path):  # a feed or a calendar: in that language, nothing remembered
            environ, asked = i18n.speaking(environ, asked[0]), None
        tongue = crawlers.language(environ)
        if tongue:
            environ = dict(environ, HTTP_ACCEPT_LANGUAGE=tongue)
        if asked:  # ?lang=ko on any address: remembered for every site, and the same address without it
            return web.redirect(
                start_response,
                outer + path,
                dict(environ, QUERY_STRING=asked[1]),
                [i18n.set_cookie(asked[0], environ.get("wsgi.url_scheme") == "https")],
            )
        for site in self.sites:
            if path == site.mount or path.startswith(site.mount + "/"):
                if visitor and not site.public:
                    return not_found(environ, start_response)
                if path == site.mount:
                    return web.redirect(start_response, outer + site.mount + "/", environ)
                client = crawlers.kind(environ.get("HTTP_USER_AGENT", ""))
                if crawlers.blocked(dict(environ, SCRIPT_NAME=outer), self.disallow.get(site.mount), client):
                    return web.plain(start_response, "403 Forbidden", b"Disallowed for crawlers by /robots.txt\n")
                environ = dict(
                    environ,
                    SCRIPT_NAME=outer + site.mount,
                    PATH_INFO=path[len(site.mount) :],
                    **{
                        "homepage.home": outer + "/",
                        "homepage.site": site.say(i18n.chosen(environ), "name"),
                        "homepage.title": self._title(environ),
                        # crawler / preview / script / person: a site can spare a crawler its costly work
                        "homepage.client": client,
                    },
                )
                if self.pictures is not None and site.files is None:
                    return self.pictures.answer(site.app, environ, start_response)
                return site.app(environ, start_response)
        if path.startswith("/push/") and path in OWN:
            if self.allowed_hosts is not None and not self.allowed_hosts(environ.get("HTTP_HOST", "")):
                return web.plain(start_response, "400 Bad Request", b"Bad Request")
            from homepage import common

            return common.push_route(self, environ, start_response, path, visitor)
        if path in ACCOUNT_PATHS:  # アカウントと、owner の利用者管理・履歴
            from homepage import accountpages

            if self.allowed_hosts is not None and not self.allowed_hosts(environ.get("HTTP_HOST", "")):
                return web.plain(start_response, "400 Bad Request", b"Bad Request")
            return accountpages.route(self, environ, start_response, path, visitor)
        if path in ("/_corelab/sync", "/_corelab/runs"):  # CoreLab's sync codes and solution numbers
            from homepage import corelab

            if self.allowed_hosts is not None and not self.allowed_hosts(environ.get("HTTP_HOST", "")):
                return web.plain(start_response, "400 Bad Request", b"Bad Request")
            return corelab.route(environ, start_response, path)
        if path in OWN or path.startswith(("/app/shots/", "/hangar/")):
            return self._own(environ, start_response, path, method, visitor)
        legacy = next((item for item in self.apps.values() if item.legacy is not None), None)
        if legacy is not None:
            if path.startswith(legacy.legacy) or method not in ("GET", "HEAD"):
                return legacy.app(environ, start_response)
            # Only an address that site still knows: a typo on the list's own address gets the list's 404
            # (not that site's "article not found" with its way back to its articles).
            if not self._knows(legacy, environ, path):
                return self._missing(environ, start_response, visitor)
            # Not permanent: a browser keeps a permanent redirect for good, so an address that is
            # unknown today (a typo, or a site added later) would keep going to News Site.
            return web.redirect(start_response, outer + legacy.mount + path, environ)
        return self._missing(environ, start_response, visitor)

    def _missing(self, environ, start_response, visitor: bool):
        """The list's own 404, with the way to each site the visitor may see, and first the addresses that look
        like the one asked for (a typo: /vall/ → VAL Tracker, /chnages → 更新履歴; the rest of the path kept)."""
        lang = i18n.chosen(environ)
        outer = environ.get("SCRIPT_NAME", "")
        shown = self._shown(visitor)
        others = [(site.say(lang, "name"), f"{outer}{site.mount}/") for site in shown]
        return not_found(
            dict(environ, **{"homepage.title": self._title(environ)}),
            start_response,
            others=others,
            similar=self._similar(environ.get("PATH_INFO", ""), shown, lang, outer),
            find=find.form(outer + "/", lang),
        )

    def _similar(self, path: str, shown: list[Site], lang: str, outer: str) -> list[tuple[str, str]]:
        """(name, address) of at most 3 addresses close to ``path``: a site whose mount is close to its first
        part (the rest kept, so /vall/p/x → /val/p/x), and the list's own pages close to the whole of it."""
        first, _, rest = web.wsgi_text(path).lower().lstrip("/").partition("/")
        mounts = {site.mount.lstrip("/"): site for site in shown}
        found: list[tuple[str, str]] = []
        for name in difflib.get_close_matches(first, list(mounts), n=2, cutoff=0.6):
            site = mounts[name]
            found.append((site.say(lang, "name"), f"{outer}/{name}/{rest}"))
        pages = {
            "changes": release.TITLE.get(lang, release.TITLE["ja"]),
            "status": i18n.text(lang, "稼働状況"),
            "app": i18n.text(lang, "PC アプリ"),
            "survey": i18n.text(lang, "診断のまとめ"),
        }
        for name in difflib.get_close_matches(web.wsgi_text(path).lower().strip("/"), list(pages), n=1, cutoff=0.6):
            found.append((pages[name], f"{outer}/{name}"))
        return found[:3]

    @staticmethod
    def _knows(app: App, environ, path: str) -> bool:
        """Whether ``app`` has a page at ``path`` under its mount (asked with HEAD; anything but a 404 counts,
        and so does a site that cannot be asked: the old way, the redirect, then stays)."""
        seen = {}

        def start_response(status, headers, exc_info=None):
            seen["status"] = status
            return lambda data: None

        asked = dict(
            environ,
            REQUEST_METHOD="HEAD",
            SCRIPT_NAME=environ.get("SCRIPT_NAME", "") + app.mount,
            PATH_INFO=path,
            HTTP_ACCEPT="*/*",
        )
        try:
            body = app.app(asked, start_response)
            try:
                for _ in body:
                    pass
            finally:
                close = getattr(body, "close", None)
                if close:
                    close()
        except Exception:  # a broken site keeps the old redirect
            return True
        return not str(seen.get("status", "")).startswith("404")

    def _own(self, environ, start_response, path: str, method: str, visitor: bool):
        """The portal's own addresses (OWN)."""
        if self.allowed_hosts is not None and not self.allowed_hosts(environ.get("HTTP_HOST", "")):
            return web.plain(start_response, "400 Bad Request", b"Bad Request")
        if method not in ("GET", "HEAD"):
            return web.plain(start_response, "405 Method Not Allowed", b"Method Not Allowed")
        outer = environ.get("SCRIPT_NAME", "")
        if path == "/owner":  # the owner's own names need no login (the server answers it under the public ones)
            return web.redirect(start_response, outer + "/", dict(environ, QUERY_STRING=""))
        if path in FILES:
            name, kind = FILES[path]
            stamp = web.stamp(PACKAGE / name)
            current = environ.get("QUERY_STRING", "") == f"v={web.version(PACKAGE / name)}"
            return send(
                start_response,
                kind,
                web.read(PACKAGE / name),
                web.IMMUTABLE if current or kind == "font/woff2" else "public, max-age=86400",
                environ=environ if kind.startswith("text/") else None,  # the pictures are compressed already
                file=(PACKAGE / name, stamp),
            )
        if path == "/robots.txt":
            origin = f"{environ.get('wsgi.url_scheme', 'http')}://{environ.get('HTTP_HOST', 'localhost')}{outer}"
            return send(
                start_response, "text/plain; charset=utf-8", self.robots(origin).encode(), "public, max-age=86400"
            )
        if path == "/sitemap.xml":
            body = self.sitemap(environ, visitor).encode()
            return send(start_response, "application/xml", body, "public, max-age=3600", environ=environ)
        if path == "/search":
            return self._search(environ, start_response, visitor)
        if path == "/_ops":  # 保守用（homepage/ops.py）。合言葉が無ければほかと同じ 404
            if not ops.allowed(environ):
                return not_found(environ, start_response)
            asked = ops.asked(environ.get("QUERY_STRING", ""))
            if asked["site"]:  # that site's own process (homepage/split.py) measures itself
                return self._site_ops(environ, start_response, asked["site"])
            body = ops.report(with_memory=asked["memory"], profile_seconds=asked["profile"])
            return send(start_response, "application/json", body, "no-store")
        if path == "/_ops/backup":  # 別リージョンへのバックアップ（deploy/backup.py, offsite-backup.yml）
            if not ops.allowed(environ) or not ops.OFFSITE.is_file():
                return not_found(environ, start_response)
            body = ops.OFFSITE.read_bytes()
            start_response(
                "200 OK",
                [
                    ("Content-Type", "application/octet-stream"),
                    ("Content-Length", str(len(body))),
                    ("Cache-Control", "no-store"),
                    ("Last-Modified", web.http_date(ops.OFFSITE.stat().st_mtime_ns)),
                    *web.SECURITY_HEADERS,
                ],
            )
            return [body]
        if path == "/changes":
            body = notes.page(environ, self._sources(visitor), self._name(environ)).encode("utf-8")
            return send(start_response, "text/html; charset=utf-8", body, "no-cache", vary=True, environ=environ)
        if path == "/changes.atom":
            body = notes.feed(environ, self._sources(visitor), self._name(environ))
            return send(start_response, "application/atom+xml", body, "public, max-age=600", vary=True, environ=environ)
        if path == "/changes.json":  # the PC app's update notice lists what changed since its build
            found = [
                {"day": line["day"].isoformat(), "kind": line["kind"], "pr": line["pr"], **line["texts"]}
                for line in notes.gather(self._sources(visitor))
            ]
            body = json.dumps({"changes": found}, ensure_ascii=False).encode()
            return send(start_response, "application/json", body, "public, max-age=300")
        if path == "/app":  # the PC app's download page (Y2 Converter converts only there)
            from homepage import apppage

            body = apppage.page(environ, self._name(environ), appbuild.latest(wait=False)).encode("utf-8")
            return send(start_response, "text/html; charset=utf-8", body, "no-cache", vary=True, environ=environ)
        if path.startswith("/app/shots/"):  # the download page's pictures (homepage/shots/, desktop/shots.py)
            from homepage import apppage

            name = path.removeprefix("/app/shots/")
            body = apppage.shot_file(name)
            if body is None:
                return not_found(environ, start_response)
            current = environ.get("QUERY_STRING", "") == f"v={apppage.shot_version(name)}"
            kind = "image/avif" if name.endswith(".avif") else "image/webp"
            return send(start_response, kind, body, web.IMMUTABLE if current else "public, max-age=86400")
        if path == "/hangar" or path.startswith("/hangar/"):  # アプリの中だけのページ: ここでは開き方を案内する
            return web.found(start_response, f"{environ.get('SCRIPT_NAME', '')}/app#app-settings")
        if path == "/app/latest":  # the PC app's build on its release (homepage/appbuild.py)
            body = json.dumps(appbuild.latest()).encode()
            return send(start_response, "application/json", body, "public, max-age=300")
        if path == "/settings":
            from homepage import common

            body = common.settings_page(self, environ, visitor, self._name(environ)).encode("utf-8")
            return send(start_response, "text/html; charset=utf-8", body, "no-cache", vary=True, environ=environ)
        if path == "/survey":  # 診断のまとめ（homepage/survey.py）
            body = survey.page(self, environ, visitor, self._name(environ)).encode("utf-8")
            return send(
                start_response,
                "text/html; charset=utf-8",
                body,
                "no-cache",
                vary=True,
                environ=environ,
                scripts=True,
            )
        if path == "/_common/find.json":  # 横断検索の中身（homepage/find.py）
            asked = find.words(environ)
            lang = i18n.chosen(environ)
            body = find.as_json(find.gather(self._shown(visitor), asked, lang), asked, lang)
            return send(start_response, "application/json", body, "private, max-age=60", vary=True, environ=environ)
        if (
            path == "/_common/now.json"
        ):  # 各サイトの今（一覧の欄と同じもの）。PC アプリの一覧が聞く（homepage/desktop.py Far）
            lang = i18n.chosen(environ)
            sites = {site.mount: site.now(lang) for site in self._shown(visitor) if site.files is None}
            body = json.dumps({"sites": sites}, ensure_ascii=False).encode()
            return send(start_response, "application/json", body, "private, max-age=60", vary=True, environ=environ)
        if path == "/_common/sites.json":
            from homepage import common

            body = json.dumps(common.sites_json(self, environ, visitor), ensure_ascii=False).encode()
            return send(start_response, "application/json", body, "no-cache", vary=True, environ=environ)
        if path == "/status":
            body = health.page(environ, self._health_rows(environ, visitor), self._name(environ)).encode("utf-8")
            return send(start_response, "text/html; charset=utf-8", body, "no-cache", vary=True, environ=environ)
        if path == "/status.json":
            body = json.dumps(health.report(self._health_rows(environ, visitor)), ensure_ascii=False, indent=1).encode()
            return send(start_response, "application/json", body, "no-store")
        if path == "/version.json":
            body = json.dumps(self.versions(visitor), ensure_ascii=False, indent=1).encode()
            return send(start_response, "application/json", body, "no-store")
        if path == "/portal.webmanifest":
            body = json.dumps(self.manifest(environ), ensure_ascii=False).encode()
            return send(start_response, "application/manifest+json", body, "no-cache", vary=True, environ=environ)
        return send(
            start_response,
            "text/html; charset=utf-8",
            self._front(environ, visitor),
            "no-cache",
            vary=True,
            environ=environ,
            form=True,
            scripts=True,
        )

    def _site_ops(self, environ, start_response, mount: str):
        """``/_ops?site=/val``: the answer of that site's process, or 404 for a site in this process."""
        remote = next((site.app for site in self.sites if site.mount == mount and hasattr(site.app, "ops")), None)
        if remote is None:
            return not_found(environ, start_response)
        try:
            body = remote.ops(environ.get("QUERY_STRING", ""))
        except (OSError, ValueError) as exc:
            body = json.dumps({"site_error": f"{type(exc).__name__}: {exc}"}).encode()
        return send(start_response, "application/json", body, "no-store")

    def _search(self, environ, start_response, visitor: bool):
        """The search over every site (``/search?q=...``, homepage/find.py). With ``site`` (a card's search box:
        ``/search?site=/val&q=...``) on to that site's own search with the words, its top without them. The way
        works without a script, and also to a page's ``#...`` (CoreLab)."""
        asked = dict(parse_qsl(web.wsgi_text(environ.get("QUERY_STRING", ""))))
        if "site" not in asked:
            from homepage import common

            shown, lang, outer = self._shown(visitor), i18n.chosen(environ), environ.get("SCRIPT_NAME", "")
            own = [*common.own_pages(lang, outer, self.desktop), *common.site_pages(shown, lang, outer)]
            body = find.page(environ, shown, own, self._name(environ)).encode("utf-8")
            return send(
                start_response,
                "text/html; charset=utf-8",
                body,
                "private, no-cache",  # private: the service worker keeps no page of somebody's words
                vary=True,
                environ=environ,
                form=True,
            )
        site = next(
            (
                item
                for item in self.sites
                if item.mount == asked["site"] and item.search and (item.public or not visitor)
            ),
            None,
        )
        if site is None:
            return not_found(environ, start_response)
        words = find.words(environ)
        target = environ.get("SCRIPT_NAME", "") + site.mount
        target += site.search.replace("{q}", quote(words, safe="")) if words else "/"
        return web.found(start_response, target, [("Cache-Control", "no-store")])

    def _shown(self, visitor: bool) -> list[Site]:
        """The sites on the list, as this visitor sees it."""
        return [site for site in self.sites if site.listed and (site.public or not visitor)]

    def _visitor(self, environ) -> bool:
        if VISITOR_KEY in environ:  # the server said (a public name, and whether the owner signed in there)
            return environ[VISITOR_KEY] is True
        return self.visitor_hosts is not None and bool(self.visitor_hosts(environ.get("HTTP_HOST", "")))

    def robots(self, origin: str = "") -> str:
        """Crawlers may read pages but not call the sites' APIs or searches, nor walk what each site disallows.
        The link-preview fetchers that keep to robots.txt (crawlers.POLITE: X, Facebook, LinkedIn, Discord) read only
        a link someone shared, so they may read everything (the others ignore the file)."""
        paths = ["/search", *(item.mount + part for item in self.apps.values() for part in item.disallow)]
        paths += [part for item in self.apps.values() for part in (item.legacy or ())]
        return (
            "".join(f"User-agent: {name}\n" for name in crawlers.POLITE)
            + "Allow: /\n\nUser-agent: *\n"
            + "".join(f"Disallow: {part}\n" for part in dict.fromkeys(paths))
            + (f"\nSitemap: {origin}/sitemap.xml\n" if origin else "")
        )

    def sitemap(self, environ, visitor: bool = True) -> str:
        """``/sitemap.xml``: the list, its own pages and each public site's front page, at the address the
        visitor used (robots.txt names it; tests/test_sitemap.py checks robots.txt lets each one be read)."""
        origin = f"{environ.get('wsgi.url_scheme', 'http')}://{environ.get('HTTP_HOST', 'localhost')}"
        outer = environ.get("SCRIPT_NAME", "")
        paths = ["/", "/survey", "/changes", "/status", "/app"]
        paths += [f"{site.mount}/" for site in self._shown(visitor)]
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + "".join(f"<url><loc>{html.escape(origin + outer + path)}</loc></url>\n" for path in paths)
            + "</urlset>\n"
        )

    def versions(self, visitor: bool = True) -> dict:
        """What is live now (``/version.json``): each site's git commit ("/" is Home Page itself), and
        when the server started. New Home Page code counts once the server restarted into it; pages,
        styles and sites.toml count at once (they are read for every request), and so do folder sites."""
        commits = {"/": self._home_commit()[0]}
        commits.update({site.mount: self._commit(site)[0] for site in self.sites if site.public or not visitor})
        return {"started": self.started.isoformat(timespec="seconds"), "versions": commits}

    def _pending(self) -> bool:
        return self.restart_pending is not None and self.restart_pending()

    def _home_commit(self, pending: bool | None = None) -> tuple[str, datetime | None]:
        """Home Page's live commit: the one on disk, unless its new code still waits for the restart."""
        return self.commit if (self._pending() if pending is None else pending) else status.git_head(HOME)

    def _commit(self, site: Site) -> tuple[str, datetime | None]:
        """A site's live commit: a Python site's since the server's start (new code needs a restart),
        a folder site's as it is on disk (its files are served as they are)."""
        if site.folder is None:
            return "", None
        if site.files is None:
            live = self.live_commits.get(site.mount)
            if live is not None:  # its own process, which restarts by itself
                commit, when = live()
                return commit, datetime.fromisoformat(when) if isinstance(when, str) else when
            return self.app_commits.get(site.mount, ("", None))
        return status.git_head(site.folder)

    def manifest(self, environ) -> dict:
        """The list as an app on a phone's home screen (Android asks for this; iPhones take apple-touch-icon), with the
        sites in the menu that opens when its icon is held. A browser asks for it without cookies unless the page's link
        says ``crossorigin="use-credentials"``; without them it would be in the default language."""
        lang = i18n.chosen(environ)
        settings = {**self.settings, **self.page_texts.get(lang, {})}
        name = self._name(environ)
        home = environ.get("SCRIPT_NAME", "") + "/"
        icon = lambda file, size, purpose: {
            "src": web.asset(file, home),
            "sizes": size,
            "type": "image/png",
            "purpose": purpose,
        }
        return {
            "name": name,
            "short_name": name,
            "description": _setting(settings, "lead", ""),
            "lang": lang,
            "id": home,
            "start_url": home,
            "scope": home,
            "display": "standalone",
            "background_color": PAPER[0],
            "theme_color": PAPER[0],
            "icons": [
                icon("icon-192.png", "192x192", "any"),
                icon("icon-512.png", "512x512", "any"),
                icon("icon-maskable.png", "512x512", "maskable"),
            ],
            "shortcuts": [
                {
                    "name": site.say(lang, "name"),
                    "description": site.say(lang, "subtitle"),
                    "url": f"{home[:-1]}{site.mount}/",
                    "icons": [
                        {"src": f"{home[:-1]}{site.mount}{path}", "sizes": "180x180", "type": "image/png"}
                        for path in (site.icon,)
                        if path
                    ],
                }
                for site in self._shown(self._visitor(environ))
            ],
        }

    # -- the page -----------------------------------------------------------------------------

    def _front(self, environ, visitor: bool) -> bytes:
        """The list as it is sent. With ``front_seconds`` it is kept for each kind of visitor: made again at once when a
        file it says something about changed (_front_stamp), and in the background when it is older than that, so that
        nobody waits for it."""
        if not self.front_seconds:
            return self.index(environ, visitor).encode("utf-8")
        said = (environ.get(name, "") for name in ("wsgi.url_scheme", "HTTP_HOST", "SCRIPT_NAME", OWNER_KEY))
        key = (i18n.chosen(environ), visitor, *said)
        stamp, now = self._front_stamp(), time.monotonic()
        at, was, body = self._fronts.get(key) or (-math.inf, None, b"")

        def make() -> bytes:
            made = self.index(environ, visitor).encode("utf-8")
            if len(self._fronts) >= FRONTS and key not in self._fronts:  # any *.ts.net name reaches the server
                self._fronts.clear()
            self._fronts[key] = (now, stamp, made)
            return made

        if was != stamp or now - at >= FRONT_OLDEST_SECONDS:
            return make()
        if now - at >= self.front_seconds:
            self._fronts[key] = (now, stamp, body)  # one visitor starts the next one, not everybody meanwhile
            threading.Thread(target=make, name="list again", daemon=True).start()
        return body

    def _front_stamp(self) -> tuple:
        """The times and sizes of the files the list is made of (its page and styles, sites.toml, each site's release
        notes) and what runs: a change of one shows in the next answer, looked at once a second."""
        now = time.monotonic()
        if now - self._front_looked[0] < CHECK_SECONDS:
            return self._front_looked[1]
        folders = [HOME, *(site.folder for site in self.sites if site.folder)]
        files = [PACKAGE / name for name in ("page.html", "portal.css", "floor.css", "floor.js", "og.png")]
        files += [self.config, *(folder / release.FILE for folder in folders)]
        commits = [self._home_commit()[0], *(self._commit(site)[0] for site in self.sites)]
        self._front_looked = (now, (*map(web.stamp, files), *commits))
        return self._front_looked[1]

    def index(self, environ, visitor: bool) -> str:
        shown = self._shown(visitor)
        lang = i18n.chosen(environ)
        settings = {**self.settings, **self.page_texts.get(lang, {})}
        title, headline = self._title(environ), self._name(environ)
        lead = _setting(settings, "lead", "")
        about = _setting(settings, "about", "")
        scheme = environ.get("wsgi.url_scheme", "http")
        host = environ.get("HTTP_HOST", "") or environ.get("SERVER_NAME", "")
        home = environ.get("SCRIPT_NAME", "") + "/"
        origin = f"{scheme}://{host}" if host else ""
        e = html.escape
        say = _sayer(lang)
        sources = self._sources(visitor)
        uptime = health.read()
        downs = {row.mount: health.down_note(row, uptime, lang, home) for row in self._health_rows(environ, visitor)}
        values = {
            "lang": lang,
            "locale": i18n.LOCALES[lang],
            "menu": i18n.menu(lang),
            "theme": theme_button(lang),
            "theme_script": THEME_SCRIPT,
            "title": e(title if headline == title else f"{headline} · {title}"),
            "wordmark": _wordmark(headline, lang),
            "brand": e(headline),
            "description": e(lead or title),
            "url": e(f"{origin}{web.url_path(home)}") if host else "",
            "image": e(f"{origin}{web.url_path(home)}og.png?v={web.version(PACKAGE / 'og.png')}") if host else "",
            "image_alt": e(f"{headline}: " + " · ".join(site.say(lang, "name") for site in shown)),
            "stencil": e(f"{home}fonts/stencil.woff2"),  # as floor.css names it: else it is fetched twice
            "css": e(web.asset("portal.css", home)),
            "css_integrity": web.integrity("portal.css"),
            "floor_css": e(web.asset("floor.css", home)),
            "floor_integrity": web.integrity("floor.css"),
            "floor_js": e(web.asset("floor.js", home)),
            "nav": page_links(lang, home),
            "to_floor": say("サイトへ移動"),
            "icon": e(f"{home}favicon.svg"),
            "touch_icon": e(web.asset("apple-touch-icon.png", home)),
            "manifest": e(f"{home}portal.webmanifest"),
            "lead": f'<p class="lead">{mark(lead, lang)}</p>' if lead else "",
            "log": self._log(shown, lang, visitor, home),
            "sites": "\n".join(
                self._bay(site, n, visitor, lang, home, downs.get(site.mount, "")) for n, site in enumerate(shown, 1)
            ),
            "survey": survey.entry(survey.surveyed(shown, visitor), lang, home, len(shown) + 1),
            "footnav": self._foot_nav(sources, lang, home),
            "feed": e(f"{home}changes.atom?{i18n.COOKIE}={lang}"),
            "feed_title": e(notes.changes.TITLE[lang]),
            "about": f"<p>{mark(about, lang)}</p>" if about else "",
            "owner": "" if visitor or self.desktop else self._owner_note(lang, environ.get(OWNER_KEY) is True),
        }
        page = web.read(PACKAGE / "page.html").decode("utf-8")
        return re.sub(r"\{\{ (\w+) \}\}", lambda m: values.get(m.group(1), ""), page)

    def _sources(self, visitor: bool) -> list[notes.Source]:
        """Whose release notes the visitor may read: Home Page's own (under its name) and every site they see."""
        there = lambda repo: self.code + repo if self.code and repo else ""  # noqa: E731
        found = [notes.Source("/", self._named, HOME, there("home-page"))]
        found += [
            notes.Source(site.mount, lambda lang, site=site: site.say(lang, "name"), site.folder, there(site.repo))
            for site in self.sites
            if site.public or not visitor
        ]
        return found

    def release_lines(self) -> list[dict]:
        """Every line of the release notes a visitor may read (the notifications, homepage/push.py). Not what changed in
        the PC app alone: these go to browsers, and the app says itself what is new in it."""
        self.refresh()
        return [line for line in notes.gather(self._sources(visitor=True)) if not line["app"]]

    def _health_rows(self, environ, visitor: bool) -> list[health.Row]:
        """The /status lines: the list itself, then every site the visitor sees, each with what serves it."""
        lang = i18n.chosen(environ)
        home = environ.get("SCRIPT_NAME", "") + "/"
        commit, when = self._home_commit()
        sources = {source.mount: source for source in self._sources(visitor)}
        rows = [health.Row("/", sources["/"].name(lang), home, health.MAIN, commit, when, sources["/"].repository)]
        for site in self.sites:
            if not (site.public or not visitor):
                continue
            commit, when = self._commit(site)
            source = sources.get(site.mount)
            own = site.mount in self.live_commits  # its own process (homepage/split.py)
            rows.append(
                health.Row(
                    site.mount,
                    site.say(lang, "name"),
                    environ.get("SCRIPT_NAME", "") + site.mount + "/",
                    health.unit_for(site.mount, own),
                    commit,
                    when,
                    source.repository if source else "",
                )
            )
        return rows

    def overview(self, environ) -> dict:
        """What the owner's page (homepage/ownerpage.py) says of the whole: ``rows`` (the lines of /status), ``pages``
        (the sites with pages of the owner's own: name, address, bay, their links), ``machine``, ``problems`` (what in
        sites.toml is wrong), ``notes`` (the deploy scripts', as HTML) and ``pending`` (new code waits)."""
        self.refresh()
        lang, outer = i18n.chosen(environ), environ.get("SCRIPT_NAME", "")
        return {
            "rows": self._health_rows(environ, visitor=False),
            "pages": [
                (
                    site.say(lang, "name"),
                    f"{outer}{site.mount}/",
                    site.bay,
                    [(text, outer + site.mount + path) for text, path in site.shortcuts(lang, "owner_links")],
                )
                for site in self.sites
                if site.owner_links
            ],
            "machine": status.machine(HOME),
            "problems": list(self.problems),
            "notes": [self._left_note(text) for text in self._left_notes()],
            "pending": self._pending(),
        }

    def _title(self, environ) -> str:
        """What the front page is, for the ways back to it: 「サイト一覧」 (sites.toml ``title``)."""
        lang = i18n.chosen(environ)
        return _setting({**self.settings, **self.page_texts.get(lang, {})}, "title", i18n.text(lang, "サイト一覧"))

    def _name(self, environ) -> str:
        """What the place is called, for a browser's tab, a pasted link and a phone's home screen."""
        return self._named(i18n.chosen(environ))

    def _named(self, lang: str) -> str:
        """「Hangar」 (sites.toml ``headline``), or the title without one. The title "サイト一覧" says little in a tab
        among others, and reads as a way back among the sites' names."""
        settings = {**self.settings, **self.page_texts.get(lang, {})}
        return _setting(settings, "headline", "") or _setting(settings, "title", i18n.text(lang, "サイト一覧"))

    def _log(self, shown: list[Site], lang: str, visitor: bool, home: str) -> str:
        """What changed lately (every site's changes.json), newest first: the day, the site and one plain line,
        then the way to all of them (/changes)."""
        e = html.escape
        rows = []
        lines = notes.gather(self._sources(visitor))
        if not self.desktop:  # what changed in the PC app alone is news inside it (all of it is on /changes)
            lines = [line for line in lines if not line["app"]]
        for line in _spread(lines):
            source = line["source"]
            target = f"{home}changes?site=/" if source.mount == "/" else f"{source.mount}/"
            where = f'<a href="{e(target)}">{e(source.name(lang))}</a>'
            rows.append(
                f'<li><time datetime="{line["day"].isoformat()}">{e(i18n.month_day(lang, line["day"]))}</time>'
                f"{where}<p>{notes.shown(notes.changes.text(line, lang), lang)}</p></li>"
            )
        if not rows:
            return ""
        return (
            f'<aside class="log" aria-labelledby="log-head"><h2 id="log-head">{_sayer(lang)("最近の変更")}</h2>'
            f'<ol>{"".join(rows)}</ol><p class="log-all"><a href="{e(home)}changes">{_sayer(lang)("すべての変更")}</a></p></aside>'
        )

    def _bay(
        self, site: Site, number: int, visitor: bool, lang: str = i18n.DEFAULT, home: str = "/", down: str = ""
    ) -> str:
        """One site's bay on the floor, in the site's own look (``bay``): its name and number, what it is in a line,
        what it has right now (or its most used pages) and its own search, so that it can be used from here."""
        e = html.escape
        say = _sayer(lang)
        anchor = _anchor(site)
        name, subtitle = site.say(lang, "name"), site.say(lang, "subtitle")
        description = (self.desktop and site.say(lang, "app_description")) or site.say(lang, "description")
        private = "" if site.public or visitor else f'<span class="private">{say("非公開（持ち主だけ）")}</span>'
        now = site.now(lang)
        note = now.get("note", "")
        updated = site.updated()
        if not note and updated:
            note = i18n.updated(lang, updated)
        rows = "".join(
            f'<li><a href="{e(site.mount + path)}">'
            + (f"<small>{e(extra)}</small>" if extra else "")
            + f"<span>{mark(text, lang)}</span></a></li>"
            for text, path, extra in now.get("items", [])
        )
        shortcuts = site.shortcuts(lang)
        links = "".join(
            f'<li><a href="{e(site.mount + path)}"><span>{mark(text, lang)}</span></a></li>' for text, path in shortcuts
        )
        if links:  # with nothing of its own to show now, the pages take that place as rows
            links = (
                f'<nav class="{"links" if rows else "now links-now"}" aria-label="{e(name)}: {say("よく使うページ")}">'
                f"<ul>{links}</ul></nav>"
            )
        body, links = ("", links) if rows else (links, "")
        if rows:
            heading = now.get("title") or i18n.text(lang, "新着")
            body = (
                f'<div class="now"><p class="now-head">{mark(heading, lang)}'
                f"{f'<span>{e(note)}</span>' if note else ''}</p><ol>{rows}</ol></div>"
            )
        picture = now.get("image", "")
        if picture:
            body = f'<img class="art" src="{e(site.mount + picture)}" alt="" decoding="async">{body}'
        find = ""
        if site.search:
            hint = _hint(site, lang)
            find = _search_form(
                home, f'<input type="hidden" name="site" value="{e(site.mount)}">', hint, f"{name}: {hint}", lang
            )
        label = site.say(lang, "open") or i18n.text(lang, "{name} を開く", name=name)
        return (
            f'<section class="bay {site.bay}" id="{anchor}" aria-labelledby="{anchor}-name">'
            f'<span class="no" aria-hidden="true">{number}</span>'
            f'<h2 id="{anchor}-name"><a href="{e(site.mount)}/">{e(name)}</a>{private}</h2>'
            + (f'<p class="desc">{mark(description or subtitle, lang)}</p>' if description or subtitle else "")
            + down  # いま答えていない（health.down_note）
            + body
            + f'<div class="use">{find}{links}<p class="go"><a class="open" href="{e(site.mount)}/">{e(label)}</a></p></div>'
            "</section>"
        )

    @staticmethod
    def _foot_nav(sources: list[notes.Source], lang: str, home: str) -> str:
        """The page's end: the release notes, their feed, and where each site's code is (its GitHub page).
        ``web-only``: the PC app hides it (homepage/shell/page.css); no feed reader can reach the app's address."""
        e = html.escape
        say = _sayer(lang)
        code = "".join(
            f'<li><a class="outlink" href="{e(source.repository)}" target="_blank" rel="noopener">{e(source.name(lang))}</a></li>'
            for source in sources
            if source.repository
        )
        code = f'<div class="code"><span>{say("ソースコード（GitHub）")}</span><ul>{code}</ul></div>' if code else ""
        return (
            f'<nav class="foot-nav" aria-label="{say("リリースノートとソースコード")}"><ul>'
            f'<li><a href="{e(home)}app">{say("PC アプリ")}</a></li>'
            f'<li><a href="{e(home)}account">{say("アカウント")}</a></li>'
            f'<li><a href="{e(home)}survey">{say("診断のまとめ")}</a></li>'
            f'<li><a href="{e(home)}changes">{e(notes.changes.TITLE[lang])}</a></li>'
            f'<li class="web-only"><a href="{e(home)}changes.atom?{i18n.COOKIE}={lang}">{say("フィード（Atom）")}</a></li>'
            f'<li><a href="{e(home)}status">{say("稼働状況")}</a></li></ul>{code}</nav>'
        )

    def _left_notes(self) -> list[str]:
        try:
            files = sorted(self.owner_notes.glob("*.txt"))[:10]
            return [item.read_text(encoding="utf-8")[:4000] for item in files]
        except OSError:
            return []

    @staticmethod
    def _left_note(text: str) -> str:
        """A note's lines: an https address as a link, a key (``ssh-...``) to copy whole, the rest as text."""
        e = html.escape
        parts = []
        for line in filter(None, (line.strip() for line in text.splitlines())):
            if line.startswith("https://") and " " not in line:
                parts.append(f'<p><a href="{e(line)}" target="_blank" rel="noreferrer">{e(line)}</a></p>')
            elif line.startswith("ssh-"):
                parts.append(f'<p><code class="copy">{e(line)}</code></p>')
            else:
                parts.append(f"<p>{e(line)}</p>")
        return f'<div class="left-note" role="status">{"".join(parts)}</div>'

    def _owner_note(self, lang: str = i18n.DEFAULT, signed_in: bool = False) -> str:
        """For the owner only (never a visitor): what in sites.toml is wrong, the deploy scripts' notes,
        what runs now (each site's commit and when it arrived, the machine), how to add a site, and on
        a device signed in under the public name (homepage.owner), the way to sign out."""
        e = html.escape
        say = _sayer(lang)
        problems = "".join(f"<li>{e(p)}</li>" for p in self.problems)
        problems = f'<ul class="problems" role="status">{problems}</ul>' if problems else ""
        problems += "".join(self._left_note(text) for text in self._left_notes())
        signed = (
            f'<p><a href="/owner">{say("持ち主のページ（全サイトの状態・利用者・操作履歴）")}</a></p>'
            if signed_in
            else ""
        )
        return (
            f'<div class="owner"><h2>{say("持ち主向け")}</h2>{problems}{self._running(lang)}{signed}'
            f"<p>{mark(i18n.text(lang, 'サイトを足すには sites.toml に [[site]] を1つ書き足します（VM へは master に push して約 1 分）。'), lang)} "
            f"{mark(i18n.text(lang, 'この欄は訪問者には表示されません。'), lang)}</p></div>"
        )

    def _running(self, lang: str) -> str:
        """The owner's view of what runs: each site's commit and when it arrived, then the machine."""
        e = html.escape
        say = _sayer(lang)
        pending = self._pending()
        rows = [("Home Page", *self._home_commit(pending))] + [
            (site.say(lang, "name"), *self._commit(site)) for site in self.sites
        ]
        lines = "".join(
            f'<tr><th scope="row">{e(name)}</th><td><code>{e(commit[:7])}</code></td>'
            f"<td>{e(i18n.moment(lang, when)) if when else ''}</td></tr>"
            for name, commit, when in rows
            if commit
        )
        machine = status.machine(HOME)
        facts = [say("起動 {when}", when=i18n.moment(lang, self.started))]
        if pending:
            facts.append(say("新しいコードで再起動待ち"))
        if "load" in machine:
            facts.append(say("負荷 {load}", load=f"{machine['load']:.2f}"))
        for key, label in (("memory", "メモリ {used} / {total}"), ("swap", "スワップ {used} / {total}")):
            if key in machine:
                used, total = machine[key]
                facts.append(say(label, used=status.size(used), total=status.size(total)))
        if "process" in machine:
            facts.append(say("このサーバー {size}", size=status.size(machine["process"])))
        if "disk" in machine:
            facts.append(say("ディスクの空き {size}", size=status.size(machine["disk"][0])))
        table = f'<table class="running"><caption>{say("動いている版")}</caption>{lines}</table>' if lines else ""
        # each fact on one line ("16 GB" never splits), a line may break between them
        return f'{table}<p class="machine">{" ".join(f"<span>{fact}</span>" for fact in facts)}</p>'


def _spread(lines: list[dict]) -> list[dict]:
    """The newest CHANGES_SHOWN lines, with at most CHANGES_PER_SITE from one site (then the rest, if few sites). Of
    one day, as on /changes, what is new comes before what is better and what is mended: the same repair on four sites
    filled the list with one sentence."""
    lines = sorted(lines, key=lambda line: (-line["day"].toordinal(), release.KINDS.index(line["kind"])))
    picked, count = [], {}
    for line in lines:
        mount = line["source"].mount
        if count.get(mount, 0) < CHANGES_PER_SITE:
            count[mount] = count.get(mount, 0) + 1
            picked.append(line)
        if len(picked) == CHANGES_SHOWN:
            return picked
    rest = [line for line in lines if not any(line is other for other in picked)]
    picked += rest[: CHANGES_SHOWN - len(picked)]
    picked.sort(key=lambda line: line["day"], reverse=True)
    return picked


def build(
    apps=(), allowed_hosts=None, visitor_hosts=None, config: Path | None = None, notes=(), previews=None, **more
) -> Portal:
    """The portal for a server: ``apps`` are the sites it provides (``App``), the rest comes from sites.toml.
    ``more``: ``desktop`` and ``code``, for the PC app (homepage/desktop.py)."""
    return Portal(apps, allowed_hosts, visitor_hosts, config or CONFIG, notes, previews, **more)


# -- helpers --------------------------------------------------------------------------------------


def _preview_file(file: Path, lang: str = i18n.DEFAULT) -> dict:
    """A folder site's preview, from the JSON file sites.toml names (read again when it changes):
    {"title": "見出し", "note": "ひとこと", "items": [["文", "/path/in/the/site"], ...]}. Any text can
    instead be {"ja": "見出し", "ko": "...", "en-GB": "...", "zh-TW": "..."} (Japanese when the language is missing)."""
    data = json.loads(web.read(file).decode("utf-8"))

    def say(value):
        return value.get(lang, value.get(i18n.DEFAULT, "")) if isinstance(value, dict) else value

    preview = _clean_preview(data, say)
    return {**preview, "items": preview["items"][:5]} if preview else {}


def _clean_preview(value, say=lambda text: text) -> dict:
    """A site's preview as the index shows it: ``title`` and ``note`` texts (or ""), ``image`` (a picture in the
    site, a path starting with /) and ``items``: a text, a path in the site (starting with /) and, if there is
    more to say, a few words set before it (a time, an outlet, a number); ``say`` picks each text's language.
    Anything else is left out, so a site that returns something odd still gets its card."""
    if not isinstance(value, dict):
        return {}

    def text(raw) -> str:
        raw = say(raw)
        return raw if isinstance(raw, str) else ""

    items, image = value.get("items"), value.get("image")
    rows = (
        [(*item, "")[:3] for item in items if isinstance(item, (list, tuple)) and len(item) in (2, 3)]
        if isinstance(items, (list, tuple))
        else []
    )
    return {
        "title": text(value.get("title")),
        "note": text(value.get("note")),
        "image": image if isinstance(image, str) and image.startswith("/") else "",
        "items": [
            (text(words), path, text(extra))
            for words, path, extra in rows
            if text(words) and isinstance(path, str) and path.startswith("/")
        ],
    }


def _links(value, key: str = "links") -> tuple:
    """sites.toml ``links``: [["文", "/サイト内のパス"], ...] as (text, path) pairs."""
    if not isinstance(value, list) or not all(
        isinstance(item, list)
        and len(item) == 2
        and all(isinstance(part, str) and part.strip() for part in item)
        and item[1].startswith("/")
        for item in value
    ):
        raise ValueError(f'{key} は [["文", "/サイト内のパス"], …] の並びです。')
    return tuple((text.strip(), path.strip()) for text, path in value)


def _translations(entry: dict, keys: tuple) -> dict:
    """sites.toml's language tables (``[ko]``, ``[site.en-GB]`` ...): lang -> {key: text} with the keys allowed."""
    found = {}
    for lang in i18n.LANGS:
        table = entry.get(lang)
        if table is None:
            continue
        if not isinstance(table, dict):
            raise ValueError(f'[{lang}] は表（[{lang}] の下に key = "…"）です。')
        texts = {}
        for key in keys:
            if key not in table:
                continue
            value = table[key]
            if key.endswith("links"):
                if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                    raise ValueError(f'[{lang}] の {key} は文字列の並び（["…", "…"]）です。')
            elif not isinstance(value, str):
                raise ValueError(f'[{lang}] の {key} は文字列（"…"）です。')
            texts[key] = value
        found[lang] = texts
    return found


def _wordmark(text: str, lang: str = i18n.DEFAULT) -> str:
    """The list's name across the whole page: a short Latin name in stencil letters, any other in plain big type."""
    if not re.fullmatch(r"[A-Za-z0-9 .&-]{2,12}", text):
        return f"<h1>{mark(text, lang)}</h1>"
    return f'<h1 class="wordmark"><span class="words">{html.escape(text)}</span>{stencil(text)}</h1>'


def _anchor(site: Site) -> str:
    """The id of a site's section (the nav jumps to it): its mount without slashes, "news" for /news."""
    word = site.mount.strip("/").replace("/", "-") or "site"
    return word if word not in ("top", "theme") else f"site-{word}"


def _hint(site: Site, lang: str) -> str:
    return site.say(lang, "search_hint") or i18n.text(lang, "{name} の中を検索", name=site.say(lang, "name"))


def _search_form(home: str, where: str, hint: str, label: str, lang: str) -> str:
    """A search box: on to the chosen site's own search through /search (``where`` names the site)."""
    e = html.escape
    say = _sayer(lang)
    return (
        f'<form class="find" action="{e(home)}search" method="get" role="search" aria-label="{e(label)}">{where}'
        f'<input type="search" name="q" placeholder="{e(hint)}" aria-label="{e(label)}" '
        f'maxlength="{find.CHARACTERS}" required autocapitalize="off" spellcheck="false" enterkeyhint="search">'
        f'<button type="submit" title="{say("検索")}"><svg viewBox="0 0 24 24" aria-hidden="true">'
        '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m15.5 15.5 5 5"/></svg>'
        f'<span class="words">{say("検索")}</span></button></form>'
    )


def _sayer(lang: str) -> Callable[..., str]:
    """``say("サイト一覧")``: a portal text in ``lang``, escaped for HTML."""
    return lambda ja, **values: html.escape(i18n.text(lang, ja, **values))


def _takes_an_argument(function) -> bool:
    try:
        return any(
            p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_POSITIONAL)
            for p in inspect.signature(function).parameters.values()
        )
    except TypeError, ValueError:
        return False


#: A folder site's alias (sites.toml ``aliases``): an address in the site, and where it goes (a path, maybe with #).
ALIAS = re.compile(r"/[a-z0-9][a-z0-9._/-]*")
ALIAS_TARGET = re.compile(r"/(?!/)[A-Za-z0-9._~/?#=&-]*")


#: The name of a site's repository on GitHub (sites.toml ``repo``): what ``git clone`` calls the folder.
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def site_folder(base: Path, entry: dict, key: str = "python") -> Path:
    """Where a ``[[site]]`` is: the folder it names, seen from ``base`` (where sites.toml is), or, when that one is
    not there, a clone under the repository's own name (``repo``) next to this repository: what a developer has
    who has just cloned them all side by side. launcher.py finds them by the same rule."""
    named = (base / str(entry.get(key, ""))).resolve()
    repo = entry.get("repo")
    if isinstance(repo, str) and REPO.fullmatch(repo) and not named.is_dir():
        clone = (base.parent / repo).resolve()
        if clone.is_dir():
            return clone
    return named


def _text(entry: dict, key: str) -> str:
    value = entry.get(key, "")
    if not isinstance(value, str):
        raise ValueError(f'{key} は文字列（"…"）です。')
    return value.strip()


def _flag(entry: dict, key: str, otherwise: bool = True) -> bool:
    value = entry.get(key, otherwise)
    if not isinstance(value, bool):
        raise ValueError(f"{key} は true か false です。")
    return value


def _setting(settings: dict, key: str, default: str) -> str:
    value = settings.get(key, default)
    return value.strip() if isinstance(value, str) else default
