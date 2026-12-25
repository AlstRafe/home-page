"""Hangar: every site in one Windows app (Hangar.exe, built by .github/workflows/desktop.yml from desktop/Hangar.py).

The owner's decision (2026-12-15): YouTube refuses the VM (and Cloudflare WARP) as a bot, so Y2 Converter
converts on each person's own PC and line, inside one app that also holds the other sites. The app is the
site list (this package) on 127.0.0.1 in an app window, with:

- VAL Tracker at /val, signed in through this PC's Riot Client as in its own app (valtracker.desktop: the
  window, the priorities that leave the CPU and GPU to VALORANT, one copy at a time, the update button). The
  shell is VAL Tracker's: ``valtracker.desktop.adopt`` gives it this app's name, data folder and release.
- Y2 Converter at /y2: converts here, for the PC's owner (no visitor limits), files in the app's data folder.
  Its ffmpeg and yt-dlp run as children of the app, so they too give way to a game (below-normal priority).
- CoreLab at /infra: the same files as the site (the build puts the Infra Game folder next to sites.toml).
- NewsBridge at /news: the public site (its collector and article store live on the VM), relayed through the
  app (``Relayed``), so the window stays on the app: its language, the way back to the site list, Back.

Data: %LOCALAPPDATA%\\Hangar (HANGAR_HOME elsewhere): VAL Tracker in ``val``, Y2 Converter's files in ``y2``.
"""

from __future__ import annotations

import gzip
import http.client
import json
import os
import re
import shutil
import sys
import threading
from http.cookies import SimpleCookie
from pathlib import Path

from homepage import App, build, i18n, web

NAME = "Hangar"
#: The public site: where the app asks for its newest build and release notes, and where NewsBridge is.
PUBLIC = "https://haruxera.duckdns.org"
REPOSITORY = "https://github.com/AlstRafe/home-page"
#: The GitHub release every master build replaces (desktop.yml).
RELEASE = "app"
ASSET = f"{REPOSITORY}/releases/download/{RELEASE}/Hangar-windows.zip"
#: 差分更新の一覧（desktop.yml が appbuild.py --packs で作る。valtracker/update.py の delta）。
MANIFEST = f"{REPOSITORY}/releases/download/{RELEASE}/Hangar-files.json"
PAGE = f"{REPOSITORY}/releases/tag/{RELEASE}"
#: What the build's --check asks (path, status, Host): every site answers here, nothing answers another name.
CHECKS = (
    ("/", 200, None),
    ("/val/", 200, None),
    ("/val/live/state", 200, None),
    ("/val/settings", 200, None),
    ("/y2/", 200, None),
    ("/y2/api/health", 200, None),
    ("/infra/", 200, None),
    ("/hangar/", 200, None),
    ("/hangar/mini", 200, None),
    ("/hangar/api/state", 200, None),
    ("/", 403, "rebound.example"),
)


def bundle() -> Path | None:
    """The built app's files (PyInstaller), or None when run from the clones."""
    found = getattr(sys, "_MEIPASS", None)
    return Path(found) if found else None


def config() -> Path:
    """sites.toml: next to this package in a clone, in the app's bundle (``Home Page/sites.toml``) when built."""
    built = bundle()
    if built:
        return built / "Home Page" / "sites.toml"
    return Path(__file__).resolve().parent.parent / "sites.toml"


def _own_folders() -> None:
    """In the build every package sits at the top of the bundle, where each repository would read its own
    changes.json from the same place. The build puts them in folders named as the clones (desktop.yml), and the
    release notes are read there: Home Page's and Y2 Converter's here, VAL Tracker's at the top (its own app's
    place, which its shell reads)."""
    built = bundle()
    if not built:
        return
    from y2conv import web as y2_web

    import homepage

    homepage.HOME = built / "Home Page"
    y2_web.ROOT = built / "y2-converter"


#: Request headers the relay passes on (the window's own; never the app's other cookies or its Host).
PASSED = (
    "HTTP_ACCEPT",
    "HTTP_ACCEPT_LANGUAGE",
    "HTTP_ACCEPT_ENCODING",
    "HTTP_USER_AGENT",
    "CONTENT_TYPE",
    "HTTP_IF_NONE_MATCH",
    "HTTP_IF_MODIFIED_SINCE",
    "HTTP_RANGE",
    "HTTP_X_CSRF_TOKEN",
    "HTTP_SEC_FETCH_SITE",
)
#: The cookies that go to NewsBridge: the language, NewsBridge's own session (its scripts' POSTs need it), the reader's
#: time zone (``newsbridge-zone``) and what the reader chose there (``newsbridge-topics``, ``-sections``, ``-mute``).
#: VAL Tracker's (``val_session``, ``tz``) stay here.
COOKIES = re.compile(rf"{i18n.COOKIE}|session|newsbridge-[a-z-]+")
#: Answer headers that belong to one connection or to the public name, not to the app's window.
DROPPED = {"connection", "keep-alive", "transfer-encoding", "strict-transport-security", "alt-svc", "set-cookie"}
OFFLINE = {
    "ja": (
        "NewsBridge を開けません",
        "NewsBridge はインターネットの上の公開サイトから読みます。回線を確かめて、もう一度開いてください。",
        "もう一度",
        "サイト一覧",
    ),
    "ko": (
        "NewsBridge를 열 수 없습니다",
        "NewsBridge는 인터넷의 공개 사이트에서 읽어 옵니다. 연결을 확인하고 다시 열어 주세요.",
        "다시 시도",
        "사이트 목록",
    ),
    "en-GB": (
        "NewsBridge can't be opened",
        "NewsBridge is read from the public site on the internet. Check your connection and open it again.",
        "Try again",
        "Site list",
    ),
    "zh-TW": (
        "無法開啟 NewsBridge",
        "NewsBridge 從網際網路上的公開網站讀取。請確認連線後再開啟一次。",
        "再試一次",
        "網站列表",
    ),
}


class Relayed:
    """A site that lives only on the public server (NewsBridge), served through the app: the window asks the app,
    the app asks the public site over one kept-alive connection per thread. Its links are under its mount, so the
    reader stays in the app (the site list, Back, the language chosen here). Only NewsBridge's own cookies travel;
    cookies it sets come back for this address. When the internet is away, a page says so in the reader's language."""

    def __init__(self, base: str, timeout: float = 20):
        scheme, _, rest = base.rstrip("/").partition("://")
        self.host = rest
        self.secure = scheme == "https"
        self.timeout = timeout
        self.local = threading.local()

    def _connection(self, fresh: bool = False) -> http.client.HTTPConnection:
        kept = getattr(self.local, "connection", None)
        if kept is None or fresh:
            if kept is not None:
                kept.close()
            kind = http.client.HTTPSConnection if self.secure else http.client.HTTPConnection
            kept = self.local.connection = kind(self.host, timeout=self.timeout)
        return kept

    def _ask(self, method: str, target: str, body: bytes, headers: dict) -> http.client.HTTPResponse:
        for attempt in (0, 1):  # a kept connection the server has closed fails once: ask again on a new one
            connection = self._connection(fresh=attempt == 1)
            try:
                connection.request(method, target, body=body or None, headers=headers)
                return connection.getresponse()
            except http.client.HTTPException, OSError:
                connection.close()
                self.local.connection = None
                if attempt:
                    raise
        raise OSError("unreachable")

    def __call__(self, environ, start_response):
        path = environ.get("SCRIPT_NAME", "") + (environ.get("PATH_INFO", "") or "/")
        query = environ.get("QUERY_STRING", "")
        target = path + (f"?{query}" if query else "")
        headers = {
            key[5:].replace("_", "-").title() if key.startswith("HTTP_") else "Content-Type": environ[key]
            for key in PASSED
            if environ.get(key)
        }
        jar = SimpleCookie()
        try:
            jar.load(environ.get("HTTP_COOKIE", ""))
        except Exception:  # a cookie the parser refuses: NewsBridge's own come along without it
            jar = SimpleCookie()
        kept = "; ".join(f"{name}={one.coded_value}" for name, one in jar.items() if COOKIES.fullmatch(name))
        if kept:
            headers["Cookie"] = kept
        headers["Host"] = self.host
        headers["Accept-Encoding"] = "gzip"  # ページはアプリが手を入れる（Shell）ので、開ける形で
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        body = environ["wsgi.input"].read(length) if length > 0 else b""
        method = environ.get("REQUEST_METHOD", "GET")
        try:
            answer = self._ask(method, target, body, headers)
            content = answer.read()
        except http.client.HTTPException, OSError:
            return self._offline(environ, start_response)
        opened = answer.getheader("Content-Encoding", "") == "gzip" and "html" in answer.getheader("Content-Type", "")
        if opened:
            try:
                content = gzip.decompress(content)
            except OSError, EOFError:
                return self._offline(environ, start_response)
        out = []
        for name, value in answer.getheaders():
            low = name.lower()
            if low in DROPPED or (opened and low in ("content-encoding", "content-length")):
                continue
            if low == "location":
                value = self._local(value)
            out.append((name, value))
        for value in answer.headers.get_all("Set-Cookie") or ():
            out.append(("Set-Cookie", self._cookie(value)))
        if opened:
            out.append(("Content-Length", str(len(content))))
        start_response(f"{answer.status} {answer.reason}", out)
        return [] if method == "HEAD" else [content]

    def _local(self, location: str) -> str:
        """A redirect to the public name stays in the app."""
        for scheme in ("https://", "http://"):
            if location.startswith(scheme + self.host):
                return location[len(scheme + self.host) :] or "/"
        return location

    @staticmethod
    def _cookie(value: str) -> str:
        """A cookie for the public name, for this address instead: no Domain, and not only over https."""
        parts = value.split(";")
        own = [part for part in parts if part.strip().lower().partition("=")[0] not in ("domain", "secure")]
        return ";".join(own)

    def _offline(self, environ, start_response):
        lang = i18n.chosen(environ)
        title, words, again, home = OFFLINE.get(lang, OFFLINE["ja"])
        from html import escape

        here = escape(environ.get("SCRIPT_NAME", "") + (environ.get("PATH_INFO", "") or "/"))
        page = (
            f'<!doctype html><html lang="{lang}"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f"<title>{title}</title><style>body{{font:16px/1.7 system-ui,sans-serif;max-width:36rem;margin:12vh auto;"
            f"padding:0 1.5rem;color:#141614;background:#b9beba}}a{{color:inherit}}@media(prefers-color-scheme:dark){{"
            f"body{{color:#dfe3df;background:#191c1b}}}}</style><h1>{title}</h1><p>{words}</p>"
            f'<p><a href="{here}">{again}</a> · <a href="/">{home}</a></p></html>'
        ).encode()
        start_response(
            "502 Bad Gateway",
            [
                ("Content-Type", "text/html; charset=utf-8"),
                ("Cache-Control", "no-store"),
                ("Content-Length", str(len(page))),
            ],
        )
        return [page]


#: What Hangar adds to every page (Shell): its files, and the sites in the order of Alt+1..5.
SHELL = Path(__file__).resolve().parent / "shell"
SHELL_FILES = {
    "/hangar/shell.js": ("hangar.js", "text/javascript"),
    "/hangar/shell.css": ("hangar.css", "text/css"),
    "/hangar/settings.js": ("settings.js", "text/javascript"),
    "/hangar/settings.css": ("settings.css", "text/css"),
}
SHELL_SITES = (
    ("/", None),
    ("/val/", "VAL Tracker"),
    ("/y2/", "Y2 Converter"),
    ("/infra/", "CoreLab"),
    ("/news/", "NewsBridge"),
)
SHELL_WORDS = {
    "ja": {
        "home": "サイト一覧",
        "palette": "サイトへ移動",
        "update": "新しいバージョンがあります。ここから更新できます ›",
        "settings": "PC アプリの設定",
        "bookmarked": "ブックマークしました（Ctrl+K で開けます）",
        "problems": "{n} 件の確認に問題があります。PC アプリの設定で見られます ›",
    },
    "ko": {
        "home": "사이트 목록",
        "palette": "사이트로 이동",
        "update": "새 버전이 있습니다. 여기에서 업데이트할 수 있습니다 ›",
        "settings": "PC 앱 설정",
        "bookmarked": "북마크했습니다(Ctrl+K로 열 수 있습니다)",
        "problems": "확인 {n}건에 문제가 있습니다. PC 앱 설정에서 볼 수 있습니다 ›",
    },
    "en-GB": {
        "home": "Site list",
        "palette": "Go to a site",
        "update": "A new version is ready. Update it here ›",
        "settings": "PC app settings",
        "bookmarked": "Bookmarked (open it with Ctrl+K)",
        "problems": "{n} checks found a problem. See them in the PC app settings ›",
    },
    "zh-TW": {
        "home": "網站列表",
        "palette": "前往網站",
        "update": "有新版本。可以在這裡更新 ›",
        "settings": "PC 應用程式設定",
        "bookmarked": "已加入書籤（按 Ctrl+K 開啟）",
        "problems": "有 {n} 項檢查發現問題。可在 PC 應用程式設定中查看 ›",
    },
}
#: Where the update button is (VAL Tracker's settings show it at the top).
UPDATE_PAGE = "/val/settings"


#: 公開サーバーがどのページにも足す共通の部品のタグ（homepage/common.py の tags()）。
COMMON_TAGS = re.compile(rb'<link rel="stylesheet" href="/_common/[^"]*">|<script src="/_common/[^"]*"[^>]*></script>')


def _csp_with_self(policy: str) -> str:
    """The page's CSP, with the app's own files allowed for scripts and styles (Hangar's shell)."""
    parts = []
    for part in policy.split(";"):
        words = part.split()
        if words and words[0] in ("script-src", "style-src") and "'self'" not in words:
            words.insert(1, "'self'")
        parts.append(" ".join(words))
    return "; ".join(part for part in parts if part)


class Served:
    """What the shell serves (valtracker.desktop.serve wraps ``wsgi_app``): the portal with every site, and on every
    page of every site the app's own keys, site switcher and update strip (homepage/shell). On 127.0.0.1 nothing is
    compressed (the pages are opened to add that), except what the relay brings from the internet."""

    def __init__(self, wsgi, val=None, hangar=None):
        self.portal = wsgi
        self.val = val
        self.hangar = hangar  # homepage.hangar.Hangar: /hangar/ の下
        self.wsgi_app = self._serve

    def __call__(self, environ, start_response):
        return self.wsgi_app(environ, start_response)

    def _serve(self, environ, start_response):
        path = environ.get("PATH_INFO", "")
        if path in SHELL_FILES:
            name, kind = SHELL_FILES[path]
            body = (SHELL / name).read_bytes()
            start_response(
                "200 OK",
                [
                    ("Content-Type", f"{kind}; charset=utf-8"),
                    ("Cache-Control", "no-cache"),
                    ("Content-Length", str(len(body))),
                ],
            )
            return [body]
        if path == "/settings":  # ブラウザ用の設定（部品の /_common/ はアプリに無い）。アプリの設定は /hangar/
            return web.found(start_response, "/hangar/")
        if path == "/account":  # アカウントは公開サイトのもの（このアプリの記録はこの PC の中）
            return web.found(start_response, PUBLIC + "/account")
        environ.pop("HTTP_ACCEPT_ENCODING", None)
        site = self.portal
        if self.hangar is not None and (path == "/hangar" or path.startswith("/hangar/")):
            environ["SCRIPT_NAME"], environ["PATH_INFO"] = "/hangar", path[len("/hangar") :] or "/"
            site = self.hangar
        seen: dict = {}

        def held(status, headers, exc_info=None):
            seen["status"], seen["headers"], seen["exc"] = status, list(headers), exc_info
            return lambda data: seen.setdefault("written", []).append(data)

        answer = site(environ, held)
        headers = seen.get("headers", [])
        kind = next((value for name, value in headers if name.lower() == "content-type"), "")
        packed = any(name.lower() == "content-encoding" for name, _ in headers)
        if "text/html" not in kind or packed or environ.get("REQUEST_METHOD") == "HEAD":
            start_response(seen["status"], headers, seen.get("exc"))
            return answer
        try:
            body = b"".join(seen.get("written", [])) + b"".join(answer)
        finally:
            close = getattr(answer, "close", None)
            if close:
                close()
        body = COMMON_TAGS.sub(b"", body)  # 中継した NewsBridge に公開サーバーが足した部品。ここには無く 404 になる
        body = body.replace(b"</head>", self._tags(environ).encode() + b"</head>", 1)
        out = []
        for name, value in headers:
            low = name.lower()
            if low == "content-length":
                continue
            if low == "content-security-policy":
                value = _csp_with_self(value)
            out.append((name, value))
        out.append(("Content-Length", str(len(body))))
        start_response(seen["status"], out, seen.get("exc"))
        return [body]

    def _tags(self, environ) -> str:
        from html import escape

        lang = i18n.chosen(environ)
        words = SHELL_WORDS.get(lang, SHELL_WORDS["ja"])
        sites = [{"path": path, "name": name or words["home"]} for path, name in SHELL_SITES]
        config = getattr(self.val, "config", None) or {}
        update = UPDATE_PAGE if config.get("VAL_UPDATE") else ""
        marks = self.hangar.store.bookmarks() if self.hangar is not None else []
        problems = self.hangar.problems() if self.hangar is not None else 0
        return (
            '<link rel="stylesheet" href="/hangar/shell.css">'
            f'<script src="/hangar/shell.js" defer data-sites="{escape(json.dumps(sites, ensure_ascii=False))}"'
            f' data-words="{escape(json.dumps(words, ensure_ascii=False))}" data-update="{escape(update)}"'
            f' data-bookmarks="{escape(json.dumps(marks, ensure_ascii=False))}" data-problems="{problems}"></script>'
        )


def y2_done(job, notify=None, lang=None) -> str:
    """Y2 Converter finished a conversion: a Windows notification (only while the owner is in another program and
    never over the game: valtracker.tray). Selecting it brings the window back on Y2 Converter."""
    from valtracker import desktop as shell
    from y2conv import i18n as y2_i18n

    ok = job.status == "done"
    words = y2_i18n.text(lang or shell.dialog_lang(), "変換が終わりました" if ok else "変換できませんでした")
    name = job.file.name if ok and job.file is not None else job.title
    if notify is not None:
        return notify(words, name or "Y2 Converter", "/y2/")
    return shell.notify(words, name or "Y2 Converter", "/y2/", kind="y2")


def pick_folder(start: str) -> str | None:
    """Y2 Converter's 「保存先を変える」: Windows' folder picker in the app's window (valtracker.desktop)."""
    from valtracker import desktop as shell

    choose = getattr(shell, "choose_folder", None)
    return choose(start) if choose is not None else None


def _game(name: str):
    """valtracker.desktop の試合中・ゲーム前面の判定（Y2 Converter の低負荷モード）。読めなければ「いいえ」。"""

    def asked() -> bool:
        from valtracker import desktop as shell

        try:
            return bool(getattr(shell, name)())
        except Exception:
            return False

    return asked


def apps(folder: Path, val) -> list[App]:
    """The sites the app runs itself, and NewsBridge as a link to the public site."""
    # Y2 Converter fetches ffmpeg and deno here at the first conversion (y2conv/tools.py), not in the download
    os.environ.setdefault("Y2CONV_TOOLS", str(folder / "y2-tools"))
    from y2conv import NAME as Y2_NAME
    from y2conv.web import create_app as y2_app

    y2 = y2_app(
        mount="/y2",
        work=folder / "y2",
        mode="pc",
        on_done=y2_done,
        pick_folder=pick_folder,
        busy=_game("busy"),  # 試合中・ゲームが前面: 次の変換と再生リストの見回りを待つ
        in_front=_game("game_in_front"),  # ゲームが前面: 変換後にフォルダーを出さない
    )
    return [
        App("/val", "/val", val, "VAL Tracker"),
        App("/y2", "/y2", y2, Y2_NAME),
        App("/news", "/news", Relayed(PUBLIC), "NewsBridge"),
    ]


#: アプリの /hangar/（compose が作る。identity の通知の選択が読む）。
HANGAR: list = []


def compose(folder: Path, val) -> Served:
    """The app's WSGI: the site list and every site, for this PC's owner only (127.0.0.1, never a visitor)."""
    from valtracker import desktop as shell

    from homepage.hangar import Hangar

    _own_folders()
    portal = build(apps(folder, val), allowed_hosts=None, visitor_hosts=lambda host: False, config=config())
    hangar = Hangar(folder, shell=shell, val=val, site=PUBLIC)
    HANGAR[:] = [hangar]
    hangar.first_checkup()  # 初めての起動: この PC の確認（106）
    tell_updates(val)
    return Served(portal, val, hangar)


#: 新しい版の通知を出したビルド（同じものは 1 回だけ）。
_TOLD: set = set()


def tell_updates(val, every: float = 300, notify=None) -> None:
    """新しい版が出たら（VAL Tracker のシェルが app.config["VAL_UPDATE"] に入れる）、Windows の通知を 1 回（種類 "update"）。"""
    config = getattr(val, "config", None)
    if config is None:
        return

    def run():
        from valtracker import desktop as shell

        while not shell.QUITTING.wait(every):
            found = config.get("VAL_UPDATE") or {}
            commit = found.get("commit")
            if commit and commit not in _TOLD:
                _TOLD.add(commit)
                words = SHELL_WORDS.get(shell.dialog_lang(), SHELL_WORDS["ja"])["update"].rstrip(" ›")
                (notify or shell.notify)(NAME, words, UPDATE_PAGE, kind="update")

    threading.Thread(target=run, name="tell-updates", daemon=True).start()


#: 通知領域のメニューとジャンプリストの各サイト（Alt+1..5 と同じ順）と、アプリの設定。
def pages(lang: str) -> list[tuple[str, str]]:
    words = SHELL_WORDS.get(lang, SHELL_WORDS["ja"])
    found = [(name or words["home"], path) for path, name in SHELL_SITES]
    return [*found, (words["settings"], "/hangar/")]


def allowed(kind: str) -> bool:
    """通知の種類を出してよいか（/hangar/ の選択）。"""
    return HANGAR[0].store.allowed(kind) if HANGAR else True


def identity():
    from valtracker import desktop

    return desktop.Identity(
        name=NAME,
        mutex="Local\\Hangar.Desktop",
        home_env="HANGAR_HOME",
        first_page="/",
        site=PUBLIC,
        asset=ASSET,
        top=NAME,
        exe=f"{NAME}.exe",
        page=PAGE,
        run_name=NAME,
        agent="Hangar-desktop",
        mount="/val",
        val_folder="val",
        compose=compose,
        checks=CHECKS,
        manifest=MANIFEST,
        pages=pages,
        allowed=allowed,
    )


def carry_over(target: Path, source: Path | None) -> bool:
    """At the first start, VAL Tracker's own app's settings, accounts and lists come along: its data folder is
    copied (the old app keeps its own) into Hangar's VAL Tracker folder, unless that exists already. Logs and
    update leftovers stay behind. True when copied."""
    if source is None or target.exists() or not source.is_dir():
        return False
    staged = target.with_name(target.name + ".copying")
    shutil.rmtree(staged, ignore_errors=True)
    try:
        shutil.copytree(source, staged, ignore=shutil.ignore_patterns("*.log", "update", "*.old"))
        staged.rename(target)
    except OSError:
        shutil.rmtree(staged, ignore_errors=True)
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    from valtracker import desktop

    desktop.adopt(identity())
    local = os.environ.get("LOCALAPPDATA")
    carry_over(desktop.data_folder() / "val", Path(local) / "VAL Tracker" if local else None)
    return desktop.main(argv)


if __name__ == "__main__":
    sys.exit(main())
