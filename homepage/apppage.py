"""/app: the download page of Hangar, the PC app with every site (homepage/desktop.py). Y2 Converter converts only
there (YouTube refuses the VM), so its public page links here."""

from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone

from homepage import desktop, i18n, notes
from homepage.pages import shell
from homepage.phrases import mark

JST = timezone(timedelta(hours=9))

#: (name, what it does in the app). Names stay as they are in every language.
PARTS = (
    (
        "VAL Tracker",
        "この PC の Riot クライアントでサインインして、ロビーと試合中の情報、フレンド、試合が見つかったときの知らせ。VALORANT の邪魔をしないよう、優先度を下げて GPU を使いません。",
    ),
    (
        "Y2 Converter",
        "YouTube の動画を MP3・M4A・MP4 に。変換はこの PC と回線で行い、上限はありません。変換の道具（ffmpeg と deno）は最初の変換のときに取ってきます。",
    ),
    ("CoreLab", "Linux・Docker・Kubernetes の演習。サイトと同じものがオフラインでも動きます。"),
    ("NewsBridge", "公開サイトをアプリの中で開きます（記事はサーバーが集めています）。"),
)
STEPS = (
    "Hangar-windows.zip をダウンロードする",
    "zip を右クリックして「すべて展開」",
    "展開したフォルダーの Hangar.exe を開く。「Windows によって PC が保護されました」と出たら「詳細情報」→「実行」",
    "新しい版が出るとアプリの中に知らせが出て、ボタン 1 つで入れ替わります",
)

CARRY = "VAL Tracker の PC アプリを使っていた場合は、初めて開いたときに設定・アカウント・一覧を引き継ぎます。そのあと古いアプリは消してかまいません。"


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
    parts = "".join(
        f"<li><b>{e(name)}</b><span>{mark(i18n.text(lang, words), lang)}</span></li>" for name, words in PARTS
    )
    steps = "".join(f"<li>{mark(i18n.text(lang, step), lang)}</li>" for step in STEPS)
    main = (
        f'<div class="notes-head app-head"><h1>{mark(heading, lang)}</h1><p class="lead">{mark(lead, lang)}</p>'
        f'<p class="app-get"><a class="app-download" href="{e(desktop.ASSET)}">{say("ダウンロード")}</a>'
        f'<span class="app-facts">{" · ".join(facts)}</span></p></div>'
        f'<section class="notes-day" aria-labelledby="app-parts"><h2 id="app-parts">{say("入っているもの")}</h2>'
        f'<ul class="app-parts">{parts}</ul></section>'
        f'<section class="notes-day" aria-labelledby="app-steps"><h2 id="app-steps">{say("入れ方")}</h2>'
        f'<ol class="app-steps">{steps}</ol><p class="app-note">{mark(i18n.text(lang, CARRY), lang)}</p>'
        f'<p class="notes-feed"><a href="{e(desktop.PAGE)}">{say("リリース（GitHub）")}</a> · '
        f'<a href="{e(home)}changes">{e(notes.changes.TITLE[lang])}</a></p></section>'
    )
    head = f'<meta name="description" content="{e(lead)}">'
    return shell(lang, home, f"{e(heading)} · {e(title)}", main, brand=title, body="notes app-page", head=head)
