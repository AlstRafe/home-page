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
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from test_homepage import PUBLIC, call  # noqa: E402

import homepage  # noqa: E402
from homepage import accountpages, accounts, accountsync, common, owner, ownerpage, server  # noqa: E402

DAY = 86400
WINDOWS = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36"
)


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
    def test_a_code_opens_the_account_however_it_is_typed_and_is_not_kept(self):
        user, code, token = self.store.create(" 名\n前 ", {})
        self.assertEqual((user["name"], len(code)), ("名 前", 16))
        for typed in (code, accounts.spaced(code), accounts.spaced(code).lower().replace("-", " "), f"　{code}\n"):
            found, _ = self.store.login(typed, {})
            self.assertEqual(found["id"], user["id"])
        for typed in ("", code[:-1], code + "A", "I" * 16, None):
            self.assertEqual(self.store.login(typed, {"REMOTE_ADDR": f"192.0.2.{len(str(typed))}"}), "wrong")
        self.store.close()
        kept = b"".join(path.read_bytes() for path in self.tmp.glob("accounts.sqlite3*"))
        self.assertNotIn(code.encode(), kept)
        self.assertNotIn(token.encode(), kept)
        if sys.platform != "win32":  # Windows のフォルダは持ち主ごと。POSIX の許可の印は無い
            self.assertEqual((self.tmp / "accounts.sqlite3").stat().st_mode & 0o077, 0)

    def test_guessing_is_refused_for_the_one_who_guesses_only(self):
        _, code, _ = self.store.create("", {})
        guess, other = {"REMOTE_ADDR": "192.0.2.9"}, {"REMOTE_ADDR": "192.0.2.10"}
        results = [self.store.login("A" * 16, guess, now=1000 + turn) for turn in range(30)]
        self.assertEqual((results[0], results[-1]), ("wrong", "busy"))
        self.assertEqual(self.store.login(code, guess, now=1031), "busy")
        self.assertEqual(self.store.login(code, other, now=1031)[0]["name"], "")
        self.assertNotEqual(self.store.login(code, guess, now=1031 + DAY), "busy")

    def test_new_accounts_have_limits_and_the_owner_can_close_the_door(self):
        self.assertIn("busy", [self.store.create("", {"REMOTE_ADDR": "192.0.2.9"}, now=1000 + n) for n in range(30)])
        self.store.set_option("signup", "closed")
        self.assertEqual(self.store.create("", {"REMOTE_ADDR": "192.0.2.10"}), "closed")
        self.assertNotIsInstance(self.store.create("", {}, owner=True), str)
        with mock.patch.object(accounts, "USERS_MAX", 1):
            self.assertEqual(self.store.create("", {}, owner=True), "full")

    def cookie(self, token):
        return {"HTTP_COOKIE": f"user={token}", "REMOTE_ADDR": "198.51.100.1"}

    def test_each_device_is_signed_out_by_itself(self):
        user, code, first = self.store.create("", {})
        _, second = self.store.login(code, {})
        self.assertEqual(len(self.store.devices(user["id"])), 2)
        self.store.sign_out(user["id"], self.store.device(first)["id"])
        self.assertIsNone(self.store.session(self.cookie(first)))
        self.assertEqual(self.store.session(self.cookie(second))[0]["id"], user["id"])
        self.store.stop(user["id"])
        self.assertIsNone(self.store.session(self.cookie(second)))
        self.assertEqual(self.store.login(code, {}), "stopped")
        self.store.stop(user["id"], False)
        _, third = self.store.login(code, {})
        fresh = self.store.renew_code(user["id"], self.store.device(third)["id"])
        self.assertEqual(self.store.login(code, {}), "wrong")
        self.assertIsNotNone(self.store.session(self.cookie(third)))
        self.store.login(fresh, {})
        with mock.patch.object(accounts, "DEVICES_MAX", 2):
            self.store.login(fresh, {})
        self.assertEqual(len(self.store.devices(user["id"])), 2)

    def test_what_nobody_uses_goes_away(self):
        old, _, _ = self.store.create("", {}, now=1000)
        accountsync.exchange(self.store, old["id"], {"put": {"recent": [0, "[]"]}}, now=1000)
        self.store.record("login", {}, now=1000)
        self.store.create("", {"REMOTE_ADDR": "192.0.2.3"}, now=1000 + 401 * DAY)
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
        user, _, token = self.store.create("", {}, owner=True)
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
        user, _, _ = self.store.create("", {}, owner=True)
        self.assertFalse(self.store.is_owner(user))


class SyncTests(Base):
    def setUp(self):
        super().setUp()
        self.user = self.store.create("", {})[0]["id"]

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

    def join(self, name="", cookie="", **more):
        """新しいアカウントの (コード, この端末の cookie)。"""
        answers = []

        def start(status, headers, exc_info=None):
            answers.append([value.split(";")[0] for key, value in headers if key == "Set-Cookie"])
            return lambda data: None

        body = urlencode({"do": "new", "name": name}).encode()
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
        page = b"".join(self.app(environ, start)).decode()
        return re.search(r"((?:[A-Z0-9]{4}-){3}[A-Z0-9]{4})", page).group(1), "; ".join(answers[0])

    def test_without_an_account_nothing_changes(self):
        for path in ("/", "/settings"):
            page = self.get(path)[2]
            self.assertIn('href="/account"', page)
        self.assertEqual(self.get("/_account/sync")[0], 405)
        self.assertEqual(self.post("/_account/sync", {})[0], 401)
        self.assertEqual(self.get("/account/data.json")[0], 303)
        self.portal.accounts = None  # アカウントの無いサーバー（PC アプリ）
        self.assertEqual(self.get("/account")[0], 404)

    def test_a_code_from_one_device_signs_the_next_one_in(self):
        code, first = self.join("x")
        self.assertTrue(first.startswith("__Host-user="))
        page = words(self.get("/account", first)[2])
        self.assertIn("<h1>x</h1>", page)
        self.assertNotIn(code, page)  # 見せるのは 1 度だけ
        self.assertEqual(self.post("/account", {"do": "login", "code": "x" * 16})[0], 401)
        status, headers, _ = self.post("/account", {"do": "login", "code": code.lower()})
        self.assertEqual((status, headers["Location"]), (303, "/account"))
        for part in ("Secure", "HttpOnly", "SameSite=Lax", "Path=/"):
            self.assertIn(part, headers["Set-Cookie"])
        second = headers["Set-Cookie"].split(";")[0]
        page = words(self.get("/account", second)[2])
        self.assertIn("198.51.100.7", page)
        self.assertIn("Chrome 145 / Windows 10 / 11", page)
        status, headers, _ = self.post("/account", {"do": "logout"}, second)
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        self.assertIn('id="account-code"', self.get("/account", second)[2])
        self.assertIn("<h1>x</h1>", self.get("/account", first)[2])

    def test_the_sites_never_see_the_cookies_and_another_site_cannot_press_a_button(self):
        _, cookie = self.join()
        self.get("/", f"lang=ko; {cookie}; {self.root}")
        self.assertEqual(self.seen[-1], "lang=ko")
        for more in ({"HTTP_ORIGIN": "https://evil.example"}, {"HTTP_SEC_FETCH_SITE": "cross-site"}):
            self.assertEqual(self.post("/account", {"do": "delete", "sure": "on"}, cookie, **more)[0], 403)
        self.assertEqual(self.post("/account", {"do": "delete"}, cookie)[0], 303)  # 確かめの印がない
        self.assertEqual(len(self.store.users()), 1)
        self.post("/account", {"do": "delete", "sure": "on"}, cookie)
        self.assertEqual(self.store.users(), [])

    def test_others_see_only_their_own_history_and_cannot_change_it(self):
        _, mine = self.join("mine", REMOTE_ADDR="192.0.2.1")
        self.join("other", REMOTE_ADDR="192.0.2.77")
        (user,) = [person for person in self.store.users() if person["name"] == "mine"]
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
        code, cookie = self.join("somebody")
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
        self.assertIn('id="account-code"', self.get("/account", cookie)[2])
        self.assertEqual(self.post("/account", {"do": "login", "code": code})[0], 403)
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

    def test_an_owners_code_brings_all_rights_with_it(self):
        code, cookies = self.join("root", self.root)
        self.assertIn("__Host-owner=", cookies)
        self.assertEqual(self.get("/owner/users", cookies)[0], 200)
        self.assertIn("このアカウントは owner です", words(self.get("/account", cookies)[2]))
        (user,) = self.store.users()
        self.post("/owner/users", {"do": "delete", "sure": "on", "id": user["id"]}, self.root)
        self.assertEqual(len(self.store.users()), 1)  # 自分を閉め出さない（本人の /account で）
        self.store.sign_out(user["id"])
        self.assertEqual(self.get("/owner/users", cookies)[0], 404)
        _, plain = self.join("plain")
        self.post("/account", {"do": "owner"}, plain)  # owner の端末でなければ、なれない
        self.assertFalse(self.store.is_owner(self.store.session({"HTTP_COOKIE": plain, "wsgi.url_scheme": "https"})[0]))

    def test_private_pages_are_not_kept_and_the_answers_to_buttons_work_like_other_pages(self):
        _, cookie = self.join("somebody")
        status, headers, page = self.get("/account", cookie)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn("og:image", page)
        for answer in (
            page,
            self.post("/account", {"do": "code"}, cookie)[2],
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


if __name__ == "__main__":
    unittest.main()
