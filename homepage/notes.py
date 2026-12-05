"""リリースノート: /changes（全サイトをまとめたページ、?site=/val で 1 サイト）と /changes.atom（フィード）。

中身は各サイトのリポジトリの changes.json（homepage/changes.py）。Home Page 自身のものは「サイト一覧」の名前で出る。
各サイトにも自分の見た目のリリースノートがある（News Site /news/changes、CoreLab #/changes、VAL Tracker /val/changes）。
"""

from __future__ import annotations

import hashlib
import html
from datetime import date
from urllib.parse import parse_qsl, urlencode
from xml.sax.saxutils import escape as xml_escape

from homepage import changes, i18n, status, web
from homepage.pages import THEME_SCRIPT, theme_button
from homepage.phrases import mark

#: How many lines the feed carries.
FEED_LINES = 40


class Source:
    """Where some lines come from: a site (its mount, name, folder), or Home Page itself (mount "/")."""

    def __init__(self, mount: str, name, folder) -> None:
        self.mount = mount
        self.name = name  # callable(lang) -> str
        self.folder = folder
        self.repository = status.repository(folder)

    def lines(self) -> list[dict]:
        return [dict(line, source=self) for line in changes.read(self.folder)]


def gather(sources: list[Source]) -> list[dict]:
    """Every source's lines, newest day first (a site's own order kept within a day)."""
    found = [line for source in sources for line in source.lines()]
    found.sort(key=lambda line: line["day"], reverse=True)
    return found


def chosen(environ, sources: list[Source]) -> Source | None:
    """The source ``?site=/val`` names, or None (all of them)."""
    asked = dict(parse_qsl(web.wsgi_text(environ.get("QUERY_STRING", "")))).get("site", "")
    asked = asked.rstrip("/") or ("/" if asked else "")
    return next((source for source in sources if source.mount.rstrip("/") == asked.rstrip("/") and asked), None)


def chosen_kind(environ) -> str:
    """The kind ``?kind=fix`` names (changes.KINDS), or "" (every kind)."""
    asked = dict(parse_qsl(web.wsgi_text(environ.get("QUERY_STRING", "")))).get("kind", "")
    return asked if asked in changes.KINDS else ""


def _query(site: Source | None, kind: str) -> str:
    """``?site=…&kind=…`` for the filters given ("" without any)."""
    pairs = [("site", site.mount)] if site else []
    pairs += [("kind", kind)] if kind else []
    return ("?" + urlencode(pairs, safe="/")) if pairs else ""


def page(environ, sources: list[Source], title: str) -> str:
    """The /changes page in the visitor's language. ``title``: the portal's name (sites.toml), for its own lines."""
    lang = i18n.chosen(environ)
    e = html.escape
    say = lambda ja, **values: e(i18n.text(lang, ja, **values))  # noqa: E731
    home = environ.get("SCRIPT_NAME", "") + "/"
    only = chosen(environ, sources)
    kind = chosen_kind(environ)
    shown = [only] if only else sources
    every = gather(shown)
    lines = [line for line in every if line["kind"] == kind] if kind else every
    heading = changes.TITLE[lang]
    names = [source.name(lang) for source in shown]  # the portal's own too (its tab is there)
    lead = i18n.text(
        lang,
        "{names} で変わったことを、新しい順に載せています。番号は GitHub の変更（プルリクエスト）です。",
        names=(" · " if lang != "ja" else "・").join(names) if names else title,
    )
    current = ' aria-current="page"'
    links = [f'<a href="{e(home)}changes{e(_query(None, kind))}"{"" if only else current}>{say("すべて")}</a>']
    links += [
        f'<a href="{e(home)}changes{e(_query(source, kind))}"{current if source is only else ""}>'
        f"{e(source.name(lang))}</a>"
        for source in sources
        if source.lines()
    ]
    counts = {name: sum(line["kind"] == name for line in every) for name in changes.KINDS}
    kinds = [
        f'<a href="{e(home)}changes{e(_query(only, ""))}"{"" if kind else current}>{say("すべて")}'
        f'<span class="n">{len(every)}</span></a>'
    ]
    kinds += [
        f'<a href="{e(home)}changes{e(_query(only, name))}"{current if name == kind else ""}>'
        f'{e(changes.KIND_NAMES[name][lang])}<span class="n">{counts[name]}</span></a>'
        for name in changes.KINDS
        if counts[name]
    ]
    code = ""
    if only and only.repository:
        code = f' · <a href="{e(only.repository)}">{say("{name} のソースコード（GitHub）", name=only.name(lang))}</a>'

    days = "".join(_day(day, found, lang, home, show_site=only is None) for day, found in changes.by_day(lines))
    if not days:
        empty = "この条件の変更はありません。" if every else "まだ何も載っていません。"
        days = f'<p class="lead">{say(empty)}</p>'
    feed = f"{home}changes.atom{_query(only, kind)}"
    page_title = f"{heading} · {only.name(lang)}" if only else f"{heading} · {title}"
    return (
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light dark">'
        f"<script>{THEME_SCRIPT}</script><title>{e(page_title)}</title>"
        f'<meta name="description" content="{e(lead)}">'
        f'<link rel="alternate" type="application/atom+xml" title="{e(heading)}" href="{e(feed)}">'
        f'<link rel="icon" href="{e(home)}favicon.svg" type="image/svg+xml">'
        f'<link rel="stylesheet" href="{e(web.asset("portal.css", home))}"></head>'
        f'<body class="notes"><header class="ln"><a class="brand" href="{e(home)}">{e(title)}</a>'
        f'<div class="tools">{theme_button(lang)}{i18n.menu(lang)}</div></header>'
        f'<main><div class="notes-head"><h1>{mark(heading, lang)}</h1><p class="lead">{mark(lead, lang)}</p>'
        f'<nav class="notes-sites" aria-label="{say("サイトで絞り込む")}">{"".join(links)}</nav>'
        f'<nav class="notes-kinds" aria-label="{say("種類で絞り込む")}">{"".join(kinds)}</nav>'
        f'<p class="notes-feed"><a href="{e(feed)}">{say("フィード（Atom）")}</a>{code}</p></div>'
        f'<div class="notes-days">{days}</div></main>'
        f'<footer class="foot"><div><p><a class="back" href="{e(home)}"><span class="arrow-back" aria-hidden="true">←</span>'
        f"{say('サイト一覧')}</a></p></div></footer></body></html>"
    )


def _day(day: date, found: list[dict], lang: str, home: str, show_site: bool) -> str:
    e = html.escape
    rows = "".join(_line(line, lang, home, show_site) for line in found)
    return (
        f'<section class="notes-day" id="d{day.isoformat()}"><h2><time datetime="{day.isoformat()}">'
        f"{e(i18n.full_day(lang, day))}</time></h2><ul>{rows}</ul></section>"
    )


def _line(line: dict, lang: str, home: str, show_site: bool) -> str:
    e = html.escape
    source = line["source"]
    kind = line["kind"]
    where = ""
    if show_site:
        target = home if source.mount == "/" else f"{source.mount}/"
        where = f'<a class="where" href="{e(target)}">{e(source.name(lang))}</a>'
    prs = ""
    if line["pr"] and source.repository:
        prs = (
            '<span class="prs">'
            + "".join(f'<a href="{e(source.repository)}/pull/{number}">#{number}</a>' for number in line["pr"])
            + "</span>"
        )
    return (
        f'<li class="note"><span class="kind kind-{kind}">{e(changes.KIND_NAMES[kind][lang])}</span>{where}'
        f"<p>{mark(changes.text(line, lang), lang)}</p>{prs}</li>"
    )


def feed(environ, sources: list[Source], title: str) -> bytes:
    """/changes.atom: the newest FEED_LINES lines of every site (or ``?site=``), in the visitor's language."""
    lang = i18n.chosen(environ)
    scheme = environ.get("wsgi.url_scheme", "http")
    host = environ.get("HTTP_HOST", "") or environ.get("SERVER_NAME", "")
    home = environ.get("SCRIPT_NAME", "") + "/"
    origin = f"{scheme}://{host}"
    only = chosen(environ, sources)
    kind = chosen_kind(environ)
    lines = [line for line in gather([only] if only else sources) if not kind or line["kind"] == kind][:FEED_LINES]
    x = xml_escape
    heading = changes.TITLE[lang]
    page_url = f"{origin}{home}changes" + _query(only, kind)
    updated = (lines[0]["day"] if lines else date(2026, 1, 1)).isoformat() + "T00:00:00+09:00"
    entries = []
    for line in lines:
        source = line["source"]
        name = source.name(lang)
        text = changes.text(line, lang)
        when = line["day"].isoformat() + "T00:00:00+09:00"
        anchor = f"{origin}{home}changes?site={source.mount}#d{line['day'].isoformat()}"
        key = f"{source.mount}:{line['day'].isoformat()}:" + hashlib.sha1(line["texts"]["ja"].encode()).hexdigest()[:12]
        entries.append(
            f"<entry><id>tag:{x(host or 'localhost')},2026:{x(key)}</id>"
            f"<title>{x(name)}: {x(changes.KIND_NAMES[line['kind']][lang])}</title>"
            f'<updated>{when}</updated><link href="{x(anchor)}"/>'
            f'<content type="text">{x(text)}</content></entry>'
        )
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="{lang}">'
        f"<id>{x(page_url)}</id><title>{x(heading)} · {x(only.name(lang) if only else title)}</title>"
        f'<updated>{updated}</updated><link rel="alternate" href="{x(page_url)}"/>'
        f'<link rel="self" href="{x(origin + home)}changes.atom{x(_query(only, kind))}"/><author><name>{x(title)}</name></author>'
        + "".join(entries)
        + "</feed>"
    ).encode("utf-8")
