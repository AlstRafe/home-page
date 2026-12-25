"""The server (homepage/server.py) and launcher.py, without starting either. Run: python -m unittest discover -s tests"""

from __future__ import annotations

import functools
import http.client
import importlib.util
import io
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from test_homepage import call

import homepage
from homepage import ops, owner, server

FACTORY = """
def site(mount, host):
    def app(environ, start_response):
        body = f"{environ['SCRIPT_NAME']} {environ['PATH_INFO']}".encode()
        start_response("200 OK", [("Content-Type", "text/plain"), ("Content-Length", str(len(body)))])
        return [body]
    return {"app": app, "name": "Shop", "subtitle": "a shop", "disallow": ["/api/"], "version": lambda: "v1",
            "preview": lambda: {"items": [("today", "/today")]}, "host": host}


def broken(mount, host):
    raise RuntimeError("no database")
"""


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "Shop" / "shopsite").mkdir(parents=True)
        (self.tmp / "Shop" / "shopsite" / "__init__.py").write_text(FACTORY, encoding="utf-8")
        self.code, self.packages = ["a"], ""
        self.config = self.tmp / "sites.toml"
        self.config.write_text(
            """title = "x"

[server]
port = 5099
listen = "local"
hosts = ["MyPC.local"]

[[site]]
mount = "/shop"
python = "Shop"
entry = "shopsite:site"
description = "Buy things."

[[site]]
mount = "/broken"
python = "Shop"
entry = "shopsite:broken"

[[site]]
mount = "/nowhere"
python = "Nowhere"
entry = "nothing:site"
""",
            encoding="utf-8",
        )

    def tearDown(self):
        sys.modules.pop("shopsite", None)
        while str(self.tmp / "Shop") in sys.path:
            sys.path.remove(str(self.tmp / "Shop"))
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_settings_and_what_restarts_the_server(self):
        settings = server.read_settings(self.config)
        self.assertEqual((settings.port, settings.listen, settings.hosts), (5099, "local", ("mypc.local",)))
        self.assertEqual([entry["mount"] for entry in settings.python_sites], ["/shop", "/broken", "/nowhere"])
        self.assertEqual(server.addresses(settings), ["127.0.0.1"])
        before = server.settings_stamp(self.config)
        text = self.config.read_text(encoding="utf-8")
        self.config.write_text(text.replace("Buy things.", "Buy more things."), encoding="utf-8")
        self.assertEqual(server.settings_stamp(self.config), before)  # texts show without a restart
        self.config.write_text(text.replace("port = 5099", "port = 5098"), encoding="utf-8")
        self.assertNotEqual(server.settings_stamp(self.config), before)
        self.config.write_text("port = [", encoding="utf-8")
        self.assertIsNone(server.settings_stamp(self.config))  # half written: no restart for it
        self.assertEqual(server.read_settings(self.config).port, 5000)
        for port in ("true", "0", "70000", '"5001"'):
            with self.subTest(port=port):
                self.config.write_text(f"[server]\nport = {port}\n", encoding="utf-8")
                self.assertEqual(server.read_settings(self.config).port, 5000)
        self.config.write_text('[server]\nhosts = ["MyPC.local:5000", "[fd00::1]", " ", 3]\n', encoding="utf-8")
        self.assertEqual(server.read_settings(self.config).hosts, ("mypc.local", "fd00::1"))

    def test_code_changes_are_seen(self):
        package = self.tmp / "Shop" / "shopsite"
        before = server.code_stamp(package)
        (package / "__init__.py").write_text(FACTORY + "\n# changed\n", encoding="utf-8")
        self.assertNotEqual(server.code_stamp(package), before)

    def reasons(self, change, rounds: int = 2) -> list:
        """What a started server says about restarting, one round after another (``change()`` runs first)."""
        said = []

        def serve(app, hosts, port, supervised, reason, taken, started):
            self.assertEqual(taken, [])
            started()
            change()
            said.extend(reason(number) for number in range(1, rounds + 1))
            return 0

        with (
            mock.patch.object(server, "serve", serve),
            mock.patch.object(server.push, "watch"),
            mock.patch.object(server, "code_stamp", lambda: tuple(self.code)),
            mock.patch.object(server, "packages_stamp", lambda: self.packages),
        ):
            self.assertEqual(server.main(["--config", str(self.config)]), 0)
        return said

    def test_a_look_at_what_visitors_see_on_ones_own_pc(self):
        module = self.tmp / "Shop" / "shopsite" / "__init__.py"
        module.write_text(FACTORY.replace("environ['PATH_INFO']", "environ.get('homepage.visitor')"), encoding="utf-8")

        def views(*options) -> list:
            seen = []

            def serve(app, *_, **__):
                seen.extend(call(app, path)[2] for path in ("/", "/shop/"))
                return 0

            with mock.patch.object(server, "serve", serve), mock.patch.object(server.push, "watch"):
                self.assertEqual(server.main(["--config", str(self.config), "--local", *options]), 0)
            return seen

        front, shop = views()
        self.assertIn("no database", front)  # why /broken did not load is told to the owner
        self.assertEqual(shop, "/shop None")
        front, shop = views("--visitor")
        self.assertIn("Buy things.", front)
        self.assertNotIn("no database", front)
        self.assertEqual(shop, "/shop True")

    def test_a_deploy_that_lands_while_a_site_is_loading_restarts_the_server(self):
        # 2026-12-24: VAL Tracker ran with its new pages and its old translations until the next deploy
        self.code = ["a"]
        git = self.tmp / "Shop" / ".git"
        git.mkdir()
        head = git / "HEAD"
        head.write_text("1" * 40, encoding="utf-8")
        self.assertEqual(self.reasons(lambda: None), [None, None])
        sys.modules.pop("shopsite")
        module = self.tmp / "Shop" / "shopsite" / "__init__.py"
        module.write_text(
            FACTORY + f"\n__import__('pathlib').Path({str(head)!r}).write_text('2' * 40)\n", encoding="utf-8"
        )
        self.assertIn("/shop", self.reasons(lambda: None, 1)[0])
        # one that did not load is tried again with its next commit
        module.write_text("raise ImportError('half of it')", encoding="utf-8")
        sys.modules.pop("shopsite")
        self.assertEqual(self.reasons(lambda: None), [None, None])
        self.assertIn("/shop", self.reasons(lambda: head.write_text("3" * 40), 1)[0])

    def test_new_code_restarts_the_server_once_it_is_all_there(self):
        self.code = ["a"]
        self.assertEqual(self.reasons(lambda: self.code.append("b"), 3)[0], None)  # still being written
        self.code = ["a"]
        self.assertIn("Home Page", self.reasons(lambda: self.code.append("b"), 2)[1])

    def test_new_packages_restart_the_servers_like_new_code(self):
        def install(name: str):
            return lambda: setattr(self, "packages", name)

        self.packages = "old"
        self.assertEqual(self.reasons(install("new"), 3)[0], None)
        self.packages = "old"
        self.assertIn("パッケージ", self.reasons(install("new"), 2)[1])
        self.assertEqual(self.reasons(install(""), 3), [None] * 3)  # being installed: nobody says which these are
        with mock.patch.object(server, "PACKAGES", self.tmp / "requirements"):
            self.assertEqual(server.packages_stamp(), "")
            (self.tmp / "requirements").write_text("ab12\n", encoding="utf-8")
            self.assertEqual(server.packages_stamp(), "ab12")

    def test_a_library_ubuntu_replaced_is_taken_up_by_the_servers_themselves(self):
        # 2026-12-25 15:20: Ubuntu's updates restarted all four of them at once, in the afternoon
        maps = self.tmp / "maps"
        ours = "7f1 r-xp 0 08:01 9 /srv/sites/venv/lib/python3.15/x.so\n7f2 r--p 0 08:01 8 /usr/lib/x86_64-linux-gnu/libm.so.6\n"
        maps.write_text(ours + "7f3 rw-s 0 00:05 7 /dev/zero (deleted)\n7f4 r--s 0 08:01 6 /tmp/lib/x (deleted)\n")
        self.assertFalse(server.libraries_replaced(maps))
        self.assertFalse(server.libraries_replaced(self.tmp / "none"))
        looks = functools.partial(server.libraries_replaced, maps)
        with mock.patch.object(server, "libraries_replaced", looks):
            replaced = ours + "7f5 r-xp 0 08:01 5 /usr/lib/x86_64-linux-gnu/libc.so.6 (deleted)\n"
            said = self.reasons(lambda: maps.write_text(replaced), 2)
        self.assertIsNone(said[0])  # others may still be coming in
        self.assertIn("ライブラリ", said[1])

    def test_new_code_restarts_the_sites_own_processes_one_after_another(self):
        for only, turn in (("/shop", 3), ("/broken", 5)):
            with (
                self.subTest(only=only),
                mock.patch.dict(os.environ, {"HOME_ONLY": only}),
                mock.patch.object(server.split, "key", return_value="k"),
                mock.patch.object(server.split, "write_info"),
            ):
                self.code = ["a"]
                said = self.reasons(lambda: self.code.append("b"), turn + 1)
                self.assertEqual(said[:-1], [None] * turn)
                self.assertIn("Home Page", said[-1])

    def test_python_sites_are_loaded_and_the_failures_explained(self):
        host = {"port": 5099, "addresses": ["127.0.0.1"], "names": ["localhost"], "urls": ["http://127.0.0.1:5099/"]}
        apps, notes = server.load_python_sites(server.read_settings(self.config).python_sites, self.tmp, host)
        self.assertEqual([app.mount for app in apps], ["/shop"])
        shop = apps[0]
        self.assertEqual(
            (shop.key, shop.name, shop.subtitle, shop.disallow, shop.version()),
            ("/shop", "Shop", "a shop", ("/api/",), "v1"),
        )
        self.assertEqual(shop.folder, (self.tmp / "Shop").resolve())  # its commit is read from there
        self.assertEqual(len(notes), 2)
        self.assertIn("no database", notes[0])
        self.assertIn("Nowhere", notes[1])
        portal = homepage.build(apps, config=self.config, notes=notes)
        page = call(portal, "/")[2]
        self.assertIn('<a href="/shop/">Shop</a></h2>', page)
        self.assertIn("Buy things.", page)
        self.assertIn('href="/shop/today"><span>today</span></a>', page)
        self.assertIn("/broken を読み込めませんでした", page)
        self.assertEqual(call(portal, "/shop/a")[2], "/shop /a")
        self.assertEqual(
            call(portal, "/robots.txt")[2],
            "User-agent: Twitterbot\nUser-agent: facebookexternalhit\nUser-agent: LinkedInBot\nUser-agent: Discordbot\nAllow: /\n\n"
            "User-agent: *\nDisallow: /search\nDisallow: /shop/api/\n\nSitemap: http://localhost/sitemap.xml\n",
        )

    def test_names_and_the_public_name(self):
        names = server.Hosts(["100.70.1.2", "haruxera.tail1234.ts.net", "HARUXERA", None])
        for host in ("localhost:5000", "127.0.0.1:5000", "[::1]:5000", "100.70.1.2:5000", "haruxera", "x.tail9.ts.net"):
            self.assertTrue(names.allowed(host), host)
        self.assertFalse(names.allowed("evil.example"))
        self.assertTrue(names.visitor("x.tail9.ts.net"))
        self.assertFalse(names.visitor("localhost"))
        seen = {}

        def app(environ, start_response):
            seen["scheme"] = environ["wsgi.url_scheme"]
            start_response("200 OK", [])
            return [b""]

        wrapped = server.Public(app, names.visitor)
        _, headers, _ = call(wrapped, "/", host="x.tail9.ts.net")
        self.assertEqual((seen["scheme"], headers["X-Robots-Tag"]), ("https", "noindex"))
        self.assertIn("max-age=", headers["Strict-Transport-Security"])
        _, headers, _ = call(wrapped, "/")
        self.assertEqual(seen["scheme"], "http")
        self.assertNotIn("X-Robots-Tag", headers)

    def test_the_machines_own_public_domain_is_a_visitors_address(self):
        text = self.config.read_text(encoding="utf-8")
        self.assertEqual(
            (server.read_settings(self.config).public, server.read_settings(self.config).moved_to), ((), "")
        )
        self.config.write_text(
            text.replace(
                "[server]\n",
                '[server]\npublic = [" Sites.DuckDNS.org.", "", 5, "sites.duckdns.org:443"]\nmoved_to = "sites.duckdns.org"\n',
            ),
            encoding="utf-8",
        )
        settings = server.read_settings(self.config)
        self.assertEqual((settings.public, settings.moved_to), (("sites.duckdns.org",), "sites.duckdns.org"))
        self.config.write_text(
            text.replace("[server]\n", '[server]\nmoved_to = "elsewhere.example"\n'), encoding="utf-8"
        )
        self.assertEqual(server.read_settings(self.config).moved_to, "")  # only to a name it serves
        names = server.Hosts(["100.70.1.2", "haruxera"], ["sites.duckdns.org", "haruxera"])
        self.assertTrue(names.allowed("sites.duckdns.org"))
        self.assertTrue(names.visitor("SITES.duckdns.org:443"))
        self.assertFalse(names.visitor("haruxera"))  # an own name never becomes a visitor's
        self.assertNotIn("sites.duckdns.org", names.names)  # the sites are told to trust the own names only
        self.assertFalse(names.allowed("other.duckdns.org"))
        seen = {}

        def app(environ, start_response):
            seen.update(scheme=environ["wsgi.url_scheme"], visitor=environ.get(server.VISITOR_KEY))
            start_response("200 OK", [])
            return [b""]

        wrapped = server.Public(app, names.visitor)
        call(wrapped, "/news/", host="sites.duckdns.org")
        self.assertEqual(seen, {"scheme": "https", "visitor": True})
        call(wrapped, "/news/", host="haruxera")
        self.assertEqual(seen, {"scheme": "http", "visitor": None})

    def test_the_old_public_address_sends_pages_on_to_the_new_one(self):
        names = server.Hosts(["haruxera"], ["sites.duckdns.org"])
        served = []

        def app(environ, start_response):
            served.append((environ["HTTP_HOST"], environ["REQUEST_METHOD"]))
            start_response("200 OK", [])
            return [b""]

        wrapped = server.Public(app, names.visitor, "sites.duckdns.org")
        status, headers, _ = call(wrapped, "/news/a/1?lang=ko", host="haruxera.tail1234.ts.net")
        self.assertEqual((status, headers["Location"]), (307, "https://sites.duckdns.org/news/a/1?lang=ko"))
        self.assertIn("max-age=", headers["Strict-Transport-Security"])
        path = "/news/?q=" + "東京".encode().decode("latin-1")  # WSGI: the path's bytes as latin-1
        status, headers, _ = call(wrapped, path.replace("?q=", "x"), "HEAD", host="haruxera.tail1234.ts.net")
        self.assertEqual(headers["Location"], "https://sites.duckdns.org/news/x%E6%9D%B1%E4%BA%AC")
        self.assertEqual(
            call(wrapped, "", host="haruxera.tail1234.ts.net")[1]["Location"], "https://sites.duckdns.org/"
        )
        self.assertEqual(call(wrapped, "/news/relay/translate", "POST", host="haruxera.tail1234.ts.net")[0], 200)
        self.assertEqual(call(wrapped, "/", host="sites.duckdns.org")[0], 200)
        self.assertEqual(call(wrapped, "/", host="haruxera")[0], 200)  # the owner's own names stay as they are
        self.assertEqual(
            served,
            [
                ("haruxera.tail1234.ts.net", "POST"),
                ("sites.duckdns.org", "GET"),
                ("haruxera", "GET"),
            ],
        )


@unittest.skipUnless(importlib.util.find_spec("waitress"), "waitress is not installed (CI installs it)")
class RestartTests(unittest.TestCase):
    """A restart (new code, settings) lets the answers in flight go out and ends at once."""

    def test_a_restart_finishes_the_requests_being_answered_and_ends_soon(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        started, asked = threading.Event(), threading.Event()

        def app(environ, start_response):
            if environ["PATH_INFO"] == "/slow":
                started.set()
                time.sleep(0.6)
            body = environ["PATH_INFO"].encode() * 2000
            start_response("200 OK", [("Content-Type", "text/plain"), ("Content-Length", str(len(body)))])
            return [body]

        result = {}

        def run():
            result["code"] = server.serve(
                app,
                ["127.0.0.1"],
                port,
                supervised=True,
                reason=lambda rounds: "テスト" if asked.is_set() else None,
                poll_seconds=0.05,
                drain_seconds=5,
            )

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        for _ in range(100):
            try:
                idle = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                idle.request("GET", "/quick")
                break
            except OSError:
                time.sleep(0.05)
        self.assertEqual(idle.getresponse().read(), b"/quick" * 2000)  # left open: an idle keep-alive one
        slow = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        slow.request("GET", "/slow")
        self.assertTrue(started.wait(5))
        asked.set()
        began = time.monotonic()
        self.assertEqual(slow.getresponse().read(), b"/slow" * 2000)  # answered in full
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result["code"], server.RESTART_EXIT_CODE)
        self.assertLess(time.monotonic() - began, 3)  # not held up by the idle connection
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
        idle.close()
        slow.close()


class OwnerTests(unittest.TestCase):
    """持ち主のログイン: homepage/owner.py and the server's /owner."""

    PUBLIC = "sites.duckdns.org"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.file = self.tmp / "state" / "owner.json"
        self.cost, owner.SCRYPT = owner.SCRYPT, {"n": 2**4, "r": 8, "p": 1}  # the real cost is slow on purpose
        self.seen = []

        def app(environ, start_response):
            self.seen.append(
                (environ.get(server.VISITOR_KEY), environ.get(server.OWNER_KEY), environ.get("HTTP_COOKIE"))
            )
            start_response("200 OK", [])
            return [b""]

        self.owner = owner.Owner(self.file)
        self.public = server.Public(app, server.Hosts(["haruxera"], [self.PUBLIC]).visitor, owner=self.owner)

    def tearDown(self):
        owner.SCRYPT = self.cost
        shutil.rmtree(self.tmp, ignore_errors=True)

    def post(self, form, **headers):
        body = urlencode(form).encode()
        return call(
            self.public,
            "/owner",
            "POST",
            host=self.PUBLIC,
            CONTENT_LENGTH=str(len(body)),
            CONTENT_TYPE="application/x-www-form-urlencoded",
            **{"wsgi.input": io.BytesIO(body), "HTTP_ORIGIN": f"https://{self.PUBLIC}", **headers},
        )

    def test_a_password_is_kept_as_a_hash_and_checked_with_a_limit_for_everyone(self):
        self.assertFalse(self.owner.ready)
        self.assertEqual(self.owner.login("whatever"), "off")
        with self.assertRaises(ValueError):
            owner.write("short", self.file)
        owner.write("correct horse battery", self.file)
        self.assertNotIn("correct horse", self.file.read_text(encoding="utf-8"))
        if sys.platform != "win32":
            self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.owner.login("correct horse battery", now=1000), "ok")
        for second in range(5):
            self.assertEqual(self.owner.login("wrong password!", now=1000 + second), "wrong")
        self.assertEqual(self.owner.login("correct horse battery", now=1010), "busy")  # even the right one
        self.assertEqual(self.owner.login("correct horse battery", now=1061), "ok")  # a minute later
        for second in range(15):
            self.owner.login("wrong password!", now=1100 + second * 13)
        self.assertEqual(self.owner.login("correct horse battery", now=1400), "busy")  # 20 in an hour
        self.assertEqual(self.owner.login("correct horse battery", now=1000 + 3601), "ok")

    def test_the_cookie_is_signed_and_a_new_password_signs_every_device_out(self):
        owner.write("correct horse battery", self.file)
        name, value = self.owner.cookie(now=5000)
        self.assertEqual(name, "Set-Cookie")
        for part in ("__Host-owner=", "Path=/", "Secure", "HttpOnly", "SameSite=Lax"):
            self.assertIn(part, value)
        cookie = value.split(";", 1)[0]
        self.assertTrue(self.owner.signed_in({"HTTP_COOKIE": f"lang=ko; {cookie}"}, now=5001))
        self.assertTrue(self.owner.signed_in({"HTTP_COOKIE": f'x="a b; {cookie}'}, now=5001))  # after a broken one
        issued, signature = cookie.split("=", 1)[1].split(".")
        self.assertFalse(self.owner.signed_in({"HTTP_COOKIE": f"__Host-owner={int(issued) + 1}.{signature}"}, now=5001))
        self.assertFalse(self.owner.signed_in({"HTTP_COOKIE": cookie}, now=5000 + owner.SECONDS + 1))
        self.assertFalse(self.owner.signed_in({"HTTP_COOKIE": "__Host-owner=garbage"}, now=5001))
        self.assertFalse(self.owner.signed_in({}, now=5001))
        before = self.file.stat()
        owner.write("another long password", self.file)
        # Windows' clock moves in steps of about 15 ms: a new file of the same size may carry the same time.
        os.utime(self.file, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertFalse(self.owner.signed_in({"HTTP_COOKIE": cookie}, now=5001))
        self.assertEqual(owner.without_cookie(f"lang=ko; {cookie}; theme=x"), "lang=ko; theme=x")

    def test_a_signed_in_device_is_the_owners_under_the_public_name(self):
        owner.write("correct horse battery", self.file)
        call(self.public, "/news/", host=self.PUBLIC, HTTP_COOKIE="lang=ko")
        self.assertEqual(self.seen[-1], (True, False, "lang=ko"))
        status, headers, page = call(self.public, "/owner", host=self.PUBLIC)
        self.assertEqual(status, 200)
        self.assertIn('type="password"', page)
        self.assertIn("form-action 'self'", headers["Content-Security-Policy"])
        self.assertEqual((headers["Cache-Control"], headers["X-Robots-Tag"]), ("no-store", "noindex"))
        status, _, page = self.post({"password": "not it at all"})
        self.assertEqual(status, 401)
        self.assertIn("パスワードが違います", page)
        self.assertEqual(self.post({"password": "correct horse battery"}, HTTP_SEC_FETCH_SITE="cross-site")[0], 403)
        self.assertEqual(self.post({"password": "correct horse battery"}, HTTP_ORIGIN="https://evil.example")[0], 403)
        status, headers, _ = self.post({"password": "correct horse battery"}, HTTP_SEC_FETCH_SITE="same-origin")
        self.assertEqual((status, headers["Location"]), (303, "/"))
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        call(self.public, "/news/", host=self.PUBLIC, HTTP_COOKIE=f"lang=ko; {cookie}")
        self.assertEqual(self.seen[-1], (False, True, "lang=ko"))  # the sites never see the cookie
        self.assertIn("ログアウト", call(self.public, "/owner", host=self.PUBLIC, HTTP_COOKIE=cookie)[2])
        # 保守用の合言葉: ログインした端末だけが作れ、1 度だけ見え、VM にはハッシュだけが残る
        with mock.patch.object(ops, "TOKEN_FILE", self.tmp / "ops-token.sha256"):
            self.assertEqual(self.post({"do": "ops-token"})[0], 401)  # not signed in: a (failed) login
            self.assertFalse((self.tmp / "ops-token.sha256").exists())
            status, _, page = self.post({"do": "ops-token"}, HTTP_COOKIE=cookie)
            self.assertEqual(status, 200)
            token = re.search(r"Bearer ([\w-]{40,})", page).group(1)
            self.assertNotIn(token, (self.tmp / "ops-token.sha256").read_text())
            self.assertTrue(ops.allowed({"HTTP_AUTHORIZATION": f"Bearer {token}"}))
        status, headers, _ = self.post({"do": "logout"}, HTTP_COOKIE=cookie)
        self.assertEqual((status, headers["Location"]), (303, "/owner"))
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        call(self.public, "/news/", host="haruxera", HTTP_COOKIE=cookie)
        self.assertEqual(self.seen[-1], (None, None, cookie))  # the owner's own names are left as they are

    def test_the_owner_sees_the_history_of_sign_ins_and_sets_the_heartbeat(self):
        owner.write("correct horse battery", self.file)
        firefox = "Mozilla/5.0 (Windows NT 10.0) Gecko/20100101 Firefox/150.0"
        self.post({"password": "nope nope nope"}, HTTP_X_FORWARDED_FOR="203.0.113.9", HTTP_USER_AGENT=firefox)
        headers = self.post({"password": "correct horse battery"}, HTTP_X_FORWARDED_FOR="198.51.100.7")[1]
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        history = owner.history(path=self.file.with_name("owner-history.jsonl"))
        self.assertEqual([item["do"] for item in history], ["login", "wrong"])
        self.assertEqual((history[1]["from"], history[1]["device"]), ("203.0.113.x", "Firefox / Windows"))
        page = call(self.public, "/owner", host=self.PUBLIC, HTTP_COOKIE=cookie)[2]
        self.assertIn("操作履歴", page)
        self.assertIn("パスワード違い", page)
        self.assertNotIn("操作履歴", call(self.public, "/owner", host=self.PUBLIC)[2])  # visitors see none of it
        target = self.file.with_name("heartbeat-url")
        self.assertEqual(self.post({"do": "heartbeat", "url": "https://hc-ping.com/abc"})[0], 401)  # not signed in
        self.assertFalse(target.exists())
        self.assertEqual(self.post({"do": "heartbeat", "url": "http://plain"}, HTTP_COOKIE=cookie)[0], 303)
        self.assertFalse(target.exists())
        self.post({"do": "heartbeat", "url": "https://hc-ping.com/abc"}, HTTP_COOKIE=cookie)
        self.assertEqual(target.read_text().strip(), "https://hc-ping.com/abc")
        self.assertIn("hc-ping.com", call(self.public, "/owner", host=self.PUBLIC, HTTP_COOKIE=cookie)[2])
        self.post({"do": "heartbeat", "url": ""}, HTTP_COOKIE=cookie)
        self.assertFalse(target.exists())
        for index in range(owner.HISTORY_KEPT + 5):
            owner.record("login", {}, self.file.with_name("owner-history.jsonl"), now=index)
        self.assertEqual(len(self.file.with_name("owner-history.jsonl").read_text().splitlines()), owner.HISTORY_KEPT)

    def test_without_a_password_there_is_no_login(self):
        status, _, page = call(self.public, "/owner", host=self.PUBLIC, HTTP_ACCEPT_LANGUAGE="en-GB")
        self.assertEqual(status, 200)
        self.assertIn("Sign-in has not been set up yet.", page)
        self.assertNotIn('type="password"', page)
        self.assertEqual(self.post({"password": "correct horse battery"})[0], 403)
        self.assertEqual(self.seen, [])

    def test_the_list_shows_the_owner_everything_after_signing_in(self):
        apps = [homepage.App("/news", "/news", lambda environ, start: [b""], "News")]
        config = self.tmp / "sites.toml"
        config.write_text(
            '[[site]]\nmount = "/news"\napp = "/news"\n\n[[site]]\nmount = "/news-private"\nname = "x"\n'
            'folder = "nowhere"\npublic = false\n',
            encoding="utf-8",
        )
        portal = homepage.build(apps, visitor_hosts=lambda host: host == self.PUBLIC, config=config)
        page = call(portal, "/", host=self.PUBLIC, **{server.VISITOR_KEY: False, server.OWNER_KEY: True})[2]
        self.assertIn('href="/owner"', page)
        self.assertNotIn('href="/owner"', call(portal, "/", host=self.PUBLIC, **{server.VISITOR_KEY: True})[2])
        self.assertNotIn('href="/owner"', call(portal, "/", host="haruxera")[2])  # the own names need no login
        self.assertEqual(call(portal, "/owner", host="haruxera")[0], 302)


def launcher_module():
    spec = importlib.util.spec_from_file_location("homepage_launcher", ROOT / "launcher.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SiteFolderTests(unittest.TestCase):
    """Where the sites are: the folders sites.toml names (the VM, the owner's PC), or clones side by side."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.base = self.tmp / "home-page"
        self.base.mkdir()
        (self.base / "sites.toml").write_text(
            """[[site]]
mount = "/shop"
python = "../The Shop/app"
repo = "the-shop"
entry = "shopclone:site"

[[site]]
mount = "/game"
folder = "../The Game"
repo = "the-game"
name = "Game"
""",
            encoding="utf-8",
        )

    def make(self, name: str) -> Path:
        folder = self.tmp / name
        folder.mkdir(parents=True)
        return folder

    def test_the_named_folder_comes_first_and_a_clone_stands_in_for_it(self):
        launcher = launcher_module()
        launcher.CONFIG = self.base / "sites.toml"
        entry = {"python": "../The Shop/app", "repo": "the-shop"}

        def found(entry=entry) -> Path:
            folder = homepage.site_folder(self.base, entry)
            self.assertEqual(launcher.site_folder(entry), folder)  # one rule, written in both files
            return folder

        self.assertEqual(found(), self.tmp / "The Shop" / "app")  # neither is there: the note names this one
        clone = self.make("the-shop")
        self.assertEqual(found(), clone)
        self.assertEqual(found({"python": "../The Shop/app"}), self.tmp / "The Shop" / "app")
        for wrong in ("../the-shop", "home-page/../the-shop", ".", "", 5, ["the-shop"]):
            with self.subTest(wrong):
                self.assertEqual(found({"python": "../Gone", "repo": wrong}), self.tmp / "Gone")
        self.assertEqual(found(), clone)
        named = self.make("The Shop/app")
        self.assertEqual(found(), named)

    def test_clones_side_by_side_are_served_without_a_change(self):
        package = self.make("the-shop") / "shopclone"
        package.mkdir()
        (package / "__init__.py").write_text(FACTORY, encoding="utf-8")
        (self.make("the-game") / "index.html").write_text("<title>Game</title>", encoding="utf-8")
        self.addCleanup(sys.modules.pop, "shopclone", None)
        self.addCleanup(lambda: sys.path.remove(str(self.tmp / "the-shop")))
        entries = server.read_settings(self.base / "sites.toml").python_sites
        self.assertIn("the-shop を隣に clone", server.load_python_sites(entries, self.tmp / "far" / "away", {})[1][0])
        apps, notes = server.load_python_sites(entries, self.base, {"name": "test"})
        self.assertEqual((notes, [app.folder for app in apps]), ([], [self.tmp / "the-shop"]))
        self.assertEqual(server.site_heads(entries, self.base), {"/shop": ""})  # looked for in the clone
        portal = homepage.build(apps, config=self.base / "sites.toml")
        for address, answer in (("/shop/a", "/shop /a"), ("/game/", "<title>Game</title>")):
            with self.subTest(address):
                status, _, body = call(portal, address)
                self.assertEqual(status, 200)
                self.assertIn(answer, body)

    def test_every_site_of_this_list_says_its_repository_and_the_vm_puts_it_where_it_is_named(self):
        """deploy/update.sh keeps the folders of the VM; the clones a developer makes have the names on GitHub."""
        said = {
            entry["repo"]: str(entry.get("python") or entry.get("folder")).removeprefix("../")
            for entry in tomllib.loads((ROOT / "sites.toml").read_text("utf-8"))["site"]
        }
        for script in ("setup.sh", "update.sh"):
            text = (ROOT / "deploy" / script).read_text("utf-8")
            start = text.index('home-page "Home Page"')
            table = re.findall(r"([a-z0-9-]+) \"([^\"]+)\"", text[start : text.index("\n}", start)])
            with self.subTest(script):
                self.assertEqual({repo: folder for repo, folder in table if repo != "home-page"}, said)


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.launcher = launcher_module()

    def test_the_logon_task_starts_the_launcher_in_the_background(self):
        xml = self.launcher.logon_task_xml(Path(r"C:\Python\pythonw.exe"), '"launcher.py" --background', "PC\\me")
        root = xml.getroot()
        text = "".join(root.itertext())
        self.assertIn(r"C:\Python\pythonw.exe", text)
        self.assertIn("--background", text)
        self.assertIn(str(ROOT), text)
        self.assertIn("PT30S", text)

    def test_the_packages_follow_the_python_sites_requirements(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            (tmp / "App").mkdir()
            (tmp / "App" / "requirements.txt").write_text("flask\n", encoding="utf-8")
            (tmp / "sites.toml").write_text(
                '[server]\nport = 5123\n\n[[site]]\nmount = "/a"\npython = "App"\nentry = "a:site"\n', encoding="utf-8"
            )
            self.launcher.CONFIG = tmp / "sites.toml"
            port, files = self.launcher.server_settings()
            self.assertEqual((port, files), (5123, [(tmp / "App" / "requirements.txt").resolve()]))
            for wrong in ("true", "70000"):  # the server starts on 5000 then, so the launcher looks there
                (tmp / "other.toml").write_text(f"[server]\nport = {wrong}\nsite = 5\n", encoding="utf-8")
                self.launcher.CONFIG = tmp / "other.toml"
                self.assertEqual(self.launcher.server_settings(), (5000, []))
                self.assertEqual(self.launcher.python_site_servers(), [])
            self.launcher.CONFIG = tmp / "sites.toml"
            before = self.launcher.requirements_digest(files)
            (tmp / "App" / "requirements.txt").write_text("flask\nwaitress\n", encoding="utf-8")
            self.assertNotEqual(self.launcher.requirements_digest(files), before)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_this_folders_sites_toml_needs_news_sites_packages(self):
        port, files = self.launcher.server_settings()
        self.assertEqual(port, 5000)
        if (ROOT.parent / "News Site" / "work" / "app" / "requirements.txt").is_file():
            self.assertIn((ROOT.parent / "News Site" / "work" / "app" / "requirements.txt").resolve(), files)


class BindProbeTest(unittest.TestCase):
    def test_a_live_listener_is_not_bindable(self) -> None:
        with socket.socket() as live:
            live.bind(("127.0.0.1", 0))
            live.listen()
            self.assertFalse(server._bindable("127.0.0.1", live.getsockname()[1]))

    @unittest.skipIf(os.name == "nt", "TIME_WAIT reuse is a POSIX matter")
    def test_connections_the_last_run_closed_do_not_block_a_restart(self) -> None:
        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        client = socket.create_connection(("127.0.0.1", port))
        accepted, _ = listener.accept()
        accepted.close()  # the server closes first: its side waits in TIME_WAIT
        client.recv(1)
        client.close()
        listener.close()
        self.assertTrue(server._bindable("127.0.0.1", port))


if __name__ == "__main__":
    unittest.main()
