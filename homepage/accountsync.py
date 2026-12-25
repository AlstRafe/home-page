"""アカウントのデータの同期: 端末（localStorage とクッキー）にある各サイトの記録を、全端末で同じにする。

``POST /_account/sync`` {"have": {鍵: 版}, "put": {鍵: [もとの版, 値か null]}}
→ {"keys": [ここで扱う鍵], "got": {鍵: [版, 値か null]}, "same": {鍵: 版}, "left": [預からなかった鍵]}

- 値は localStorage の文字列のまま。版は、そのアカウントの中で書くたびに増える数
- 端末が見ていた版と今の版が同じなら、端末のものに置き換える（外したお気に入りは外れる）。違えば（ほかの端末も
  変えていた、または初めて合わせる）、鍵ごとの決まり（``KEYS``）で両方を合わせる。何も黙って捨てない
- 端末ごとに選ぶもの（テーマ・文字の大きさ・言語・表示の切り替え）、下書き、控え（キャッシュ）は扱わない

送るのは homepage/common/account.js（ログインした端末だけが読み込む）。各サイトは何も変えていない。
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from urllib.parse import quote, unquote

BODY_BYTES = 1536 * 1024
VALUE_BYTES = 384 * 1024
USER_BYTES = 1024 * 1024

Merge = Callable[[object, object], object]


def _number(value, default: float = 0) -> float:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else default


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value) -> list:
    return value if isinstance(value, list) else []


def _both(old: dict, new: dict) -> dict:
    """両方の名前。端末のものの並びのまま（中身が同じなら、送ってきた文字列とも同じになる）。"""
    return {**new, **{name: value for name, value in old.items() if name not in new}}


def last(_old, new):
    """1 つの選択: 後から送ったもの。"""
    return new


def rows(*names: str, at: str = "", most: int = 100) -> Merge:
    """記録の並び: ``names`` が同じなら同じもの。``at`` があれば新しいほうを残して新しい順、なければ今の端末のものが先。"""

    def key(row) -> tuple:
        return tuple(str(row.get(name, "")).casefold() for name in names)

    def merge(old, new):
        found: dict[tuple, dict] = {}
        for row in [*_list(new), *_list(old)]:
            if isinstance(row, dict) and (
                key(row) not in found or (at and _number(row.get(at)) > _number(found[key(row)].get(at)))
            ):
                found[key(row)] = row
        merged = list(found.values())
        if at:
            merged.sort(key=lambda row: -_number(row.get(at)))
        return merged[:most]

    return merge


def values(most: int) -> Merge:
    """番号や名前の並び: 両方。"""

    def merge(old, new):
        return list(dict.fromkeys(v for v in [*_list(new), *_list(old)] if isinstance(v, (int, str))))[:most]

    return merge


def each(inner: Merge | None = None, at: str = "", most: int = 1000) -> Merge:
    """名前ごとの入れ物: 名前ごとに、``at`` の新しいほう、``inner`` で合わせたもの、または今の端末のもの。"""

    def merge(old, new):
        old = _dict(old)
        merged = _both(old, _dict(new))
        for name, value in merged.items():
            if name not in old or value is old[name]:
                continue
            if at:
                if _number(_dict(value).get(at)) < _number(_dict(old[name]).get(at)):
                    merged[name] = old[name]
            elif inner:
                merged[name] = inner(old[name], value)
        if at and len(merged) > most:
            merged = dict(sorted(merged.items(), key=lambda item: -_number(_dict(item[1]).get(at)))[:most])
        return merged

    return merge


def larger(old, new):
    return max(_number(old), _number(new))


def newer_mark(old, new):
    """NewsBridge の保存の印 [付けた 1 / 外した 0, 時刻]: 後から押したほう。"""
    stamp = lambda mark: _number(mark[1]) if isinstance(mark, list) and len(mark) == 2 else -1  # noqa: E731
    return new if stamp(new) >= stamp(old) else old


def muted(old, new):
    """NewsBridge の表示しない語と媒体 {w, s}: 両方。"""
    return {name: values(20)(_dict(old).get(name), _dict(new).get(name)) for name in ("w", "s")}


def progress(old, new):
    """CoreLab の進捗: 良いほうの成績を残す（js/game/engine.js の Progress.import と同じ決まり）。"""
    old, new = _dict(old), _dict(new)
    # 「進捗を消す」を押した時刻（reset）より前のものは戻さない
    if _number(old.get("reset")) != _number(new.get("reset")):
        return max(old, new, key=lambda data: _number(data.get("reset")))
    merged = _both(old, new)

    def best(name: str, better) -> None:
        a, b = _dict(old.get(name)), _dict(new.get(name))
        if a or b:
            both = _both(a, b)
            both.update({key: better(_dict(a[key]), _dict(b[key])) for key in a.keys() & b.keys() if a[key] != b[key]})
            merged[name] = both

    def record(a: dict, b: dict, *names: str) -> dict:
        out = _both(a, b)
        out.update({name: larger(a.get(name), b.get(name)) for name in names if name in out})
        return out

    def mission(a: dict, b: dict) -> dict:
        times = [r["best"] for r in (a, b) if _number(r.get("best")) > 0]
        return {**record(a, b, "stars", "xp", "plays", "last"), **({"best": min(times)} if times else {})}

    def test(a: dict, b: dict) -> dict:
        out = record(a, b, "best", "plays", "last")
        return {**out, **{name: True for name in ("passed", "timed") if a.get(name) or b.get(name)}}

    def shift(a: dict, b: dict) -> dict:
        top = max(b, a, key=lambda r: (_number(r.get("fixed")), -_number(r.get("mean"))))
        return {**top, **({"last": larger(a.get("last"), b.get("last"))} if "last" in a or "last" in b else {})}

    best("missions", mission)
    best("drills", test)
    best("exams", test)
    best("shifts", shift)
    best("srs", lambda a, b: max(b, a, key=lambda r: _number(r.get("due"))))
    a, b = _dict(old.get("daily")), _dict(new.get("daily"))
    if a and b:
        recent = max(b, a, key=lambda r: (str(r.get("last", "")), _number(r.get("streak"))))
        merged["daily"] = {**recent, **{key: larger(a.get(key), b.get(key)) for key in ("best", "days")}}
    if _list(old.get("history")):
        merged["history"] = rows("id", "at", at="at", most=100)(old.get("history"), new.get("history"))
    if _list(old.get("badges")):
        merged["badges"] = values(500)(old.get("badges"), new.get("badges"))
    for key in ("xp", "learnt"):
        if key in old:
            merged[key] = larger(old.get(key), new.get(key))
    if old.get("seenIntro"):
        merged["seenIntro"] = True
    made = [_number(data.get("created")) for data in (old, new) if _number(data.get("created")) > 0]
    if made:
        merged["created"] = min(made)
    return merged


PLAYER = ("name", "tag")
SAVED, MARKS = "newsbridge-saved", "newsbridge-saved-marks"
#: 鍵 -> 合わせ方。「cookie:」はクッキー（サーバーも読むもの。値は % で包まれている）
KEYS: dict[str, Merge] = {
    # 一覧のサーバー（homepage/common/common.js、homepage/survey/）
    "recent": rows("u", at="at", most=30),
    "recent-off": last,
    "survey": each(at="at"),
    # NewsBridge（印が先: 保存の並びは印に合わせる）
    MARKS: each(newer_mark),
    SAVED: values(200),
    "newsbridge-read": values(1000),
    "newsbridge-read-log": rows("i", "t", at="t", most=2000),
    "newsbridge-words": rows("w", "t", most=300),
    "newsbridge-alerts": values(20),
    "newsbridge-stamps": each(larger),
    "newsbridge-place": each(at="t", most=100),
    "cookie:newsbridge-topics": values(6),
    "cookie:newsbridge-sections": last,
    "cookie:newsbridge-mute": muted,
    # CoreLab
    "corelab.progress.v2": progress,
    "corelab.custom.v1": rows("id", at="updated", most=50),
    "corelab.reports": rows("id", at="at", most=60),
    # VAL Tracker
    "val.favorites": rows(*PLAYER, most=50),
    "val.recent": rows(*PLAYER, at="at", most=8),
    "val.numbers": rows(*PLAYER, at="at", most=8),
    "val.me": last,
    "val.teams": values(100),
    "val.crosshairs": rows("code", most=30),
    "val.goals": each(),
    "val.presets": each(rows("name", most=10)),
    # Y2 Converter
    "y2.choice": last,
    "y2.did": each(larger),
}
#: いつも合わせる（置き換えない）もの。CoreLab は開いている間の進捗をメモリに持ち、丸ごと書く: ほかの端末の分が
#: 届く前から開いていたページが、それを消してしまう
ALWAYS = {"corelab.progress.v2"}
#: owner の画面と書き出しでの、どのサイトの何か
SITES = (("newsbridge", "NewsBridge"), ("corelab", "CoreLab"), ("val.", "VAL Tracker"), ("y2.", "Y2 Converter"))


def site_of(key: str) -> str:
    bare = key.removeprefix("cookie:")
    return next((name for start, name in SITES if bare.startswith(start)), "Hangar")


def read(key: str, raw: str):
    return json.loads(unquote(raw) if key.startswith("cookie:") else raw)


def write(key: str, value) -> str:
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    try:
        text.encode()
    except UnicodeEncodeError:  # 途中で切れた絵文字（題名の切り詰め）: 元と同じ \\ud83d の形で
        text = json.dumps(value, separators=(",", ":"))
    return quote(text, safe="!~*'()") if key.startswith("cookie:") else text


def joined(key: str, old: str | None, new: str) -> str:
    """両方を合わせた値。片方が壊れていれば、もう片方。"""
    if old is None or old == new:
        return new
    try:
        before = read(key, old)
    except ValueError:
        return new
    return write(key, KEYS[key](before, read(key, new)))


def exchange(store, user_id: str, body: dict, now: float | None = None) -> dict:
    """1 回の同期（モジュールの説明を参照）。"""
    now = time.time() if now is None else now
    have, put = _dict(body.get("have")), _dict(body.get("put"))
    got: dict[str, list] = {}
    same: dict[str, int] = {}
    left: list[str] = []
    with store.lock:
        con = store.db()
        con.execute("BEGIN IMMEDIATE")
        try:
            held = {
                row["key"]: row
                for row in con.execute("SELECT key, rev, size FROM data WHERE user = ?", (user_id,)).fetchall()
            }
            rev = max((row["rev"] for row in held.values()), default=0)
            size = sum(row["size"] for row in held.values())

            def kept(key: str) -> str | None:  # 要るものだけ読む（何も変わっていない同期がいちばん多い）
                if key not in held:
                    return None
                return con.execute("SELECT value FROM data WHERE user = ? AND key = ?", (user_id, key)).fetchone()[0]

            for key in KEYS:
                current = held[key]["rev"] if key in held else 0
                sent = put.get(key)
                if not (isinstance(sent, list) and len(sent) == 2):
                    if key in have and current != have[key] and current:
                        got[key] = [current, kept(key)]
                    continue
                base, value = sent
                before = kept(key)
                try:
                    after = _next(key, before, value, fresh=base == current)
                    if key == SAVED and after is not None:
                        after = _as_marked(after, kept(MARKS))
                    grown = len((after or "").encode())
                except ValueError, TypeError, AttributeError, KeyError, IndexError, RecursionError:
                    left.append(key)
                    continue
                shrunk = size - (held[key]["size"] if key in held else 0)
                if grown > VALUE_BYTES or shrunk + grown > USER_BYTES:
                    left.append(key)
                    continue
                if after != before:
                    rev += 1
                    current = rev
                    size = shrunk + grown
                    held[key] = {"rev": current, "size": grown}
                    con.execute(
                        "INSERT OR REPLACE INTO data (user, key, value, size, rev, at) VALUES (?, ?, ?, ?, ?, ?)",
                        (user_id, key, after, grown, current, now),
                    )
                if after == value:
                    same[key] = current
                else:
                    got[key] = [current, after]
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
    return {"keys": list(KEYS), "got": got, "same": same, "left": left}


def _next(key: str, before: str | None, value, fresh: bool) -> str | None:
    """預かる値。``fresh``: 端末は今の版を見てから変えた。"""
    if value is None:  # 端末で消した。ほかの端末が変えていたなら、そちらを残す
        return None if fresh else before
    if not isinstance(value, str) or len(value) > VALUE_BYTES:
        raise ValueError(key)
    read(key, value)  # JSON でなければ預からない
    if fresh and key not in ALWAYS:
        return value
    return joined(key, before, value)


def _as_marked(saved: str, marks: str | None) -> str:
    """NewsBridge の保存した記事の並びから、印で外したものを除く（印だけにあるものは足す）。"""
    try:
        known = _dict(json.loads(marks or "{}"))
        ids = [n for n in _list(json.loads(saved)) if isinstance(n, int)]
    except ValueError:
        return saved
    on = lambda n: known.get(str(n), [1])[0] == 1  # noqa: E731
    wanted = [n for n in ids if on(n)]
    more = [int(n) for n, mark in known.items() if n.isdecimal() and mark[0] == 1 and int(n) not in wanted]
    more.sort(key=lambda n: -_number(known[str(n)][1]))
    return saved if wanted == ids and not more else write(SAVED, [*wanted, *more][:200])


def held(store, user_id: str) -> list:
    """そのアカウントの記録: (鍵, 値, 時刻)、サイトの順に。"""
    with store.lock:
        found = (
            store.db()
            .execute("SELECT key, value, at FROM data WHERE user = ? AND value IS NOT NULL", (user_id,))
            .fetchall()
        )
    order = list(KEYS)
    return sorted(
        ((row["key"], row["value"], row["at"]) for row in found),
        key=lambda row: order.index(row[0]) if row[0] in order else len(order),
    )


def export(store, user_id: str) -> dict:
    """本人が書き出すもの: サイト -> 鍵 -> 中身。"""
    out: dict[str, dict] = {}
    for key, value, _ in held(store, user_id):
        try:
            found = read(key, value)
        except ValueError:
            found = value
        out.setdefault(site_of(key), {})[key.removeprefix("cookie:")] = found
    return out


def forget(store, user_id: str, key: str, now: float | None = None) -> None:
    """1 つの記録を消す（端末にも、次に合わせたとき伝わる）。"""
    now = time.time() if now is None else now
    with store.lock:
        con = store.db()
        rev = con.execute("SELECT COALESCE(MAX(rev), 0) + 1 FROM data WHERE user = ?", (user_id,)).fetchone()[0]
        con.execute(
            "UPDATE data SET value = NULL, size = 0, rev = ?, at = ? WHERE user = ? AND key = ?",
            (rev, now, user_id, key),
        )
