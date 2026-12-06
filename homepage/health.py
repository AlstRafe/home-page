"""稼働状況: /status（訪問者向けのページ）と /status.json。

VM の見張り（deploy/watchdog.py、毎分）が各サーバーに答えたかどうかと答えるまでの時間を、JST の日ごとに
``state/uptime.json`` へ数えている。このページはそれを読んで、サイトごとに「いま」・直近 90 日の帯・30 日の稼働率・
動いている版（GitHub のコミット）と、2 分以上続いた停止の記録を出す。PC（見張りなし）では「記録なし」になる。

サーバーの割り当て: News Site・VAL Tracker は別のプロセス（homepage-news / homepage-val、homepage/split.py）、
サイト一覧・CoreLab・同じプロセスの Python サイトは homepage.service。後者はこのページを返している時点で動いている。
"""

from __future__ import annotations

import html
import json
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from homepage import i18n, ops, web
from homepage.pages import THEME_SCRIPT, theme_button
from homepage.phrases import mark
from homepage.status import JST

FILE = ops.STATE / "uptime.json"
MAIN = "homepage.service"
#: A check older than this (seconds) says nothing about "now" (the watchdog runs every minute).
FRESH = 300
DAYS = 90
MONTH = 30
OUTAGES = 10

TEXTS = {
    "稼働状況": {"ko": "가동 상태", "en-GB": "Status", "zh-TW": "運作狀態"},
    "各サイトがいま動いているか、この 90 日にどれだけ止まったかを載せています。サーバーが毎分、各サイトに問い合わせた記録です。": {
        "ko": "각 사이트가 지금 동작하는지, 최근 90일 동안 얼마나 멈췄는지 보여 줍니다. 서버가 매분 각 사이트에 물어본 기록입니다.",
        "en-GB": "Whether each site is up now, and how often it went down in the last 90 days. The server asks every site once a minute.",
        "zh-TW": "顯示各網站現在是否正常運作，以及最近 90 天停止了多少。這是伺服器每分鐘詢問各網站的紀錄。",
    },
    "すべて動いています": {"ko": "모두 정상입니다", "en-GB": "All sites are up", "zh-TW": "全部正常運作"},
    "応答していないサイトがあります": {
        "ko": "응답하지 않는 사이트가 있습니다",
        "en-GB": "A site is not answering",
        "zh-TW": "有網站沒有回應",
    },
    "まだ記録がありません": {"ko": "아직 기록이 없습니다", "en-GB": "Nothing recorded yet", "zh-TW": "尚無紀錄"},
    "動いています": {"ko": "정상", "en-GB": "Up", "zh-TW": "正常"},
    "応答なし": {"ko": "응답 없음", "en-GB": "Down", "zh-TW": "無回應"},
    "記録なし": {"ko": "기록 없음", "en-GB": "No record", "zh-TW": "無紀錄"},
    "確認できていません": {"ko": "확인되지 않음", "en-GB": "Not checked lately", "zh-TW": "近期未確認"},
    "{day}: {rate}（{checks} 回確認・記録の欠け 約 {hours} 時間）": {
        "ko": "{day}: {rate} ({checks}회 확인, 기록 빠짐 약 {hours}시간)",
        "en-GB": "{day}: {rate} ({checks} checks, about {hours} h not recorded)",
        "zh-TW": "{day}：{rate}（確認 {checks} 次，紀錄缺漏約 {hours} 小時）",
    },
    "{when} から": {"ko": "{when}부터", "en-GB": "since {when}", "zh-TW": "自 {when} 起"},
    "最終確認 {when}": {"ko": "마지막 확인 {when}", "en-GB": "Last checked {when}", "zh-TW": "最後確認 {when}"},
    "応答 {ms} ms": {"ko": "응답 {ms} ms", "en-GB": "Answered in {ms} ms", "zh-TW": "回應 {ms} ms"},
    "30 日の稼働率 {rate}": {
        "ko": "30일 가동률 {rate}",
        "en-GB": "{rate} up over 30 days",
        "zh-TW": "30 天運作率 {rate}",
    },
    "動いている版 {commit}（{when} に反映）": {
        "ko": "실행 중인 버전 {commit} ({when} 반영)",
        "en-GB": "Running {commit} (live since {when})",
        "zh-TW": "執行中的版本 {commit}（{when} 上線）",
    },
    "90 日前": {"ko": "90일 전", "en-GB": "90 days ago", "zh-TW": "90 天前"},
    "30 日前": {"ko": "30일 전", "en-GB": "30 days ago", "zh-TW": "30 天前"},
    "今日": {"ko": "오늘", "en-GB": "Today", "zh-TW": "今天"},
    "{day}: {rate}（{checks} 回確認）": {
        "ko": "{day}: {rate} ({checks}회 확인)",
        "en-GB": "{day}: {rate} ({checks} checks)",
        "zh-TW": "{day}：{rate}（確認 {checks} 次）",
    },
    "{day}: 記録なし": {"ko": "{day}: 기록 없음", "en-GB": "{day}: no record", "zh-TW": "{day}：無紀錄"},
    "{name} の 90 日": {"ko": "{name}의 90일", "en-GB": "{name}, last 90 days", "zh-TW": "{name} 的 90 天"},
    "停止の記録": {"ko": "중단 기록", "en-GB": "Past outages", "zh-TW": "停止紀錄"},
    "2 分以上続いた停止はありません。": {
        "ko": "2분 이상 이어진 중단은 없습니다.",
        "en-GB": "No outage has lasted two minutes or more.",
        "zh-TW": "沒有持續 2 分鐘以上的停止。",
    },
    "続いています": {"ko": "계속되는 중", "en-GB": "ongoing", "zh-TW": "仍在持續"},
    "{n} 分": {"ko": "{n}분", "en-GB": "{n} min", "zh-TW": "{n} 分鐘"},
    "{h} 時間 {n} 分": {"ko": "{h}시간 {n}분", "en-GB": "{h} h {n} min", "zh-TW": "{h} 小時 {n} 分鐘"},
    "時間内に答えませんでした": {
        "ko": "제시간에 응답하지 않음",
        "en-GB": "No answer in time",
        "zh-TW": "未在時限內回應",
    },
    "つながりませんでした": {"ko": "연결되지 않음", "en-GB": "Could not connect", "zh-TW": "無法連線"},
    "サーバーが止まっていました": {
        "ko": "서버가 멈춰 있었음",
        "en-GB": "The server was stopped",
        "zh-TW": "伺服器已停止",
    },
    "記録の欠けている時間は、VM ごと止まっていた（見張りも動いていなかった）時間です。": {
        "ko": "기록이 빠진 시간은 VM 전체가 멈춰 있던(감시도 동작하지 않던) 시간입니다.",
        "en-GB": "Gaps in the record are times when the whole server was off, the checks included.",
        "zh-TW": "紀錄缺漏的時間，是整台 VM 停止（監控也沒有運作）的時間。",
    },
    "いま応答がありません（{when} から）。": {
        "ko": "지금 응답이 없습니다 ({when}부터).",
        "en-GB": "Not answering right now (since {when}).",
        "zh-TW": "目前沒有回應（自 {when} 起）。",
    },
}
i18n.TEXTS.update(TEXTS)

_kept: dict = {}
_lock = threading.Lock()


@dataclass
class Row:
    """One line of the page: a site (or the list itself, mount "/") and what serves it."""

    mount: str
    name: str
    link: str
    unit: str
    commit: str = ""
    when: datetime | None = None
    repository: str = ""


def unit_for(mount: str, own_process: bool) -> str:
    """The systemd unit that answers ``mount`` on the VM (deploy/systemd, homepage/split.py)."""
    return f"homepage-{mount.strip('/')}.service" if own_process else MAIN


def read(file=None) -> dict:
    """state/uptime.json (read again only when it changed); {} when there is none (the PC) or it is broken."""
    file = FILE if file is None else file
    try:
        info = file.stat()
    except OSError:
        return {}
    stamp = (info.st_mtime_ns, info.st_size)
    with _lock:
        kept = _kept.get(file)
        if kept and kept[0] == stamp:
            return kept[1]
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    with _lock:
        _kept[file] = (stamp, data)
    return data


def _unit(data: dict, unit: str) -> dict:
    units = data.get("units")
    item = units.get(unit) if isinstance(units, dict) else None
    return item if isinstance(item, dict) else {}


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def now_state(row: Row, data: dict, now: float) -> dict:
    """{"state": "up" | "down" | "unknown", "ms", "checked" (epoch), "since" (epoch of the first failed check)}."""
    item = _unit(data, row.unit)
    last = item.get("last") if isinstance(item.get("last"), dict) else {}
    checked = _number(last.get("t"))
    fresh = checked is not None and 0 <= now - checked < FRESH
    ms = _number(last.get("ms"))
    found = {"state": "unknown", "ms": int(ms) if ms is not None else None, "checked": checked, "since": None}
    if fresh and last.get("ok") is False:
        found["state"] = "down"
        found["since"] = _number(item.get("since")) or checked
    elif (fresh and last.get("ok") is True) or row.unit == MAIN:
        found["state"] = "up"  # MAIN: このページを返しているプロセスそのもの
    return found


def days(data: dict, unit: str, today: date, count: int = DAYS) -> list[tuple[date, int, int]]:
    """(day, answered, checks) for the last ``count`` JST days, oldest first (0, 0 for a day without a record)."""
    counted = _unit(data, unit).get("days")
    counted = counted if isinstance(counted, dict) else {}
    found = []
    for back in range(count - 1, -1, -1):
        day = today - timedelta(days=back)
        value = counted.get(day.isoformat())
        if isinstance(value, list) and len(value) >= 2 and all(_number(v) is not None for v in value[:2]):
            answered, checks = int(value[0]), int(value[1])
            found.append((day, max(0, min(answered, checks)), max(0, checks)))
        else:
            found.append((day, 0, 0))
    return found


def rate(found: list[tuple[date, int, int]]) -> float | None:
    """Share of checks answered (0..1), or None without any check."""
    checks = sum(c for _, _, c in found)
    return sum(a for _, a, _ in found) / checks if checks else None


def outages(data: dict, rows: list[Row]) -> list[dict]:
    """The newest OUTAGES outages of the units on the page: {"names", "start", "end", "why"} (epochs)."""
    names: dict[str, list[str]] = {}
    for row in rows:
        names.setdefault(row.unit, []).append(row.name)
    listed = data.get("outages")
    found = []
    for item in reversed(listed if isinstance(listed, list) else []):
        if not isinstance(item, dict) or item.get("unit") not in names or _number(item.get("start")) is None:
            continue
        found.append(
            {
                "names": names[item["unit"]],
                "start": item["start"],
                "end": _number(item.get("end")),
                "why": item.get("why"),
            }
        )
        if len(found) >= OUTAGES:
            break
    return found


def why(lang: str, raw) -> str:
    """The watchdog's reason ("TimeoutError: …", "HTTP 502", "inactive") in plain words."""
    raw = raw if isinstance(raw, str) else ""
    if raw.startswith("HTTP "):
        return i18n.text(lang, "エラー {status}", status=raw[5:].strip())
    if raw == "inactive":
        return i18n.text(lang, "サーバーが止まっていました")
    if "Timeout" in raw or "timed out" in raw:
        return i18n.text(lang, "時間内に答えませんでした")
    return i18n.text(lang, "つながりませんでした")


def length(lang: str, seconds: float) -> str:
    minutes = max(1, round(seconds / 60))
    if minutes < 60:
        return i18n.text(lang, "{n} 分", n=minutes)
    return i18n.text(lang, "{h} 時間 {n} 分", h=minutes // 60, n=minutes % 60)


def _when(lang: str, epoch: float) -> str:
    return i18n.moment(lang, datetime.fromtimestamp(epoch, JST))


def _percent(value: float | None) -> str:
    if value is None:
        return "–"
    shown = f"{value * 100:.2f}".rstrip("0").rstrip(".")
    return f"{'99.99' if shown == '100' and value < 1 else shown}%"


def report(rows: list[Row], data: dict | None = None, now: float | None = None) -> dict:
    """/status.json: each site's state now, its 30-day rate and running commit, and the outages."""
    data = read() if data is None else data
    now = time.time() if now is None else now
    today = datetime.fromtimestamp(now, JST).date()
    sites = []
    for row in rows:
        state = now_state(row, data, now)
        sites.append(
            {
                "mount": row.mount,
                "name": row.name,
                "state": state["state"],
                "ms": state["ms"],
                "down_since": _iso(state["since"]),
                "checked": _iso(state["checked"]),
                "up_30d": _round(rate(days(data, row.unit, today, MONTH))),
                "commit": row.commit or None,
            }
        )
    return {
        "sites": sites,
        "outages": [
            {"sites": item["names"], "start": _iso(item["start"]), "end": _iso(item["end"]), "why": item["why"]}
            for item in outages(data, rows)
        ],
    }


def _iso(epoch) -> str | None:
    return None if epoch is None else datetime.fromtimestamp(epoch, JST).isoformat(timespec="seconds")


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 5)


def down_note(row: Row, data: dict, lang: str, home: str, now: float | None = None) -> str:
    """The line a site's section on the list shows while its server does not answer ("" otherwise)."""
    state = now_state(row, data, time.time() if now is None else now)
    if state["state"] != "down":
        return ""
    e = html.escape
    words = i18n.text(lang, "いま応答がありません（{when} から）。", when=_when(lang, state["since"]))
    return (
        f'<p class="down-note" role="status"><span class="dot down" aria-hidden="true"></span>{e(words)} '
        f'<a href="{e(home)}status">{e(i18n.text(lang, "稼働状況"))}</a></p>\n'
    )


def page(environ, rows: list[Row], title: str, data: dict | None = None, now: float | None = None) -> str:
    """The /status page in the visitor's language."""
    lang = i18n.chosen(environ)
    data = read() if data is None else data
    now = time.time() if now is None else now
    today = datetime.fromtimestamp(now, JST).date()
    e = html.escape
    say = lambda ja, **values: e(i18n.text(lang, ja, **values))  # noqa: E731
    home = environ.get("SCRIPT_NAME", "") + "/"
    heading = i18n.text(lang, "稼働状況")
    lead = i18n.text(
        lang,
        "各サイトがいま動いているか、この 90 日にどれだけ止まったかを載せています。サーバーが毎分、各サイトに問い合わせた記録です。",
    )
    states = [now_state(row, data, now) for row in rows]
    recorded = any(_unit(data, row.unit).get("last") for row in rows)
    if any(state["state"] == "down" for state in states):
        overall, look = "応答していないサイトがあります", "down"
    elif recorded:
        overall, look = "すべて動いています", "up"
    else:
        overall, look = "まだ記録がありません", "unknown"
    items = "".join(_row(row, state, data, today, lang) for row, state in zip(rows, states, strict=True))
    found = outages(data, rows)
    past = "".join(
        f'<li><span class="o-when">{e(_when(lang, item["start"]))}</span>'
        f'<span class="o-names">{e(" · ".join(item["names"]))}</span>'
        f'<span class="o-len">{e(length(lang, item["end"] - item["start"]) if item["end"] else i18n.text(lang, "続いています"))}'
        f'</span><span class="o-why">{e(why(lang, item["why"]))}</span></li>'
        for item in found
    )
    past = (
        f'<ol class="outages">{past}</ol>' if past else f'<p class="lead">{say("2 分以上続いた停止はありません。")}</p>'
    )
    return (
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light dark">'
        f"<script>{THEME_SCRIPT}</script><title>{e(heading)} · {e(title)}</title>"
        f'<meta name="description" content="{e(lead)}">'
        f'<link rel="icon" href="{e(home)}favicon.svg" type="image/svg+xml">'
        f'<link rel="stylesheet" href="{e(web.asset("portal.css", home))}"></head>'
        f'<body class="notes status-page"><header class="ln"><a class="brand" href="{e(home)}">{e(title)}</a>'
        f'<div class="tools">{theme_button(lang)}{i18n.menu(lang)}</div></header>'
        f'<main><div class="notes-head"><h1>{mark(heading, lang)}</h1><p class="lead">{mark(lead, lang)}</p>'
        f'<p class="overall {look}" role="status"><span class="dot {look}" aria-hidden="true"></span>{say(overall)}</p>'
        f'</div><ul class="health">{items}</ul>'
        f'<section class="notes-day outage-list" aria-labelledby="outages-head"><h2 id="outages-head">{say("停止の記録")}</h2>'
        f'<div>{past}<p class="gap-note">{say("記録の欠けている時間は、VM ごと止まっていた（見張りも動いていなかった）時間です。")}</p>'
        f'<p class="notes-feed"><a href="{e(home)}status.json">status.json</a></p></div></section></main>'
        f'<footer class="foot"><div><p><a class="back" href="{e(home)}"><span class="arrow-back" aria-hidden="true">←</span>'
        f"{say('サイト一覧')}</a></p></div></footer></body></html>"
    )


def _row(row: Row, state: dict, data: dict, today: date, lang: str) -> str:
    e = html.escape
    say = lambda ja, **values: e(i18n.text(lang, ja, **values))  # noqa: E731
    look = state["state"]
    word = {
        "up": "動いています",
        "down": "応答なし",
        "unknown": "確認できていません" if state["checked"] else "記録なし",
    }[look]
    facts = []
    if look == "down" and state["since"]:
        facts.append(say("{when} から", when=_when(lang, state["since"])))
    if state["ms"] is not None and look == "up":
        facts.append(say("応答 {ms} ms", ms=state["ms"]))
    if state["checked"]:
        facts.append(say("最終確認 {when}", when=_when(lang, state["checked"])))
    found = days(data, row.unit, today)
    month = rate(found[-MONTH:])
    if month is not None:
        facts.append(say("30 日の稼働率 {rate}", rate=_percent(month)))
    if row.commit:
        short = e(row.commit[:7])
        commit = f'<a href="{e(row.repository)}/commit/{e(row.commit)}">{short}</a>' if row.repository else short
        when = e(i18n.moment(lang, row.when.astimezone(JST))) if row.when else ""
        key = "動いている版 {commit}（{when} に反映）"
        facts.append(e(TEXTS[key].get(lang, key)).format(commit=commit, when=when) if when else commit)
    minutes = (datetime.now(JST) - datetime.combine(today, datetime.min.time(), JST)).total_seconds() // 60
    bars = "".join(
        _bar(day, answered, checks, lang, int(minutes) if day == today else 1440) for day, answered, checks in found
    )
    return (
        f'<li class="health-row"><div class="h-head"><a class="h-name" href="{e(row.link)}">{e(row.name)}</a>'
        f'<span class="h-state {look}"><span class="dot {look}" aria-hidden="true"></span>{say(word)}</span></div>'
        f'<p class="h-facts">{"<span>" + "</span><span>".join(facts) + "</span>" if facts else ""}</p>'
        f'<div class="bars" role="img" aria-label="{say("{name} の 90 日", name=row.name)}">{bars}</div>'
        f'<div class="bars-scale"><span class="far">{say("90 日前")}</span><span class="near">{say("30 日前")}</span>'
        f"<span>{say('今日')}</span></div></li>"
    )


def _bar(day: date, answered: int, checks: int, lang: str, expected: int = 1440) -> str:
    """One day's bar: green, amber (under 99.9 %), red (under 99 %), grey without a check; paler when the
    record has holes (the watchdog checks once a minute: ``expected`` checks in a whole day)."""
    label = i18n.full_day(lang, day)
    if not checks:
        return f'<span class="d none" title="{html.escape(i18n.text(lang, "{day}: 記録なし", day=label))}"></span>'
    share = answered / checks
    look = "ok" if share >= 0.999 else "minor" if share >= 0.99 else "major"
    missing = max(0, expected - checks)
    if missing > max(30, expected * 0.05):
        look += " gap"
        tip = i18n.text(
            lang,
            "{day}: {rate}（{checks} 回確認・記録の欠け 約 {hours} 時間）",
            day=label,
            rate=_percent(share),
            checks=checks,
            hours=max(1, round(missing / 60)),
        )
    else:
        tip = i18n.text(lang, "{day}: {rate}（{checks} 回確認）", day=label, rate=_percent(share), checks=checks)
    return f'<span class="d {look}" title="{html.escape(tip)}"></span>'
