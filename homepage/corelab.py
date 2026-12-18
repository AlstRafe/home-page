"""CoreLab（/infra）が使うサーバー側の小さな保管場所。CoreLab 自体は静的ファイルのまま。

- 端末間の同期 ``POST /_corelab/sync``（同じオリジンのページから、JSON）
    {"op": "new", "data": {...}}          → {"code": "ABCDEFGHJKMN"}（英大文字と数字 12 文字、紛らわしい字なし）
    {"op": "get", "code": "..."}          → {"data": {...}, "at": 秒}  / 無ければ 404 {"error": "missing"}
    {"op": "put", "code": "...", "data"}  → {"at": 秒}
    {"op": "drop", "code": "..."}         → {"ok": true}
  data は CoreLab の進捗と自作ミッション（中身は見ない。256 KB まで）。90 日使われないコードは消す。
- 解き方の比較 ``POST /_corelab/runs`` {mission, lines, seconds, route}、``GET /_corelab/runs?mission=<id>``
  クリア 1 回ごとの行数・秒数・使ったコマンド名の並び（引数は CoreLab が送らない。ここでも名前の形しか通さない）。
  誰の記録かは持たない（IP も Cookie も残さない）。ミッションごとに新しい 2000 件まで。

保管先は instance/corelab/corelab.sqlite3。名前やメールアドレスは持たない。
"""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
import statistics
import threading
import time
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs

from homepage import HOME

PATH = HOME / "instance" / "corelab" / "corelab.sqlite3"
ROUTES = ("/_corelab/sync", "/_corelab/runs")
SYNC_BYTES = 256 * 1024
RUN_BYTES = 4096
CODES_MAX = 20000
KEEP_SECONDS = 90 * 86400
RUNS_PER_MISSION = 2000
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE = re.compile(r"[A-HJ-NP-Z2-9]{12}")
MISSION = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
COMMAND = re.compile(r"[a-z0-9][a-z0-9._+-]{0,23}( [a-z][a-z-]{0,23})?")

_lock = threading.Lock()
_opened: dict[Path, sqlite3.Connection] = {}


def _db(path: Path = PATH) -> sqlite3.Connection:
    con = _opened.get(path)
    if con is None:
        path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("CREATE TABLE IF NOT EXISTS sync (code TEXT PRIMARY KEY, data TEXT NOT NULL, at REAL NOT NULL)")
        con.execute(
            "CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, mission TEXT NOT NULL,"
            " lines INTEGER NOT NULL, seconds INTEGER NOT NULL, route TEXT NOT NULL)"
        )
        con.execute("CREATE INDEX IF NOT EXISTS runs_mission ON runs (mission, id)")
        _opened[path] = con
    return con


def _expire(con: sqlite3.Connection, now: float) -> None:
    con.execute("DELETE FROM sync WHERE at < ?", (now - KEEP_SECONDS,))


def sync(body: dict, path: Path = PATH, now: float | None = None) -> tuple[str, dict]:
    """One sync request: (HTTP status, answer)."""
    now = time.time() if now is None else now
    op = body.get("op")
    code = body.get("code")
    data = body.get("data")
    if op in ("new", "put"):
        if not isinstance(data, dict):
            return "400 Bad Request", {"error": "body"}
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        if len(text.encode()) > SYNC_BYTES:
            return "413 Content Too Large", {"error": "size"}
    elif op not in ("get", "drop"):
        return "400 Bad Request", {"error": "body"}
    if op != "new" and not (isinstance(code, str) and CODE.fullmatch(code)):
        return "400 Bad Request", {"error": "format"}
    with _lock:
        con = _db(path)
        _expire(con, now)
        if op == "new":
            if con.execute("SELECT COUNT(*) FROM sync").fetchone()[0] >= CODES_MAX:
                return "503 Service Unavailable", {"error": "full"}
            while True:
                code = "".join(secrets.choice(ALPHABET) for _ in range(12))
                if not con.execute("SELECT 1 FROM sync WHERE code = ?", (code,)).fetchone():
                    break
            con.execute("INSERT INTO sync VALUES (?, ?, ?)", (code, text, now))
            return "200 OK", {"code": code}
        row = con.execute("SELECT data FROM sync WHERE code = ?", (code,)).fetchone()
        if op == "drop":
            con.execute("DELETE FROM sync WHERE code = ?", (code,))
            return "200 OK", {"ok": True}
        if row is None:
            return "404 Not Found", {"error": "missing"}
        if op == "get":
            con.execute("UPDATE sync SET at = ? WHERE code = ?", (now, code))
            return "200 OK", {"data": json.loads(row[0]), "at": int(now)}
        con.execute("UPDATE sync SET data = ?, at = ? WHERE code = ?", (text, now, code))
        return "200 OK", {"at": int(now)}


def add_run(body: dict, path: Path = PATH) -> tuple[str, dict]:
    mission, lines, seconds, route = (body.get(k) for k in ("mission", "lines", "seconds", "route"))
    if not (
        isinstance(mission, str)
        and MISSION.fullmatch(mission)
        and type(lines) is int
        and 0 < lines <= 5000
        and type(seconds) is int
        and 0 <= seconds <= 86400
        and isinstance(route, list)
        and len(route) <= 40
        and all(isinstance(c, str) and COMMAND.fullmatch(c) for c in route)
    ):
        return "400 Bad Request", {"error": "body"}
    with _lock:
        con = _db(path)
        con.execute(
            "INSERT INTO runs (mission, lines, seconds, route) VALUES (?, ?, ?, ?)",
            (mission, lines, seconds, "\n".join(route)),
        )
        con.execute(
            "DELETE FROM runs WHERE mission = ? AND id <= (SELECT id FROM runs WHERE mission = ? ORDER BY id DESC LIMIT 1 OFFSET ?)",
            (mission, mission, RUNS_PER_MISSION),
        )
    return "200 OK", {"ok": True}


def runs(mission: str, path: Path = PATH) -> tuple[str, dict]:
    """The mission's numbers: how many clears, commands and seconds (quartiles), the commands most used."""
    if not MISSION.fullmatch(mission or ""):
        return "400 Bad Request", {"error": "mission"}
    with _lock:
        rows = _db(path).execute("SELECT lines, seconds, route FROM runs WHERE mission = ?", (mission,)).fetchall()
    n = len(rows)
    if not n:
        return "200 OK", {"n": 0}
    lines = sorted(r[0] for r in rows)
    seconds = sorted(r[1] for r in rows)

    def quart(values: list[int]) -> dict:
        if len(values) < 2:
            return {"p25": values[0], "median": values[0], "p75": values[0]}
        q = statistics.quantiles(values, n=4, method="inclusive")
        return {"p25": round(q[0]), "median": round(q[1]), "p75": round(q[2])}

    used: Counter = Counter()
    routes: Counter = Counter()
    for r in rows:
        names = r[2].split("\n") if r[2] else []
        used.update(set(names))
        if names:
            routes[tuple(names)] += 1
    return "200 OK", {
        "n": n,
        "lines": quart(lines),
        "seconds": quart(seconds),
        "commands": [[c, round(k * 100 / n)] for c, k in used.most_common(8)],
        "routes": [{"route": list(r), "n": k} for r, k in routes.most_common(3) if k > 1 or n == 1],
    }


def route(environ, start_response, path: str):
    from homepage import common

    def answer(status: str, data: dict):
        body = json.dumps(data, ensure_ascii=False).encode()
        start_response(
            status,
            [
                ("Content-Type", "application/json; charset=utf-8"),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"),
                ("X-Content-Type-Options", "nosniff"),
            ],
        )
        return [body]

    method = environ.get("REQUEST_METHOD", "GET")
    if path == "/_corelab/runs" and method in ("GET", "HEAD"):
        mission = parse_qs(environ.get("QUERY_STRING", "")).get("mission", [""])[0]
        return answer(*runs(mission))
    if method != "POST":
        return answer("405 Method Not Allowed", {"error": "method"})
    body = common.read_json(environ, SYNC_BYTES + 1024 if path == "/_corelab/sync" else RUN_BYTES)
    if body is None:
        return answer("400 Bad Request", {"error": "body"})
    return answer(*(sync(body) if path == "/_corelab/sync" else add_run(body)))
