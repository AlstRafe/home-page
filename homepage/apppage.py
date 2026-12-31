"""/app: the download page of Hangar, the PC app with every site (homepage/desktop.py). Y2 Converter converts only
there (YouTube refuses the VM), so its public page links here. Each site is shown as it looks in the app's window
(homepage/shots/, made by desktop/shots.py), in the visitor's language and theme."""

from __future__ import annotations

import html
import re
from datetime import datetime, timedelta, timezone

from homepage import desktop, i18n, notes, web
from homepage.pages import shell
from homepage.phrases import mark

JST = timezone(timedelta(hours=9))

#: The pictures: homepage/shots/<shot>-<light|dark>-<lang>-<width>.webp (desktop/shots.py), at /app/shots/.
SHOTS = web.PACKAGE / "shots"
SHOT_FILE = re.compile(r"[a-z0-9]+-(?:light|dark)-[a-zA-Z-]+-[0-9]+\.(?:webp|avif)")
SHOT_WIDTHS = (480, 1200)
#: The window's page in desktop/shots.js (1180 x 760), as the pictures keep it.
SHOT_SIZE = (1200, 773)
#: How wide the pictures are on the page (portal.css .app-hero, .app-part): the opening's across the page, the
#: sites' beside their words from 64rem on.
WIDE = "(min-width: 67rem) 65rem, calc(100vw - 2rem)"
BESIDE = "(min-width: 64rem) 42rem, calc(100vw - 2rem)"

#: (picture, name, what it does in the app, what the picture shows). Names stay as they are in every language.
PARTS = (
    (
        "val",
        "VAL Tracker",
        "この PC の Riot クライアントでサインインして、ロビーと試合中の情報、フレンド、試合が見つかったときの知らせ。VALORANT の邪魔をしないよう、優先度を下げて GPU を使いません。",
        "VAL Tracker のエージェント選択の画面",
    ),
    (
        "y2",
        "Y2 Converter",
        "YouTube の動画を MP3・M4A・MP4 に。変換はこの PC と回線で行い、上限はありません。変換の道具（ffmpeg と deno）は最初の変換のときに取ってきます。",
        "Y2 Converter で動画を読み込んだところ",
    ),
    (
        "corelab",
        "CoreLab",
        "Linux・Docker・Kubernetes の演習。サイトと同じものがオフラインでも動きます。",
        "CoreLab のミッションとターミナル",
    ),
    (
        "news",
        "NewsBridge",
        "公開サイトをアプリの中で開きます（記事はサーバーが集めています）。",
        "NewsBridge の新着記事",
    ),
)
SAMPLE = "VAL Tracker と Y2 Converter の画面に写っているアカウント・試合・動画は見本です。"
STEPS = (
    "Hangar-windows.zip をダウンロードする",
    "zip を右クリックして「すべて展開」",
    "展開したフォルダーの Hangar.exe を開く。「Windows によって PC が保護されました」と出たら「詳細情報」→「実行」",
    "新しい版が出ると、右上の「アップデート」が知らせます。ボタン 1 つで入れ替わります",
)

#: アプリの設定（/hangar/）の開き方。ブラウザの /hangar/ もここへ来る。
SETTINGS = "アップデート、ダークモード、文字の大きさ、Windows の起動時に開く、通知、ブックマーク、バックアップは、アプリの中の設定にあります。ブラウザのこのページからは開けません。"
OPENING = (
    "ウィンドウの右上の「設定」（または Ctrl+,）を押す。どのサイトを開いていても同じ場所にあります",
    "タスクバーの右端にある Hangar のアイコンを右クリックして「設定」を選ぶ",
)
#: アップデートのしかた。上のバーが無かった版（2026-12-31 より前）からは、VAL Tracker の設定にあるボタンで。
UPDATING = (
    "新しい版が出ると、右上の「アップデート」が「アップデートあり」に変わります。押して「いますぐ更新」を選ぶと、1 分ほどで開き直します",
    "右上に「アップデート」が無い古い版では、VAL Tracker を開き、右上のスライダーの印（設定）から「いますぐ更新」を押す",
)

CARRY = "VAL Tracker の PC アプリを使っていた場合は、初めて開いたときに設定・アカウント・一覧を引き継ぎます。そのあと古いアプリは消してかまいません。"


def shot_file(name: str) -> bytes | None:
    """A picture of the page by its file name (/app/shots/<name>), None if there is no such picture."""
    if not SHOT_FILE.fullmatch(name):
        return None
    path = SHOTS / name
    body = web.read(path) if path.is_file() else b""
    return body or None


def shot_version(name: str) -> str:
    return web.version(SHOTS / name)


def window(home: str, shot: str, lang: str, alt: str, sizes: str) -> str:
    """A picture in Hangar's window (its title bar drawn by the page) as a <figure>: the light and the dark one, the
    page's theme shows one of them (portal.css .shot-dark), each in two widths."""
    e = html.escape
    if not (SHOTS / f"{shot}-light-{lang}-{SHOT_WIDTHS[-1]}.webp").is_file():
        lang = "ja"
        if not (SHOTS / f"{shot}-light-ja-{SHOT_WIDTHS[-1]}.webp").is_file():
            return ""  # Hangar itself carries no pictures (desktop.yml): its own copy of this page goes without
    pictures = []
    for theme in ("light", "dark"):

        def srcset(kind: str, theme: str = theme) -> str:
            return ", ".join(
                f"{home}app/shots/{name}?v={shot_version(name)} {width}w"
                for width in SHOT_WIDTHS
                for name in [f"{shot}-{theme}-{lang}-{width}.{kind}"]
            )

        largest = f"{shot}-{theme}-{lang}-{SHOT_WIDTHS[-1]}.webp"
        # AVIF first where it is there (about a quarter smaller); WebP for the browsers without it
        avif = (
            f'<source type="image/avif" srcset="{e(srcset("avif"))}" sizes="{sizes}">'
            if (SHOTS / largest.replace(".webp", ".avif")).is_file()
            else ""
        )
        pictures.append(
            f'<picture class="shot-{theme}">{avif}<img src="{e(home)}app/shots/{largest}?v={shot_version(largest)}" '
            f'srcset="{e(srcset("webp"))}" sizes="{sizes}" width="{SHOT_SIZE[0]}" height="{SHOT_SIZE[1]}" '
            f'alt="{e(alt)}" loading="lazy" decoding="async"></picture>'
        )
    bar = (
        f'<div class="app-bar" aria-hidden="true"><img src="{e(home)}favicon.svg" alt="" width="16" height="16">'
        f"<span>{e(desktop.NAME)}</span><i></i><i></i><i></i></div>"
    )
    return f'<figure class="app-shot"><div class="app-window">{bar}{"".join(pictures)}</div></figure>'


def page(environ, title: str, latest: dict | None = None) -> str:
    """The page in the visitor's language. ``latest``: the released build (appbuild.latest()), its date shown."""
    lang = i18n.chosen(environ)
    e = html.escape
    say = lambda ja, **values: e(i18n.text(lang, ja, **values))  # noqa: E731
    home = environ.get("SCRIPT_NAME", "") + "/"
    heading = desktop.NAME
    lead = i18n.text(
        lang,
        "このサイトのすべてが 1 つのウィンドウに入った Windows の PC アプリです。YouTube の変換（Y2 Converter）は、このアプリの中でだけできます。",
    )
    facts = [say("Windows 10 / 11"), say("無料"), "zip"]
    if latest and isinstance(latest.get("time"), int):
        day = datetime.fromtimestamp(latest["time"], JST).date()
        facts.append(say("{day} の版", day=i18n.full_day(lang, day)))
    get = (
        f'<p class="app-get"><a class="app-download" href="{e(desktop.ASSET)}">{say("ダウンロード")}</a>'
        f'<span class="app-facts">{" · ".join(facts)}</span></p>'
    )
    hero = (
        f'<div class="app-hero"><div class="notes-head app-head"><h1>{mark(heading, lang)}</h1>'
        f'<p class="lead">{mark(lead, lang)}</p>{get}</div>'
        f"{window(home, 'list', lang, i18n.text(lang, 'Hangar のサイト一覧'), WIDE)}</div>"
    )
    parts = "".join(
        f'<article class="app-part" aria-labelledby="app-{shot}"><div class="app-words"><h3 id="app-{shot}">{e(name)}</h3>'
        f"<p>{mark(i18n.text(lang, words), lang)}</p></div>"
        f"{window(home, shot, lang, i18n.text(lang, alt), BESIDE)}</article>"
        for shot, name, words, alt in PARTS
    )
    ways = "".join(f"<li>{mark(i18n.text(lang, way), lang)}</li>" for way in OPENING)
    updating = "".join(f"<li>{mark(i18n.text(lang, way), lang)}</li>" for way in UPDATING)
    steps = "".join(f"<li>{mark(i18n.text(lang, step), lang)}</li>" for step in STEPS)
    main = (
        hero
        + f'<section class="app-parts" aria-labelledby="app-parts"><div class="app-in"><h2 id="app-parts">{say("入っているもの")}</h2>'
        f'{parts}<p class="app-note">{mark(i18n.text(lang, SAMPLE), lang)}</p></div></section>'
        f'<section class="app-install" aria-labelledby="app-steps"><div class="app-in"><h2 id="app-steps">{say("入れ方")}</h2>'
        f'<ol class="app-steps">{steps}</ol><p class="app-note">{mark(i18n.text(lang, CARRY), lang)}</p>{get}'
        f'<h2 id="app-settings">{say("アプリの設定を開く")}</h2><p>{mark(i18n.text(lang, SETTINGS), lang)}</p>'
        f'<ul class="app-ways">{ways}</ul>'
        f'<h2 id="app-update">{say("アプリをアップデートする")}</h2><ul class="app-ways">{updating}</ul>'
        f"{window(home, 'settings', lang, i18n.text(lang, 'Hangar の設定の画面。右上に「アップデートあり」'), WIDE)}"
        f'<p class="notes-feed"><a class="outlink" href="{e(desktop.PAGE)}" target="_blank" rel="noopener">{say("リリース（GitHub）")}</a>'
        f'<a href="{e(home)}changes">{e(notes.changes.TITLE[lang])}</a></p></div></section>'
    )
    head = f'<meta name="description" content="{e(lead)}">'
    return shell(lang, home, f"{say('PC アプリ')} · {e(title)}", main, body="notes app-page", head=head, here="app")
