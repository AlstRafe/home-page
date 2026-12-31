"""全サイト共通のアカウント: ID とパスワードで入る。メールアドレスは預からない。

- パスワードは scrypt のハッシュだけを残す（``Press``: 計算は 1 つずつ。VM の小さな CPU をふさがせない）。推し量る人は、
  同じ所から（``WRONG_NEAR``）と、同じ ID へ（``WRONG_ID``。その人がいつも使う所からは別）の回数で断る
- メールが無いので、忘れたときの道は 2 つ: ログイン中の端末で決め直す（今のパスワードは聞かない）か、owner が
  /owner/users で仮のパスワードを作って渡す
- 2026-12-26 の昼までは、サーバーが作る 16 文字の「合言葉コード」だけで入った。そのころのアカウントは、本人が ID と
  パスワードを決めるまでコードで入れる（``login``）。決めるとコードは消える
- 入った端末は ``COOKIE``（端末ごとの乱数、``devices`` に SHA-256）で見分け、1 台ずつログアウトさせられる
- 権限は 3 つ: 訪問者（今までどおり、データは端末の中だけ）、利用者（データを全端末で同期。各サイトから見れば訪問者の
  まま）、owner（全部）。owner は /owner のパスワードで入った端末でアカウントを作るか「owner にする」を押したもの。
  そのアカウントで入った端末には、owner の cookie（homepage/owner.py）も渡す。/owner のパスワードを決め直すと鍵が変わり、
  どのアカウントも owner でなくなる（アカウントのパスワードが漏れたときの非常口）
- 履歴（``log``）: ログインなどの日時（秒まで）・IP アドレス・端末。本人は自分のものを見るだけ、owner は全員のものを見て、
  メモを付け、消せる

データの同期は homepage/accountsync.py、ページは homepage/accountpages.py。保管先は owner.json と同じフォルダの
accounts.sqlite3（deploy/backup.py が毎日写しを取る）。一覧のプロセスだけが開く。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import socket
import sqlite3
import threading
import time
import unicodedata
from collections import deque
from pathlib import Path
from urllib.parse import quote

from homepage import owner as owner_login

FILE = owner_login.FILE.with_name("accounts.sqlite3")
#: 断ったもの（ownerpage.py が目立たせる）。同じ所から続けば 1 行にまとめて数える（推し量る人が履歴を埋められない）
REFUSED = ("wrong", "busy", "account-wrong", "account-stopped")
#: 続けて同じなら 1 行にまとめるもの
REPEATED = (*REFUSED, "admin-view")
COOKIE = "__Host-user"
#: 端末がログインしたままでいる長さ（cookie の上限）。使うたびに延びる
SECONDS = owner_login.SECONDS
#: ID: 半角の英数字と . _ -（大文字と小文字は同じもの）
LOGIN = re.compile(r"[a-z0-9][a-z0-9._-]{2,19}")
LOGIN_MIN, LOGIN_MAX = 3, 20
#: 管理者のふりができる ID は、owner だけが取れる
RESERVED = frozenset(("admin", "administrator", "hangar", "owner", "root", "support", "system"))
PASSWORD_MIN, PASSWORD_MAX = 8, 128
#: だれもが最初に試すもの（小文字で。長さが足りないものは要らない）
COMMON = frozenset(
    "password password1 password12 password123 passw0rd p@ssw0rd p@ssword 12345678 123456789 1234567890 123123123 "
    "87654321 987654321 0987654321 11223344 1q2w3e4r 1q2w3e4r5t 1qaz2wsx zaq12wsx qwertyui qwertyuiop qwerty12 qwerty123 "
    "asdfghjk asdfghjkl zxcvbnm1 abcd1234 abc12345 abcdefgh abcdefg1 iloveyou sunshine princess football baseball "
    "superman starwars pokemon1 letmein1 welcome1 valorant valorant1 doraemon sakura12 changeme trustno1".split()
)
#: 合言葉コードと仮のパスワード: 読み違えやすい I O 0 1 を除いた 32 文字 × 16 = 80 ビット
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
#: 1 つの ID へ、どこからでも（本人の端末がいつもいる所からは数えない: 他人が本人を閉め出せない）
WRONG_ID = ((3600, 30), (86400, 100))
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


def tidy_login(typed: object) -> str:
    """「　Ｔａｒｏ 」 -> 「taro」。ID の形でなければ ""。"""
    login = unicodedata.normalize("NFKC", str(typed or "")).strip().lower()
    return login if LOGIN.fullmatch(login) else ""


def tidy_password(typed: object) -> str:
    """全角で打っても半角で打っても同じもの。前後の空白もパスワードのうち。"""
    return unicodedata.normalize("NFKC", str(typed or ""))


def weak(password: str, login: str, least: int = PASSWORD_MIN) -> str:
    """使えないパスワードのわけ（"short"・"long"・"easy"）。使えるなら ""。"""
    if len(password) < least:
        return "short"
    if len(password) > PASSWORD_MAX:
        return "long"
    plain = password.lower()
    easy = plain in COMMON or len(set(plain)) < 4 or (login in plain and len(plain) - len(login) < 4)
    return "easy" if easy else ""


def called(user) -> str:
    """画面と履歴での呼び名: 名前、なければ ID、それもなければ（まだコードのアカウント）番号。"""
    return user["name"] or user["login"] or user["id"]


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


class Press:
    """パスワードのハッシュ（scrypt）。わざと重い計算なので 1 つずつで、待てる数も決まっている。"""

    def __init__(self) -> None:
        self._one = threading.Lock()
        self._queue = threading.BoundedSemaphore(1 + owner_login.WAITING)

    def _work(self, password: str, salt: bytes, cost: dict[str, int]) -> bytes | None:
        if not self._queue.acquire(blocking=False):
            return None
        try:
            if not self._one.acquire(timeout=owner_login.PATIENCE):
                return None
            try:
                return owner_login.scrypt(password, salt, **cost)
            finally:
                self._one.release()
        finally:
            self._queue.release()

    def make(self, password: str) -> str | None:
        """残す形: ``n$r$p$塩$ハッシュ``。混んでいれば None。"""
        salt, cost = secrets.token_bytes(16), owner_login.SCRYPT
        made = self._work(password, salt, cost)
        return None if made is None else "$".join((*(str(cost[key]) for key in "nrp"), salt.hex(), made.hex()))

    def check(self, password: str, kept: str) -> bool | None:
        """合っているか（混んでいれば None）。``kept`` が空（そんな ID は無い）でも同じだけかかり、必ず違う。"""
        n, r, p, salt, right = (kept or _NOBODY).split("$")
        made = self._work(password, bytes.fromhex(salt), {"n": int(n), "r": int(r), "p": int(p)})
        return None if made is None else hmac.compare_digest(made, bytes.fromhex(right)) and bool(kept)


_NOBODY = "$".join((*(str(owner_login.SCRYPT[key]) for key in "nrp"), "00" * 16, "00" * 32))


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
        self.new_all, self.new_near = Limit(NEW_LIMITS), Limit(NEW_NEAR)
        self.wrong_near, self.wrong_id = Limit(WRONG_NEAR), Limit(WRONG_ID)
        self.press = Press()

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
            have = {row["name"] for row in con.execute("PRAGMA table_info(users)")}
            for column in ("login", "password"):  # 合言葉コードだけのころの表に足す
                if column not in have:
                    con.execute(f"ALTER TABLE users ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
            con.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_login ON users (login) WHERE login != ''")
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
            name or (called(user) if user else ""),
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

    def create(self, login: str, password: str, environ, owner: bool = False, now: float | None = None):
        """(アカウント, cookie の値)。作れないときは理由（"closed"・"busy"・"full"・"id"・"taken"・"short"・"long"・"easy"）。"""
        now = time.time() if now is None else now
        near = owner_login.client(environ)
        if not owner:
            if not self.open:
                return "closed"
            if self.new_near.full(near, now) or self.new_all.full("", now) or self.wrong_near.full(near, now):
                return "busy"
        self.sweep(now)
        if self.count() >= USERS_MAX:
            return "full"
        chosen = self._choose(login, password, owner)
        if isinstance(chosen, str):
            if chosen == "taken":  # どの ID があるかを、いくつも確かめられないように
                self.wrong_near.add(near, now)
            return chosen
        user_id = secrets.token_hex(5)
        try:
            with self.lock:
                self.db().execute(
                    "INSERT INTO users (id, code, name, made, seen, owner, login, password) VALUES (?, ?, '', ?, ?, ?, ?, ?)",
                    (user_id, secrets.token_bytes(32), now, now, self._mark() if owner else "", *chosen),
                )
        except sqlite3.IntegrityError:  # 調べてから書くまでの間に、ほかの人が取った
            return "taken"
        self.new_near.add(near, now)
        self.new_all.add("", now)
        user = self.user(user_id)
        return user, self._sign_in(user, environ, now)

    def _choose(self, login: str, password: str, owner: bool, mine: str = "") -> tuple[str, str] | str:
        """選んだ ID とパスワードの (ID, 残す形)。使えなければ理由。``mine``: 自分のアカウント（その ID は使われていてよい）。"""
        login, password = tidy_login(login), tidy_password(password)
        if not login:
            return "id"
        holder = self.by_login(login)
        if (holder is not None and holder["id"] != mine) or (login in RESERVED and not owner):
            return "taken"
        why = weak(password, login, owner_login.SHORTEST if owner else PASSWORD_MIN)
        if why:
            return why
        kept = self.press.make(password)
        return "busy" if kept is None else (login, kept)

    def by_login(self, login: str):
        login = tidy_login(login)
        with self.lock:
            return self.db().execute("SELECT * FROM users WHERE login = ?", (login,)).fetchone() if login else None

    def login(self, login: str, password: str, environ, now: float | None = None):
        """(アカウント, cookie の値)。入れないときは理由（"wrong"・"busy"・"stopped"）。パスワードの欄に合言葉コードでもよい
        （ブラウザが前に覚えたものを入れてくる）。"""
        now = time.time() if now is None else now
        near, user = owner_login.client(environ), self.by_login(login)
        if self.wrong_near.full(near, now):
            return "busy"
        if user is not None and self.wrong_id.full(user["id"], now):
            if near not in {device["ip"] for device in self.devices(user["id"])}:
                return "busy"
        old = self._by_code(password) if user is None else None
        if old is not None:
            user, right = old, True
        else:
            right = self.press.check(tidy_password(password)[: PASSWORD_MAX + 1], user["password"] if user else "")
        if right is None:
            return "busy"
        if not right:
            self.wrong_near.add(near, now)
            if user is not None:
                self.wrong_id.add(user["id"], now)
            return "wrong"
        if user["stopped"]:
            return "stopped"
        return user, self._sign_in(user, environ, now)

    def _by_code(self, typed: str):
        """合言葉コードのアカウント（ID とパスワードをまだ決めていないものだけ）。"""
        code = tidy(typed)
        if not code:
            return None
        with self.lock:
            return self.db().execute("SELECT * FROM users WHERE code = ? AND login = ''", (_digest(code),)).fetchone()

    @property
    def codes(self) -> bool:
        """まだコードで入るアカウントがあるか（無くなれば、コードの入れ方も書かない）。"""
        with self.lock:
            return self.db().execute("SELECT 1 FROM users WHERE login = '' LIMIT 1").fetchone() is not None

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

    def set_login(self, user_id: str, login: str, password: str, owner: bool, keep: int | None = None) -> str:
        """ID とパスワードを決める・決め直す。だめなら理由。この端末（``keep``）のほかはログアウトし、コードは消える。"""
        chosen = self._choose(login, password, owner, mine=user_id)
        if isinstance(chosen, str):
            return chosen
        try:
            with self.lock:
                self.db().execute(
                    "UPDATE users SET login = ?, password = ?, code = ? WHERE id = ?",
                    (*chosen, secrets.token_bytes(32), user_id),
                )
        except sqlite3.IntegrityError:
            return "taken"
        self.sign_out(user_id, others_than=keep)
        return ""

    def lend_password(self, user_id: str) -> str:
        """仮のパスワード（忘れた人へ owner が渡す）。前のパスワードは使えなくなり、全端末がログアウトする。"""
        password = spaced(new_code())
        kept = self.press.make(password)
        if kept is None:
            return ""
        with self.lock:
            self.db().execute("UPDATE users SET password = ? WHERE id = ? AND login != ''", (kept, user_id))
        self.sign_out(user_id)
        return password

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


class Reader:
    """どのサイトのプロセスからも、cookie の持ち主のアカウントだけを見る（保管場所を作る・書くのは一覧のプロセスの Store だけ）。"""

    def __init__(self, path: Path = FILE) -> None:
        self.path = Path(path)
        self.lock = threading.Lock()
        self._db: sqlite3.Connection | None = None

    def who(self, token: str, now: float | None = None) -> str:
        """アカウントの番号。ログインしていない、止められている、保管場所がまだ無いときは ""。"""
        now = time.time() if now is None else now
        try:
            with self.lock:
                if self._db is None:
                    where = f"file:{quote(str(self.path))}?mode=ro"
                    self._db = sqlite3.connect(where, uri=True, check_same_thread=False, timeout=2)
                row = self._db.execute(
                    "SELECT users.id FROM devices JOIN users ON users.id = devices.user"
                    " WHERE devices.token = ? AND devices.seen > ? AND users.stopped = 0",
                    (_digest(token), now - SECONDS),
                ).fetchone()
        except sqlite3.Error:
            return ""
        return row[0] if row else ""

    def close(self) -> None:
        with self.lock:
            if self._db is not None:
                self._db.close()
                self._db = None


class Who:
    """この要求のアカウント（homepage.ACCOUNT_KEY）: 呼ばれたときに 1 度だけ調べる。ログインした端末のどのページも、聞かない
    サイトでは保管場所を読まない。"""

    def __init__(self, reader: Reader, token: str) -> None:
        self.reader, self.token = reader, token
        self._said: str | None = None

    def __call__(self) -> str:
        if self._said is None:
            self._said = self.reader.who(self.token)
        return self._said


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
