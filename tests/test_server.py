"""The server (homepage/server.py) and launcher.py, without starting either. Run: python -m unittest discover -s tests"""

from __future__ import annotations

import functools
import http.client
import importlib.util
import io
import itertools
import json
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
from datetime import datetime
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from test_homepage import call

import homepage
from homepage import accounts, health, ops, owner, ownerpage, server
from homepage.status import JST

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


def words(page: str) -> str:
    """The page without the places for a line break in its texts (homepage/phrases.py, ownerpage._sentences)."""
    page = re.sub(r'</span>(<wbr>| )<span class="one">', lambda found: found[1], page)
    return page.replace("<wbr>", "").replace("\xa0", " ")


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
        self.store = accounts.Store(self.file.with_name("accounts.sqlite3"), self.owner)
        public = server.Hosts(["haruxera"], [self.PUBLIC]).visitor
        self.public = server.Public(app, public, owner=self.owner, store=self.store)

    def tearDown(self):
        owner.SCRYPT = self.cost
        self.store.close()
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

    def page(self, cookie="", path="/owner"):
        return call(self.public, path, host=self.PUBLIC, HTTP_COOKIE=cookie)[2]

    def sign_in(self, **headers):
        """The cookie of a device that has just signed in."""
        owner.write("correct horse battery", self.file)
        answer = self.post({"password": "correct horse battery"}, **headers)
        return answer[1]["Set-Cookie"].split(";", 1)[0]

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
        self.assertIn("パスワードが違います", words(page))
        self.assertEqual(self.post({"password": "correct horse battery"}, HTTP_SEC_FETCH_SITE="cross-site")[0], 403)
        self.assertEqual(self.post({"password": "correct horse battery"}, HTTP_ORIGIN="https://evil.example")[0], 403)
        status, headers, _ = self.post({"password": "correct horse battery"}, HTTP_SEC_FETCH_SITE="same-origin")
        self.assertEqual((status, headers["Location"]), (303, "/owner"))
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        call(self.public, "/news/", host=self.PUBLIC, HTTP_COOKIE=f"lang=ko; {cookie}")
        self.assertEqual(self.seen[-1], (False, True, "lang=ko"))  # the sites never see the cookie
        self.assertIn("ログアウト", self.page(cookie))
        status, headers, _ = self.post({"do": "logout"}, HTTP_COOKIE=cookie)
        self.assertEqual((status, headers["Location"]), (303, "/owner"))
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        call(self.public, "/news/", host="haruxera", HTTP_COOKIE=cookie)
        self.assertEqual(self.seen[-1], (None, None, cookie))  # the owner's own names are left as they are

    def test_a_new_token_is_shown_for_a_while_and_ends_the_old_one_only_when_it_is_used(self):
        cookie = self.sign_in()
        file = self.tmp / "ops-token.sha256"

        def works(token):
            return ops.allowed({"HTTP_AUTHORIZATION": f"Bearer {token}"})

        def shown(page):
            found = re.search(r"Bearer ([\w-]{40,})", page)
            return found.group(1) if found else ""

        with mock.patch.multiple(ops, TOKEN_FILE=file, _shown=("", 0.0)):
            status, _, page = self.post({"do": "ops-token"})  # not signed in (any more)
            self.assertEqual(status, 401)
            self.assertIn("ログインが切れています", words(page))
            self.assertFalse(file.exists())
            tokens = []
            for _ in range(2):
                status, headers, _ = self.post({"do": "ops-token"}, HTTP_COOKIE=cookie)
                self.assertEqual(status, 303)
                address = headers["Location"]
                self.assertTrue(address.startswith("/owner?done=token&at=") and address.endswith("#token"), address)
                page = self.page(cookie, address.partition("#")[0])
                self.assertIn("新しい合言葉を作りました。", words(page))
                tokens.append(shown(page))
                self.assertEqual(shown(self.page(cookie)), tokens[-1])  # read again: the same, no third one
                self.assertNotIn(tokens[-1], file.read_text())
                self.assertTrue(works(tokens[0]))
            self.assertEqual(shown(self.page(cookie)), tokens[1])  # the first is in use, the second waits
            self.assertTrue(works(tokens[1]))
            self.assertFalse(works(tokens[0]))
            page = self.page(cookie, address.partition("#")[0])
            self.assertEqual((shown(page), "新しい合言葉を作りました。" in words(page)), ("", False))
            self.assertEqual(self.post({"do": "ops-token-end"}, HTTP_COOKIE=cookie)[0], 303)
            self.assertFalse(works(tokens[1]))
            self.assertIn("いま使える合言葉はありません。", words(self.page(cookie)))

    def test_the_owner_sees_the_history_of_sign_ins(self):
        owner.write("correct horse battery", self.file)
        firefox = "Mozilla/5.0 (Windows NT 10.0) Gecko/20100101 Firefox/150.0"
        for _ in range(3):
            self.post({"password": "nope nope nope"}, HTTP_X_FORWARDED_FOR="203.0.113.9", HTTP_USER_AGENT=firefox)
        cookie = self.sign_in(HTTP_X_FORWARDED_FOR="198.51.100.7")
        history = self.store.log()
        self.assertEqual([(item["do"], item["times"]) for item in history], [("login", 1), ("wrong", 3)])
        self.assertEqual((history[1]["ip"], history[1]["device"]), ("203.0.113.9", "Firefox 150 / Windows 10 / 11"))
        page = words(self.page(cookie))
        for part in ("操作履歴", "パスワード違い", "3 回", "203.0.113.9", "/owner/log", "/owner/users"):
            self.assertIn(part, page)
        self.assertRegex(page, r'<time datetime="\d{4}-\d\d-\d\dT[^"]+\+09:00">\d\d:\d\d:\d\d</time>')
        self.assertNotIn("操作履歴", self.page())  # visitors see none of it
        self.post({"do": "ops-token"})  # a page left open after its sign-in ended is no wrong password
        self.assertEqual(len(self.store.log()), 2)

    def test_the_history_shows_this_device_and_the_newest_under_their_days(self):
        cookie = self.sign_in()
        page = words(self.page(cookie))
        self.assertEqual(page.count('class="this">この端末<'), 1)
        self.assertRegex(page, r"この端末は \d+月\d+日 \d\d:\d\d からログインしています。")
        now, near = time.time(), {"REMOTE_ADDR": "203.0.113.7", "HTTP_USER_AGENT": "curl/8"}
        self.store.record("account-login", near)  # another device at the same moment
        self.assertEqual(self.page(cookie).count('class="this"'), 1)
        for turn in range(12):
            self.store.record("login", near, now=now - 86400 * (3 - turn // 3), name="owner")
        self.store.note(self.store.log(limit=1)[0]["id"], "外から")
        log = words(self.page(cookie)).partition('id="log"')[2]
        self.assertEqual((log.count("<h3>"), log.count("<li><time")), (3, ownerpage.HISTORY_SHOWN))
        self.assertIn("<p>owner · curl/8</p><p><code>203.0.113.7</code></p><p><strong>外から</strong></p>", log)
        self.assertNotIn('class="this"', log)  # not one of these

    def test_the_owners_page_counts_the_accounts(self):
        cookie = self.sign_in()
        self.assertIn("利用者は 0 人です。いまは、だれでもアカウントを作れます。", words(self.page(cookie)))
        self.store.create("taro", "a horse and a battery", {})
        self.store.set_option("signup", "closed")
        page = words(self.page(cookie))
        self.assertIn("利用者は 1 人です。いまは、owner の端末でだけアカウントを作れます。", page)

    def test_the_browser_is_named_on_phones_too(self):
        apple, android = "Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X)", "Mozilla/5.0 (Linux; Android 16)"
        for agent, name in (
            (f"{apple} Version/19.0 Mobile/15E148 Safari/604.1", "Safari 19 / iPhone (iOS 19.0)"),
            (f"{apple} CriOS/145.0 Mobile/15E148 Safari/604.1", "Chrome 145 / iPhone (iOS 19.0)"),
            (f"{apple} FxiOS/150.0 Mobile/15E148 Safari/605.1.15", "Firefox 150 / iPhone (iOS 19.0)"),
            (f"{apple} Version/19.0 EdgiOS/145.0 Mobile/15E148 Safari/604.1", "Edge 145 / iPhone (iOS 19.0)"),
            (f"{android} Chrome/145.0 Mobile Safari/537.36 EdgA/145.0", "Edge 145 / Android 16"),
            ("curl/8.5.0", "curl/8.5.0"),
        ):
            self.assertEqual(owner.device({"HTTP_USER_AGENT": agent}), name)

    def test_the_heartbeat_says_what_came_of_it(self):
        cookie = self.sign_in()
        target = self.file.with_name("heartbeat-url")
        url = "https://hc-ping.com/abc"
        with mock.patch.object(server, "ping", return_value=True) as ping:
            self.assertEqual(self.post({"do": "heartbeat", "url": url})[0], 401)  # not signed in
            self.assertFalse(target.exists())
            for wrong in ("http://plain", "nowhere", "https://a b.example/", ""):
                status, _, page = self.post({"do": "heartbeat", "url": wrong}, HTTP_COOKIE=cookie)
                self.assertEqual(status, 400)
                self.assertIn(f'value="{wrong}"', page)  # still in its field, to be put right
                self.assertIn('role="alert"', page)
            self.assertFalse(target.exists())
            ping.assert_not_called()
            address = self.post({"do": "heartbeat", "url": " hc-ping.com/abc "}, HTTP_COOKIE=cookie)[1]["Location"]
            self.assertEqual(target.read_text().strip(), url)
            ping.assert_called_once_with(url)
            page = words(self.page(cookie, address.partition("#")[0]))
            self.assertIn("保存しました。試しに送った合図も届きました。", page)
            self.assertIn("hc-ping.com", page)
            self.assertNotIn(url, page)  # whoever has it could stop the alarm: only its host is shown
            ping.return_value = False
            address = self.post({"do": "heartbeat-test"}, HTTP_COOKIE=cookie)[1]["Location"]
            self.assertIn("?done=tested-lost&", address)
            with mock.patch.object(server.time, "time", return_value=time.time() + ownerpage.SAID_SECONDS + 60):
                self.assertNotIn('id="said"', self.page(cookie, address.partition("#")[0]))  # an old tab
            address = self.post({"do": "heartbeat-off"}, HTTP_COOKIE=cookie)[1]["Location"]
            self.assertTrue(address.startswith("/owner?done=off&"))
            self.assertFalse(target.exists())
        done = [item["do"] for item in self.store.log()]
        self.assertEqual(done, ["heartbeat-off", "heartbeat", "login"])

    def test_a_result_of_the_last_address_is_not_shown_for_a_new_one(self):
        target, diag = self.tmp / "heartbeat-url", self.tmp / "diag.json"
        diag.write_text('{"heartbeat": "404"}')
        os.utime(diag, (1000, 1000))
        with mock.patch.object(ops, "DIAG", diag):
            self.assertEqual(server.owner_heartbeat(target), {"host": "", "last": ""})
            target.write_text("https://hc-ping.com/abc\n")
            self.assertEqual(server.owner_heartbeat(target), {"host": "hc-ping.com", "last": ""})
            os.utime(target, (900, 900))
            self.assertEqual(server.owner_heartbeat(target), {"host": "hc-ping.com", "last": "404"})

    def test_the_board_says_how_the_sites_and_the_machine_are(self):
        now, cookie = time.time(), self.sign_in()
        units = {"homepage.service": "Hangar", "homepage-val.service": "VAL Tracker"}
        records = {unit: {"last": {"t": now - 30, "ok": True, "ms": 21}, "days": {}} for unit in units}
        records["homepage.service"]["days"][datetime.now(JST).date().isoformat()] = [999, 1000, 0]
        overview = {
            "rows": [health.Row("/", name, "/", unit) for unit, name in units.items()],
            "pages": [("VAL Tracker", "/val/", "arena", [("ライブ", "/val/live")])],
            "machine": {"load": 0.5, "waiting": 0.012, "memory": (600, 1000), "disk": (30 * 10**9, 40 * 10**9)},
        }
        self.public.overview = lambda environ: overview
        self.assertNotIn("board", self.page())  # nothing of it before the login
        uptime, diag = self.tmp / "uptime.json", self.tmp / "diag.json"

        def board(alerts=(), hours=5, checked=now):
            uptime.write_text(json.dumps({"units": records}))
            made = datetime.fromtimestamp(now - hours * 3600)  # noqa: DTZ006 - named by this machine's clock
            backups = [f"news-instance-{made:%Y%m%d-%H%M%S}.tar.gz 41234 KB", "news-instance-x.tar.gz.part 0 KB"]
            diag.write_text(json.dumps({"alerts": list(alerts), "backups": backups if hours else []}))
            os.utime(diag, (checked, checked))
            os.utime(uptime, (now, now + next(turns)))  # another file than the last one, on any disk's clock
            return words(self.page(cookie))

        turns = itertools.count(1)
        with mock.patch.object(health, "FILE", uptime), mock.patch.object(ops, "DIAG", diag):
            page = board()
            for part in (
                'class="lamp up" aria-hidden="true"></span><span>すべて動いています</span>',
                f"点検 {datetime.fromtimestamp(now, JST):%H:%M}",
                "<b>21</b> ms</span>",
                "30 日 99.9%",
                '<b>1</b> %</span><span class="t-note">負荷 0.50',
                '<b>60</b> %</span><span class="t-note">空き 400 B',
                '<b>25</b> %</span><span class="t-note">空き 28 GB',
                '<b>5</b> 時間前</span><span class="t-note">40 MB',
                '<a href="/val/live"><span>ライブ</span></a>',
            ):
                self.assertIn(part, page)
            self.assertNotIn('class="findings"', page)
            self.assertNotIn("style=", page)  # the CSP takes none
            page = board(
                ["homepage-val.service の CPU 14%（予算 10%）", "何か新しい警告"], hours=60, checked=now - 3600
            )
            for part in ("確かめるところが 4 件あります", "VAL Tracker の CPU 14%（予算 10%）", "何か新しい警告"):
                self.assertIn(part, page)
            self.assertRegex(page, r"VM の点検が .+ から止まっています。")
            self.assertRegex(page, r"\d+月\d+日 \d\d:\d\d からバックアップがありません。")
            self.assertIn("バックアップがありません。", board(hours=0))
            records["homepage-val.service"]["last"]["t"] = now - 3600  # nobody checked it for an hour
            page = board()
            self.assertIn("確かめるところが 1 件あります", page)
            self.assertIn("いまの記録がありません: VAL Tracker", page)
            records["homepage-val.service"].update(last={"t": now, "ok": False, "ms": None}, since=now - 600)
            page = board()
            self.assertIn('class="lamp down" aria-hidden="true"></span><span>応答していないサイトがあります', page)
            self.assertRegex(page, r'tile site down"><a href="/"><span class="t-name">VAL Tracker</span>.+?応答なし')

    def test_a_ping_tells_whether_it_was_taken(self):
        answer = mock.MagicMock(status=200)
        answer.__enter__.return_value = answer
        with mock.patch.object(server.urllib.request, "urlopen", return_value=answer) as opened:
            self.assertTrue(server.ping("https://hc-ping.com/abc"))
            self.assertEqual(opened.call_args.kwargs["timeout"], server.PING_SECONDS)
            for error in (OSError("no route"), http.client.BadStatusLine("x"), ValueError("url")):
                opened.side_effect = error
                self.assertFalse(server.ping("https://hc-ping.com/abc"))

    def test_the_page_works_like_the_others(self):
        owner.write("correct horse battery", self.file)
        browser = {"HTTP_SEC_FETCH_DEST": "document"}
        status, headers, _ = call(self.public, "/owner?lang=ko", host=self.PUBLIC, **browser)  # the language menu
        self.assertEqual((status, headers["Location"]), (302, "/owner"))
        self.assertIn("lang=ko", headers["Set-Cookie"])
        self.assertEqual(call(self.public, "/owner/", host=self.PUBLIC, **browser)[1]["Location"], "/owner")
        cookie = self.sign_in()
        for page in (
            call(self.public, "/owner", host=self.PUBLIC, **browser)[2],
            call(self.public, "/owner", host=self.PUBLIC, HTTP_COOKIE=cookie, **browser)[2],
            self.post({"password": "not it at all"}, **browser)[2],  # the answer to a button has them too
            self.post({"do": "heartbeat", "url": "x"}, HTTP_COOKIE=cookie, **browser)[2],
            self.post({"password": "not it at all"}, HTTP_SEC_FETCH_SITE="cross-site", **browser)[2],
        ):
            self.assertEqual((page.count('class="common-find"'), page.count("/_common/common.js")), (1, 1))
            self.assertLess(page.count('class="back"'), 2)
            self.assertNotIn("og:image", page)

    def test_a_button_pressed_twice_signs_in_and_a_crowd_is_refused(self):
        owner.write("correct horse battery", self.file)
        checking, right = threading.Event(), owner.scrypt

        def slow(*args, **cost):
            checking.wait(5)
            return right(*args, **cost)

        results = []
        with mock.patch.object(owner, "scrypt", slow):
            tries = [
                threading.Thread(target=lambda: results.append(self.owner.login("correct horse battery")))
                for _ in range(1 + owner.WAITING)
            ]
            for one in tries:
                one.start()
            until = time.monotonic() + 5
            while self.owner._queue._value and time.monotonic() < until:
                time.sleep(0.01)
            self.assertEqual(self.owner.login("correct horse battery"), "busy")
            checking.set()
            for one in tries:
                one.join(5)
        self.assertEqual(results, ["ok"] * (1 + owner.WAITING))

    def test_too_many_tries_say_how_long_to_wait(self):
        owner.write("correct horse battery", self.file)
        self.assertEqual(self.owner.wait(now=1000), 0)
        for second in range(5):
            self.owner.login("wrong password!", now=1000 + second)
        self.assertEqual(self.owner.wait(now=1010), 50)  # the first of the five is a minute old then
        self.assertEqual(self.owner.wait(now=1060), 0)
        for second in range(15):
            self.owner.login("wrong password!", now=1100 + second * 13)
        self.assertEqual(self.owner.wait(now=1400), 3200)
        with mock.patch.object(self.owner, "wait", return_value=610):
            status, headers, page = self.post({"password": "correct horse battery"})
        self.assertEqual((status, headers["Retry-After"]), (429, "610"))
        self.assertIn("約 11 分後", words(page))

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
