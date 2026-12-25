"""全サイト共通のアカウント: 名前もメールアドレスも要らず、「合言葉コード」だけで入る。

- コードはサーバーが作る 16 文字（80 ビット）で、作ったときに 1 度だけ見せる。ここに残すのは SHA-256 だけ。人が考えた
  パスワードと違って当てられない長さなので、遅いハッシュ（scrypt）は要らず、VM の小さな CPU を使わない
- 入った端末は ``COOKIE``（端末ごとの乱数、``devices`` に SHA-256）で見分け、1 台ずつログアウトさせられる
- 権限は 3 つ: 訪問者（今までどおり、データは端末の中だけ）、利用者（データを全端末で同期。各サイトから見れば訪問者の
  まま）、owner（全部）。owner は /owner のパスワードで入った端末でアカウントを作るか「owner にする」を押したもの。
  そのコードで入った端末には、owner の cookie（homepage/owner.py）も渡す。/owner のパスワードを決め直すと鍵が変わり、
  どのアカウントも owner でなくなる（コードが漏れたときの非常口）
- 履歴（``log``）: ログインなどの日時（秒まで）・IP アドレス・端末。本人は自分のものを見るだけ、owner は全員のものを見て、
  メモを付け、消せる

データの同期は homepage/accountsync.py、ページは homepage/accountpages.py。保管先は owner.json と同じフォルダの
accounts.sqlite3（deploy/backup.py が毎日写しを取る）。一覧のプロセスだけが開く。
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import socket
import sqlite3
import threading
import time
from collections import deque
from pathlib import Path

from homepage import owner as owner_login

FILE = owner_login.FILE.with_name("accounts.sqlite3")
#: 断ったもの（ownerpage.py が目立たせる）。同じ所から続けば 1 行にまとめて数える（推し量る人が履歴を埋められない）
REFUSED = ("wrong", "busy", "account-wrong", "account-stopped")
#: 続けて同じなら 1 行にまとめるもの
REPEATED = (*REFUSED, "admin-view")
COOKIE = "__Host-user"
#: 端末がログインしたままでいる長さ（cookie の上限）。使うたびに延びる
SECONDS = owner_login.SECONDS
#: 読み違えやすい I O 0 1 を除いた 32 文字 × 16 = 80 ビット
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 16
CODE = re.compile(rf"[{ALPHABET}]{{{CODE_LENGTH}}}")
NAME_MAX = 24
MEMO_MAX = 80
USERS_MAX = 2000
DEVICES_MAX = 20
#: これだけ使われないアカウントは消す（owner のものは残す）
UNUSED_SECONDS = 400 * 86400
#: 履歴を残す長さ
LOG_SECONDS = 365 * 86400
LOG_MAX = 50_000
#: 全員ぶんまとめて、(秒, 回数)。同じ所からは ``NEAR``
NEW_LIMITS = ((3600, 60), (86400, 300))
NEW_NEAR = ((3600, 5), (86400, 10))
WRONG_NEAR = ((60, 10), (3600, 60))
#: 「最後に使った時刻」を書くのは、この間に 1 度
SEEN_EVERY = 3600

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, code BLOB NOT NULL UNIQUE, name TEXT NOT NULL, made REAL NOT NULL, seen REAL NOT NULL,
    stopped INTEGER NOT NULL DEFAULT 0, owner TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY, token BLOB NOT NULL UNIQUE, user TEXT NOT NULL, tag TEXT NOT NULL, name TEXT NOT NULL,
    ip TEXT NOT NULL, made REAL NOT NULL, seen REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS devices_user ON devices (user);
CREATE TABLE IF NOT EXISTS data (
    user TEXT NOT NULL, key TEXT NOT NULL, value TEXT, size INTEGER NOT NULL, rev INTEGER NOT NULL, at REAL NOT NULL, PRIMARY KEY (user, key)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS log (
    id INTEGER PRIMARY KEY, at REAL NOT NULL, do TEXT NOT NULL, user TEXT NOT NULL, name TEXT NOT NULL,
    ip TEXT NOT NULL, host TEXT NOT NULL DEFAULT '', device TEXT NOT NULL, memo TEXT NOT NULL DEFAULT '',
    times INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS log_at ON log (at);
CREATE INDEX IF NOT EXISTS log_user ON log (user, at);
CREATE TABLE IF NOT EXISTS options (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
"""


def tidy(typed: object) -> str:
    """「abcd-efgh-…」 -> 「ABCDEFGH…」。コードの形でなければ ""。"""
    code = re.sub(r"[\s\u3000‐-―ー−-]", "", str(typed or "")).upper()
    return code if CODE.fullmatch(code) else ""


def spaced(code: str) -> str:
    return "-".join(code[at : at + 4] for at in range(0, len(code), 4))


def clean_text(text: object, most: int) -> str:
    """名前やメモ: 1 行の、見える文字だけ。"""
    return "".join(c for c in " ".join(str(text or "").split()) if c.isprintable())[:most].strip()


def _digest(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()


def new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))


class Limit:
    """同じ相手（``who``）の回数を、メモリの中だけで数える。"""

    def __init__(self, spans) -> None:
        self.spans = spans
        self._at: dict[str, deque[float]] = {}

    def full(self, who: str, now: float) -> bool:
        times = self._at.get(who, ())
        return any(sum(1 for at in times if now - at < span) >= most for span, most in self.spans)

    def add(self, who: str, now: float) -> None:
        if len(self._at) > 5000:  # 古いものから忘れる
            longest = max(span for span, _ in self.spans)
            self._at = {key: times for key, times in self._at.items() if times and now - times[-1] < longest}
        self._at.setdefault(who, deque(maxlen=max(most for _, most in self.spans))).append(now)


class Store:
    """アカウントの保管場所。``owner``（homepage.owner.Owner）: owner の権限と cookie をそこから。"""

    def __init__(self, path: Path = FILE, owner: owner_login.Owner | None = None, names: bool = False) -> None:
        self.path = Path(path)
        self.owner = owner
        #: IP アドレスの名前（逆引き。回線の会社がわかる）を後から調べるか
        self.names = names
        self.lock = threading.RLock()
        self._db: sqlite3.Connection | None = None
        self._swept = 0.0
        self.new_all, self.new_near, self.wrong_near = Limit(NEW_LIMITS), Limit(NEW_NEAR), Limit(WRONG_NEAR)

    def db(self) -> sqlite3.Connection:
        """``lock`` を持って使う。"""
        if self._db is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fresh = not self.path.exists()
            con = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None, timeout=10)
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA synchronous=NORMAL")
            con.executescript(_SCHEMA)
            if fresh:
                self.path.chmod(0o600)
            self._db = con
            self._take_over()
        return self._db

    def close(self) -> None:
        with self.lock:
            if self._db is not None:
                self._db.close()
                self._db = None

    def _take_over(self) -> None:
        """前の形の履歴（owner-history.jsonl。IP は最後の数が伏せてあり、正しく取れてもいなかった）を 1 度だけ移す。"""
        old = self.path.with_name("owner-history.jsonl")
        try:
            lines = old.read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        for raw in lines:
            try:
                item = json.loads(raw)
                # 127.0.0.x は Caddy のアドレスで、来た人のものではない
                ip = "" if str(item.get("from", "")).startswith("127.") else str(item.get("from", ""))
                device = str(item.get("device", "")).removesuffix(" / ?")
                row = (float(item["at"]), str(item["do"]), ip, device, max(1, int(item.get("times", 1))))
            except ValueError, KeyError, TypeError, AttributeError:
                continue
            self._db.execute(
                "INSERT INTO log (at, do, user, name, ip, device, times) VALUES (?, ?, '', '', ?, ?, ?)", row
            )
        old.replace(old.with_name("owner-history.old"))

    # -- 履歴 ---------------------------------------------------------------------------------------

    def record(self, action: str, environ, user=None, now: float | None = None, name: str = "") -> None:
        """1 件残す。履歴が書けなくても、ログインそのものは止めない。"""
        now = time.time() if now is None else now
        ip = owner_login.client(environ)
        same = (
            action,
            user["id"] if user else "",
            name or (user["name"] if user else ""),
            ip,
            owner_login.device(environ),
        )
        try:
            with self.lock:
                con = self.db()
                if action in REPEATED:
                    newest = con.execute("SELECT * FROM log ORDER BY id DESC LIMIT 1").fetchone()
                    if (
                        newest is not None
                        and tuple(newest[key] for key in ("do", "user", "name", "ip", "device")) == same
                    ):
                        con.execute("UPDATE log SET at = ?, times = times + 1 WHERE id = ?", (now, newest["id"]))
                        return
                made = con.execute(
                    "INSERT INTO log (at, do, user, name, ip, device) VALUES (?, ?, ?, ?, ?, ?)", (now, *same)
                )
                entry = made.lastrowid
        except sqlite3.Error, OSError:
            return
        if self.names and ip:
            threading.Thread(target=self._look_up, args=(entry, ip), name="ip-name", daemon=True).start()

    def _look_up(self, entry: int, ip: str) -> None:
        try:
            host = socket.gethostbyaddr(ip)[0][:200]
        except OSError, UnicodeError:
            return
        with self.lock:
            self.db().execute("UPDATE log SET host = ? WHERE id = ?", (host, entry))

    def log(self, user: str | None = None, limit: int = 50, before: int = 0) -> list[sqlite3.Row]:
        """新しい順。``user``: その人のものだけ（None: 全員）。``before``: この番号より古いもの。"""
        where, values = ["1"], []
        if user is not None:
            where.append("user = ?")
            values.append(user)
        if before:
            where.append("id < ?")
            values.append(before)
        with self.lock:
            return (
                self.db()
                .execute(f"SELECT * FROM log WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?", (*values, limit))
                .fetchall()
            )

    def note(self, entry: int, memo: str) -> None:
        with self.lock:
            self.db().execute("UPDATE log SET memo = ? WHERE id = ?", (clean_text(memo, MEMO_MAX), entry))

    def drop_log(self, entries=(), user: str | None = None, everything: bool = False) -> int:
        with self.lock:
            if everything:
                return self.db().execute("DELETE FROM log").rowcount
            if user is not None:
                return self.db().execute("DELETE FROM log WHERE user = ?", (user,)).rowcount
            return sum(self.db().execute("DELETE FROM log WHERE id = ?", (entry,)).rowcount for entry in entries)

    # -- 権限 ---------------------------------------------------------------------------------------

    def _mark(self) -> str:
        """owner の印: 今の /owner の鍵から作る。パスワードを決め直すと変わり、前に付けた印は効かなくなる。"""
        return self.owner.mark() if self.owner is not None else ""

    def is_owner(self, user) -> bool:
        mark = self._mark()
        return bool(user and mark and user["owner"] == mark)

    def make_owner(self, user_id: str, on: bool = True) -> None:
        with self.lock:
            self.db().execute("UPDATE users SET owner = ? WHERE id = ?", (self._mark() if on else "", user_id))
            tags = [] if on else self._tags("user = ?", (user_id,))
        self._sign_owner_out(tags)

    # -- 登録とログイン ---------------------------------------------------------------------------------

    def option(self, key: str, default: str = "") -> str:
        with self.lock:
            row = self.db().execute("SELECT value FROM options WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_option(self, key: str, value: str) -> None:
        with self.lock:
            self.db().execute("INSERT OR REPLACE INTO options VALUES (?, ?)", (key, value))

    @property
    def open(self) -> bool:
        """新しいアカウントをだれでも作れるか（owner はいつでも作れる）。"""
        return self.option("signup", "open") == "open"

    def create(self, name: str, environ, owner: bool = False, now: float | None = None):
        """(アカウント, コード, cookie の値)。作れないときは理由（"closed"・"busy"・"full"）。"""
        now = time.time() if now is None else now
        near = owner_login.client(environ)
        if not owner:
            if not self.open:
                return "closed"
            if self.new_near.full(near, now) or self.new_all.full("", now):
                return "busy"
        self.sweep(now)
        with self.lock:
            con = self.db()
            if self.count() >= USERS_MAX:
                return "full"
            code, user_id = new_code(), secrets.token_hex(5)
            con.execute(
                "INSERT INTO users (id, code, name, made, seen, owner) VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, _digest(code), clean_text(name, NAME_MAX), now, now, self._mark() if owner else ""),
            )
            user = self.user(user_id)
        self.new_near.add(near, now)
        self.new_all.add("", now)
        return user, code, self._sign_in(user, environ, now)

    def login(self, typed: str, environ, now: float | None = None):
        """(アカウント, cookie の値)。入れないときは理由（"wrong"・"busy"・"stopped"）。"""
        now = time.time() if now is None else now
        near = owner_login.client(environ)
        if self.wrong_near.full(near, now):
            return "busy"
        code = tidy(typed)
        with self.lock:
            user = (
                self.db().execute("SELECT * FROM users WHERE code = ?", (_digest(code),)).fetchone() if code else None
            )
        if user is None:
            self.wrong_near.add(near, now)
            return "wrong"
        if user["stopped"]:
            return "stopped"
        return user, self._sign_in(user, environ, now)

    def _sign_in(self, user, environ, now: float) -> str:
        token = secrets.token_urlsafe(32)
        with self.lock:
            con = self.db()
            con.execute(
                "INSERT INTO devices (token, user, tag, name, ip, made, seen) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    _digest(token),
                    user["id"],
                    secrets.token_hex(6),
                    owner_login.device(environ),
                    owner_login.client(environ),
                    now,
                    now,
                ),
            )
            con.execute("UPDATE users SET seen = ? WHERE id = ?", (now, user["id"]))
            old = con.execute(
                "SELECT id FROM devices WHERE user = ? ORDER BY seen DESC, id DESC LIMIT -1 OFFSET ?",
                (user["id"], DEVICES_MAX),
            ).fetchall()
        for row in old:  # 台数の上限: いちばん使っていないものから
            self.sign_out(user["id"], row["id"])
        return token

    def session(self, environ, now: float | None = None):
        """この要求の (アカウント, 端末)。ログインしていなければ None。"""
        token = cookie_value(environ)
        if not token:
            return None
        now = time.time() if now is None else now
        with self.lock:
            con, device = self.db(), self.device(token)
            if device is None or now - device["seen"] > SECONDS:
                return None
            user = self.user(device["user"])
            if user is None or user["stopped"]:
                return None
            if now - device["seen"] > SEEN_EVERY:
                con.execute(
                    "UPDATE devices SET seen = ?, ip = ?, name = ? WHERE id = ?",
                    (now, owner_login.client(environ), owner_login.device(environ), device["id"]),
                )
                con.execute("UPDATE users SET seen = ? WHERE id = ?", (now, user["id"]))
        return user, device

    def renew_code(self, user_id: str, keep: int) -> str:
        """新しいコード。前のコードは使えなくなり、この端末（``keep``）のほかはログアウトする。"""
        code = new_code()
        with self.lock:
            self.db().execute("UPDATE users SET code = ? WHERE id = ?", (_digest(code), user_id))
        self.sign_out(user_id, others_than=keep)
        return code

    # -- アカウントと端末 -------------------------------------------------------------------------------

    def user(self, user_id: str):
        with self.lock:
            return self.db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

    def count(self) -> int:
        with self.lock:
            return self.db().execute("SELECT COUNT(*) FROM users").fetchone()[0]

    def users(self) -> list[sqlite3.Row]:
        """owner の一覧: 最後に使った順に、端末の数とデータの大きさも。"""
        with self.lock:
            return (
                self.db()
                .execute(
                    "SELECT users.*, (SELECT COUNT(*) FROM devices WHERE user = users.id) AS devices,"
                    " (SELECT COALESCE(SUM(size), 0) FROM data WHERE user = users.id) AS size"
                    " FROM users ORDER BY seen DESC"
                )
                .fetchall()
            )

    def device(self, token: str) -> sqlite3.Row | None:
        with self.lock:
            return self.db().execute("SELECT * FROM devices WHERE token = ?", (_digest(token),)).fetchone()

    def devices(self, user_id: str) -> list[sqlite3.Row]:
        with self.lock:
            return self.db().execute("SELECT * FROM devices WHERE user = ? ORDER BY seen DESC", (user_id,)).fetchall()

    def rename(self, user_id: str, name: str) -> None:
        with self.lock:
            self.db().execute("UPDATE users SET name = ? WHERE id = ?", (clean_text(name, NAME_MAX), user_id))

    def stop(self, user_id: str, on: bool = True) -> None:
        """入れなくする（データは残る）／元に戻す。"""
        with self.lock:
            self.db().execute("UPDATE users SET stopped = ? WHERE id = ?", (int(on), user_id))
        if on:
            self.sign_out(user_id)

    def sign_out(self, user_id: str, device: int | None = None, others_than: int | None = None) -> None:
        """端末 1 台、``others_than`` のほか全部、または全部をログアウト。"""
        where, values = "user = ?", [user_id]
        if device is not None:
            where += " AND id = ?"
            values.append(device)
        if others_than is not None:
            where += " AND id != ?"
            values.append(others_than)
        with self.lock:
            tags = self._tags(where, values)
            self.db().execute(f"DELETE FROM devices WHERE {where}", values)
        self._sign_owner_out(tags)

    def _tags(self, where: str, values) -> list[str]:
        return [row["tag"] for row in self.db().execute(f"SELECT tag FROM devices WHERE {where}", values)]

    def _sign_owner_out(self, tags: list[str]) -> None:
        """その端末に渡した owner の cookie も、どのサイトのプロセスでも効かなくする。"""
        if tags and self.owner is not None and self.owner.ready:
            self.owner.revoke(tags)

    def delete(self, user_id: str) -> None:
        """アカウントとデータ。履歴は「いつ何があったか」として残る（owner が消せる）。"""
        self.sign_out(user_id)
        with self.lock:
            con = self.db()
            con.execute("DELETE FROM data WHERE user = ?", (user_id,))
            con.execute("DELETE FROM users WHERE id = ?", (user_id,))

    def sweep(self, now: float) -> None:
        """使われていないアカウントと端末、古い履歴を消す（多くて 1 日に 1 度）。"""
        if now - self._swept < 86400:
            return
        self._swept = now
        with self.lock:
            con = self.db()
            for row in con.execute(
                "SELECT id FROM users WHERE seen < ? AND owner = ''", (now - UNUSED_SECONDS,)
            ).fetchall():
                self.delete(row["id"])
            con.execute("DELETE FROM devices WHERE seen < ?", (now - SECONDS,))
            con.execute("DELETE FROM log WHERE at < ?", (now - LOG_SECONDS,))
            con.execute(
                "DELETE FROM log WHERE id <= (SELECT id FROM log ORDER BY id DESC LIMIT 1 OFFSET ?)", (LOG_MAX,)
            )


# -- cookie ------------------------------------------------------------------------------------------------


def _cookie_name(environ) -> str:
    # __Host- は https だけのもの: 手元の http://127.0.0.1 で試すときは付けない
    return COOKIE if environ.get("wsgi.url_scheme") == "https" else COOKIE.removeprefix("__Host-")


def cookie_value(environ) -> str:
    return owner_login.read_cookie(environ.get("HTTP_COOKIE", ""), _cookie_name(environ))


def set_cookie(environ, token: str) -> tuple[str, str]:
    """この端末をログインさせる（空なら忘れさせる）Set-Cookie。"""
    secure = " Secure;" if environ.get("wsgi.url_scheme") == "https" else ""
    age = SECONDS if token else 0
    return "Set-Cookie", f"{_cookie_name(environ)}={token}; Path=/; Max-Age={age};{secure} HttpOnly; SameSite=Lax"
