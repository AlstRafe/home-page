"""全サイト横断の検索: 1 つの言葉で、どのサイトの中に何があるかを出す。

- ``/search?q=…``: 結果のページ（サイトごとに、見つかったものとそのサイトでの続き）
- ``/_common/find.json?q=…``: 同じものを、どのサイトでも Ctrl+K の欄（homepage/common/common.js）の下へ

サイトの答え方（どれも任意。何も無いサイトは「そのサイトで検索」だけ出る）:

- Python のサイト: ``site()`` の返す ``find(words, lang)`` -> ``[(題名, サイト内のパス, ひとこと), ...]``
- フォルダのサイト: sites.toml の ``find = "find.json"``（題名とひとことを 4 言語で持つ一覧。ここで探す。``in_file``）
- sites.toml の ``takes = "正規表現"``: その形の言葉（Riot ID、YouTube のリンク）はそのサイトがそのまま受け取る。先頭に出す。
  ``takes_only = true`` のサイト（Y2 Converter）の検索はほかの言葉を受け取らないので、「そのサイトで検索」は出さず、
  ``find`` の答えだけを出す（``only_takes``）
"""

from __future__ import annotations

import html
import json
import re
import threading
import time
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl, quote

from homepage import i18n, web
from homepage.phrases import mark

#: 1 つのサイトから出す数と、答えを待つ秒（遅いサイトは「そのサイトで検索」だけになる）
ITEMS = 5
WAIT = 2.5
#: 同じ言葉の答えを使い回す秒と数（打つたびに 4 つのサイトへ聞くので）
KEEP_SECONDS = 180.0
KEPT = 400
#: 言葉の長さ（1 文字では探さない。欄に入るのは CHARACTERS まで）
SHORTEST = 2
CHARACTERS = 200

#: ひらがなはカタカナと同じに、「ヴァンダル」は、ふだん書かれる「バンダル」と同じに（VAL Tracker の find.py と同じ）。
_KANA = {code: code + 0x60 for code in range(0x3041, 0x3097)}
_VU = {"ヴァ": "バ", "ヴィ": "ビ", "ヴェ": "ベ", "ヴォ": "ボ", "ヴ": "ブ"}

_kept: OrderedDict = OrderedDict()
_lock = threading.Lock()


@dataclass
class Group:
    """1 つのサイトの答え。direct: 言葉をそのまま受け取るサイト（takes）。"""

    mount: str
    name: str
    items: list = field(default_factory=list)
    #: そのサイトの検索（言葉を入れたアドレス。検索の無いサイトは ""）
    more: str = ""
    direct: bool = False


def words(environ) -> str:
    asked = dict(parse_qsl(web.wsgi_text(environ.get("QUERY_STRING", ""))))
    return " ".join(asked.get("q", "").split())[:CHARACTERS]


def folded(text: str) -> str:
    """見比べるときの形: 全角・半角、大文字・小文字、ひらがな・カタカナ（変換する前の「じぇっと」）の違いを無くす。"""
    text = " ".join(unicodedata.normalize("NFKC", text).casefold().split()).translate(_KANA)
    return re.sub("ヴ[ァィェォ]?", lambda found: _VU[found[0]], text)


def rank(title: str, asked: str) -> int:
    """題名の当てはまり具合: 同じ 4、その言葉で始まる 3（"CKA" と「CKA 対策」）、続きのある始まり 2（"CKAD"）、含む 1、ほか 0。"""
    title, asked = folded(title), folded(asked)
    if title == asked:
        return 4
    if title.startswith(asked):
        return 2 if re.match("[a-z0-9]", title[len(asked) :]) else 3
    return int(_within(asked, title))


def _within(part: str, text: str) -> bool:
    """``part`` が ``text`` にあるか。英数字は語の頭だけ（"ion" は "Ion" に当たり、"Dimension" には当たらない）。"""
    if part not in text:
        return False
    return not part[:1].isascii() or re.search(rf"(?<![a-z0-9]){re.escape(part)}", text) is not None


def clean(found) -> list[tuple[str, str, str]]:
    """サイトの答えのうち、(題名, / で始まるパス, ひとこと) の形のものだけを ITEMS 個まで。"""
    rows = []
    for item in found if isinstance(found, (list, tuple)) else ():
        if not isinstance(item, (list, tuple)) or len(item) not in (2, 3):
            continue
        title, path, note = (*item, "")[:3]
        if isinstance(title, str) and title.strip() and isinstance(path, str) and path.startswith("/"):
            rows.append((title.strip(), path, note if isinstance(note, str) else ""))
    return rows[:ITEMS]


def in_file(file: Path, asked: str, lang: str) -> list[tuple[str, str, str]]:
    """フォルダのサイトの一覧（``[{"t": 題名, "p": パス, "n": ひとこと, "k": ほかの言葉}, ...]``。t と n は言語ごとの
    表でもよい）から、どの言葉も含むもの。どの言語の題名でも当たり、題名の当てはまるものが先。"""
    parts = folded(asked).split()
    found = []
    for order, (entry, text) in enumerate(_entries(file, web.stamp(file))):
        if all(_within(part, text) for part in parts):
            title = _said(entry["t"], lang)
            best = max(rank(one, asked) for one in _all(entry["t"]))
            found.append((-best, order, (title, entry["p"], _said(entry.get("n", ""), lang))))
    found.sort(key=lambda row: row[:2])
    return [row[2] for row in found[:ITEMS]]


@lru_cache(maxsize=8)
def _entries(file: Path, stamp) -> list[tuple[dict, str]]:
    """一覧の中身と、探す相手の文字（題名はどの言語でも、ほかの言葉、パス）。ファイルが変わると読み直す。"""
    rows = json.loads(web.read(file).decode("utf-8"))
    return [
        (row, folded(" ".join([*_all(row["t"]), str(row.get("k", "")), row["p"]])))
        for row in rows
        if isinstance(row, dict) and row.get("t") and str(row.get("p", "")).startswith("/")
    ]


def _all(value) -> list[str]:
    return [str(text) for text in value.values()] if isinstance(value, dict) else [str(value)]


def _said(value, lang: str) -> str:
    return str(value.get(lang, value.get(i18n.DEFAULT, ""))) if isinstance(value, dict) else str(value)


def _ask(site, asked: str, lang: str) -> list[tuple[str, str, str]]:
    """そのサイトの答え（少しの間は前の答え）。失敗したサイトは空。"""
    key = (site.mount, lang, folded(asked))
    with _lock:
        kept = _kept.get(key)
        if kept and time.monotonic() - kept[0] < KEEP_SECONDS:
            _kept.move_to_end(key)
            return kept[1]
    try:
        found = clean(site.find(asked, lang))
    except Exception:  # 1 つのサイトの失敗で検索は止めない
        return []
    with _lock:
        _kept[key] = (time.monotonic(), found)
        while len(_kept) > KEPT:
            _kept.popitem(last=False)
    return found


def forget() -> None:
    """覚えている答えを消す（テスト用）。"""
    with _lock:
        _kept.clear()


def gather(sites: list, asked: str, lang: str) -> list[Group]:
    """見えるサイトすべての答え。言葉をそのまま受け取るサイト、題名がいちばん当てはまるサイト、残り（一覧の順）の順に。"""
    answers: dict[str, list] = {}
    threads = []
    if len(asked) >= SHORTEST:
        for site in sites:
            if site.find and not _direct(site, asked):

                def ask(site=site):
                    answers[site.mount] = _ask(site, asked, lang)

                threads.append(threading.Thread(target=ask, name=f"find {site.mount}", daemon=True))
    for thread in threads:
        thread.start()
    until = time.monotonic() + WAIT
    for thread in threads:
        thread.join(max(0.0, until - time.monotonic()))
    groups = []
    for site in sites:
        items = [(title, site.mount + path, note) for title, path, note in answers.get(site.mount, [])]
        direct = _direct(site, asked)
        there = site.search and (direct or not only_takes(site))
        more = site.mount + site.search.replace("{q}", quote(asked, safe="")) if there else ""
        if items or more:
            groups.append(Group(site.mount, site.say(lang, "name"), items, more, direct))
    groups.sort(key=lambda group: (-group.direct, -max((rank(item[0], asked) for item in group.items), default=-1)))
    return groups


def _direct(site, asked: str) -> bool:
    return bool(asked and site.takes and site.search and site.takes.search(asked))


def only_takes(site) -> bool:
    """検索の欄が、決まった形の言葉（YouTube のリンク）だけを受け取るサイト。中を探せないサイトもそう扱う。"""
    return bool(site.takes and (site.takes_only or not site.find))


def as_json(groups: list[Group], asked: str, lang: str) -> bytes:
    """Ctrl+K の欄へ。題名は 2 行に折れるので、文節の間に改行できる印を入れておく。"""
    from homepage.common import broken

    data = {
        "q": asked,
        "sites": [
            {
                "mount": group.mount,
                "items": [(broken(title, lang), path, note) for title, path, note in group.items],
                "direct": group.direct,
            }
            for group in groups
            if group.items or group.direct
        ],
    }
    return json.dumps(data, ensure_ascii=False).encode()


def form(home: str, lang: str, asked: str = "", focus: bool = False) -> str:
    """全サイトを探す欄（検索のページと 404）。"""
    e = html.escape
    label = i18n.text(lang, "全サイトを検索")
    return (
        f'<form class="find find-all" action="{e(home)}search" method="get" role="search" aria-label="{e(label)}">'
        f'<input type="search" name="q" value="{e(asked)}" aria-label="{e(label)}" '
        f'placeholder="{e(i18n.text(lang, "記事・コマンド・Riot ID など"))}" maxlength="{CHARACTERS}" required '
        f'autocapitalize="off" spellcheck="false" enterkeyhint="search"{" autofocus" if focus else ""}>'
        f'<button type="submit">{e(i18n.text(lang, "検索"))}</button></form>'
    )


def _pages(own: list[tuple[str, str, str]], asked: str) -> list[tuple[str, str]]:
    """一覧のページとサイトのうち、どの言葉も含むもの。ほかの言葉にそのままあれば、名前が同じなのと同じに先へ。"""
    parts = folded(asked).split()
    found = []
    for name, href, others in own:
        text = folded(f"{name} {others}")
        if parts and all(part in text for part in parts):
            called = [folded(other) for other in others.split(",")]
            found.append((4 if " ".join(parts) in called else rank(name, asked), name, href))
    found.sort(key=lambda row: -row[0])
    return [(name, href) for _, name, href in found]


def page(environ, sites: list, own: list[tuple[str, str, str]], title: str) -> str:
    """``/search?q=…``: サイトごとの答え。own: 一覧のページとサイトの (名前, アドレス, 同じに探すほかの言葉)、
    言葉を含むものを先頭の区画に。"""
    from homepage.pages import shell

    lang = i18n.chosen(environ)
    home = environ.get("SCRIPT_NAME", "") + "/"
    e = html.escape
    say = lambda ja, **values: i18n.text(lang, ja, **values)  # noqa: E731
    asked = words(environ)
    heading = say("「{q}」の検索結果", q=asked) if asked else say("全サイトを検索")
    groups = gather(sites, asked, lang) if asked else []
    pages = _pages(own, asked)[:ITEMS]
    for group in groups:  # 上の区画に出すページは、サイトの答えでくり返さない
        group.items = [item for item in group.items if item[1] not in {href for _, href in pages}]
    parts = []
    for group in groups:
        if group.direct:  # この形の言葉を受け取るサイト: 開くボタンを先頭に
            parts.append(
                f'<section class="notes-day"><h2>{e(group.name)}</h2><div><p class="go"><a class="open" '
                f'href="{e(group.more)}">{e(say("{site} で開く", site=group.name))}</a></p></div></section>'
            )
    if pages:
        rows = "".join(f'<li><a href="{e(href)}">{mark(name, lang)}</a></li>' for name, href in pages)
        parts.append(
            f'<section class="notes-day"><h2>{e(say("ページ"))}</h2><div><ol class="hits">{rows}</ol></div></section>'
        )
    for group in groups:
        if not group.items:
            continue
        rows = "".join(
            f'<li><a href="{e(href)}">{mark(name, lang)}</a>{f"<small>{mark(note, lang)}</small>" if note else ""}</li>'
            for name, href, note in group.items
        )
        more = (
            f'<p class="more"><a href="{e(group.more)}">{e(say("{site} でもっと探す", site=group.name))}'
            f'<span aria-hidden="true"> ›</span></a></p>'
            if group.more
            else ""
        )
        parts.append(
            f'<section class="notes-day"><h2>{e(group.name)}</h2><div><ol class="hits">{rows}</ol>{more}</div></section>'
        )
    rest = [group for group in groups if not group.items and not group.direct and group.more]
    if (
        asked and not parts and any(site.find for site in sites)
    ):  # 中を探せるサイトが 1 つも無ければ、各サイトの検索だけ
        parts.append(
            f'<section class="notes-day"><h2>{e(say("見つかりません"))}</h2><div><p>'
            f"{mark(say('別の言葉か、短い言葉でも試してください。'), lang)}</p></div></section>"
        )
    if rest:  # 見つからなかった（か、答えられない）サイト: その検索へ
        rows = "".join(
            f'<li><a href="{e(group.more)}">{e(say("{site} で検索", site=group.name))}</a></li>' for group in rest
        )
        label = say("ほかのサイト") if len(rest) < len(groups) else say("サイトごとに検索")
        parts.append(f'<section class="notes-day"><h2>{e(label)}</h2><div><ul class="hits">{rows}</ul></div></section>')
    if not asked:  # まだ何も入れていない: どのサイトが何を受け取るか
        rows = "".join(
            f'<li><a href="{e(site.mount)}/">{e(site.say(lang, "name"))}</a>'
            f"<small>{mark(site.say(lang, 'search_hint'), lang)}</small></li>"
            for site in sites
            if site.search
        )
        parts.append(
            f'<section class="notes-day"><h2>{e(say("入れられるもの"))}</h2><div><ul class="hits">{rows}</ul></div></section>'
        )
    main = (
        f'<div class="notes-head"><h1>{mark(heading, lang)}</h1>{form(home, lang, asked, focus=not asked)}</div>'
        f'<div class="notes-days found">{"".join(parts)}</div>'
    )
    head = '<meta name="robots" content="noindex">'
    return shell(lang, home, f"{e(heading)} · {e(title)}", main, brand=title, body="notes search", head=head)
