"""Hangar, the all-sites PC app (homepage/desktop.py), its build stamp (homepage/appbuild.py) and what the site
answers the app (/app/latest, /changes.json). Run: python -m unittest discover -s tests"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_homepage import call

import homepage
from homepage import appbuild, desktop

HOME = Path(__file__).resolve().parents[1]
#: The other sites' clones next to Home Page (as on the PC and the VM); CI has only Home Page.
OTHERS = HOME.parent
SITES = all(importlib.util.find_spec(name) for name in ("valtracker", "y2conv"))


def git(folder: Path, *args: str, when: int = 0) -> None:
    stamp = f"@{when} +0900"
    env = dict(os.environ, GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)
    subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True, env=env)


def repo(root: Path, name: str, path: str, when: int) -> None:
    """A clone ``name`` under ``root`` whose one commit (at ``when``) changed ``path``."""
    folder = root / name
    (folder / path).parent.mkdir(parents=True, exist_ok=True)
    (folder / path).write_text("x", encoding="utf-8")
    git(folder, "init", "-q")
    git(folder, "-c", "user.name=t", "-c", "user.email=t@example.com", "add", ".")
    git(folder, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x", when=when)


class RelayedTests(unittest.TestCase):
    """NewsBridge through the app: a stand-in public site on this machine."""

    @classmethod
    def setUpClass(cls):
        import http.server

        seen = cls.seen = []

        class Public(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                seen.append((self.path, self.headers.get("Cookie"), self.headers.get("Host")))
                if self.path.startswith("/news/packed"):
                    import gzip

                    body = gzip.compress(b"<html><head></head><body>packed</body></html>")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Encoding", "gzip")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path.startswith("/news/old"):
                    self.send_response(301)
                    self.send_header("Location", f"https://{self.headers['Host']}/news/new")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                body = b"page " + self.path.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Set-Cookie", "newsbridge-topics=a; Domain=example.org; Path=/; Secure")
                self.send_header("Strict-Transport-Security", "max-age=1")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                said = self.rfile.read(int(self.headers["Content-Length"])).decode()
                body = f"{self.headers.get('X-CSRF-Token')} {self.headers.get('Sec-Fetch-Site')} {said}".encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Public)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        relay = desktop.Relayed(f"http://127.0.0.1:{cls.server.server_port}")
        cls.site = homepage.build([homepage.App("/news", "/news", relay, "N")])

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def test_the_page_comes_through_the_app(self):
        status, headers, body = call(
            self.site,
            "/news/article/3?page=2",
            HTTP_COOKIE="lang=ko; val_session=owner; tz=540; newsbridge-zone=Asia/Seoul; newsbridge-mute=y; session=n",
        )
        self.assertEqual((status, body), (200, "page /news/article/3?page=2"))
        path, cookie, host = self.seen[-1]
        # NewsBridge's own come along (its sections, muted words and session too), VAL Tracker's stay in the app
        self.assertEqual(cookie, "lang=ko; newsbridge-zone=Asia/Seoul; newsbridge-mute=y; session=n")
        self.assertEqual(host, f"127.0.0.1:{self.server.server_port}")
        self.assertNotIn("Strict-Transport-Security", headers)
        self.assertEqual(headers["Set-Cookie"], "newsbridge-topics=a; Path=/")  # for http://127.0.0.1 of the app

    def test_what_a_page_sends_keeps_its_token(self):
        import io

        status, _, body = call(
            self.site,
            "/news/api/sync",
            REQUEST_METHOD="POST",
            CONTENT_LENGTH="7",
            HTTP_X_CSRF_TOKEN="t0ken",
            HTTP_SEC_FETCH_SITE="same-origin",
            **{"wsgi.input": io.BytesIO(b'{"a":1}')},
        )
        self.assertEqual((status, body), (200, 't0ken same-origin {"a":1}'))

    def test_a_packed_page_is_opened_for_the_app(self):
        status, headers, body = call(self.site, "/news/packed")
        self.assertEqual((status, body), (200, "<html><head></head><body>packed</body></html>"))
        self.assertNotIn("Content-Encoding", headers)
        self.assertEqual(headers["Content-Length"], str(len(body)))

    def test_a_redirect_stays_in_the_app(self):
        status, headers, _ = call(self.site, "/news/old")
        self.assertEqual((status, headers["Location"]), (301, "/news/new"))

    def test_offline_says_so_in_the_readers_language(self):
        site = homepage.build([homepage.App("/news", "/news", desktop.Relayed("http://127.0.0.1:9", timeout=2), "N")])
        status, _, body = call(site, "/news/", HTTP_COOKIE="lang=en-GB")
        self.assertEqual(status, 502)
        self.assertIn("NewsBridge can't be opened", body)
        self.assertIn('href="/news/"', body)


class FarTests(unittest.TestCase):
    """What the list and the search in the app show of the sites whose data is on the public server."""

    def setUp(self):
        self.asked = []
        self.far = desktop.Far("https://example.test")
        self.answers = {
            "/_common/now.json": {"sites": {"/news": {"title": "Newest", "items": [["A", "/a/1"]]}}},
            "/_common/find.json?q=a%20b": {
                "sites": [
                    {"mount": "/val", "items": [["Ranks", "/val/ranks", ""]]},
                    {"mount": "/news", "items": [["Big\u200bnews", "/news/a/1", "CNA"], ["x", "/elsewhere", ""]]},
                ]
            },
        }

        def ask(method, target, body, headers):
            self.asked.append((target, headers["Cookie"]))
            if target not in self.answers:
                raise OSError("offline")
            text = json.dumps(self.answers[target]).encode()
            return mock.Mock(status=200, read=lambda: text)

        self.far.relay._ask = ask

    def test_now(self):
        self.assertEqual(self.far.now("/news")("ja")["title"], "Newest")
        self.assertEqual(self.far.now("/val")("ja"), {})
        self.assertEqual(self.asked, [("/_common/now.json", "lang=ja")])  # one question for every site
        self.far.now("/news")("ko")
        self.assertEqual(self.asked[-1][1], "lang=ko")

    def test_find(self):
        self.assertEqual(self.far.find("/news")("a b", "ja"), [("Bignews", "/a/1", "CNA")])
        with self.assertRaises(OSError):  # homepage/find.py leaves the site out
            self.far.find("/news")("offline", "ja")


class CarryOverTests(unittest.TestCase):
    def test_val_trackers_own_app_data_comes_along_once(self):
        root = Path(tempfile.mkdtemp())
        old = root / "VAL Tracker"
        (old / "update").mkdir(parents=True)
        (old / "prefs.json").write_text("{}", encoding="utf-8")
        (old / "desktop.log").write_text("x", encoding="utf-8")
        target = root / "Hangar" / "val"
        target.parent.mkdir()
        self.assertTrue(desktop.carry_over(target, old))
        self.assertEqual(sorted(item.name for item in target.iterdir()), ["prefs.json"])
        (old / "prefs.json").write_text('{"new": 1}', encoding="utf-8")
        self.assertFalse(desktop.carry_over(target, old))  # Hangar's own folder is never overwritten
        self.assertEqual((target / "prefs.json").read_text(encoding="utf-8"), "{}")
        self.assertFalse(desktop.carry_over(root / "Hangar" / "other", None))


class StampTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def test_the_newest_commit_of_any_clone(self):
        repo(self.root, "Home Page", "homepage/x.py", 1_000)
        repo(self.root, "y2-converter", "y2conv/x.py", 3_000)
        repo(self.root, "Infra Game", "js/x.js", 2_000)
        found = appbuild.source(self.root)
        self.assertEqual(found["time"], 3_000)
        self.assertEqual(len(found["commit"]), 40)

    def test_files_outside_the_app_do_not_count(self):
        repo(self.root, "Home Page", "homepage/x.py", 1_000)
        repo(self.root, "y2-converter", "README.md", 3_000)
        self.assertEqual(appbuild.source(self.root)["time"], 1_000)

    def test_nothing_without_home_page(self):
        repo(self.root, "y2-converter", "y2conv/x.py", 3_000)
        self.assertIsNone(appbuild.source(self.root))

    def test_asked_again_only_after_a_while(self):
        read = mock.Mock(side_effect=[{"time": 1}, None, {"time": 2}])
        appbuild._kept.update(at=0.0, found=None)
        self.assertEqual(appbuild.latest(10.0, read), {"time": 1})
        self.assertEqual(appbuild.latest(10.0 + appbuild.KEPT - 1, read), {"time": 1})
        self.assertEqual(appbuild.latest(10.0 + appbuild.KEPT, read), {"time": 1})  # GitHub did not answer
        self.assertEqual(appbuild.latest(10.0 + 2 * appbuild.KEPT, read), {"time": 2})
        self.assertEqual(read.call_count, 3)
        appbuild._kept.update(at=0.0, found=None)

    def test_the_released_stamp(self):
        def answer(text):
            reply = mock.MagicMock()
            reply.__enter__.return_value.read.return_value = text
            return mock.patch.object(appbuild.urllib.request, "urlopen", return_value=reply)

        with answer(b"a" * 40 + b" 1765000000\n"):
            self.assertEqual(appbuild.released(), {"commit": "a" * 40, "time": 1765000000})
        with answer(b"<html>not found</html>"):
            self.assertIsNone(appbuild.released())
        with mock.patch.object(appbuild.urllib.request, "urlopen", side_effect=OSError):
            self.assertIsNone(appbuild.released())


class SiteAnswersTheAppTests(unittest.TestCase):
    def setUp(self):
        self.portal = homepage.build([])

    def test_app_latest(self):
        with mock.patch.object(appbuild, "latest", return_value={"commit": "a" * 40, "time": 5}):
            status, headers, body = call(self.portal, "/app/latest")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"commit": "a" * 40, "time": 5})
        self.assertIn("application/json", headers["Content-Type"])

    def test_download_page(self):
        with mock.patch.object(appbuild, "latest", return_value={"commit": "a" * 40, "time": 1765760400}):
            for lang in ("ja", "ko", "en-GB", "zh-TW"):
                status, _, body = call(self.portal, "/app", HTTP_COOKIE=f"lang={lang}")
                self.assertEqual(status, 200)
                self.assertIn(f'href="{desktop.ASSET}"', body)
                self.assertIn(f'lang="{lang}"', body)
        self.assertIn("2025", body)  # the released build's day
        self.assertIn('href="/app"', call(self.portal, "/")[2])  # the list links to it

    def test_download_page_shows_each_site_in_the_apps_window(self):
        from homepage import apppage

        shots = ["list", *(part[0] for part in apppage.PARTS), "settings"]
        for lang in ("ja", "ko", "en-GB", "zh-TW"):
            body = call(self.portal, "/app", HTTP_COOKIE=f"lang={lang}")[2]
            self.assertEqual(body.count('class="app-window"'), len(shots))
            for shot in shots:
                for theme in ("light", "dark"):
                    for width in apppage.SHOT_WIDTHS:
                        name = f"{shot}-{theme}-{lang}-{width}.webp"
                        self.assertTrue((apppage.SHOTS / name).is_file(), name)
                        self.assertIn(f"/app/shots/{name}?v=", body)
            self.assertNotIn(
                'alt=""', body.replace('<img src="/favicon.svg" alt=""', "")
            )  # every picture says what it is

    def test_app_pictures(self):
        from homepage import apppage

        name = "val-dark-en-GB-1200.webp"
        status, headers, body = call(self.portal, f"/app/shots/{name}", QUERY_STRING=f"v={apppage.shot_version(name)}")
        self.assertEqual((status, headers["Content-Type"]), (200, "image/webp"))
        self.assertIn("immutable", headers["Cache-Control"])
        for wrong in ("../portal.css", "val-dark-en-GB-1200.png", "nothing-dark-ja-1200.webp", "x/../og.png"):
            self.assertEqual(call(self.portal, f"/app/shots/{wrong}")[0], 404, wrong)

    def test_the_apps_settings_address_in_a_browser_says_how_to_open_them(self):
        for path in ("/hangar", "/hangar/", "/hangar/mini"):
            status, headers, _ = call(self.portal, path)
            self.assertEqual((status, headers["Location"]), (302, "/app#app-settings"), path)
        self.assertIn('id="app-settings"', call(self.portal, "/app")[2])

    def test_download_page_without_pictures(self):
        """Hangar's own copy of the portal carries no pictures (desktop.yml): its download page goes without them."""
        from homepage import apppage

        with mock.patch.object(apppage, "SHOTS", Path(tempfile.mkdtemp())):
            status, _, body = call(self.portal, "/app")
        self.assertEqual(status, 200)
        self.assertNotIn("app-window", body)
        self.assertIn("VAL Tracker", body)

    def test_changes_json_in_the_shape_the_app_reads(self):
        status, _, body = call(self.portal, "/changes.json")
        self.assertEqual(status, 200)
        lines = json.loads(body)["changes"]
        self.assertTrue(lines)
        for line in lines:
            self.assertRegex(line["day"], r"^\d{4}-\d\d-\d\d$")
            self.assertIn("ja", line)


@unittest.skipUnless(SITES, "VAL Tracker and Y2 Converter are not installed here")
class AppTests(unittest.TestCase):
    """The app's WSGI with every site, as the window serves it on 127.0.0.1."""

    def setUp(self):
        def val(environ, start_response):
            start_response("200 OK", [("Content-Type", "text/plain")])
            return [b"val " + environ["PATH_INFO"].encode()]

        offline = mock.patch.object(
            desktop.Far, "_json", side_effect=OSError("offline")
        )  # no question to the real site
        offline.start()
        self.addCleanup(offline.stop)
        self.app = desktop.compose(Path(tempfile.mkdtemp()), val)

    def test_every_site(self):
        self.assertEqual(call(self.app, "/")[0], 200)
        self.assertEqual(call(self.app, "/val/live")[2], "val /live")
        self.assertEqual(call(self.app, "/y2/api/health")[0], 200)
        with mock.patch.object(
            desktop.Relayed, "__call__", lambda self, environ, start: (start("204 No Content", []), [])[1]
        ):
            self.assertEqual(call(self.app, "/news/")[0], 204)  # through the app, not a jump to the public site

    def test_a_finished_conversion_is_a_notification(self):
        from types import SimpleNamespace

        said = []
        done = SimpleNamespace(status="done", file=Path("Song.mp3"), title="Song")
        failed = SimpleNamespace(status="error", file=None, title="Song")
        desktop.y2_done(done, lambda *words: said.append(words) or "", "en-GB")
        desktop.y2_done(failed, lambda *words: said.append(words) or "", "ja")
        self.assertEqual(said, [("Conversion finished", "Song.mp3", "/y2/"), ("変換できませんでした", "Song", "/y2/")])

    def test_every_page_gets_the_apps_keys(self):
        status, headers, body = call(self.app, "/", HTTP_COOKIE="lang=en-GB", HTTP_ACCEPT_ENCODING="gzip, zstd")
        self.assertEqual(status, 200)
        self.assertNotIn("Content-Encoding", headers)  # nothing packed on 127.0.0.1: the page is opened
        self.assertIn('<script src="/hangar/shell.js" defer', body)
        self.assertEqual(int(headers["Content-Length"]), len(body.encode()))
        policy = dict(
            part.strip().split(" ", 1) for part in headers["Content-Security-Policy"].split(";") if part.strip()
        )
        self.assertIn("'self'", policy["script-src"])
        self.assertIn('/hangar/shell.js" defer', call(self.app, "/y2/")[2])
        self.assertEqual(call(self.app, "/hangar/shell.js")[0], 200)
        for name in desktop.SHELL_FILES:
            self.assertEqual(call(self.app, name)[0], 200, name)
        self.assertNotIn("hangar/shell", call(self.app, "/y2/api/health")[2])

    def test_the_bar_is_around_every_page_the_window_opens(self):
        """Back, the sites, updates and settings stand on every page of the window, whatever it opens; the page itself
        is what the frame under the bar gets, and nothing else may hold it in a frame."""
        for page in ("/", "/val/live", "/y2/", "/hangar/", "/hangar/frame", "/nope", "/account"):
            status, headers, body = call(self.app, page, HTTP_SEC_FETCH_DEST="document")
            self.assertEqual(status, 200, page)
            for part in ("back", "forward", "reload", "marks", "update", "settings", "site"):
                self.assertIn(f'id="{part}"', body, page)
            for path, _ in desktop.SHELL_SITES:
                self.assertIn(f'<a href="{path}" title=', body, page)
            self.assertIn("frame-src 'self'", headers["Content-Security-Policy"])
        status, headers, body = call(self.app, "/", HTTP_SEC_FETCH_DEST="iframe", HTTP_ACCEPT="text/html")
        self.assertEqual(status, 200)
        self.assertNotIn('id="site"', body)
        self.assertIn("frame-ancestors 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers.get("X-Frame-Options", "SAMEORIGIN"), "SAMEORIGIN")
        self.assertIn("Sec-Fetch-Dest", headers["Vary"])  # the same address, two answers
        # the small window that stays on top has no room for it
        self.assertNotIn('id="site"', call(self.app, "/hangar/mini", HTTP_SEC_FETCH_DEST="document")[2])
        # what a page sends goes to the page, not to the bar
        self.assertEqual(call(self.app, "/hangar/api/bar", HTTP_SEC_FETCH_DEST="empty")[0], 200)

    def test_a_page_that_refuses_every_frame_opens_under_the_bar_only(self):
        headers = [
            ("X-Frame-Options", "DENY"),
            ("Vary", "Cookie"),
            ("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"),
        ]
        framed = dict(desktop._framed(headers))
        self.assertEqual(framed["X-Frame-Options"], "SAMEORIGIN")
        self.assertEqual(framed["Vary"], "Cookie, Sec-Fetch-Dest")
        self.assertIn("frame-ancestors 'self'", framed["Content-Security-Policy"])

    def test_the_browsers_settings_and_download_pages_are_the_apps_settings_here(self):
        for path in ("/settings", "/app"):
            status, headers, _ = call(self.app, path)
            self.assertEqual((status, headers["Location"]), (302, "/hangar/"), path)
        self.assertEqual(call(self.app, "/hangar/")[0], 200)
        # the list's own links to the download page: not inside the app
        for page in ("/", "/changes"):
            self.assertNotIn('href="/app"', call(self.app, page, HTTP_COOKIE="lang=en-GB")[2], page)

    def test_the_public_servers_shared_parts_are_taken_out(self):
        from homepage import common

        def relayed(environ, start_response):
            start_response("200 OK", [("Content-Type", "text/html")])
            return [f"<head>{common.tags()}</head>".encode()]

        self.assertNotIn("/_common/", call(desktop.Served(relayed), "/news/")[2])

    def test_the_owner_is_never_a_visitor(self):
        status, _, body = call(self.app, "/y2/")
        self.assertEqual(status, 200)
        self.assertNotIn("/owner", body)

    def test_what_only_a_browser_needs_is_marked_and_hidden_here(self):
        """「サイト一覧へ戻る」, feeds and the like carry ``web-only`` on every site; the app's own style hides them."""
        self.assertIn(".web-only", call(self.app, "/hangar/page.css")[2])
        for page in ("/", "/changes", "/y2/"):
            self.assertIn('href="/hangar/page.css"', call(self.app, page)[2], page)
        self.assertRegex(call(self.app, "/changes")[2], r'<a[^>]*class="[^"]*web-only[^"]*"[^>]*changes\.atom')

    def test_the_list_in_the_app(self):
        body = call(self.app, "/", HTTP_COOKIE="lang=en-GB")[2]
        self.assertIn("on this PC", body)  # what Y2 Converter does here, not what the public page can do
        self.assertNotIn('id="owner"', body)  # the server's state is nobody's concern here
        # the search over every site: the app's settings, and no page to download the app that is open
        found = call(self.app, "/search?q=settings", HTTP_COOKIE="lang=en-GB")[2]
        self.assertIn('href="/hangar/"', found)
        self.assertNotIn('href="/settings"', found)
        self.assertNotIn('href="/app"', call(self.app, "/search?q=Windows", HTTP_COOKIE="lang=en-GB")[2])

    def test_links_that_are_handed_on_are_the_public_sites(self):
        """An address on 127.0.0.1 opens nothing for anybody else."""
        import json

        body = call(self.app, "/y2/", HTTP_SEC_FETCH_DEST="document")[2]
        words = json.loads(body.split('id="bar-words">', 1)[1].split("</script>", 1)[0])
        self.assertEqual(words["site"], desktop.PUBLIC)
        for part in ("page", "search", "context", "lookup"):
            self.assertIn(f'id="{part}"', body)

    @unittest.skipUnless((OTHERS / "Infra Game" / "index.html").is_file(), "no Infra Game clone next to Home Page")
    def test_corelab(self):
        self.assertEqual(call(self.app, "/infra/")[0], 200)


if __name__ == "__main__":
    unittest.main()
