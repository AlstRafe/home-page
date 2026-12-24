"""``/survey``: 診断のまとめ。各サイトの設問診断の結果を 1 ページに集める。

各サイト（NewsBridge・CoreLab・VAL Tracker・Y2 Converter）の診断と、ここの 5 問は、どれも同じ部品
（homepage/survey/survey.js・survey.css。ここが元で、各リポジトリに同じファイルがある）で動き、答えと結果をブラウザの
localStorage "survey" にだけ残す。全サイトが同じオリジンなので、このページ（summary.js）はそれを読んで並べ、サイトを
またいだ傾向を出す。サーバーは設問も答えも受け取らない。決まりは docs/CONVENTIONS.md「設問診断」。
"""

from __future__ import annotations

import html
import json

from homepage import i18n, web
from homepage.phrases import mark

#: The page's own background (portal.css .survey --bg), light and dark, for the phone's toolbar.
COLOURS = ("#e9ecf4", "#141a2b")
#: 診断のあるサイト: マウント -> (診断のアドレス, 診断の名前, 1 行の説明)
SURVEYS = {
    "/news": ("/survey", "読み方診断", "好きなジャンル、記事の読み方、補うとよいところ（9 問）"),
    "/infra": ("/#/survey", "インフラ業務の力だめし", "分野ごとの正解数、向いている仕事、次に解くミッション（15 問）"),
    "/val": ("/survey", "プレイスタイル診断", "撃ち合いと立ち回りの傾向、向いている役割、伸ばすところ（11 問）"),
    "/y2": ("/survey", "変換のしかた診断", "使いみちに合う形式と設定（7 問）"),
}
#: このパッケージから配るファイル（homepage.FILES に入る）
SCRIPTS = ("survey/survey.js", "survey/survey-data.js", "survey/summary.js")
STYLE = "survey/survey.css"


def surveyed(sites, visitor: bool) -> list:
    """診断のあるサイトのうち、訪問者に見えるもの（一覧の順）。"""
    return [site for site in sites if site.listed and (site.public or not visitor) and site.mount in SURVEYS]


def links(sites, lang: str, home: str) -> str:
    """サイトごとの診断への入口（``<li>``）。結果があれば summary.js が中身を結果に替える。"""
    e = html.escape
    items = []
    for site in sites:
        address, name, about = SURVEYS[site.mount]
        items.append(
            f'<li data-site="{e(site.mount)}" data-name="{e(site.say(lang, "name"))}"><p class="who">{e(site.say(lang, "name"))}</p>'
            f'<h3><a href="{e(home.rstrip("/") + site.mount + address)}">{mark(i18n.text(lang, name), lang)}</a></h3>'
            f"<p>{mark(i18n.text(lang, about), lang)}</p></li>"
        )
    return "".join(items)


def entry(sites, lang: str, home: str, number: int) -> str:
    """一覧ページの 1 区画。このブラウザに 7 日間の課題があれば、floor.js が説明を今日の課題に替える。"""
    if not sites:
        return ""
    say = lambda ja: mark(i18n.text(lang, ja), lang)  # noqa: E731
    e = html.escape
    rows = "".join(
        f'<li><a href="{e(home.rstrip("/") + site.mount + SURVEYS[site.mount][0])}"><span>{say(SURVEYS[site.mount][1])}</span></a></li>'
        for site in sites
    )
    words = {
        key: i18n.text(lang, ja, n="{n}") for key, ja in (("min", "{n} 分"), ("open", "開く"), ("today", "今日の課題"))
    }
    return (
        '<section class="bay chart" id="survey" aria-labelledby="survey-name">'
        f'<span class="no" aria-hidden="true">{number}</span>'
        f'<h2 id="survey-name"><a href="{e(home)}survey">{say("診断")}</a></h2>'
        f'<div id="tasks" data-words="{e(json.dumps(words, ensure_ascii=False))}">'
        f'<p class="desc">{say("数分の設問で弱いところを見つけ、直すための課題を 7 日分組みます。答えはブラウザの外へ出ません。")}</p></div>'
        f'<nav class="now links-now" aria-label="{e(i18n.text(lang, "サイトごとの診断"))}"><ul>{rows}</ul></nav>'
        f'<div class="use"><p class="go"><a class="open" href="{e(home)}survey">{say("診断のまとめを見る")}</a></p></div></section>'
    )


def page(portal, environ, visitor: bool, title: str) -> str:
    from homepage.pages import shell

    lang = i18n.chosen(environ)
    e = html.escape
    say = lambda ja: mark(i18n.text(lang, ja), lang)  # noqa: E731
    home = environ.get("SCRIPT_NAME", "") + "/"
    main = (
        f'<div class="notes-head"><h1>{say("診断のまとめ")}</h1>'
        f'<p class="lead">{say("各サイトの診断の結果をここに集め、サイトをまたいだ傾向、補うとよいところ、次にすることを出します。答えも結果もこのブラウザにだけ残り、サーバーには送りません。")}</p>'
        f'<noscript><p class="lead">{say("まとめの表示には JavaScript を使います。各サイトの診断へは下のリンクから行けます。")}</p></noscript></div>'
        '<div class="notes-days">'
        '<div id="survey-total" hidden></div>'
        f'<section class="notes-day survey-part" aria-labelledby="survey-sites"><h2 id="survey-sites">{say("サイトごとの診断")}</h2>'
        f'<ul class="survey-sites" id="survey-list">{links(surveyed(portal.sites, visitor), lang, home)}</ul></section>'
        '<div id="survey-after" hidden></div>'
        f'<section class="notes-day survey-part" aria-labelledby="survey-own"><h2 id="survey-own">{say("ふだんの使い方")}</h2>'
        f'<div><p class="lead">{say("どのサイトから使うと合うかの 5 問です。答えると、上のまとめにも入ります。")}</p>'
        '<div class="sv" id="survey-home"></div></div></section>'
        "</div>"
    )
    head = (
        f'<meta name="description" content="{e(i18n.text(lang, "全サイトの診断の結果を 1 ページにまとめます。"))}">'
        + (
            f'<link rel="stylesheet" href="{e(web.asset(STYLE, home))}">'
            + "".join(f'<script src="{e(web.asset(name, home))}" defer></script>' for name in SCRIPTS)
        )
    )
    page_title = f"{e(i18n.text(lang, '診断のまとめ'))} · {e(title)}"
    return shell(
        lang, home, page_title, main, brand=title, body="notes survey", head=head, here="survey", colours=COLOURS
    )
