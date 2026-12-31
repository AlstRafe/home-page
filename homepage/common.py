"""全サイト共通の部品（homepage/common/）: どのサイトのどのページにも、サーバーが同じものを足す。

各サイト（NewsBridge・CoreLab・VAL Tracker・Y2 Converter・一覧）のリポジトリは触らずに、このサーバーを通る HTML の
``</head>`` の前に 3 つのタグを入れる（``Layer``）。VM ではサイトごとのプロセス（homepage/split.py）もこのサーバーなので、
Caddy がどのプロセスへ渡しても同じになる。入れるもの:

- ``early.js``: 設定ページで選んだ文字の大きさを最初の描画の前に
- ``account.js``: アカウントに入った端末だけが読み込む、記録の同期（common.js が足す。homepage/accountsync.py）
- ``common.css``・``common.js``: 全サイト横断の検索（Ctrl+K とヘッダーの虫眼鏡）、最近見たもの、初めての案内、
  ページの移り変わり（View Transitions）、オフライン用の Service Worker（``/sw.js``）の登録、設定ページの部品
- 貼ったリンクに出るもの: そのページの題名を描いた og:image（homepage/ogcard.py。サイトのトップは各サイトの og.png の
  まま）と、ページが自分で書いていない題名・説明・アドレス・サイト名

ページの CSP には、ここのファイル（'self'）と /_common/sites.json・/push/ への fetch（connect-src 'self'）を足す。
一覧のサーバーだけが答えるもの（Caddy が一覧のプロセスへ渡すアドレス）: ``/settings``（設定ページ）、
``/_common/sites.json``（横断検索のサイト一覧）、``/_common/find.json``（横断検索の中身、homepage/find.py）、
``/_common/now.json``（各サイトの今。PC アプリの一覧が聞く）、
``/push/*``（通知、homepage/push.py）。
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from urllib.parse import parse_qsl, urlencode

from homepage import crawlers, find, i18n, ogcard, packed, push, web
from homepage.phrases import mark

PACKAGE_FILES = Path(__file__).resolve().parent / "common"
#: アドレス -> (ファイル, 種類)。?v= が今の版なら 1 年取っておいてよい
FILES = {
    "/_common/common.js": ("common.js", "text/javascript; charset=utf-8"),
    "/_common/common.css": ("common.css", "text/css; charset=utf-8"),
    "/_common/account.js": ("account.js", "text/javascript; charset=utf-8"),
    "/_common/early.js": ("early.js", "text/javascript; charset=utf-8"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
}
MARK = b"/_common/common.js"
OG_PATH = "/_common/og.png"
TITLE = re.compile(rb"<title[^>]*>(.*?)</title>", re.S | re.I)
OG_IMAGE = re.compile(rb'<meta\s+property="og:image"\s+content="([^"]*)"\s*/?>', re.I)
OG_EXTRA = re.compile(rb'<meta\s+(?:property="og:image:(?:width|height|alt|type)"|name="twitter:image")[^>]*>', re.I)
TWITTER_CARD = re.compile(rb'<meta\s+name="twitter:card"\s+content="[^"]*"\s*/?>', re.I)
OG_NAME = re.compile(rb'<meta\s+property="(og:[a-z_]+)"', re.I)
DESCRIPTION = re.compile(rb'<meta\s+name="description"\s+content="([^"]*)"', re.I)
#: 全サイトの検索の虫眼鏡と、その前に入れる相手（ヘッダーのダークモードのボタン）。common.js が言葉と動きを付ける。
#: スクリプトが入れると、遅い回線では開いて 1〜2 秒後にヘッダーのほかのボタンが横へずれる
THEME = re.compile(rb'<button\b[^>]*\bid="(?:theme|theme-toggle|themeBtn)"')
FIND = (
    b'<button type="button" class="common-find"><svg viewBox="0 0 24 24" aria-hidden="true">'
    b'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m15.5 15.5 5 5"/></svg></button>'
)
#: 題名から作ったカードにしないページ: トップ（各サイトの og.png のほうが中身を伝える）と、自分の写真を持つページ
#: （NewsBridge の記事）。どのページも同じ絵（og.png とアイコン）は、カードにする
TOP = re.compile(r"^/(?:[a-z0-9-]+/?)?$")
GENERAL = re.compile(rb"/(?:og|icon-\d+)\.png(?:\?[^/]*)?$")
#: ページのアドレス（貼ったリンクに出るものは、これでも変わる）
ADDRESS = ("wsgi.url_scheme", "HTTP_HOST", "SCRIPT_NAME", "PATH_INFO", "QUERY_STRING")
#: 部品を足す答え: ふつうのページと、見つからない・失敗したページ（文字の大きさと、どこへでも移れる検索がいる）
PAGE = re.compile(r"200|4\d\d|5\d\d")
#: 作ったばかりのページ（部品を足して圧縮したもの）を覚えておく量（バイト）
RECENT_BYTES = 1536 * 1024
#: CSP に 'self' を足す指示
WIDEN = ("script-src", "style-src", "connect-src", "img-src", "worker-src", "manifest-src")


def asset(name: str) -> str:
    return f"/_common/{name}?v={web.version(PACKAGE_FILES / name)}"


def tags() -> str:
    return (
        f'<link rel="stylesheet" href="{asset("common.css")}">'
        f'<script src="{asset("early.js")}"></script>'
        f'<script src="{asset("common.js")}" data-account="{asset("account.js")}" defer></script>'
    )


def widen(policy: str) -> str:
    """ページの CSP に、共通の部品（同じオリジンのスクリプト・スタイル・fetch・Service Worker）を足したもの。"""
    parts = [part.split() for part in policy.split(";") if part.strip()]
    named = {words[0].lower(): words for words in parts}
    default = named.get("default-src", [])
    for name in WIDEN:
        words = named.get(name)
        if words is None:
            if "'self'" in default or "*" in default:
                continue
            parts.append([name, "'self'"])
            continue
        if "'none'" in words:
            words.remove("'none'")
        if "'self'" not in words and "*" not in words:
            words.insert(1, "'self'")
    return "; ".join(" ".join(words) for words in parts)


def _document(environ) -> bool:
    """ページとして開かれるものか（スクリプトの fetch には、部品を足さない答えを返す）。"""
    dest = environ.get("HTTP_SEC_FETCH_DEST")
    accept = environ.get("HTTP_ACCEPT", "")
    if dest == "empty":
        # 共通の Service Worker（common/sw.js）が自分で取り直すページ: どのブラウザも行き先を empty と言うが、Accept は
        # ページを開いたときのまま（スクリプトの fetch は */* か text/html だけ）
        return "application/xhtml+xml" in accept
    if dest:
        return dest in ("document", "iframe")
    # 貼られたリンクの題名と絵を取りに来るもの（X・Discord・LINE など）は、Accept が */* で、行き先も言わない
    return "text/html" in accept or crawlers.kind(environ.get("HTTP_USER_AGENT", "")) == "preview"


#: その人だけのページ（homepage/accountpages.py）: 中身を覚えておかず、共有カードも作らず、ボタンへの答えにも部品を足す
PRIVATE = re.compile(r"/(?:account|owner)(?:/|$)")


class Layer:
    """WSGI: 共通のファイルを配り、HTML のページに共通の部品を足す（一覧も各サイトも同じ）。

    サイトから受けたページが前と同じ中身なら、足して圧縮したものを使い回す（中身で見分けるので、古いページは出ない）。
    ``keep=False``: 持ち主のページ（/owner）用。中身を覚えておかず、共有カードも作らず、ボタン（POST）への答えにも足す。"""

    def __init__(self, app, keep: bool = True) -> None:
        self.app, self.keep = app, keep
        #: サイトから受けた中身と依頼の違い -> (ETag の中身, 送る中身（None: 304 で済み、まだ作っていない）, その圧縮)
        self._made = packed.Recent(RECENT_BYTES)

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "")
        method = environ.get("REQUEST_METHOD", "GET")
        if path in FILES and method in ("GET", "HEAD"):
            return self._file(environ, start_response, path)
        if path == OG_PATH and method in ("GET", "HEAD"):
            return self._og(environ, start_response)
        keep = self.keep and not PRIVATE.match(path)
        if method not in (("GET",) if keep else ("GET", "POST")) or not _document(environ):
            return self.app(environ, start_response)
        wanted = web.packing(environ)
        environ = dict(environ)
        environ.pop("HTTP_ACCEPT_ENCODING", None)  # 中身に足すので、包まずにもらう（あとでここで包む）
        # 印（ETag）も、足したあとの中身のもの。サイトの印のままだと、部品だけが新しくなったときと、スクリプトが先に
        # 読んだ（部品の無い）同じページがブラウザに残っているときに、304 で古い方のページが出る
        had = environ.pop("HTTP_IF_NONE_MATCH", "")
        environ.pop("HTTP_IF_MODIFIED_SINCE", None)
        seen: dict = {}

        def held(status, headers, exc_info=None):
            seen["status"], seen["headers"], seen["exc"] = status, list(headers), exc_info
            return lambda data: seen.setdefault("written", []).append(data)

        answer = self.app(environ, held)
        chunks = iter(answer)
        first = []
        if "status" not in seen:  # start_response を最初の 1 片で呼ぶアプリ
            first = [next(chunks, b"")]
        headers = seen.get("headers", [])
        kind = next((value for name, value in headers if name.lower() == "content-type"), "")
        encoded = any(name.lower() == "content-encoding" for name, _ in headers)
        code = seen.get("status", "")[:3]
        if not PAGE.fullmatch(code) or "text/html" not in kind or encoded:
            start_response(seen["status"], headers, seen.get("exc"))
            return _rest(seen.get("written", []) + first, chunks, answer)
        try:
            body = b"".join(seen.get("written", [])) + b"".join(first) + b"".join(chunks)
        finally:
            close = getattr(answer, "close", None)
            if close:
                close()
        tagged = code == "200" and any(name.lower() == "etag" for name, _ in headers)
        had = had if tagged else ""
        parts, card = tags(), keep and ogcard.ready()
        where = [environ.get(name, "") for name in ADDRESS]
        key = (packed.digest(body), code, wanted, parts, card, *where)
        tag, made, how = self._made.get(key) or ("", None, "")
        if made is None and not (tag and tag in had):
            body = self._add(body, environ, code, parts, card)
            tag = packed.digest(body)
            if tag not in had:
                how = wanted if len(body) >= web.GZIP_MIN else ""
                made = web.pack(body, how)
            if keep:
                self._made.put(key, (tag, made, how), len(made or b"") + 500)
        same = made is None or tag in had
        out = []
        for name, value in headers:
            low = name.lower()
            if low in ("content-length", "etag", "last-modified") or (same and low == "content-type"):
                continue
            if low == "content-security-policy":
                value = widen(value)
            out.append((name, value))
        if tagged:
            out.append(("ETag", f'W/"{tag}"'))
        if not any(name.lower() == "vary" and "accept-encoding" in value.lower() for name, value in out):
            out.append(("Vary", "Accept-Encoding"))
        if same:
            start_response("304 Not Modified", out)
            return [b""]
        out.append(("Content-Length", str(len(made))))
        if how:
            out.append(("Content-Encoding", how))
        start_response(seen["status"], out, seen.get("exc"))
        return [made]

    def _add(self, body: bytes, environ, code: str, parts: str, card: bool) -> bytes:
        head, closing, rest = body.partition(b"</head>")
        if MARK in head or not closing:  # 2 度足さない（一覧のプロセスがサイトのプロセスから受けたもの）
            return body
        if code == "200":
            head = self._share(head, environ, card)
        else:  # common.js へ: 最近見たものに残さず、初めての案内も出さない
            parts = f'<meta name="common-error" content="{code}">' + parts
        rest = THEME.sub(lambda theme: FIND + theme.group(), rest, count=1)
        return b"".join((head, parts.encode(), closing, rest))

    def _share(self, head: bytes, environ, card: bool) -> bytes:
        """貼ったリンクに出るもの。ページが自分で書いていないもの（題名・説明・アドレス・サイト名）を <title> と
        <meta name="description"> から足し、絵はそのページの題名のカードにする（描けるとき。しないページ: TOP、GENERAL）。"""
        found = TITLE.search(head)
        title = " ".join(html.unescape(found.group(1).decode("utf-8", "replace")).split()) if found else ""
        if not title:
            return head
        name, label = ogcard.split_title(title)
        query = environ.get("QUERY_STRING", "")
        about = DESCRIPTION.search(head)
        said = set(OG_NAME.findall(head))
        more = [
            (b"og:type", b"website"),
            (b"og:title", html.escape(title).encode()),
            (b"og:description", about.group(1) if about else b""),  # もう HTML の文字になっている
            (b"og:url", html.escape(web.address(environ) + (f"?{query}" if query else "")).encode()),
            (b"og:site_name", html.escape(label.partition(" · ")[0] or title).encode()),
        ]
        head += b"".join(
            b'<meta property="%s" content="%s">' % (key, value) for key, value in more if value and key not in said
        )
        path = environ.get("SCRIPT_NAME", "") + environ.get("PATH_INFO", "")
        own = OG_IMAGE.search(head)
        if not card or (own and (TOP.match(path) or not GENERAL.search(own.group(1)))):
            return head
        host, face = environ.get("HTTP_HOST", ""), ogcard.face_of(path)
        signature = ogcard.sign(name[:200], label[:40], host, face)
        address = urlencode({"t": name[:200], "s": label[:40], "f": face, "k": signature})
        url = f"{environ.get('wsgi.url_scheme', 'http')}://{host}{OG_PATH}?{address}"
        picture = (
            f'<meta property="og:image" content="{html.escape(url)}">'
            '<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">'
            f'<meta property="og:image:alt" content="{html.escape(title)}">'
        ).encode()
        head = OG_IMAGE.sub(b"", OG_EXTRA.sub(b"", head))
        twitter = b'<meta name="twitter:card" content="summary_large_image">'
        if TWITTER_CARD.search(head):
            return TWITTER_CARD.sub(lambda _: twitter, head, count=1) + picture
        return head + picture + twitter

    def _file(self, environ, start_response, path: str):
        name, kind = FILES[path]
        file = PACKAGE_FILES / name
        current = environ.get("QUERY_STRING", "") == f"v={web.version(file)}"
        body = web.read(file)
        how = web.packing(environ) if len(body) >= web.GZIP_MIN else ""
        body = packed.small(file, web.stamp(file), lambda: web.read(file), how)
        cache = web.IMMUTABLE if current and path != "/sw.js" else "no-cache"
        headers = [
            ("Content-Type", kind),
            ("Content-Length", str(len(body))),
            ("Cache-Control", cache),
            ("Vary", "Accept-Encoding"),
            ("X-Content-Type-Options", "nosniff"),
        ]
        if how:
            headers.append(("Content-Encoding", how))
        if path == "/sw.js":
            headers.append(("Service-Worker-Allowed", "/"))
        start_response("200 OK", headers)
        return [b""] if environ.get("REQUEST_METHOD") == "HEAD" else [body]

    def _og(self, environ, start_response):
        asked = dict(parse_qsl(web.wsgi_text(environ.get("QUERY_STRING", ""))))
        body = None
        if ogcard.ready():
            host = environ.get("HTTP_HOST", "")
            body = ogcard.card(asked.get("t", ""), asked.get("s", ""), host, asked.get("k", ""), asked.get("f", ""))
        if body is None:
            return web.plain(start_response, "404 Not Found", b"Not Found")
        start_response(
            "200 OK",
            [
                ("Content-Type", "image/png"),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "public, max-age=604800"),
                ("X-Content-Type-Options", "nosniff"),
            ],
        )
        return [b""] if environ.get("REQUEST_METHOD") == "HEAD" else [body]


def _rest(already: list, chunks, answer):
    """包みも足しもしない答えを、そのまま流す（ダウンロードや動画も止めずに）。"""
    try:
        yield from already
        yield from chunks
    finally:
        close = getattr(answer, "close", None)
        if close:
            close()


# -- 一覧のサーバーだけが答えるもの ---------------------------------------------------------------------


#: 初めての案内（サイトのトップではない所から入った人には、この前にそのサイトの説明が 1 枚）: (題名, 本文)
TOUR = (
    (
        "言語とダークモード",
        "右上で日本語・한국어・English・中文と、ダークモードを切り替えられます。選んだものは全サイトで同じです。",
    ),
    (
        "全サイトを検索",
        "虫眼鏡か Ctrl+K で、全サイトの記事・コマンド・ページをまとめて探せます。最近見たものにも戻れます。文字の大きさや通知は設定ページで変えられます。",
    ),
)


def broken(text: str, lang: str) -> str:
    """文節の間に改行できる印（幅のない空白）を入れた文字だけの文: スクリプトが textContent に入れるもの用。"""
    return html.unescape(mark(text, lang).replace("<wbr>", "\u200b"))


def sites_json(portal, environ, visitor: bool) -> dict:
    """横断検索の材料: 訪問者に見えるサイト（名前・説明・検索の有無・よく使うページ）と、一覧のページ。"""
    lang = i18n.chosen(environ)
    settings = {**portal.settings, **portal.page_texts.get(lang, {})}
    found = []
    for site in portal.sites:
        if not site.listed or (visitor and not site.public):
            continue
        found.append(
            {
                "mount": site.mount,
                "name": site.say(lang, "name"),
                "about": site.say(lang, "subtitle") or site.say(lang, "description"),
                "called": site.say(lang, "called"),
                "intro": broken(site.say(lang, "description"), lang),
                "search": bool(site.search),
                "takes": site.takes.pattern if site.takes else "",
                "only": find.only_takes(site),
                "hint": site.say(lang, "search_hint")
                or i18n.text(lang, "{name} の中を検索", name=site.say(lang, "name")),
                "links": [[text, site.mount + path] for text, path in site.shortcuts(lang)],
            }
        )
    return {
        "home": i18n.text(lang, "サイト一覧"),
        "intro": broken(str(settings.get("lead", "")), lang),
        "tour": [[i18n.text(lang, title), broken(i18n.text(lang, body), lang)] for title, body in TOUR],
        "sites": found,
        "pages": [list(page) for page in own_pages(lang, "")],
    }


def own_pages(lang: str, outer: str, desktop: bool = False) -> list[tuple[str, str, str]]:
    """一覧のサーバーの (ページの名前, アドレス, 検索で同じものとして探すほかの言葉。間に「, 」)。
    ``desktop``: PC アプリの中。設定はアプリの設定のページで、アプリのダウンロードのページは無い。"""
    say = lambda ja: i18n.text(lang, ja)  # noqa: E731
    pages = [
        (say("サイト一覧"), outer + "/", say("Hangar, ホーム, トップページ")),
        (
            say("設定（文字の大きさ・ダークモード・通知・最近見たもの）"),
            outer + "/settings",
            say("文字サイズ, フォント, テーマ, 夜間モード, 言語, 履歴, オフライン"),
        ),
        (
            say("アカウント（ログイン・端末の同期・履歴）"),
            outer + "/account",
            say("サインイン, ID, パスワード, 登録, 引き継ぎ, 機種変更"),
        ),
        (say("全サイトの更新履歴"), outer + "/changes", say("リリースノート, 新機能, アップデート")),
        (say("稼働状況"), outer + "/status", say("障害情報, 重い, 遅い, つながらない")),
        (say("PC アプリ"), outer + "/app", say("Hangar, Windows, ダウンロード, インストール")),
        (say("診断のまとめ（好み・傾向・力だめし）"), outer + "/survey", say("クイズ, アンケート")),
    ]
    if desktop:
        settings = (say("設定"), outer + "/hangar/", say("アップデート, 保存先, 通知, 起動, テーマ, 夜間モード"))
        pages = [settings if page[1].endswith("/settings") else page for page in pages if not page[1].endswith("/app")]
    return pages


def site_pages(sites: list, lang: str, outer: str) -> list[tuple[str, str, str]]:
    """各サイトのトップとよく使うページ: 「VAL Tracker」「ランキング（VAL Tracker）」。形は own_pages と同じ。"""
    left, right = ("（", "）") if lang in ("ja", "zh-TW") else (" (", ")")
    found = []
    for site in sites:
        name = site.say(lang, "name")
        found.append((name, f"{outer}{site.mount}/", site.say(lang, "called")))
        found += [(f"{text}{left}{name}{right}", outer + site.mount + path, "") for text, path in site.shortcuts(lang)]
    return found


def settings_page(portal, environ, visitor: bool, title: str) -> str:
    """``/settings``: 全サイトで同じに効く、このブラウザの設定（部品は common.js が動かす）。"""
    lang = i18n.chosen(environ)
    e = html.escape
    say = lambda ja, **values: e(i18n.text(lang, ja, **values))  # noqa: E731
    home = environ.get("SCRIPT_NAME", "") + "/"

    def radios(name: str, choices) -> str:
        return "".join(
            f'<label class="choice"><input type="radio" name="{name}" value="{value}">'
            f"<span{f' class=size-{value}' if name == 'text-size' else ''}>{say(text)}</span></label>"
            for value, text in choices
        )

    sizes = radios("text-size", (("s", "小さめ"), ("m", "標準"), ("l", "大きめ"), ("xl", "とても大きい")))
    themes = radios("theme", (("auto", "端末に合わせる"), ("light", "ライト"), ("dark", "ダーク")))
    current = ' aria-current="true"'
    langs = "".join(
        f'<a href="?{i18n.COOKIE}={code}" lang="{code}" hreflang="{code}"{current if code == lang else ""}>'
        f"{e(i18n.NAMES[code])}</a>"
        for code in i18n.LANGS
    )
    shown = [site for site in portal.sites if site.listed and (site.public or not visitor)]
    picks = "".join(
        f'<label class="choice"><input type="checkbox" name="push-site" value="{e(mount)}">'
        f"<span>{e(name)}</span></label>"
        for mount, name in [("/", title), *((site.mount, site.say(lang, "name")) for site in shown)]
    )
    push_part = ""
    if push.available():
        push_part = (
            f'<section class="notes-day settings-part" id="common-push"><h2>{say("通知")}</h2><div>'
            f'<p class="lead">{mark(i18n.text(lang, "選んだサイトのリリースノートに新しい変更が載ると、この端末に知らせます。送るのは変更の 1 行とリンクだけで、名前やメールアドレスは使いません。"), lang)}</p>'
            f'<fieldset><legend>{say("知らせてほしいサイト")}</legend><div class="choices">{picks}</div></fieldset>'
            f'<p class="settings-row"><button type="button" class="button" id="common-push-start">{say("この端末で受け取る")}</button>'
            f'<button type="button" class="button quiet" id="common-push-stop" hidden>{say("受け取るのをやめる")}</button>'
            f'<button type="button" class="button quiet" id="common-push-test" hidden>{say("試しに 1 件送る")}</button></p>'
            f'<p class="said" id="common-push-state" role="status"></p></div></section>'
        )
    main = (
        f'<div class="notes-head"><h1>{mark(i18n.text(lang, "設定"), lang)}</h1>'
        f'<p class="lead">{mark(i18n.text(lang, "ここで選んだものは、このブラウザで開く全サイト（{names}）に同じに効きます。文字の大きさとテーマはサーバーに送りません。", names=(" · " if lang != "ja" else "・").join(site.say(lang, "name") for site in shown)), lang)}</p>'
        '<noscript><p class="lead">'
        f"{say('この設定は JavaScript を使います。ブラウザで JavaScript を有効にしてください。')}</p></noscript></div>"
        '<div class="notes-days" id="common-settings">'
        f'<section class="notes-day settings-part"><h2>{say("アカウント")}</h2><div>'
        f'<p class="lead">{mark(i18n.text(lang, "ログインすると、保存した記事や進捗、お気に入りが、どの端末でも同じになります。"), lang)}</p>'
        f'<p class="settings-row"><a class="button" href="{e(home)}account">{say("ログイン・アカウントを作る")}</a></p></div></section>'
        f'<section class="notes-day settings-part"><h2>{say("文字の大きさ")}</h2><div>'
        f'<p class="lead">{mark(i18n.text(lang, "ページ全体を拡大・縮小します。全サイトに同じに効き、次に開いたときも覚えています。"), lang)}</p>'
        f'<fieldset><legend class="visually-hidden">{say("文字の大きさ")}</legend><div class="choices">{sizes}</div></fieldset></div></section>'
        f'<section class="notes-day settings-part"><h2>{say("ダークモード")}</h2><div>'
        f'<fieldset><legend class="visually-hidden">{say("ダークモード")}</legend><div class="choices">{themes}</div></fieldset></div></section>'
        f'<section class="notes-day settings-part"><h2>{say("言語")}</h2><div>'
        f'<nav class="choices" aria-label="{say("言語")}">{langs}</nav></div></section>'
        f'<section class="notes-day settings-part"><h2>{say("最近見たもの")}</h2><div>'
        f'<p class="lead">{mark(i18n.text(lang, "開いたページをこのブラウザに 30 件まで覚えて、どのサイトからでも Ctrl+K（虫眼鏡）で戻れるようにしています。"), lang)}</p>'
        '<ol class="settings-recent" id="common-recent"></ol>'
        f'<p class="settings-row"><label class="choice"><input type="checkbox" id="common-recent-off"><span>{say("記録しない")}</span></label>'
        f'<button type="button" class="button quiet" id="common-recent-clear">{say("履歴を消す")}</button></p>'
        '<p class="said" id="common-recent-said" role="status"></p></div></section>'
        f"{push_part}"
        f'<section class="notes-day settings-part"><h2>{say("オフライン")}</h2><div>'
        f'<p class="lead">{mark(i18n.text(lang, "開いたページを新しい 40 件までこの端末に取っておき、電波がないときはそれを出します。ホーム画面に追加すると、アプリのように開けます。"), lang)}</p>'
        '<p id="common-offline-count"></p>'
        f'<p class="settings-row"><button type="button" class="button quiet" id="common-offline-clear">{say("保存したページを消す")}</button></p>'
        '<p class="said" id="common-offline-said" role="status"></p></div></section>'
        f'<section class="notes-day settings-part"><h2>{say("初めての案内")}</h2><div>'
        f'<p class="lead">{mark(i18n.text(lang, "初めて開いたときに出る案内を、もう一度出します。"), lang)}</p>'
        f'<p class="settings-row"><a class="button quiet" id="common-tour-again" href="{e(home)}">{say("一覧でもう一度見る")}</a></p></div></section>'
        "</div>"
    )
    head = f'<meta name="description" content="{say("全サイト共通の設定")}">'
    from homepage.pages import shell

    return shell(lang, home, f"{say('設定')} · {e(title)}", main, body="notes settings", head=head)


def read_json(environ, limit: int | None = None) -> dict | None:
    """同じオリジンのページから送られた JSON（limit バイトまで。既定は通知の 4 KB）。ほかは None。"""
    origin = environ.get("HTTP_ORIGIN")
    scheme = environ.get("wsgi.url_scheme", "http")
    if environ.get("HTTP_SEC_FETCH_SITE", "same-origin") != "same-origin" or (
        origin is not None and origin != f"{scheme}://{environ.get('HTTP_HOST', '')}"
    ):
        return None
    if "application/json" not in environ.get("CONTENT_TYPE", ""):
        return None
    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        return None
    if not 0 < length <= (push.BODY_BYTES if limit is None else limit):
        return None
    try:
        found = json.loads(environ["wsgi.input"].read(length))
    except ValueError, UnicodeDecodeError:
        return None
    return found if isinstance(found, dict) else None


def push_route(portal, environ, start_response, path: str, visitor: bool):
    """``/push/key``（GET）と ``/push/subscribe``・``/push/unsubscribe``・``/push/test``（POST）。"""

    def answer(status: str, data: dict | None = None):
        body = json.dumps(data or {}).encode()
        start_response(
            status,
            [
                ("Content-Type", "application/json"),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"),
                ("X-Content-Type-Options", "nosniff"),
            ],
        )
        return [body]

    if not push.available():
        return answer("404 Not Found")
    method = environ.get("REQUEST_METHOD", "GET")
    if path == "/push/key":
        if method not in ("GET", "HEAD"):
            return answer("405 Method Not Allowed")
        return answer("200 OK", {"key": push.public_key()})
    if path not in ("/push/subscribe", "/push/unsubscribe", "/push/test"):
        return answer("404 Not Found")
    if method != "POST":
        return answer("405 Method Not Allowed")
    body = read_json(environ)
    if body is None:
        return answer("400 Bad Request", {"error": "body"})
    if path == "/push/subscribe":
        mounts = {"/", *(site.mount for site in portal.sites if site.listed and (site.public or not visitor))}
        problem = push.subscribe(body, mounts)
        return answer("400 Bad Request", {"error": problem}) if problem else answer("200 OK", {"ok": True})
    if path == "/push/unsubscribe":
        push.unsubscribe(body.get("endpoint"))
        return answer("200 OK", {"ok": True})
    return answer("200 OK", {"ok": True}) if push.test(body.get("endpoint")) else answer("429 Too Many Requests")
