"""アカウント（homepage/accounts.py の保管場所、accountsync.py の同期、accountpages.py のページ）。

ページは server.Public を通して、公開の名前で開いた人と同じに呼ぶ。履歴の IP アドレスだけは本物の waitress で:
前は waitress が X-Forwarded-For を消していて、どの行も 127.0.0.1 だった。"""

from __future__ import annotations

import http.client
import io
import json
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import urlencode
from wsgiref.simple_server import WSGIRequestHandler, make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from test_homepage import PUBLIC, call  # noqa: E402

import homepage  # noqa: E402
from homepage import accountpages, accounts, accountsync, common, desktop, owner, ownerpage, server  # noqa: E402

DAY = 86400
WINDOWS = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36"
)


PASSWORD = "a horse and a battery"


def words(page: str) -> str:
    return page.replace("<wbr>", "").replace("\xa0", " ").replace("⁠", "")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.owner = owner.Owner(self.tmp / "owner.json")
        self.store = accounts.Store(self.tmp / "accounts.sqlite3", self.owner)
        self.addCleanup(self.store.close)


class StoreTests(Base):
    def test_the_id_and_the_password_open_the_account_and_the_password_is_not_kept(self):
        user, token = self.store.create(" Ｔａｒｏ_1 ", "パスワード 12", {})
        self.assertEqual((user["login"], accounts.called(user)), ("taro_1", "taro_1"))
        for login, password in (("taro_1", "パスワード 12"), ("TARO_1 ", "パスワード　１２")):
            self.assertEqual(self.store.login(login, password, {})[0]["id"], user["id"])
        wrong = (
            ("taro_1", "パスワード 1"),
            ("taro_1", ""),
            ("taro", "パスワード 12"),
            ("", "パスワード 12"),
            (None, None),
        )
        for number, (login, password) in enumerate(wrong):
            self.assertEqual(self.store.login(login, password, {"REMOTE_ADDR": f"192.0.2.{number}"}), "wrong")
        self.store.close()
        kept = b"".join(path.read_bytes() for path in self.tmp.glob("accounts.sqlite3*"))
        self.assertNotIn("パスワード".encode(), kept)
        self.assertNotIn(token.encode(), kept)
        if sys.platform != "win32":  # Windows のフォルダは持ち主ごと。POSIX の許可の印は無い
            self.assertEqual((self.tmp / "accounts.sqlite3").stat().st_mode & 0o077, 0)

    def test_what_cannot_be_an_id_or_a_password(self):
        self.store.create("taro", PASSWORD, {})
        for login, password, why in (
            ("ab", PASSWORD, "id"),
            ("a" * 21, PASSWORD, "id"),
            ("-taro", PASSWORD, "id"),
            ("太郎さん", PASSWORD, "id"),
            ("TARO", PASSWORD, "taken"),
            ("admin", PASSWORD, "taken"),
            ("hanako", "a horse", "short"),
            ("hanako", "a horse" * 20, "long"),
            ("hanako", "Password123", "easy"),
            ("hanako", "aabbaabbaabb", "easy"),
            ("hanako", "hanako123", "easy"),
        ):
            with self.subTest(login=login, password=password):
                self.assertEqual(self.store.create(login, password, {"REMOTE_ADDR": why}), why)
        self.assertEqual(self.store.create("hanako", "a horse 1", {}, owner=True), "short")  # owner は長く
        self.assertEqual(self.store.create("admin", PASSWORD, {}, owner=True)[0]["login"], "admin")

    def test_guessing_is_refused_for_the_one_who_guesses_only(self):
        home = {"REMOTE_ADDR": "192.0.2.10"}
        self.store.create("taro", PASSWORD, home, now=1000)
        guess = {"REMOTE_ADDR": "192.0.2.9"}
        results = [self.store.login("taro", "A" * 16, guess, now=1000 + turn) for turn in range(12)]
        self.assertEqual((results[0], results[-1]), ("wrong", "busy"))
        self.assertEqual(self.store.login("taro", PASSWORD, guess, now=1031), "busy")
        self.assertNotIsInstance(self.store.login("taro", PASSWORD, home, now=1031), str)
        self.assertNotIsInstance(self.store.login("taro", PASSWORD, guess, now=1031 + DAY), str)

    def test_guessing_from_many_places_never_shuts_the_right_person_out(self):
        home = {"REMOTE_ADDR": "192.0.2.10"}
        self.store.create("taro", PASSWORD, home, now=1000)
        with mock.patch.object(self.store.press, "check", return_value=False):
            guesses = [self.store.login("taro", "x", {"REMOTE_ADDR": f"198.51.100.{n}"}, now=1000) for n in range(40)]
        self.assertEqual((guesses[0], guesses[-1]), ("wrong", "busy"))
        self.assertEqual(self.store.login("taro", PASSWORD, {"REMOTE_ADDR": "203.0.113.1"}, now=1001), "busy")
        self.assertNotIsInstance(self.store.login("taro", PASSWORD, home, now=1001), str)

    def test_only_a_few_wait_while_a_password_is_checked(self):
        started, go = threading.Event(), threading.Event()

        def slow(*_args, **_cost):
            started.set()
            go.wait(5)
            return b""

        answers = []
        with mock.patch.object(owner, "scrypt", slow):
            tries = [threading.Thread(target=lambda: answers.append(self.store.press.make("x"))) for _ in range(3)]
            for one in tries:
                one.start()
            started.wait(5)
            for _ in range(500):  # 3 人ともが列に入るまで
                if self.store.press._queue._value == 0:
                    break
                threading.Event().wait(0.01)
            self.assertIsNone(self.store.press.make("x"))
            go.set()
            for one in tries:
                one.join(5)
        self.assertEqual(len([answer for answer in answers if answer]), 3)

    def test_an_account_of_the_code_days_chooses_an_id_and_a_password(self):
        code = accounts.new_code()
        with sqlite3.connect(self.store.path) as con:  # 2026-12-26 の昼までの表
            con.execute(
                "CREATE TABLE users (id TEXT PRIMARY KEY, code BLOB NOT NULL UNIQUE, name TEXT NOT NULL, made REAL NOT NULL,"
                " seen REAL NOT NULL, stopped INTEGER NOT NULL DEFAULT 0, owner TEXT NOT NULL DEFAULT '')"
            )
            for number, digest in enumerate((accounts._digest(code), b"another")):
                con.execute("INSERT INTO users VALUES (?, ?, '', 1, ?, 0, '')", (f"old{number}", digest, time.time()))
        con.close()
        self.assertTrue(self.store.codes)
        for typed in (code, accounts.spaced(code), accounts.spaced(code).lower().replace("-", " "), f"　{code}\n"):
            user, token = self.store.login("", typed, {})
            self.assertEqual((user["id"], accounts.called(user)), ("old0", "old0"))
        self.assertEqual(self.store.login("", code[:-1], {}), "wrong")
        here = self.store.device(token)["id"]
        self.assertEqual(self.store.set_login("old0", "taro", "short", False, here), "short")
        self.assertEqual(self.store.set_login("old0", "taro", PASSWORD, False, here), "")
        self.assertEqual([device["id"] for device in self.store.devices("old0")], [here])  # この端末はそのまま
        self.assertEqual(self.store.login("", code, {}), "wrong")
        self.assertEqual(self.store.login("taro", PASSWORD, {})[0]["id"], "old0")
        self.assertEqual(self.store.set_login("old1", "Taro", PASSWORD, False), "taken")
        self.assertTrue(self.store.codes)
        self.store.set_login("old1", "jiro", PASSWORD, False)
        self.assertFalse(self.store.codes)
        self.store.close()  # もう 1 度開いても同じ
        self.assertEqual(self.store.login("jiro", PASSWORD, {})[0]["id"], "old1")

    def test_new_accounts_have_limits_and_the_owner_can_close_the_door(self):
        near = {"REMOTE_ADDR": "192.0.2.9"}
        self.assertIn("busy", [self.store.create(f"user{n}", PASSWORD, near, now=1000 + n) for n in range(12)])
        self.store.set_option("signup", "closed")
        self.assertEqual(self.store.create("taro", PASSWORD, {"REMOTE_ADDR": "192.0.2.10"}), "closed")
        self.assertNotIsInstance(self.store.create("taro", PASSWORD, {}, owner=True), str)
        with mock.patch.object(accounts, "USERS_MAX", 1):
            self.assertEqual(self.store.create("jiro", PASSWORD, {}, owner=True), "full")

    def test_nobody_can_ask_which_ids_there_are_without_end(self):
        self.store.create("taro", PASSWORD, {})
        near = {"REMOTE_ADDR": "192.0.2.9"}
        answers = [self.store.create("taro", PASSWORD, near, now=1000 + n) for n in range(12)]
        self.assertEqual((answers[0], answers[-1]), ("taken", "busy"))

    def cookie(self, token):
        return {"HTTP_COOKIE": f"user={token}", "REMOTE_ADDR": "198.51.100.1"}

    def test_each_device_is_signed_out_by_itself(self):
        user, first = self.store.create("taro", PASSWORD, {})
        _, second = self.store.login("taro", PASSWORD, {})
        self.assertEqual(len(self.store.devices(user["id"])), 2)
        self.store.sign_out(user["id"], self.store.device(first)["id"])
        self.assertIsNone(self.store.session(self.cookie(first)))
        self.assertEqual(self.store.session(self.cookie(second))[0]["id"], user["id"])
        self.store.stop(user["id"])
        self.assertIsNone(self.store.session(self.cookie(second)))
        self.assertEqual(self.store.login("taro", PASSWORD, {}), "stopped")
        self.assertEqual(self.store.login("taro", "wrong one", {}), "wrong")  # 止まっていることは本人にだけ言う
        self.store.stop(user["id"], False)
        _, third = self.store.login("taro", PASSWORD, {})
        _, fourth = self.store.login("taro", PASSWORD, {})
        self.assertEqual(
            self.store.set_login(user["id"], "taro", "a new password", False, self.store.device(third)["id"]), ""
        )
        self.assertEqual(self.store.login("taro", PASSWORD, {}), "wrong")
        self.assertIsNotNone(self.store.session(self.cookie(third)))
        self.assertIsNone(self.store.session(self.cookie(fourth)))
        with mock.patch.object(accounts, "DEVICES_MAX", 2):
            self.store.login("taro", "a new password", {})
            self.store.login("taro", "a new password", {})
        self.assertEqual(len(self.store.devices(user["id"])), 2)
        lent = self.store.lend_password(user["id"])
        self.assertEqual(self.store.devices(user["id"]), [])
        self.assertEqual(self.store.login("taro", "a new password", {}), "wrong")
        self.assertEqual(self.store.login("taro", lent, {})[0]["id"], user["id"])

    def test_what_nobody_uses_goes_away(self):
        old, _ = self.store.create("taro", PASSWORD, {}, now=1000)
        accountsync.exchange(self.store, old["id"], {"put": {"recent": [0, "[]"]}}, now=1000)
        self.store.record("login", {}, now=1000)
        self.store.create("jiro", PASSWORD, {"REMOTE_ADDR": "192.0.2.3"}, now=1000 + 401 * DAY)
        self.assertIsNone(self.store.user(old["id"]))
        self.assertEqual(self.store.log(), [])
        with sqlite3.connect(self.store.path) as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM data").fetchone()[0], 0)
        con.close()

    def test_the_history_counts_repeats_and_takes_the_old_file_over(self):
        lines = [
            {"at": 5, "do": "login", "from": "127.0.0.x", "device": "Chrome / Windows"},
            {"at": 6, "do": "wrong", "from": "203.0.113.x", "device": "curl / ?", "times": 3},
        ]
        old = self.tmp / "owner-history.jsonl"
        old.write_text("\n".join([*map(json.dumps, lines), "not json", "[]"]), encoding="utf-8")
        rows = [(row["do"], row["ip"], row["device"], row["times"]) for row in self.store.log()]
        # 127.0.0.x は来た人ではなく Caddy
        self.assertEqual(rows, [("wrong", "203.0.113.x", "curl", 3), ("login", "", "Chrome / Windows", 1)])
        self.assertFalse(old.exists())
        there = {"REMOTE_ADDR": "203.0.113.9", "HTTP_USER_AGENT": WINDOWS}
        for second in range(4):
            self.store.record("wrong", there, now=100 + second)
        self.store.record("login", there, now=200)
        self.store.record("login", there, now=201)
        rows = self.store.log(limit=3)
        self.assertEqual([(row["do"], row["at"], row["times"]) for row in rows][-1], ("wrong", 103, 4))
        self.assertEqual([row["do"] for row in rows[:2]], ["login", "login"])  # ログインは 1 回ずつ
        self.store.note(rows[0]["id"], "自分\nの端末")
        self.assertEqual(self.store.log(limit=1)[0]["memo"], "自分 の端末")
        self.assertEqual(self.store.drop_log([rows[0]["id"], rows[2]["id"], 999]), 2)
        self.assertEqual(self.store.drop_log(everything=True), 3)


class OwnerCookieTests(Base):
    def test_a_device_of_an_owners_account_can_be_signed_out_everywhere(self):
        owner.write("correct horse battery", self.owner.path)
        user, token = self.store.create("taro", PASSWORD, {}, owner=True)
        self.assertTrue(self.store.is_owner(user))
        tag = self.store.device(token)["tag"]
        one = {"HTTP_COOKIE": self.owner.cookie(tag=tag)[1].split(";")[0]}
        other = {"HTTP_COOKIE": self.owner.cookie()[1].split(";")[0]}
        elsewhere = owner.Owner(self.owner.path)  # 別のプロセス（/news など）
        self.assertTrue(elsewhere.signed_in(one))
        self.store.sign_out(user["id"], self.store.device(token)["id"])
        for reader in (self.owner, elsewhere):
            self.assertFalse(reader.signed_in(one))
            self.assertTrue(reader.signed_in(other))
        forged = one["HTTP_COOKIE"].replace(f"-{tag}", "")
        self.assertFalse(elsewhere.signed_in({"HTTP_COOKIE": forged}))
        owner.write("another long password", self.owner.path)  # 決め直すと、owner のアカウントもふつうに戻る
        self.assertFalse(self.store.is_owner(self.store.user(user["id"])))

    def test_without_a_password_nobody_is_the_owner(self):
        user, _ = self.store.create("taro", PASSWORD, {}, owner=True)
        self.assertFalse(self.store.is_owner(user))


class SyncTests(Base):
    def setUp(self):
        super().setUp()
        self.user = self.store.create("taro", PASSWORD, {})[0]["id"]

    def sync(self, put=None, have=None):
        # ブラウザの JSON.stringify と同じ形で
        put = {key: [base, json.dumps(value, separators=(",", ":"))] for key, (base, value) in (put or {}).items()}
        return accountsync.exchange(self.store, self.user, {"have": have or {}, "put": put})

    def got(self, answer, key):
        rev, value = answer["got"][key]
        return rev, json.loads(value)

    def test_every_key_is_the_same_on_both_sides(self):
        script = (common.PACKAGE_FILES / "account.js").read_text(encoding="utf-8")
        listed = re.findall(r'"([^"]+)"', script[script.index("var KEYS = [") : script.index("];")])
        self.assertEqual(listed, list(accountsync.KEYS))

    def test_a_second_device_gets_everything_and_both_keep_what_they_had(self):
        one, two = {"name": "A", "tag": "1"}, {"name": "B", "tag": "2"}
        rev = self.sync({"val.favorites": (0, [one])})["same"]["val.favorites"]
        rev2, both = self.got(self.sync({"val.favorites": (0, [two])}), "val.favorites")
        self.assertEqual(both, [two, one])
        self.assertEqual(self.got(self.sync(have={"val.favorites": rev}), "val.favorites"), (rev2, both))
        # 今の版を見てから外したものは、外れたまま
        self.assertIn("val.favorites", self.sync({"val.favorites": (rev2, [two])})["same"])
        self.assertEqual(self.got(self.sync(have={"val.favorites": rev2}), "val.favorites")[1], [two])

    def test_the_better_progress_stays_and_clearing_it_is_not_undone(self):
        key = "corelab.progress.v2"
        phone = {"xp": 10, "missions": {"a": {"stars": 3, "best": 50, "last": 1}, "b": {"stars": 1}}}
        pc = {"xp": 30, "missions": {"a": {"stars": 1, "best": 20, "last": 9}}}
        self.sync({key: (0, phone)})
        rev, merged = self.got(self.sync({key: (0, pc)}), key)
        self.assertEqual(merged["missions"]["a"], {"stars": 3, "best": 20, "last": 9})
        self.assertEqual((merged["xp"], merged["missions"]["b"]), (30, {"stars": 1}))
        cleared = {"xp": 0, "missions": {}, "reset": 99}
        self.assertIn(key, self.sync({key: (rev, cleared)})["same"])
        self.assertEqual(self.got(self.sync({key: (rev, pc)}), key)[1], cleared)

    def test_the_later_press_decides_what_is_saved(self):
        marks, saved = "newsbridge-saved-marks", "newsbridge-saved"
        self.sync({marks: (0, {"1": [1, 100], "2": [1, 100]}), saved: (0, [1, 2])})
        answer = self.sync({marks: (0, {"1": [0, 200], "3": [1, 200]}), saved: (0, [3])})
        self.assertEqual(self.got(answer, marks)[1], {"1": [0, 200], "3": [1, 200], "2": [1, 100]})
        self.assertEqual(sorted(self.got(answer, saved)[1]), [2, 3])

    def test_nonsense_is_left_and_harms_nothing(self):
        put = {"recent": [0, "not json"], "nobody": [0, "1"], "survey": 5, "val.me": [0, 7], "y2.did": [0, "\ud800"]}
        answer = accountsync.exchange(self.store, self.user, {"put": put, "have": []})
        self.assertEqual(sorted(answer["left"]), ["recent", "val.me", "y2.did"])
        self.assertEqual(accountsync.export(self.store, self.user).keys() & accountsync.KEYS.keys(), set())
        for key in accountsync.KEYS:  # どの合わせ方も、思わぬ形の値で落ちない
            for value in ("null", "[]", "{}", "3", '"x"', "[[1]]", '{"a": 1}', '[{"at": "x"}, 5, null]'):
                accountsync.exchange(self.store, self.user, {"put": {key: [0, value]}})
        with mock.patch.object(accountsync, "USER_BYTES", 10):
            self.assertEqual(self.sync({"recent": (0, [{"u": "/" * 20}])})["left"], ["recent"])


class PageTests(Base):
    def setUp(self):
        super().setUp()
        owner.write("correct horse battery", self.owner.path)
        config = self.tmp / "sites.toml"
        config.write_text("", encoding="utf-8")
        self.portal = homepage.build([], visitor_hosts=lambda host: host == PUBLIC, config=config)
        self.portal.accounts = self.store
        self.seen = []
        layered = common.Layer(self.portal)

        def inside(environ, start_response):
            self.seen.append(environ.get("HTTP_COOKIE", ""))
            return layered(environ, start_response)

        self.app = server.Public(inside, lambda host: host == PUBLIC, "", self.owner, self.store)
        self.root = self.owner.cookie()[1].split(";")[0]

    def get(self, path, cookie="", **more):
        return call(self.app, path, host=PUBLIC, HTTP_COOKIE=cookie, HTTP_SEC_FETCH_DEST="document", **more)

    def post(self, path, form, cookie="", **more):
        body = urlencode(form).encode()
        headers = {
            "CONTENT_LENGTH": str(len(body)),
            "wsgi.input": io.BytesIO(body),
            "HTTP_ORIGIN": f"https://{PUBLIC}",
            "HTTP_X_FORWARDED_FOR": "198.51.100.7",
            "REMOTE_ADDR": "127.0.0.1",
            "HTTP_USER_AGENT": WINDOWS,
            **more,
        }
        return call(
            self.app, path, host=PUBLIC, method="POST", HTTP_COOKIE=cookie, HTTP_SEC_FETCH_DEST="document", **headers
        )

    def join(self, login="taro", cookie="", **more):
        """新しいアカウントで入った、この端末の cookie。"""
        answers = []

        def start(status, headers, exc_info=None):
            answers.append([value.split(";")[0] for key, value in headers if key == "Set-Cookie"])
            return lambda data: None

        body = urlencode({"do": "new", "id": login, "password": PASSWORD}).encode()
        environ = {
            "REQUEST_METHOD": "POST",
            "PATH_INFO": "/account",
            "HTTP_HOST": PUBLIC,
            "HTTP_COOKIE": cookie,
            "CONTENT_LENGTH": str(len(body)),
            "wsgi.input": io.BytesIO(body),
            "wsgi.url_scheme": "http",
            **more,
        }
        list(self.app(environ, start))
        return "; ".join(answers[0])

    def enter(self, login="taro", password=PASSWORD, cookie="", **more):
        return self.post("/account", {"do": "login", "id": login, "password": password}, cookie, **more)

    def test_without_an_account_nothing_changes(self):
        for path in ("/", "/settings"):
            page = self.get(path)[2]
            self.assertIn('href="/account"', page)
        self.assertEqual(self.get("/_account/sync")[0], 405)
        self.assertEqual(self.post("/_account/sync", {})[0], 401)
        self.assertEqual(self.get("/account/data.json")[0], 303)
        self.portal.accounts = None  # アカウントの無いサーバー（PC アプリ）
        self.assertEqual(self.get("/account")[0], 404)

    def test_a_site_may_ask_whose_account_it_is(self):
        """人ごとのものを持つサイト（VAL Tracker の評価など）へ: cookie は渡さず、聞かれたら番号だけを答える。"""
        said = []

        def site(environ, start_response):
            self.assertNotIn("user=", environ.get("HTTP_COOKIE", ""))
            said.append(environ[homepage.ACCOUNT_KEY]() if homepage.ACCOUNT_KEY in environ else None)
            start_response("200 OK", [])
            return [b""]

        reader = accounts.Reader(self.store.path)
        self.addCleanup(reader.close)
        app = server.Public(site, lambda host: host == PUBLIC, "", self.owner, who=reader)
        local = server.as_visitor(site, reader)
        ask = lambda cookie: (call(app, "/val/", host=PUBLIC, HTTP_COOKIE=cookie), said[-1])[1]  # noqa: E731
        self.assertEqual(ask("__Host-user=x"), "", "no accounts yet, and no file made for asking")
        mine = self.join()
        user = self.store.by_login("taro")["id"]
        self.assertEqual([ask(mine), ask("lang=ko"), ask("__Host-user=x")], [user, None, ""])
        call(local, "/val/", HTTP_COOKIE="lang=ko")
        self.assertIsNone(said[-1])
        self.store.stop(user)
        self.assertEqual(ask(mine), "")

    def test_the_id_and_the_password_sign_the_next_device_in(self):
        first = self.join()
        self.assertTrue(first.startswith("__Host-user="))
        page = words(self.get("/account", first)[2])
        self.assertIn("<h1>taro</h1>", page)
        self.assertNotIn(PASSWORD, page)
        for login, password in (("taro", "x" * 16), ("nobody", PASSWORD)):  # 同じ答え: ある ID かどうかは言わない
            status, _, page = self.enter(login, password)
            self.assertEqual(status, 401)
            self.assertIn("ID かパスワードが違います。", words(page))
            self.assertIn(f'name="id" value="{login}"', page)  # 打ち直さなくてよい
            self.assertNotIn(password, page)
        status, headers, _ = self.enter("Taro")
        self.assertEqual((status, headers["Location"]), (303, "/account"))
        for part in ("Secure", "HttpOnly", "SameSite=Lax", "Path=/"):
            self.assertIn(part, headers["Set-Cookie"])
        second = headers["Set-Cookie"].split(";")[0]
        page = words(self.get("/account", second)[2])
        self.assertIn("198.51.100.7", page)
        self.assertIn("Chrome 145 / Windows 10 / 11", page)
        status, headers, _ = self.post("/account", {"do": "logout"}, second)
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        self.assertIn('id="login-password"', self.get("/account", second)[2])
        self.assertIn("<h1>taro</h1>", self.get("/account", first)[2])

    def test_a_refused_sign_up_says_why_and_comes_first(self):
        status, _, page = self.post("/account", {"do": "new", "id": "taro<", "password": PASSWORD})
        self.assertEqual(status, 400)
        self.assertIn('value="taro&lt;"', page)
        self.assertLess(page.index('id="new-id"'), page.index('id="login-id"'))
        self.assertEqual(self.post("/account", {"do": "new", "id": "taro", "password": "taro"})[0], 400)
        self.join()
        self.assertEqual(self.post("/account", {"do": "new", "id": "taro", "password": PASSWORD})[0], 409)
        self.assertEqual(len(self.store.users()), 1)

    def test_a_new_password_from_a_device_that_is_signed_in(self):
        first, form = self.join(), {"do": "set", "id": "taro", "password": "a new password"}
        second = self.enter()[1]["Set-Cookie"].split(";")[0]
        status, _, page = self.post("/account", {**form, "password": "short"}, first)
        self.assertEqual(status, 400)
        self.assertIn('role="alert"', page)
        self.assertEqual(self.post("/account", form, first)[1]["Location"], "/account?done=set")
        self.assertIn("決めました", words(self.get("/account?done=set", first)[2]))
        self.assertIn('id="login-id"', self.get("/account", second)[2])
        self.assertEqual(self.enter()[0], 401)
        self.assertEqual(self.enter(password="a new password")[0], 303)
        self.assertEqual(self.post("/account", form)[0], 303)  # ログインしていなければ、何も起きない
        self.assertIn("account-password", [row["do"] for row in self.store.log()])

    def test_a_device_of_the_code_days_is_asked_for_an_id_and_a_password(self):
        cookie, code = self.join(), accounts.new_code()
        self.assertNotIn("合言葉コード", words(self.get("/account")[2]))
        self.store.db().execute("UPDATE users SET login = '', password = '', code = ?", (accounts._digest(code),))
        page = words(self.get("/account", cookie)[2])
        self.assertLess(page.index("ログインが ID とパスワードに変わりました"), page.index("記録の同期"))
        self.assertIn("コードで入る人", words(self.get(f"/owner/users?id={self.store.users()[0]['id']}", self.root)[2]))
        page = self.get("/account")[2]
        self.assertIn("合言葉コード", words(page))
        self.assertNotRegex(page, r'id="login-id"[^>]* required')  # ID を空けて入れる
        self.assertEqual(self.enter("", code)[0], 303)
        self.post("/account", {"do": "set", "id": "jiro", "password": PASSWORD}, cookie)
        self.assertEqual(self.enter("", code)[0], 401)
        self.assertEqual(self.enter("jiro")[0], 303)

    def test_the_sites_never_see_the_cookies_and_another_site_cannot_press_a_button(self):
        cookie = self.join()
        self.get("/", f"lang=ko; {cookie}; {self.root}")
        self.assertEqual(self.seen[-1], "lang=ko")
        for more in ({"HTTP_ORIGIN": "https://evil.example"}, {"HTTP_SEC_FETCH_SITE": "cross-site"}):
            self.assertEqual(self.post("/account", {"do": "delete", "sure": "on"}, cookie, **more)[0], 403)
        self.assertEqual(self.post("/account", {"do": "delete"}, cookie)[0], 303)  # 確かめの印がない
        self.assertEqual(len(self.store.users()), 1)
        self.post("/account", {"do": "delete", "sure": "on"}, cookie)
        self.assertEqual(self.store.users(), [])

    def test_others_see_only_their_own_history_and_cannot_change_it(self):
        mine = self.join("mine", REMOTE_ADDR="192.0.2.1")
        self.join("other", REMOTE_ADDR="192.0.2.77")
        (user,) = [person for person in self.store.users() if person["login"] == "mine"]
        self.get(f"/owner/users?id={user['id']}", self.root, REMOTE_ADDR="192.0.2.200")
        page = words(self.get("/account", mine)[2])
        self.assertIn("192.0.2.1<", page)
        self.assertIn("owner がデータを表示", page)
        self.assertNotIn("192.0.2.77", page)
        self.assertNotIn("192.0.2.200", page)  # owner の IP アドレスも
        self.assertNotIn('name="memo-', page)
        for path in accountpages.OWNER_PATHS:
            self.assertEqual(self.get(path, mine)[0], 404)
            self.assertEqual(self.post(path, {"do": "clear", "sure": "on"}, mine)[0], 404)
        self.assertTrue(self.store.log())

    def test_the_owner_checks_edits_and_deletes(self):
        cookie = self.join("somebody")
        (user,) = self.store.users()
        accountsync.exchange(self.store, user["id"], {"put": {"val.me": [0, '{"name": "<b>"}']}})
        self.assertIn("somebody", self.get("/owner/users", self.root)[2])
        page = self.get(f"/owner/users?id={user['id']}", self.root)[2]
        self.assertIn("&lt;b&gt;", page)
        self.assertNotIn("<b>&quot;", page)
        who = {"id": user["id"]}
        self.post("/owner/users", {"do": "name", "name": "renamed", **who}, self.root)
        self.assertEqual(self.store.user(user["id"])["name"], "renamed")
        self.post("/owner/users", {"do": "forget", "key": "val.me", **who}, self.root)
        self.assertEqual(accountsync.held(self.store, user["id"]), [])
        self.post("/owner/users", {"do": "stop", **who}, self.root)
        self.assertIn('id="login-id"', self.get("/account", cookie)[2])
        self.assertEqual(self.enter("somebody")[0], 403)
        newest = self.store.log(limit=1)[0]["id"]
        self.post("/owner/log", {f"memo-{newest}": "確認した", "do": "memo"}, self.root)
        self.assertIn("確認した", self.get("/owner/log", self.root)[2])
        self.assertIn("確認した", self.get("/owner", self.root)[2])
        self.post("/owner/log", {"pick": newest, "do": "drop"}, self.root)
        self.assertNotIn(newest, [row["id"] for row in self.store.log()])
        self.post("/owner/log", {"do": "clear"}, self.root)
        self.assertTrue(self.store.log())  # 確かめの印がない
        self.post(f"/owner/log?user={user['id']}", {"do": "clear", "sure": "on"}, self.root)
        self.assertEqual(self.store.log(user["id"]), [])
        self.post("/owner/users", {"do": "delete", "sure": "on", **who}, self.root)
        self.assertEqual(self.store.users(), [])
        self.post("/owner/users", {"do": "close"}, self.root)
        self.assertNotIn('value="new"', self.get("/account")[2])
        self.assertEqual(self.post("/account", {"do": "new"})[0], 403)

    def test_a_long_history_comes_in_pages(self):
        for index in range(accountpages.LOG_PAGE + 3):
            self.store.record("login", {"REMOTE_ADDR": f"192.0.2.{index}"}, now=1000 + index)
        page = self.get("/owner/log", self.root)[2]
        self.assertEqual(page.count('name="pick"'), accountpages.LOG_PAGE)
        older = re.search(r"/owner/log\?(before=\d+)", page).group(1)
        self.assertEqual(self.get(f"/owner/log?{older}", self.root)[2].count('name="pick"'), 3)
        self.assertEqual(self.get("/owner/log?before=x&user=nobody", self.root)[0], 200)

    def test_the_owner_lends_a_password_to_who_forgot_theirs(self):
        cookie = self.join("somebody")
        (user,) = self.store.users()
        page = self.post("/owner/users", {"do": "lend", "id": user["id"]}, self.root)[2]
        lent = re.search(r"((?:[A-Z0-9]{4}-){3}[A-Z0-9]{4})", page).group(1)
        self.assertNotIn(lent, self.get(f"/owner/users?id={user['id']}", self.root)[2])  # 見せるのは 1 度だけ
        self.assertIn('id="login-id"', self.get("/account", cookie)[2])
        self.assertEqual(self.enter("somebody")[0], 401)
        self.assertEqual(self.enter("somebody", lent)[0], 303)
        self.assertEqual(self.post("/owner/users", {"do": "lend", "id": user["id"]}, cookie)[0], 404)

    def test_an_owners_account_brings_all_rights_with_it(self):
        cookies = self.join("root", self.root)
        self.assertIn("__Host-owner=", cookies)
        self.assertEqual(self.get("/owner/users", cookies)[0], 200)
        self.assertIn("このアカウントは owner です", words(self.get("/account", cookies)[2]))
        (user,) = self.store.users()
        self.post("/owner/users", {"do": "delete", "sure": "on", "id": user["id"]}, self.root)
        self.assertEqual(len(self.store.users()), 1)  # 自分を閉め出さない（本人の /account で）
        self.store.sign_out(user["id"])
        self.assertEqual(self.get("/owner/users", cookies)[0], 404)
        plain = self.join("plain")
        self.post("/account", {"do": "owner"}, plain)  # owner の端末でなければ、なれない
        self.assertFalse(self.store.is_owner(self.store.session({"HTTP_COOKIE": plain, "wsgi.url_scheme": "https"})[0]))

    def test_private_pages_are_not_kept_and_the_answers_to_buttons_work_like_other_pages(self):
        cookie = self.join("somebody")
        status, headers, page = self.get("/account", cookie)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn("og:image", page)
        for answer in (
            page,
            self.post("/account", {"do": "set"}, cookie)[2],
            self.post("/account", {"do": "login"})[2],
        ):
            self.assertEqual(answer.count("/_common/common.js"), 1)
            self.assertEqual(answer.count('class="common-find"'), 1)
        worker = (common.PACKAGE_FILES / "sw.js").read_text(encoding="utf-8")
        skip = re.compile(re.search(r"var SKIP =\s*/(.*)/;", worker).group(1).replace("\\/", "/"))
        for path in accountpages.PATHS:
            self.assertRegex(path, skip)

    def test_every_action_has_its_words(self):
        source = "".join((ROOT / "homepage" / f"{name}.py").read_text("utf-8") for name in ("accountpages", "server"))
        for action in re.findall(r'record\("([a-z-]+)"', source):
            self.assertIn(action, ownerpage.HISTORY_WORDS)


class AddressTests(Base):
    def test_the_address_is_the_visitors_through_a_real_server(self):
        from waitress.server import create_server

        def site(environ, start_response):
            start_response("200 OK", [])
            names = ("HTTP_X_FORWARDED_FOR", "HTTP_FORWARDED", "HTTP_X_FORWARDED_PROTO")
            return [json.dumps([owner.client(environ), [name for name in names if name in environ]]).encode()]

        app = server.Public(site, lambda host: False)
        made = create_server(app, host="127.0.0.1", port=0, clear_untrusted_proxy_headers=False)
        thread = threading.Thread(target=made.run, daemon=True)
        thread.start()
        try:
            for said, seen in (
                ("203.0.113.45", "203.0.113.45"),
                ("10.0.0.1, 2001:db8::7", "2001:db8::7"),  # 最後のものだけが Caddy の見たもの
                ("<script>", "127.0.0.1"),
            ):
                link = http.client.HTTPConnection("127.0.0.1", made.effective_port, timeout=5)
                link.request(
                    "GET", "/", headers={"X-Forwarded-For": said, "Forwarded": "for=1", "X-Forwarded-Proto": "x"}
                )
                self.assertEqual(json.loads(link.getresponse().read()), [seen, []])
                link.close()
        finally:
            made.close()
            thread.join(5)
        self.assertIn("clear_untrusted_proxy_headers=False", (ROOT / "homepage" / "server.py").read_text("utf-8"))

    def test_only_this_machines_proxy_is_believed(self):
        self.assertEqual(
            owner.address({"REMOTE_ADDR": "192.168.1.5", "HTTP_X_FORWARDED_FOR": "203.0.113.1"}), "192.168.1.5"
        )

    def test_the_device_is_named_as_exactly_as_the_browser_says(self):
        hints = {
            "HTTP_USER_AGENT": WINDOWS,
            "HTTP_SEC_CH_UA_FULL_VERSION_LIST": '"Not)A;Brand";v="8.0.0.0", "Chromium";v="145.0.7632.46", "Google Chrome";v="145.0.7632.46"',
            "HTTP_SEC_CH_UA_PLATFORM": '"Windows"',
            "HTTP_SEC_CH_UA_PLATFORM_VERSION": '"19.0.0"',
        }
        self.assertEqual(owner.device(hints), "Chrome 145.0.7632.46 / Windows 11")
        self.assertEqual(
            owner.device({**hints, "HTTP_SEC_CH_UA_PLATFORM": '"Android"', "HTTP_SEC_CH_UA_MODEL": '"Pixel 9"'}),
            "Chrome 145.0.7632.46 / Android 19 (Pixel 9)",
        )
        self.assertEqual(owner.device({}), "?")


class _Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class HangarTests(Base):
    """PC アプリの窓（homepage/desktop.py）から、公開サーバーのアカウントに入る。"""

    def setUp(self):
        super().setUp()
        owner.write("correct horse battery", self.owner.path)
        config = self.tmp / "sites.toml"
        config.write_text("", encoding="utf-8")
        portal = homepage.build([], visitor_hosts=lambda host: host == PUBLIC, config=config)
        portal.accounts = self.store
        public = server.Public(common.Layer(portal), lambda host: host == PUBLIC, "", self.owner, self.store)
        self.sent = []

        def outside(environ, start_response):
            kept = ("PATH_INFO", "HTTP_COOKIE", "HTTP_USER_AGENT", "HTTP_HOST")
            self.sent.append({name: environ.get(name) for name in kept})
            return public({**environ, "HTTP_HOST": PUBLIC}, start_response)

        stand_in = make_server("127.0.0.1", 0, outside, handler_class=_Quiet)
        threading.Thread(target=stand_in.serve_forever, daemon=True).start()
        self.addCleanup(stand_in.server_close)
        self.addCleanup(stand_in.shutdown)
        # 公開サーバーの代わり（この PC の http）へつなぐ。cookie の名前は https のときのまま
        plain = mock.patch.object(
            desktop.Relayed,
            "_connection",
            lambda relay, fresh=False: http.client.HTTPConnection(relay.host, timeout=10),
        )
        plain.start()
        self.addCleanup(plain.stop)
        there = desktop.Account(f"https://127.0.0.1:{stand_in.server_port}")
        self.window = desktop.Served(homepage.build([], config=config), account=there)

    def windows(self, build):
        """The app on that Windows (11 is build 22000 and up), wherever the tests run."""
        system = SimpleNamespace(platform="win32", getwindowsversion=lambda: SimpleNamespace(build=build))
        return mock.patch.object(desktop, "sys", system)

    def ask(self, path, cookie="", form=None, data=None, **more):
        """(状態, ヘッダー, 本文, もらった cookie)。"""
        body = urlencode(form).encode() if form else json.dumps(data).encode() if data is not None else b""
        cookies = []

        def window(environ, start_response):
            def start(status, headers, exc_info=None):
                cookies.extend(value for name, value in headers if name == "Set-Cookie")
                return start_response(status, headers)

            return self.window(environ, start)

        sent = {
            "HTTP_COOKIE": cookie,
            "HTTP_ACCEPT": "text/html" if data is None else "*/*",
            "HTTP_USER_AGENT": WINDOWS,
            "HTTP_SEC_FETCH_SITE": "same-origin",
            "CONTENT_TYPE": "application/json" if data is not None else "application/x-www-form-urlencoded",
            "CONTENT_LENGTH": str(len(body)),
            "wsgi.input": io.BytesIO(body),
            **more,
        }
        answer = call(window, path, method="POST" if body else "GET", host="127.0.0.1:8130", **sent)
        return *answer, cookies

    def test_an_account_from_the_apps_window(self):
        status, _, page, _ = self.ask("/account", "lang=en-GB; val_session=owner")
        self.assertEqual(status, 200)
        self.assertEqual(self.sent[-1]["HTTP_COOKIE"], "lang=en-GB", "VAL Tracker's own stays in the app")
        self.assertIn("Create an account", words(page))
        self.assertIn('<script src="/hangar/account.js" defer>', page)
        self.assertNotIn("/_common/", page)
        self.assertEqual(self.window._synced({"PATH_INFO": "/"}), False)

        with self.windows(26100):
            status, headers, _, cookies = self.ask("/account", form={"do": "new", "id": "taro", "password": PASSWORD})
        self.assertEqual((status, headers["Location"]), (303, "/account"))
        self.assertEqual(len(cookies), 1)
        self.assertRegex(cookies[0], r"^user=[\w-]{40,}; Path=/; Max-Age=\d+; HttpOnly; SameSite=Lax$")
        mine = cookies[0].split(";")[0]

        page = self.ask("/account", mine)[2]
        self.assertIn("taro", page)
        self.assertIn("<strong>Hangar / Windows 11</strong>", page, "the list of devices")
        self.assertEqual(self.sent[-1]["HTTP_COOKIE"], f"__Host-{mine}")
        self.assertIn("/hangar/account.js", self.ask("/", mine)[2], "every page of a window that is signed in")
        self.assertNotIn("/hangar/account.js", self.ask("/")[2])
        self.assertEqual(self.ask("/hangar/account.js")[2], (ROOT / "homepage/common/account.js").read_text("utf-8"))

        body = {"have": {"y2.did": 0}, "put": {"y2.choice": [0, '{"kind":"mp3"}']}}
        status, _, said, _ = self.ask("/_account/sync", mine, data=body)
        self.assertEqual((status, list(json.loads(said)["same"])), (200, ["y2.choice"]))
        self.assertEqual(self.ask("/_account/sync", data=body)[0], 401)
        user = self.store.by_login("taro")
        self.assertEqual(accountsync.held(self.store, user["id"])[0][0], "y2.choice")
        self.assertEqual(self.ask("/account/data.json", mine)[0], 200)

        status, _, _, cookies = self.ask("/account", mine, form={"do": "logout"})
        self.assertEqual((status, cookies), (303, ["user=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"]))
        self.assertEqual(self.store.devices(user["id"]), [])

    def test_the_public_pages_keep_their_look(self):
        """/account and /status come from the public server, and so do their stylesheets: the app's files of the same
        names are older or newer, and a stylesheet that is not the one named (``integrity``) is not used at all."""
        for path, own in (("/account", "Create an account"), ("/status", "30")):
            status, headers, page, _ = self.ask(path, "lang=en-GB")
            self.assertEqual((status, self.sent[-1]["PATH_INFO"]), (200, path))
            self.assertIn(own, words(page))
            self.assertNotIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
            sheets = re.findall(r'<link rel="stylesheet" href="([^"]+)"', page)
            sheets.remove("/hangar/page.css")  # the app's own for every page
            self.assertTrue(sheets, path)
            for sheet in sheets:
                self.assertRegex(sheet, r"^/hangar/public/[\w-]+\.css\?v=")
                status, headers, body, _ = self.ask(sheet)
                self.assertEqual((status, self.sent[-1]["PATH_INFO"]), (200, sheet[14:].partition("?")[0]))
                self.assertIn("text/css", headers["Content-Type"])
                self.assertEqual(body, (ROOT / "homepage" / sheet[15:].partition("?")[0]).read_text("utf-8"))
        self.assertIn('href="/portal.css?v=', self.ask("/changes")[2], "the app's own pages: its own files")
        before = len(self.sent)
        for path in ("/hangar/public/owner", "/hangar/public/", "/hangar/public/../account", "/hangar/public/fonts/x"):
            self.ask(path)
        self.assertEqual(len(self.sent), before, "nothing else of the public server is under that address")

    def test_the_windows_of_the_app(self):
        user, _ = self.store.create("taro", PASSWORD, {})
        with self.windows(19045):
            self.ask("/account", form={"do": "login", "id": "taro", "password": PASSWORD})
        self.assertIn("Hangar / Windows 10", [device["name"] for device in self.store.devices(user["id"])])

    def test_a_site_in_the_window_asks_the_public_one(self):
        """What a site keeps of everyone together is on the public server; the window's account goes along."""

        def site(environ, start_response):
            body = b'{"have": {}, "put": {}}'
            asked = {
                "REQUEST_METHOD": "POST",
                "SCRIPT_NAME": "/_account",
                "PATH_INFO": "/sync",
                "CONTENT_TYPE": "application/json",
                "CONTENT_LENGTH": str(len(body)),
                "HTTP_COOKIE": environ.get("HTTP_COOKIE", ""),
                "wsgi.input": io.BytesIO(body),
            }
            return environ[homepage.PUBLIC_KEY](asked, start_response)

        self.window.portal = site
        self.assertEqual(self.ask("/val/skins")[0], 401)
        mine = self.ask("/account", form={"do": "new", "id": "taro", "password": PASSWORD})[3][0].split(";")[0]
        self.assertEqual(self.ask("/val/skins", f"val_session=x; {mine}")[0], 200)
        self.assertEqual(self.sent[-1]["HTTP_COOKIE"], f"__Host-{mine}")

    def test_an_owners_account_gives_the_window_no_owner_cookie(self):
        user, _ = self.store.create("boss", PASSWORD, {}, owner=True)
        _, _, _, cookies = self.ask("/account", form={"do": "login", "id": "boss", "password": PASSWORD})
        self.assertEqual([cookie.partition("=")[0] for cookie in cookies], ["user"])
        self.assertTrue(self.store.is_owner(user))
        self.assertEqual(self.ask("/owner/users", cookies[0].split(";")[0])[0], 404)

    def test_a_form_of_another_site_and_no_internet(self):
        form = {"do": "new", "id": "taro", "password": PASSWORD}
        self.assertEqual(self.ask("/account", form=form, HTTP_SEC_FETCH_SITE="cross-site")[0], 403)
        self.assertEqual(self.store.count(), 0)
        away = desktop.Served(self.window.portal, account=desktop.Account("http://127.0.0.1:9", timeout=2))
        status, _, page = call(away, "/account", HTTP_COOKIE="lang=ko", HTTP_ACCEPT="text/html")
        self.assertEqual(status, 502)
        self.assertIn("계정을 열 수 없습니다", page)
        self.assertIn("가동 상태를 열 수 없습니다", call(away, "/status", HTTP_COOKIE="lang=ko")[2])
        self.assertEqual(call(away, "/", HTTP_COOKIE="user=x")[0], 200, "the rest of the app goes on")

    def test_the_pages_may_ask_the_app(self):
        for policy, asked in (
            ("default-src 'none'; script-src 'sha256-x'", "connect-src 'self'"),
            ("default-src 'self'; connect-src 'none'", "connect-src 'self'"),
            ("default-src 'none'; connect-src 'self' https://x.example", "connect-src 'self' https://x.example"),
        ):
            self.assertIn(asked, desktop._csp_with_self(policy))
        self.assertEqual(desktop._csp_with_self("default-src 'self'"), "default-src 'self'")


if __name__ == "__main__":
    unittest.main()
