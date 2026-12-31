"""The front page ("/"), the sites under their paths, and sites.toml. Run: python -m unittest discover -s tests"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import homepage
from homepage import find, packed, web
from homepage.previews import Previews

H = "localhost"
PUBLIC = "haruxera.tail1234.ts.net"


def call(app, path, method="GET", host=H, raw=False, **headers):
    """One request: (status code, headers dict, body text, or bytes with raw=True).
    ``headers``: request headers as environ keys (HTTP_IF_NONE_MATCH="...")."""
    target, _, query = path.partition("?")
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": target,
        "QUERY_STRING": query,
        "SCRIPT_NAME": "",
        "HTTP_HOST": host,
        "SERVER_NAME": "localhost",
        "wsgi.url_scheme": "http",
        **headers,
    }
    seen = {}

    def start_response(status, headers, exc_info=None):
        seen["status"], seen["headers"] = int(status.split()[0]), dict(headers)

    body = b"".join(app(environ, start_response))
    return seen["status"], seen["headers"], body if raw else body.decode("utf-8", "replace")


def news(environ, start_response):
    """A stand-in for News Site: says where it was called (it has no page at /nope)."""
    if environ["PATH_INFO"].startswith("/nope"):
        start_response("404 NOT FOUND", [("Content-Type", "text/plain")])
        return [b"no such article"]
    body = f"news {environ['SCRIPT_NAME']} {environ['PATH_INFO']} {environ['REQUEST_METHOD']}".encode()
    start_response("200 OK", [("Content-Type", "text/plain"), ("Content-Length", str(len(body)))])
    return [body]


NEWS = homepage.App(
    "news",
    "/news",
    news,
    "NewsBridge",
    "翻訳して読み比べるニュース",
    preview=lambda: {"note": "取得 5分前", "items": [("台風が接近", "/stories/a"), ("株価が上昇", "/a/7")]},
    disallow=("/api/",),
    legacy=("/relay/",),
)


class HomePageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.game = self.tmp / "Infra Game"
        (self.game / "js").mkdir(parents=True)
        (self.game / ".git").mkdir()
        (self.game / "index.html").write_text(
            '<!doctype html><title>CoreLab</title><body><script src="./js/app.js"></script></body>', encoding="utf-8"
        )
        (self.game / "js" / "app.js").write_text("1;", encoding="utf-8")
        (self.game / ".git" / "config").write_text("[core]", encoding="utf-8")
        (self.game / "README.md").write_text("notes", encoding="utf-8")
        (self.tmp / "secret.js").write_text("2;", encoding="utf-8")
        self.memo = self.tmp / "Memo"
        self.memo.mkdir()
        (self.memo / "index.html").write_text(
            "<!doctype html><title>Memo</title><BODY><p>memo</p></BODY>", encoding="utf-8"
        )
        self.config = self.tmp / "sites.toml"
        self.write("""
title = "サイト一覧"
lead = "小さなサイトの入口です。"

[[site]]
app = "news"
description = "ニュースを読み比べる。"
bay = "paper"

[[site]]
mount = "/infra"
folder = "Infra Game"
name = "CoreLab"
subtitle = "インフラ運用トレーニングゲーム"
home_link = "own"
""")
        self.portal = homepage.build(
            [NEWS],
            allowed_hosts=lambda host: host in (H, PUBLIC),
            visitor_hosts=lambda host: host == PUBLIC,
            config=self.config,
        )

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, text: str) -> None:
        self.config.write_text(text, encoding="utf-8")
        # a new modification time even on a coarse clock, and past the portal's once-a-second look
        stamp = time.time() + getattr(self, "_bump", 0)
        self._bump = getattr(self, "_bump", 0) + 2
        os.utime(self.config, (stamp, stamp))
        if hasattr(self, "portal"):
            self.portal._checked = 0.0

    def test_the_index_lists_the_sites_in_order_with_what_they_have_now(self):
        status, headers, page = call(self.portal, "/")
        self.assertEqual(status, 200)
        self.assertIn('<section class="bay paper" id="news" aria-labelledby="news-name">', page)
        self.assertIn('<a href="/news/">NewsBridge</a></h2>', page)
        self.assertIn('<a href="/infra/">CoreLab</a></h2>', page)
        self.assertLess(page.index("/news/"), page.index("/infra/"))
        self.assertIn('<p class="desc">ニュースを<wbr>読み比べる。</p>', page)
        self.assertIn('<li><a href="/survey">診断</a></li><li><a href="/app">PC アプリ</a></li>', page)  # the nav
        self.assertIn('href="/news/stories/a"><span>台風が<wbr>接近</span></a>', page)
        self.assertIn("取得 5分前", page)
        self.assertIn('<a class="open" href="/infra/">CoreLab を開く', page)
        self.assertIn('<section class="bay plain" id="infra"', page)
        self.assertNotIn("{{", page)
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertIn('content="http://localhost/"', page)  # og:url
        self.assertEqual(call(self.portal, "/portal.css")[0], 200)
        self.assertEqual(call(self.portal, "/favicon.svg")[1]["Content-Type"], "image/svg+xml")
        self.assertEqual(call(self.portal, "/", host="evil.example")[0], 400)
        self.assertEqual(call(self.portal, "/", method="POST")[0], 405)

    def test_a_folder_site_under_its_path(self):
        self.assertEqual(call(self.portal, "/infra")[1]["Location"], "/infra/")
        status, headers, body = call(self.portal, "/infra/")
        self.assertEqual(status, 200)
        self.assertIn("<title>CoreLab</title>", body)
        self.assertNotIn("サイト一覧", body)  # home_link = "own": the site has its own way back
        # its own WebAssembly may be compiled (the terminal's jq), eval may not
        self.assertIn("script-src 'self' 'wasm-unsafe-eval';", headers["Content-Security-Policy"])
        self.assertNotIn("'unsafe-eval'", headers["Content-Security-Policy"])
        status, headers, _ = call(self.portal, "/infra/js/app.js")
        self.assertEqual((status, headers["Content-Type"]), (200, "text/javascript; charset=utf-8"))
        (self.game / ".claude").mkdir()
        (self.game / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
        hidden = [
            "/infra/.git/config",
            "/infra/README.md",
            "/infra/../secret.js",
            "/infra/%2e%2e/secret.js",
            "/infra/js",
            "/infra/nothing.js",
            "/infra/CLAUDE~1/settings.json",
            "/infra/.claude/settings.json",
            "/infra/js\\..\\..\\secret.js",
        ]
        try:
            (self.game / "linked").symlink_to(self.game / ".claude", target_is_directory=True)
            hidden.append("/infra/linked/settings.json")
        except OSError:  # no symlinks for this Windows account
            pass
        for path in hidden:
            self.assertEqual(call(self.portal, path)[0], 404, path)
        self.assertEqual(call(self.portal, "/infra/", method="POST")[0], 405)
        self.assertEqual(call(self.portal, "/infra/", host="evil.example")[0], 400)

    def test_a_site_without_its_own_way_back_gets_one(self):
        self.write(
            self.config.read_text(encoding="utf-8")
            + """
[[site]]
mount = "/memo"
folder = "Memo"
name = "Memo"
"""
        )
        status, _, body = call(self.portal, "/memo/")
        self.assertEqual(status, 200)
        self.assertIn('<a href="/" title="サイト一覧へ戻る"', body)
        self.assertLess(body.index("サイト一覧へ戻る"), body.index("</BODY>"))
        self.assertIn('<a class="open" href="/memo/">Memo を開く', call(self.portal, "/")[2])

    def test_folder_files_are_sent_gzipped_and_not_again_while_unchanged(self):
        script = self.game / "js" / "app.js"
        script.write_text("var mission = 1;\n" * 400, encoding="utf-8")
        status, headers, body = call(self.portal, "/infra/js/app.js", raw=True, HTTP_ACCEPT_ENCODING="gzip, br")
        self.assertEqual((status, headers["Content-Encoding"], headers["Vary"]), (200, "gzip", "Accept-Encoding"))
        self.assertEqual(gzip.decompress(body), script.read_bytes())
        self.assertLess(len(body), script.stat().st_size // 5)
        self.assertEqual(int(headers["Content-Length"]), len(body))
        status, again, body = call(
            self.portal, "/infra/js/app.js", raw=True, HTTP_ACCEPT_ENCODING="gzip", HTTP_IF_NONE_MATCH=headers["ETag"]
        )
        self.assertEqual((status, body), (304, b""))
        self.assertEqual(again["ETag"], headers["ETag"])
        status, plain, body = call(self.portal, "/infra/js/app.js", raw=True)  # no gzip: another tag
        self.assertEqual(status, 200)
        self.assertNotIn("Content-Encoding", plain)
        self.assertNotEqual(plain["ETag"], headers["ETag"])
        self.assertEqual(body, script.read_bytes())
        script.write_text("var mission = 2;\n" * 400, encoding="utf-8")
        later = time.time() + 5
        os.utime(script, (later, later))
        status, changed, body = call(
            self.portal, "/infra/js/app.js", raw=True, HTTP_ACCEPT_ENCODING="gzip", HTTP_IF_NONE_MATCH=headers["ETag"]
        )
        self.assertEqual(status, 200)
        self.assertNotEqual(changed["ETag"], headers["ETag"])
        self.assertIn(b"mission = 2", gzip.decompress(body))
        self.assertNotIn("Content-Encoding", call(self.portal, "/infra/", HTTP_ACCEPT_ENCODING="gzip")[1])  # small

    @unittest.skipIf(web.zstd is None, "Zstandard needs Python 3.14+")
    def test_browsers_that_take_zstd_get_it_and_q0_refuses_an_encoding(self):
        script = self.game / "js" / "app.js"
        script.write_text("var mission = 1;\n" * 400, encoding="utf-8")
        accept = "gzip, deflate, br, zstd"  # what Chrome sends
        status, headers, body = call(self.portal, "/infra/js/app.js", raw=True, HTTP_ACCEPT_ENCODING=accept)
        self.assertEqual((status, headers["Content-Encoding"]), (200, "zstd"))
        self.assertEqual(web.zstd.decompress(body), script.read_bytes())
        self.assertTrue(headers["ETag"].endswith('-zst"'))
        self.assertEqual(int(headers["Content-Length"]), len(body))
        gz = call(self.portal, "/infra/js/app.js", raw=True, HTTP_ACCEPT_ENCODING="gzip, zstd;q=0")[1]
        self.assertEqual(gz["Content-Encoding"], "gzip")
        self.assertNotEqual(gz["ETag"], headers["ETag"])
        self.assertNotIn("Content-Encoding", call(self.portal, "/infra/js/app.js", HTTP_ACCEPT_ENCODING="identity")[1])
        status, headers, body = call(self.portal, "/", raw=True, HTTP_ACCEPT_ENCODING=accept)  # the list too
        self.assertEqual((status, headers["Content-Encoding"]), (200, "zstd"))
        self.assertIn(b"<h1>", web.zstd.decompress(body))

    def test_scripts_in_a_template_are_bundled_for_loading_later(self):
        (self.game / "js" / "a.js").write_bytes(b"var a = 1;\n")
        (self.game / "js" / "b.js").write_bytes(b"var b = 2;\n")
        (self.game / "index.html").write_text(
            '<!doctype html><html><body><script src="js/app.js" defer></script>\n<template id="later">\n'
            '  <script src="./js/a.js" defer></script>\n  <script src="js/b.js" defer></script>\n</template></body></html>',
            encoding="utf-8",
        )
        page = call(self.portal, "/infra/")[2]
        name = re.search(r'<template id="later">\s*<script src="(_bundle/\w+\.js)" defer></script>', page).group(1)
        self.assertEqual(call(self.portal, "/infra/" + name)[2], "var a = 1;\nvar b = 2;\n")

    def test_a_pages_scripts_are_kept_until_they_change(self):
        script = self.game / "js" / "app.js"
        (self.game / "index.html").write_text(
            '<!doctype html><title>CoreLab</title><link rel="stylesheet" href="./css/app.css">'
            '<link rel="icon" href="data:image/svg+xml,x"><script src="/elsewhere.js"></script>'
            "<script src='js/app.js'></script><script src=\"./js/none.js\"></script><body></body>",
            encoding="utf-8",
        )
        status, headers, page = call(self.portal, "/infra/")
        self.assertEqual((status, headers["Cache-Control"]), (200, "no-cache"))
        address = re.search(r"js/app\.js\?v=(\w+)'", page)
        self.assertIsNotNone(address, page)
        self.assertIn('href="./css/app.css"', page)  # no such file: left as it is
        self.assertIn('href="data:image/svg+xml,x"', page)
        self.assertIn('src="/elsewhere.js"', page)
        self.assertIn('src="./js/none.js"', page)
        status, kept, _ = call(self.portal, f"/infra/js/app.js?v={address.group(1)}")
        self.assertEqual((status, kept["Cache-Control"]), (200, "public, max-age=31536000, immutable"))
        self.assertEqual(call(self.portal, "/infra/js/app.js?v=old")[1]["Cache-Control"], "no-cache")
        self.assertEqual(call(self.portal, "/infra/js/app.js")[1]["Cache-Control"], "no-cache")
        script.write_text("2;", encoding="utf-8")
        later = time.time() + 5
        os.utime(script, (later, later))
        status, again, page = call(self.portal, "/infra/", HTTP_IF_NONE_MATCH=headers["ETag"])
        self.assertEqual(status, 200)  # the page names the new version
        self.assertNotEqual(again["ETag"], headers["ETag"])
        self.assertNotIn(f"v={address.group(1)}", page)
        self.assertEqual(call(self.portal, f"/infra/js/app.js?v={address.group(1)}")[1]["Cache-Control"], "no-cache")

    def test_fonts_are_kept_a_year_under_the_address_the_styles_give(self):
        year = "public, max-age=31536000, immutable"
        page = call(self.portal, "/")[2]
        early = re.search(r'<link rel="preload" href="([^"]+)" as="font" type="font/woff2" crossorigin>', page).group(1)
        named = re.search(r'url\("([^"]+\.woff2)"\)', call(self.portal, "/floor.css")[2]).group(1)
        self.assertEqual(early, f"/{named}")  # under another address the browser would fetch it twice
        status, headers, font = call(self.portal, early, raw=True)
        self.assertEqual((status, headers["Content-Type"], headers["Cache-Control"]), (200, "font/woff2", year))
        # browsers do not ask again for a year: with other letters in it the file needs another name
        self.assertEqual(hashlib.sha256(font).hexdigest()[:12], "5cd513475188", "other bytes, same name")

        (self.game / "fonts").mkdir()
        (self.game / "fonts" / "plate.woff2").write_bytes(b"wOF2")
        (self.game / "index.html").write_text(
            '<!doctype html><link rel="preload" href="fonts/plate.woff2" as="font" type="font/woff2" crossorigin>'
            '<script src="js/app.js"></script><body></body>',
            encoding="utf-8",
        )
        page = call(self.portal, "/infra/")[2]
        self.assertIn('href="fonts/plate.woff2"', page)
        self.assertRegex(page, r"js/app\.js\?v=")
        self.assertEqual(call(self.portal, "/infra/fonts/plate.woff2", raw=True)[1]["Cache-Control"], year)

    def test_a_python_sites_preview_is_made_once_a_minute_in_the_background(self):
        made = []
        news_app = homepage.App(
            "news",
            "/news",
            news,
            "NewsBridge",
            preview=lambda lang: made.append(lang) or {"items": [(f"story {len(made)}", "/a/1")]},
        )
        portal = homepage.build([news_app], config=self.config)
        self.assertIn("story 1", call(portal, "/")[2])
        self.assertIn("story 1", call(portal, "/")[2])
        self.assertEqual(made, ["ja"])
        site = next(item for item in portal.sites if item.mount == "/news")
        site._kept["ja"] = (time.monotonic() - homepage.PREVIEW_SECONDS - 1, site._kept["ja"][1])
        self.assertIn("story 1", call(portal, "/")[2])  # at once, the old one
        for _ in range(100):
            if site._kept["ja"][1]["items"][0][0] == "story 2":
                break
            time.sleep(0.02)
        self.assertIn("story 2", call(portal, "/")[2])
        portal.warm().join(5)
        self.assertEqual(sorted(made), sorted(["ja", "ja", "ko", "en-GB", "zh-TW"]))

    def test_after_a_restart_the_list_waits_for_no_site(self):
        """The previews from before are shown at once; the sites answer when they are up."""
        file = self.config.parent / "instance" / "previews.json"
        up = threading.Event()

        def slow(lang: str) -> dict:
            up.wait(10)
            return {"items": [(f"new {lang}", "/a/2")]}

        def portal(preview):
            app = homepage.App("news", "/news", news, "NewsBridge", preview=preview)
            return homepage.build([app], config=self.config, previews=Previews(file))

        def wait_for(portal, text: str) -> None:
            for _ in range(200):
                if text in call(portal, "/")[2]:
                    return
                time.sleep(0.02)
            self.fail(f"{text} did not come")

        first = portal(slow)
        began = time.monotonic()
        self.assertNotIn("/news/a/", call(first, "/")[2])  # nothing yet, and nobody waits
        self.assertLess(time.monotonic() - began, 5)
        up.set()
        wait_for(first, "new ja")
        up.clear()
        again = portal(slow)
        self.assertIn("new ja", call(again, "/")[2])  # from before the restart
        up.set()
        for silent in (lambda lang: 1 / 0, lambda lang: {"note": "counting"}):  # no answer, or nothing to show yet
            again = portal(silent)
            again.warm().join(5)
            self.assertIn("new ja", call(again, "/")[2])
        file.write_text('{"/news ja": {"at": 1, "preview": {"items": [["old", "/a/1"]]}}, "/news ko": 3}', "utf-8")
        for lang in ("ja", "ko"):
            self.assertNotIn("/news/a/1", call(portal(lambda lang: {}), "/", HTTP_COOKIE=f"lang={lang}")[2])
        file.write_text("[broken", "utf-8")
        self.assertEqual(call(portal(slow), "/")[0], 200)

    def test_the_index_is_sent_gzipped_and_the_folder_sites_date_skips_dot_folders(self):
        status, headers, body = call(self.portal, "/", raw=True, HTTP_ACCEPT_ENCODING="gzip, deflate, br")
        self.assertEqual((status, headers["Content-Encoding"]), (200, "gzip"))
        self.assertIn(b"<h1>", gzip.decompress(body))
        self.assertEqual(headers["Vary"], "Accept-Encoding, Cookie, Accept-Language")
        self.assertNotIn("Content-Encoding", call(self.portal, "/")[1])
        css = re.search(r'portal\.css\?v=(\w+)"', gzip.decompress(body).decode()).group(1)
        self.assertEqual(
            call(self.portal, f"/portal.css?v={css}")[1]["Cache-Control"], "public, max-age=31536000, immutable"
        )
        old = time.time() - 86400 * 400
        for file in self.game.rglob("*"):
            os.utime(file, (old, old))
        later = time.time() + 86400 * 30
        os.utime(self.game / ".git" / "config", (later, later))
        files = homepage.StaticFiles(self.game)
        self.assertLess(files.newest().timestamp(), time.time() - 86400 * 300)

    def test_a_folder_sites_deferred_scripts_arrive_as_one_bundle_in_page_order(self):
        (self.game / "js" / "a.js").write_bytes(b"var order = ['a'];\n// no newline at the end")
        (self.game / "js" / "b.js").write_bytes(b"order.push('b');\n")
        (self.game / "index.html").write_text(
            '<!doctype html><html><head><script src="js/app.js"></script>\n'
            '  <script src="./js/a.js" defer></script>\n  <script src="js/b.js" defer></script>\n'
            '  <script src="https://example.com/x.js" defer></script></head><body></body></html>',
            encoding="utf-8",
        )
        page = call(self.portal, "/infra/")[2]
        name = re.search(r'<script src="(_bundle/\w+\.js)" defer></script>', page).group(1)
        self.assertNotIn("js/a.js", page)  # not "a.js": the bundle's hash may end in "a"
        self.assertNotIn("js/b.js", page)
        self.assertIn('src="js/app.js?v=', page)  # not deferred: on its own, with its version
        self.assertIn("https://example.com/x.js", page)  # not ours: left alone
        status, headers, body = call(self.portal, "/infra/" + name)
        self.assertEqual((status, headers["Cache-Control"]), (200, "public, max-age=31536000, immutable"))
        self.assertEqual(body, "var order = ['a'];\n// no newline at the end\norder.push('b');\n")
        packed = call(self.portal, "/infra/" + name, raw=True, HTTP_ACCEPT_ENCODING="gzip")
        self.assertEqual(gzip.decompress(packed[2]).decode(), body)
        self.assertEqual(call(self.portal, "/infra/" + name, HTTP_IF_NONE_MATCH=headers["ETag"])[0], 304)
        # after a restart the bundle a cached page names is still there
        fresh = homepage.build([NEWS], allowed_hosts=lambda host: host == H, config=self.config)
        self.assertEqual(call(fresh, "/infra/" + name)[2], body)
        self.assertEqual(call(self.portal, "/infra/_bundle/nothing.js", HTTP_ACCEPT="text/html")[0], 404)
        # a changed script: a new name
        later = time.time() + 5
        os.utime(self.game / "js" / "b.js", (later, later))
        self.assertNotIn(name, call(self.portal, "/infra/")[2])

    def test_a_folder_site_alias_goes_to_its_page_and_a_bad_one_is_explained(self):
        config = self.config.read_text(encoding="utf-8")
        self.write(config.replace('home_link = "own"', 'home_link = "own"\naliases = { "/changes" = "/#/changes" }'))
        for path in ("/infra/changes", "/infra/changes/"):
            status, headers, _ = call(self.portal, path)
            self.assertEqual((status, headers["Location"]), (302, "/infra/#/changes"))
        self.write(
            config.replace('home_link = "own"', 'home_link = "own"\naliases = { "/x" = "https://evil.example/" }')
        )
        self.assertIn("aliases は", call(self.portal, "/")[2])

    def test_a_folder_site_shows_what_it_has_from_its_own_json(self):
        (self.game / "portal.json").write_text(
            '{"title": "すぐ遊べるミッション", "items": [["初日の当番", "/#/play/basics-01"], '
            '["外へのリンク", "https://example.com/"], ["はじめてのコンテナ", "/#/play/docker-01"]]}',
            encoding="utf-8",
        )
        self.write(
            self.config.read_text(encoding="utf-8").replace(
                'home_link = "own"', 'home_link = "own"\npreview = "portal.json"'
            )
        )
        page = call(self.portal, "/")[2]
        self.assertIn('<p class="now-head">すぐ<wbr>遊べる<wbr>ミッション<span>更新 ', page)
        self.assertIn('<a href="/infra/#/play/basics-01"><span>初日の<wbr>当番</span></a>', page)
        self.assertIn('<a href="/infra/#/play/docker-01"><span>はじめての<wbr>コンテナ</span></a>', page)
        self.assertNotIn("example.com", page)  # only paths of the site itself
        (self.game / "portal.json").write_text("{broken", encoding="utf-8")
        later = time.time() + 5
        os.utime(self.game / "portal.json", (later, later))
        status, _, page = call(self.portal, "/")
        self.assertEqual(status, 200)
        self.assertIn('<a href="/infra/">CoreLab</a></h2>', page)
        self.assertNotIn("初日の当番", page)
        self.write(self.config.read_text(encoding="utf-8").replace('"portal.json"', '"../secret.js"'))
        self.assertIn("preview はそのフォルダの中の .json", call(self.portal, "/")[2])

    def test_sites_toml_edits_show_without_a_restart_and_mistakes_are_explained_to_the_owner(self):
        self.write(
            self.config.read_text(encoding="utf-8")
            + """
[[site]]
mount = "/memo"
folder = "Memo"
name = "Memo"
bay = "neon"

[[site]]
mount = "/gone"
folder = "Nowhere"
name = "Gone"
"""
        )
        page = call(self.portal, "/")[2]
        self.assertNotIn("/memo/", page)
        self.assertIn("3 番目のサイト: bay は", page)
        self.assertIn("4 番目のサイト:", page)
        self.assertNotIn("/gone/", page)
        self.assertIn("<h2>持ち主向け</h2>", page)
        self.assertNotIn("持ち主向け", call(self.portal, "/", host=PUBLIC)[2])
        self.write("title = [broken")
        page = call(self.portal, "/")[2]
        self.assertIn("sites.toml を読めませんでした", page)
        self.assertIn("/infra/", page)  # the last good list
        self.assertNotIn("読めませんでした", call(self.portal, "/", host=PUBLIC)[2])

    def test_notes_the_deploy_scripts_left_are_shown_to_the_owner_only(self):
        notes = self.tmp / "instance" / "owner-notes"
        notes.mkdir(parents=True)
        (notes / "deploy-key-val.txt").write_text(
            "valorant-project をまだ取得できません。<登録してください>\n"
            "https://github.com/AlstRafe/valorant-project/settings/keys/new\n"
            "ssh-ed25519 AAAAC3Nza sites-server valorant-project\n",
            encoding="utf-8",
        )
        page = call(self.portal, "/")[2]
        self.assertIn("&lt;登録してください&gt;", page)
        self.assertIn('<a href="https://github.com/AlstRafe/valorant-project/settings/keys/new"', page)
        self.assertIn('<code class="copy">ssh-ed25519 AAAAC3Nza sites-server valorant-project</code>', page)
        self.assertNotIn("ssh-ed25519", call(self.portal, "/", host=PUBLIC)[2])
        (notes / "deploy-key-val.txt").unlink()  # the VM cloned it: the note goes at once
        self.assertNotIn("ssh-ed25519", call(self.portal, "/")[2])

    def test_a_site_kept_from_the_public_name(self):
        self.write(
            self.config.read_text(encoding="utf-8").replace('home_link = "own"', 'home_link = "own"\npublic = false')
        )
        owner = call(self.portal, "/")[2]
        self.assertIn("/infra/", owner)
        self.assertIn("非公開", owner)
        visitor = call(self.portal, "/", host=PUBLIC)[2]
        self.assertNotIn("/infra/", visitor)
        self.assertEqual(visitor.count('<section class="bay ') - 1, 1)
        self.assertEqual(call(self.portal, "/infra/", host=PUBLIC)[0], 404)
        self.assertEqual(call(self.portal, "/infra/")[0], 200)

    def test_the_server_app_and_the_addresses_from_before_the_portal(self):
        self.assertEqual(call(self.portal, "/news/a/7?tr=ja")[2], "news /news /a/7 GET")
        self.assertEqual(call(self.portal, "/news")[1]["Location"], "/news/")
        status, headers, _ = call(self.portal, "/a/7?tr=ja")
        self.assertEqual((status, headers["Location"]), (302, "/news/a/7?tr=ja"))  # not kept: /memo may come later
        # A typo on the list's own address: the list's 404, not News Site's "article not found"
        status, _, page = call(self.portal, "/nope", HTTP_ACCEPT="text/html")
        self.assertEqual(status, 404)
        self.assertIn("ページが見つかりません", page)
        self.assertNotIn("no such article", page)
        self.assertIn('<li><a href="/news/">NewsBridge<span aria-hidden="true">›</span></a></li>', page)
        self.assertEqual(call(self.portal, "/relay/v1/ping", method="POST")[2], "news  /relay/v1/ping POST")
        self.assertEqual(call(self.portal, "/api/saved", method="POST")[2], "news  /api/saved POST")
        robots = call(self.portal, "/robots.txt")[2]
        self.assertEqual(
            robots,
            "User-agent: Twitterbot\nUser-agent: facebookexternalhit\nUser-agent: LinkedInBot\nUser-agent: Discordbot\nAllow: /\n\n"
            "User-agent: *\nDisallow: /search\nDisallow: /news/api/\nDisallow: /relay/\n\nSitemap: http://localhost/sitemap.xml\n",
        )
        crawler = "Mozilla/5.0 (compatible; GPTBot/1.2)"
        status, _, body = call(self.portal, "/news/api/articles", HTTP_USER_AGENT=crawler)
        self.assertEqual((status, body), (403, "Disallowed for crawlers by /robots.txt\n"), "a crawler keeps to it")
        self.assertEqual(call(self.portal, "/news/a/1", HTTP_USER_AGENT=crawler)[0], 200, "pages it may read")
        self.assertEqual(call(self.portal, "/news/api/articles", HTTP_USER_AGENT="Discordbot/2.0")[0], 200)
        self.assertEqual(call(self.portal, "/news/api/articles")[0], 200, "a person's browser is never blocked")
        seen = {}

        def site(environ, start_response):
            seen["client"] = environ.get("homepage.client")
            start_response("200 OK", [("Content-Type", "text/plain")])
            return [b""]

        portal = homepage.build([homepage.App("x", "/x", site, "X")], config=self.config)
        call(portal, "/x/p", HTTP_USER_AGENT=crawler)
        self.assertEqual(seen["client"], "crawler", "the site is told who asks")

    def test_an_app_missing_from_sites_toml_is_still_served_and_one_not_provided_is_left_out(self):
        self.write('[[site]]\nmount = "/infra"\nfolder = "Infra Game"\nname = "CoreLab"\n')
        page = call(self.portal, "/")[2]
        self.assertIn('<a href="/news/">NewsBridge</a></h2>', page)
        self.assertLess(page.index("/infra/"), page.index("/news/"))
        alone = homepage.build([], config=self.config)  # Home Page on its own: no News Site
        self.write('[[site]]\napp = "news"\n\n[[site]]\nmount = "/infra"\nfolder = "Infra Game"\nname = "CoreLab"\n')
        alone._checked = 0.0
        page = call(alone, "/")[2]
        self.assertNotIn("/news/", page)
        self.assertEqual(page.count('<section class="bay ') - 1, 1)
        self.assertEqual(call(alone, "/a/7")[0], 404)

    def test_mounts_that_would_clash_are_refused(self):
        self.write(
            '[[site]]\nmount = "/news"\nfolder = "Memo"\nname = "X"\n\n'
            '[[site]]\nmount = "/Memo"\nfolder = "Memo"\nname = "X"\n\n'
            '[[site]]\nmount = "/robots.txt"\nfolder = "Memo"\nname = "X"\n\n'
            '[[site]]\nmount = "/memo"\nfolder = "Memo"\nname = "Memo"\n\n'
            '[[site]]\nmount = "/memo"\nfolder = "Infra Game"\nname = "Again"\n'
        )
        page = call(self.portal, "/")[2]
        for number in (1, 2, 3, 5):
            self.assertIn(f"{number} 番目のサイト", page)
        self.assertIn('<a href="/memo/">Memo</a></h2>', page)
        self.assertEqual(call(self.portal, "/news/x")[2], "news /news /x GET")

    def test_a_failing_preview_never_breaks_the_index(self):
        broken = homepage.App("news", "/news", news, "NewsBridge", preview=lambda: 1 / 0)
        portal = homepage.build([broken], config=self.config)
        status, _, page = call(portal, "/")
        self.assertEqual(status, 200)
        self.assertIn('<a href="/news/">NewsBridge</a></h2>', page)
        self.assertNotIn('class="now"', page)

    def test_an_odd_preview_shows_what_it_can_and_never_breaks_the_index(self):
        odd = {
            "title": 3,
            "note": None,
            "items": [("a", "/a", "12:30"), ("b",), "c", (None, "/d"), ("e", "/e"), ("f", "/f", "x", "y")],
        }
        portal = homepage.build(
            [homepage.App("news", "/news", news, "NewsBridge", preview=lambda: odd)], config=self.config
        )
        status, _, page = call(portal, "/")
        self.assertEqual(status, 200)
        # the two well-formed items, one with a few words before it
        self.assertIn('<li><a href="/news/a"><small>12:30</small><span>a</span></a></li>', page)
        self.assertIn('<li><a href="/news/e"><span>e</span></a></li>', page)
        self.assertNotIn('href="/news/f"', page)
        self.assertIn('<p class="now-head">新着</p>', page)  # no title of its own: the usual heading
        portal = homepage.build(
            [homepage.App("news", "/news", news, "NewsBridge", preview=lambda: [1])], config=self.config
        )
        self.assertEqual(call(portal, "/")[0], 200)

    def test_addresses_with_letters_outside_ascii_or_a_percent_sign(self):
        tokyo = "東京".encode().decode("latin-1")  # WSGI: the path's bytes as latin-1 (PEP 3333)
        status, headers, _ = call(self.portal, f"/news/s/{tokyo}?lang=ko")
        self.assertEqual((status, headers["Location"]), (302, "/news/s/%E6%9D%B1%E4%BA%AC"))
        self.assertEqual(call(self.portal, "/news/s/100%?lang=ko")[1]["Location"], "/news/s/100%25")
        (self.game / "写真.js").write_text("3;", encoding="utf-8")
        status, _, body = call(self.portal, "/infra/" + "写真.js".encode().decode("latin-1"))
        self.assertEqual((status, body), (200, "3;"))
        self.assertEqual(call(self.portal, "/infra/写真.js")[0], 200)  # text already (not from a WSGI server)

    def test_one_language_for_every_site_chosen_by_the_visitor(self):
        status, headers, _ = call(self.portal, "/news/a/7?tr=ja&lang=ko")
        self.assertEqual((status, headers["Location"]), (302, "/news/a/7?tr=ja"))
        self.assertIn("lang=ko; Path=/;", headers["Set-Cookie"])
        self.assertEqual(call(self.portal, "/?lang=en-GB")[1]["Location"], "/")
        self.assertEqual(call(self.portal, "/infra/?lang=zh-TW")[1]["Location"], "/infra/")
        self.assertEqual(call(self.portal, "/?lang=fr")[0], 200)  # not one of ours: no choice
        self.assertIn("Secure", call(self.portal, "/?lang=ko", **{"wsgi.url_scheme": "https"})[1]["Set-Cookie"])
        self.write(
            self.config.read_text(encoding="utf-8").replace(
                'home_link = "own"',
                'home_link = "own"\n\n[site.ko]\nsubtitle = "인프라 운영 트레이닝 게임"',
            )
            + '\n[ko]\ntitle = "사이트 목록"\n'
        )
        status, headers, page = call(self.portal, "/", HTTP_COOKIE="lang=ko")
        self.assertIn('<html lang="ko">', page)
        self.assertIn("<h1>사이트 목록</h1>", page)
        self.assertIn("小さなサイトの入口です。", page)  # a text without a translation stays Japanese
        self.assertIn('<p class="desc">인프라 운영 트레이닝 게임</p>', page)  # no description: the subtitle
        self.assertIn("CoreLab 열기", page)
        self.assertIn('<li><a href="/changes">릴리스 노트</a></li>', page)  # the way to the release notes, below
        self.assertIn('<a href="?lang=ko" lang="ko" hreflang="ko" aria-current="true">한국어</a>', page)
        self.assertIn('<a href="?lang=en-GB" lang="en-GB" hreflang="en-GB">English</a>', page)
        self.assertIn("Cookie", headers["Vary"])
        self.assertIn("ニュースを", page)  # no [site.ko] for News: its own
        english = call(self.portal, "/", HTTP_ACCEPT_LANGUAGE="en-US,en;q=0.9,ja;q=0.5")[2]
        self.assertIn('<html lang="en-GB">', english)
        self.assertIn("Open CoreLab", english)
        self.assertIn('<li><a href="/changes">Release notes</a></li>', english)
        self.assertIn('<html lang="ja">', call(self.portal, "/", HTTP_COOKIE="lang=ja", HTTP_ACCEPT_LANGUAGE="ko")[2])

    def test_a_search_and_a_filter_outlive_a_choice_of_language(self):
        """The menu's links say the language alone (the same on every page); the browser says the page it was."""
        tokyo = quote("東京")
        for page, choice, then in (
            ("/news/search?q=AI&page=2", "/news/search?lang=ko", "/news/search?q=AI&page=2"),
            ("/val/?q=" + tokyo, "/val/?lang=ko", "/val/?q=" + tokyo),
            ("/news/s/" + tokyo + "?sort=new", "/news/s/東京?lang=ko", f"/news/s/{tokyo}?sort=new"),
            ("/y2/?side=file&lang=xx", "/y2/?lang=ko", "/y2/?side=file"),
            ("/news/search?q=AI", "/news/a/7?tr=ja&lang=ko", "/news/a/7?tr=ja"),  # its own query wins
            ("/news/search?q=AI", "/news/?lang=ko", "/news/"),  # another page's search stays there
        ):
            path = choice.encode().decode("latin-1")  # as a server passes it on
            got = call(self.portal, path, HTTP_REFERER=f"http://{H}{page}")[1]["Location"]
            self.assertEqual(got, then, choice)
        for elsewhere in ("https://other.example/news/?q=1", "http://[/news/?q=1", "", "about:blank"):
            self.assertEqual(call(self.portal, "/news/?lang=ko", HTTP_REFERER=elsewhere)[1]["Location"], "/news/")

    def test_the_browsers_languages_decide_until_the_visitor_chooses(self):
        from homepage import i18n

        cases = {
            "": "ja",
            "ja,en;q=0.8": "ja",
            "ko-KR,ko;q=0.9": "ko",
            "zh-TW,zh;q=0.9": "zh-TW",
            "zh-CN": "zh-TW",
            "en-US": "en-GB",
            "fr-FR,fr;q=0.9": "en-GB",
            "fr,ko;q=0.5,ja;q=0.8": "ja",
            "en;q=0,ko": "ko",
        }
        for header, lang in cases.items():
            self.assertEqual(i18n.from_browser(header), lang, header)
        self.assertEqual(i18n.chosen({"HTTP_COOKIE": "lang=zh-TW; other=1", "HTTP_ACCEPT_LANGUAGE": "ko"}), "zh-TW")
        self.assertEqual(i18n.chosen({"HTTP_COOKIE": "lang=xx", "HTTP_ACCEPT_LANGUAGE": "ko"}), "ko")

    def test_previews_and_the_way_back_in_the_visitors_language(self):
        seen = []
        news_app = homepage.App(
            "news",
            "/news",
            news,
            "NewsBridge",
            preview=lambda lang: seen.append(lang) or {"note": f"note-{lang}", "items": [("x", "/a/1")]},
        )
        portal = homepage.build([news_app], config=self.config)
        self.assertIn("note-zh-TW", call(portal, "/", HTTP_COOKIE="lang=zh-TW")[2])
        self.assertEqual(seen, ["zh-TW"])
        (self.game / "portal.json").write_text(
            '{"title": {"ja": "すぐ遊べるミッション", "en-GB": "Missions to play now"}, '
            '"items": [[{"ja": "初日の当番", "ko": "첫날 당번"}, "/#/play/basics-01"]]}',
            encoding="utf-8",
        )
        self.write(
            self.config.read_text(encoding="utf-8").replace(
                'home_link = "own"', 'home_link = "own"\npreview = "portal.json"'
            )
        )
        self.assertIn(
            '<p class="now-head">Missions to play now<span>Updated ',
            call(self.portal, "/", HTTP_COOKIE="lang=en-GB")[2],
        )
        korean = call(self.portal, "/", HTTP_COOKIE="lang=ko")[2]
        self.assertIn(">첫날 당번</span></a>", korean)
        self.assertIn('<p class="now-head">すぐ<wbr>遊べる<wbr>ミッション<span>업데이트 ', korean)
        self.write(
            self.config.read_text(encoding="utf-8") + '\n[[site]]\nmount = "/memo"\nfolder = "Memo"\nname = "Memo"\n'
        )
        status, headers, body = call(self.portal, "/memo/", HTTP_COOKIE="lang=en-GB")
        self.assertIn('title="Back to all sites"', body)
        self.assertIn("All sites</a>", body)
        self.assertNotEqual(headers["ETag"], call(self.portal, "/memo/")[1]["ETag"])
        self.assertIn("Cookie", headers["Vary"])

    def test_light_or_dark_is_chosen_with_the_button_and_shared_with_the_sites(self):
        status, headers, page = call(self.portal, "/")
        self.assertIn('<button type="button" class="theme" id="theme" title="ダークモード: 自動 → オフ → オン">', page)
        for words in ("ダークモード 自動", "ダークモード オフ", "ダークモード オン"):
            self.assertIn(f'<span class="words">{words}</span>', page)
        # the script that applies and saves the choice (localStorage "theme", as News Site and CoreLab) runs
        # in <head>, before the page is painted, and the CSP allows exactly it
        self.assertLess(page.index(f"<script>{homepage.THEME_SCRIPT}</script>"), page.index("<body"))
        self.assertIn('localStorage.getItem("theme")', homepage.THEME_SCRIPT)
        self.assertIn(f"script-src 'self' {homepage.THEME_HASH};", headers["Content-Security-Policy"])
        korean = call(self.portal, "/", HTTP_COOKIE="lang=ko")[2]
        self.assertIn('title="다크 모드: 자동 → 끔 → 켬"', korean)
        self.assertIn('<span class="words">다크 모드 켬</span>', korean)
        english = call(self.portal, "/", HTTP_COOKIE="lang=en-GB")[2]
        self.assertIn('<span class="words">Dark mode: auto</span>', english)
        missing = call(self.portal, "/infra/nothing.html", HTTP_ACCEPT="text/html")[2]
        self.assertIn(f"<script>{homepage.THEME_SCRIPT}</script>", missing)  # a 404 is in the chosen theme too

    def test_a_missing_page_shows_the_way_back_to_browsers(self):
        status, headers, page = call(
            self.portal, "/infra/nothing.html", HTTP_ACCEPT="text/html,*/*", HTTP_COOKIE="lang=ko"
        )
        self.assertEqual(status, 404)
        self.assertIn('<html lang="ko">', page)
        self.assertIn("페이지를 찾을 수 없습니다", page)
        self.assertIn('<a class="open" href="/infra/">CoreLab 첫 화면으로</a>', page)
        self.assertIn('href="/"><span class="arrow-back" aria-hidden="true">←</span>사이트 목록</a>', page)
        self.assertEqual(call(self.portal, "/infra/nothing.js")[2], "Not Found")  # not a browser page
        alone = homepage.build([], config=self.config)
        status, _, page = call(alone, "/nothing", HTTP_ACCEPT="text/html")
        self.assertEqual(status, 404)
        self.assertIn("<h1>ページが<wbr>見つかりません</h1>", page)
        self.assertIn("<title>ページが見つかりません</title>", page)
        self.assertNotIn("のトップへ", page)

    def test_link_previews_and_the_home_screen_icon(self):
        status, headers, page = call(self.portal, "/", host=PUBLIC, **{"wsgi.url_scheme": "https"})
        self.assertEqual(status, 200)
        image = re.search(r'<meta property="og:image" content="(https://[^"]+)">', page)
        self.assertIsNotNone(image, page)
        self.assertTrue(image.group(1).startswith(f"https://{PUBLIC}/og.png?v="))
        self.assertIn('<meta name="twitter:card" content="summary_large_image">', page)
        self.assertIn('<meta property="og:image:alt" content="サイト一覧: NewsBridge · CoreLab">', page)
        touch = re.search(r'<link rel="apple-touch-icon" href="(/apple-touch-icon\.png\?v=\w+)">', page)
        self.assertIsNotNone(touch, page)
        for address, size in ((image.group(1).split(PUBLIC)[1], (1200, 630)), (touch.group(1), (180, 180))):
            status, headers, body = call(self.portal, address, raw=True)
            self.assertEqual((status, headers["Content-Type"]), (200, "image/png"), address)
            self.assertEqual(headers["Cache-Control"], "public, max-age=31536000, immutable")
            self.assertEqual(body[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual((int.from_bytes(body[16:20]), int.from_bytes(body[20:24])), size)  # IHDR
        self.assertEqual(call(self.portal, "/apple-touch-icon.png")[1]["Cache-Control"], "public, max-age=86400")

    def test_a_folder_sites_relative_share_links_are_completed(self):
        (self.game / "og.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        (self.game / "index.html").write_text(
            '<!doctype html><title>CoreLab</title><meta property="og:url" content="./">'
            '<meta property="og:image" content="og.png"><meta property="og:title" content="CoreLab">'
            '<meta property="og:image" content="https://example.com/x.png"><body>' + "x" * 2000 + "</body>",
            encoding="utf-8",
        )
        self.write(self.config.read_text(encoding="utf-8").replace('home_link = "own"\n', ""))
        page = call(self.portal, "/infra/", host=PUBLIC, **{"wsgi.url_scheme": "https"})[2]
        self.assertIn(f'<meta property="og:url" content="https://{PUBLIC}/infra/">', page)
        self.assertIn(f'<meta property="og:image" content="https://{PUBLIC}/infra/og.png">', page)
        self.assertIn('<meta property="og:image" content="https://example.com/x.png">', page)  # full already
        self.assertIn("サイト一覧へ戻る", page)  # and the way back still comes
        status, headers, body = call(self.portal, "/infra/", raw=True, HTTP_ACCEPT_ENCODING="gzip")
        self.assertEqual((status, headers["Content-Encoding"]), (200, "gzip"))
        self.assertIn(b'content="http://localhost/infra/og.png"', gzip.decompress(body))
        self.assertNotEqual(call(self.portal, "/infra/", host=PUBLIC)[1]["ETag"], headers["ETag"].replace("-gz", ""))
        with mock.patch.object(packed, "_pages", packed.Recent(4000)):  # any *.ts.net name reaches the server
            for name in range(40):
                call(self.portal, "/infra/", host=f"n{name}.ts.net", HTTP_ACCEPT_ENCODING="gzip")
            self.assertLessEqual(packed._pages.size, 4000)

    def test_every_answer_says_what_the_browser_may_not_do(self):
        for path in ("/", "/portal.css", "/og.png", "/infra/", "/infra/js/app.js"):
            headers = call(self.portal, path)[1]
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff", path)
            self.assertEqual(headers["X-Frame-Options"], "DENY", path)
            self.assertEqual(headers["Cross-Origin-Opener-Policy"], "same-origin", path)
            self.assertIn("camera=()", headers["Permissions-Policy"], path)
            self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"], path)

    def test_this_folders_own_sites_toml_reads_cleanly(self):
        from dataclasses import replace

        portal = homepage.build([replace(NEWS, key="/news")])  # as the server loads the Python site
        problems = [p for p in portal.problems if "index.html がありません" not in p]
        self.assertEqual(problems, [])
        self.assertEqual(portal.sites[0].mount, "/news")

    def search_and_links(self, links_ko='["오늘의 요약", "목록"]') -> None:
        self.write(f"""
[[site]]
app = "news"
search = "/?q={{q}}"
search_hint = "記事を検索"
links = [["今日のまとめ", "/digest"], ["読み比べ一覧", "/stories"]]

[site.ko]
search_hint = "기사 검색"
links = {links_ko}

[[site]]
mount = "/infra"
folder = "Infra Game"
name = "CoreLab"
search = "/#/ref?q={{q}}"
public = false
""")

    def test_a_cards_search_box_goes_on_to_the_sites_own_search(self):
        self.search_and_links()
        status, headers, page = call(self.portal, "/")
        self.assertIn('<form class="find" action="/search" method="get" role="search" aria-label="', page)
        self.assertIn('<input type="hidden" name="site" value="/news">', page)
        self.assertIn('placeholder="記事を検索"', page)
        self.assertIn('placeholder="CoreLab の中を検索"', page)  # no hint: the site's name
        self.assertIn("form-action 'self'", headers["Content-Security-Policy"])  # the box may send itself
        self.assertIn('placeholder="기사 검색"', call(self.portal, "/", HTTP_COOKIE="lang=ko")[2])

        def where(query: str, **headers) -> tuple[int, str]:
            status, answer, _ = call(self.portal, "/search?" + query, **headers)
            return status, answer.get("Location", "")

        # The words, any letters, quoted for the address; a # in a Riot ID or a page's own #... both work.
        self.assertEqual(
            where("site=/news&q=%E5%8F%B0%E9%A2%A8+%E6%8E%A5%E8%BF%91"),
            (302, "/news/?q=%E5%8F%B0%E9%A2%A8%20%E6%8E%A5%E8%BF%91"),
        )
        self.assertEqual(where("site=/news&q=Name%23JP1"), (302, "/news/?q=Name%23JP1"))
        self.assertEqual(where("site=/infra&q=kubectl+get+pods"), (302, "/infra/#/ref?q=kubectl%20get%20pods"))
        self.assertEqual(where("site=/news&q=++"), (302, "/news/"))  # nothing to look for: the site's top
        self.assertEqual(where("site=/news&q=" + "a" * 500)[1], "/news/?q=" + "a" * find.CHARACTERS)
        self.assertEqual(where("site=/nowhere&q=x")[0], 404)
        self.assertEqual(where("q=x")[0], 200)  # no site: the search over every site (test_find)
        self.assertEqual(where("site=/infra&q=x", HTTP_HOST=PUBLIC)[0], 404)  # a site kept from the public
        self.assertEqual(where("site=/news&q=x", HTTP_HOST=PUBLIC), (302, "/news/?q=x"))
        self.assertIn("Disallow: /search\n", call(self.portal, "/robots.txt")[2])

    def test_a_cards_shortcuts_in_the_visitors_language(self):
        self.search_and_links()
        page = call(self.portal, "/")[2]
        row = '<li><a href="{}"><span>{}</span></a></li>'
        # With something of its own to show now, the shortcuts are one line of links under the search box
        links = '<nav class="links" aria-label="NewsBridge: よく使うページ"><ul>'
        self.assertIn(
            links + row.format("/news/digest", "今日の<wbr>まとめ") + row.format("/news/stories", "読み比べ一覧"),
            page,
        )
        korean = call(self.portal, "/", HTTP_COOKIE="lang=ko")[2]
        self.assertIn(row.format("/news/digest", "오늘의 요약"), korean)
        self.assertIn(row.format("/news/stories", "목록"), korean)
        self.assertIn("/news/digest", call(self.portal, "/", HTTP_COOKIE="lang=en-GB")[2])
        # Without, they are the bay's rows
        self.write(
            self.config.read_text(encoding="utf-8").replace(
                'app = "news"', 'mount = "/memo"\nfolder = "Memo"\nname = "Memo"'
            )
        )
        page = call(self.portal, "/")[2]
        self.assertIn('<nav class="now links-now" aria-label="Memo: よく使うページ"><ul>', page)
        self.assertIn(row.format("/memo/digest", "今日の<wbr>まとめ"), page)

    def test_the_pages_only_the_owner_has(self):
        self.search_and_links()
        own = 'bay = "paper"\nowner_links = [["翻訳の設定", "/settings"]]\n'
        text = self.config.read_text(encoding="utf-8").replace('app = "news"\n', f'app = "news"\n{own}')
        self.write(text.replace("[site.ko]\n", '[site.ko]\nowner_links = ["번역 설정"]\n'))
        name = {"SCRIPT_NAME": "/x"}
        found = self.portal.overview(name)
        self.assertEqual(found["pages"], [("NewsBridge", "/x/news/", "paper", [("翻訳の設定", "/x/news/settings")])])
        self.assertEqual([row.name for row in found["rows"]][1:], ["NewsBridge", "CoreLab"])  # hidden ones as well
        self.assertEqual((found["problems"], found["notes"]), ([], []))
        self.assertIn("disk", found["machine"])
        self.assertEqual(
            self.portal.overview({"HTTP_COOKIE": "lang=ko"})["pages"][0][3], [("번역 설정", "/news/settings")]
        )
        self.assertNotIn("/news/settings", call(self.portal, "/")[2])  # not on the list: a visitor cannot open them
        self.write(text.replace("[site.ko]\n", "[site.ko]\nowner_links = []\n"))
        problems = self.portal.overview({})["problems"]
        self.assertIn("[ko] の owner_links は、owner_links と同じ数の名前を同じ順に並べます（1 個）", problems[0])

    def notes(self, entries) -> None:
        """CoreLab's changes.json in the test's folder site, and its GitHub remote."""
        (self.game / "changes.json").write_text(json.dumps({"changes": entries}, ensure_ascii=False), encoding="utf-8")
        (self.game / ".git" / "config").write_text(
            '[remote "origin"]\n\turl = git@github.com:someone/infra-game.git\n', encoding="utf-8"
        )

    def test_recent_changes_come_from_the_sites_release_notes_newest_first(self):
        self.notes(
            [
                {
                    "day": "2099-01-02",
                    "kind": "new",
                    "pr": [8],
                    "ja": "ミッションを足しました。",
                    "en-GB": "More missions.",
                },
                {"day": "2099-01-01", "kind": "fix", "ja": "直しました。"},
            ]
        )
        page = call(self.portal, "/")[2]
        self.assertIn('<h2 id="log-head">最近の変更</h2>', page)
        self.assertIn('<time datetime="2099-01-02">1月2日</time><a href="/infra/">CoreLab</a>', page)
        self.assertLess(page.index("2099-01-02"), page.index("2099-01-01"))
        self.assertIn('<p class="log-all"><a href="/changes">すべての変更</a></p>', page)
        english = call(self.portal, "/", HTTP_COOKIE="lang=en-GB")[2]
        self.assertIn("<p>More missions.</p>", english)
        self.assertIn("2 Jan", english)
        self.assertIn("直しました。", english)  # no English line: the Japanese one

    def test_what_changed_in_the_pc_app_alone_is_no_news_on_the_web(self):
        self.notes(
            [
                {"day": "2099-01-02", "kind": "new", "app": True, "ja": "アプリの窓を直しました。"},
                {"day": "2099-01-01", "kind": "fix", "ja": "直しました。"},
            ]
        )
        page = call(self.portal, "/")[2]
        self.assertNotIn("2099-01-02", page)
        self.assertIn("2099-01-01", page)
        self.assertNotIn("アプリの窓", str(self.portal.release_lines()))  # and no notification to a browser
        every = call(self.portal, "/changes")[2]
        self.assertIn('<span class="kind kind-new">新機能</span><span class="kind kind-app">PC アプリ</span>', every)
        self.portal.desktop = True
        self.assertIn("2099-01-02", call(self.portal, "/")[2])

    def test_what_the_sites_have_now_for_the_pc_apps_list(self):
        status, headers, body = call(self.portal, "/_common/now.json", HTTP_COOKIE="lang=en-GB")
        self.assertEqual((status, headers["Content-Type"]), (200, "application/json"))
        sites = json.loads(body)["sites"]
        self.assertIn("/news", sites)
        self.assertNotIn("/infra", sites)  # a folder: the app has it itself

    def test_the_release_notes_page_lists_every_site_by_day_and_filters_one(self):
        self.notes([{"day": "2099-01-02", "kind": "new", "pr": [8, 9], "ja": "ミッションを足しました。"}])
        status, headers, page = call(self.portal, "/changes")
        self.assertEqual(status, 200)
        self.assertIn("<title>リリースノート · サイト一覧</title>", page)
        self.assertIn('<time datetime="2099-01-02">2099年1月2日</time>', page)
        self.assertIn('<span class="kind kind-new">新機能</span><a class="where" href="/infra/">CoreLab</a>', page)
        self.assertIn(
            '<a href="https://github.com/someone/infra-game/pull/8" target="_blank" rel="noopener">#8</a>', page
        )
        self.assertIn('<a href="/changes?site=/infra">CoreLab</a>', page)
        self.assertIn('<a href="/changes" aria-current="page">すべて</a>', page)
        one = call(self.portal, "/changes?site=/infra")[2]
        self.assertIn('<a href="/changes?site=/infra" aria-current="page">CoreLab</a>', one)
        self.assertNotIn('class="where"', one)  # one site: no site name on each line
        self.assertIn("<title>リリースノート · CoreLab</title>", one)
        korean = call(self.portal, "/changes", HTTP_COOKIE="lang=ko")[2]
        self.assertIn("<h1>릴리스 노트</h1>", korean)
        self.assertIn("2099년 1월 2일", korean)
        feed = call(self.portal, "/changes.atom?site=/infra")
        self.assertEqual(feed[1]["Content-Type"], "application/atom+xml")
        self.assertIn("<title>CoreLab: 新機能</title>", feed[2])
        self.assertIn('<content type="text">ミッションを足しました。</content>', feed[2])
        # A broken file is no page error: that site has no lines
        (self.game / "changes.json").write_text("{", encoding="utf-8")
        self.assertEqual(call(self.portal, "/changes")[0], 200)

    def test_commands_in_a_line_are_shown_as_code(self):
        self.notes(
            [
                {
                    "day": "2099-01-02",
                    "kind": "new",
                    "ja": "`docker ps` と `a<b` を足しました。`docker run -p 8080:80 nginx:1.29` で動きます。",
                    "ko": "`docker ps`와 `oc debug node/…`를 더했습니다.",
                }
            ]
        )
        for path in ("/", "/changes"):  # a particle stays with the command before it
            page = call(self.portal, path)[2]
            self.assertIn(
                '<code class="whole">docker ps</code>\u00a0と <code class="whole">a&lt;b</code>\u00a0を', page, path
            )
            self.assertIn("<code>docker run -p 8080:80 nginx:1.29</code>\u00a0で", page, path)  # may break at a space
            self.assertNotIn("`", page[page.index("2099-01-02") :][:600], path)
        korean = call(self.portal, "/changes", HTTP_COOKIE="lang=ko")[2]
        self.assertIn('<code class="whole">docker ps</code>와 <code class="whole">oc debug node/…</code>', korean)
        feed = call(self.portal, "/changes.atom?site=/infra")[2]
        self.assertIn('<content type="text">docker ps と a&lt;b を足しました。docker run -p ', feed)

    def test_one_busy_site_does_not_fill_the_recent_changes(self):
        self.notes([{"day": f"2099-01-0{n}", "kind": "fix", "ja": f"直した {n}。"} for n in range(9, 0, -1)])
        page = call(self.portal, "/")[2]
        log = page[page.index('<aside class="log"') : page.index("</aside>")]
        # CoreLab's lines are newer than all of the portal's own, yet the portal keeps its share; with only two
        # sources the rest is CoreLab's again
        self.assertEqual(log.count('<a href="/changes?site=/">'), homepage.CHANGES_PER_SITE)
        self.assertEqual(log.count('<a href="/infra/">CoreLab</a>'), homepage.CHANGES_SHOWN - homepage.CHANGES_PER_SITE)
        self.assertLess(log.index("2099-01-09"), log.index("2099-01-07"))  # still newest first

    def test_of_a_days_changes_the_list_shows_what_is_new_first(self):
        self.notes(
            [
                {"day": "2099-01-02", "kind": "fix", "ja": "直した所。"},
                {"day": "2099-01-02", "kind": "new", "ja": "足した物。"},
                {"day": "2099-01-01", "kind": "new", "ja": "前の日の物。"},
            ]
        )
        page = call(self.portal, "/")[2].replace("<wbr>", "")
        self.assertLess(page.index("足した物。"), page.index("直した所。"))
        self.assertLess(page.index("直した所。"), page.index("前の日の物。"))

    def test_the_index_ends_with_what_changed_lately(self):
        self.notes(
            [
                {"day": "2099-01-02", "kind": "new", "ja": "新しいミッション。", "ko": "새 미션."},
                {"day": "2099-01-01", "kind": "fix", "ja": "古い修正。"},
            ]
        )
        page = call(self.portal, "/")[2]
        log = page[page.index('<aside class="log"') : page.index("</aside>")]
        self.assertIn('<time datetime="2099-01-02">1月2日</time><a href="/infra/">CoreLab</a>', log)
        self.assertIn("新しい<wbr>ミッション。", log)
        self.assertIn('<a href="/changes">', log)
        self.assertIn("새 미션.", call(self.portal, "/", HTTP_COOKIE="lang=ko")[2])

    def test_the_page_end_has_the_release_notes_the_feed_and_the_code(self):
        self.notes([{"day": "2099-01-02", "kind": "new", "ja": "a"}])
        page = call(self.portal, "/")[2]
        self.assertIn(
            '<link rel="alternate" type="application/atom+xml" title="リリースノート" href="/changes.atom?lang=ja">',
            page,
        )
        foot = page[page.index('<footer class="foot">') :]
        self.assertIn('<li><a href="/changes">リリースノート</a></li>', foot)
        self.assertIn('<li class="web-only"><a href="/changes.atom?lang=ja">フィード（Atom）</a></li>', foot)
        self.assertIn(
            '<a class="outlink" href="https://github.com/someone/infra-game" target="_blank" rel="noopener">CoreLab</a>',
            foot,
        )

    def test_a_link_to_another_site_never_replaces_the_page(self):
        """GitHub in place of the page left a visitor (and the PC app's window) with no way back: always a new tab."""
        self.notes([{"day": "2099-01-02", "kind": "new", "pr": [8], "ja": "足しました。"}])
        seen = 0
        for path in ("/", "/changes", "/changes?site=/infra", "/status", "/app", "/survey", "/account", "/nope"):
            page = call(self.portal, path, HTTP_ACCEPT="text/html")[2]
            for link in re.findall(r'<a [^>]*href="https?://[^>]*>', page):
                if ".zip" in link:  # a download: the page stays
                    continue
                seen += 1
                self.assertIn('target="_blank"', link, path)
        self.assertGreater(seen, 2)

    def test_a_feed_is_read_in_the_language_of_its_address(self):
        # a feed reader keeps no cookie and sends no language: a redirect that sets one always ended in Japanese
        self.notes([{"day": "2099-01-02", "kind": "new", "ja": "足しました。", "ko": "추가했습니다."}])
        status, headers, feed = call(self.portal, "/changes.atom?site=/infra&lang=ko")
        self.assertEqual(status, 200)
        self.assertNotIn("Set-Cookie", headers)
        self.assertIn('xml:lang="ko"', feed)
        self.assertIn("추가했습니다.", feed)
        self.assertIn(f'<link rel="self" href="http://{H}/changes.atom?site=/infra&amp;lang=ko"/>', feed)
        self.assertIn(f"<id>http://{H}/changes?site=/infra&amp;lang=ko</id>", feed)
        japanese = call(self.portal, "/changes.atom?site=/infra")[2]
        self.assertIn(f"<id>http://{H}/changes?site=/infra</id>", japanese)  # as subscribers have had it
        page = call(self.portal, "/changes?lang=ko")
        self.assertEqual((page[0], page[1]["Location"]), (302, "/changes"))
        seen = {}

        def site(environ, start_response):
            seen.update(environ)
            start_response("200 OK", [("Content-Type", "text/calendar")])
            return [b""]

        portal = homepage.build([homepage.App("x", "/x", site, "X")], config=self.config)
        self.assertEqual(call(portal, "/x/games.ics?team=a&lang=zh-TW", HTTP_COOKIE="a=1; lang=ko; b=2")[0], 200)
        self.assertEqual((seen["HTTP_COOKIE"], seen["QUERY_STRING"]), ("a=1; b=2; lang=zh-TW", "team=a&lang=zh-TW"))

    def test_a_link_pasted_into_kakaotalk_is_previewed_in_korean(self):
        agent = "facebookexternalhit/1.1; kakaotalk-scrap/1.0; +https://devtalk.kakao.com/t/scrap/33984"
        self.assertIn('<html lang="ko">', call(self.portal, "/changes", HTTP_USER_AGENT=agent)[2])
        asked = {"HTTP_USER_AGENT": agent, "HTTP_ACCEPT_LANGUAGE": "en"}
        self.assertIn('<html lang="en-GB">', call(self.portal, "/changes", **asked)[2])
        self.assertIn('<html lang="ja">', call(self.portal, "/changes", HTTP_USER_AGENT="Twitterbot/1.0")[2])

    def test_a_tab_and_a_pasted_link_say_the_name_of_the_place(self):
        self.write(self.config.read_text(encoding="utf-8").replace("title =", 'headline = "Hangar"\ntitle =', 1))
        front = call(self.portal, "/")[2]
        self.assertIn("<title>Hangar · サイト一覧</title>", front)
        self.assertIn('<meta property="og:site_name" content="Hangar">', front)
        for address, title in (("/changes", "リリースノート"), ("/status", "稼働状況"), ("/app", "PC アプリ")):
            page = call(self.portal, address)[2]
            self.assertIn(f"<title>{title} · Hangar</title>", page)
            self.assertIn('<a class="brand" href="/">サイト一覧</a>', page)  # the way back says where it leads

    def test_the_release_notes_filter_by_kind_with_the_site_kept(self):
        self.notes(
            [
                {"day": "2099-01-03", "kind": "new", "ja": "足しました。"},
                {"day": "2099-01-02", "kind": "fix", "ja": "直しました。"},
                {"day": "2099-01-01", "kind": "fix", "ja": "また直しました。"},
            ]
        )
        page = call(self.portal, "/changes?site=/infra&kind=fix")[2]
        self.assertIn("直しました。", page)
        self.assertNotIn("足しました。", page)
        self.assertIn(
            '<a href="/changes?site=/infra&amp;kind=fix" aria-current="page">修正<span class="n">2</span></a>', page
        )
        self.assertIn('<a href="/changes?site=/infra">すべて<span class="n">3</span></a>', page)
        self.assertIn('<a href="/changes?kind=fix">すべて</a>', page)  # every site, the kind kept
        self.assertIn('href="/changes.atom?site=/infra&amp;kind=fix&amp;lang=ja"', page)
        self.assertIn(
            '<a class="outlink" href="https://github.com/someone/infra-game" target="_blank" rel="noopener">CoreLab のソースコード（GitHub）</a>',
            page,
        )
        self.assertIn("<title>CoreLab: 修正</title>", call(self.portal, "/changes.atom?site=/infra&kind=fix")[2])
        self.assertNotIn("CoreLab: 新機能", call(self.portal, "/changes.atom?site=/infra&kind=fix")[2])
        self.assertIn("この条件の変更はありません。", call(self.portal, "/changes?site=/infra&kind=better")[2])
        self.assertIn("足しました。", call(self.portal, "/changes?site=/infra&kind=nonsense")[2])  # unknown: all

    def test_the_release_notes_come_in_pages_of_whole_days(self):
        days = [f"2099-01-{day:02}" for day in range(28, 0, -1)]
        self.notes([{"day": day, "kind": kind, "ja": f"{day}{kind}"} for day in days for kind in ("new", "fix")])
        first = call(self.portal, "/changes?site=/infra")[2]
        self.assertIn("2099-01-16fix", first)  # 13 days of 2 lines: 25 lines or a little more
        self.assertNotIn("2099-01-15new", first)
        self.assertIn('href="/changes?site=/infra&amp;before=2099-01-16">これより前の変更（30 件）</a>', first)
        self.assertNotIn("いちばん新しい変更へ", first)
        self.assertIn('すべて<span class="n">56</span>', first)
        last = call(self.portal, "/changes?site=/infra&before=2099-01-03")[2]
        self.assertIn("2099-01-02new", last)
        self.assertNotIn("2099-01-03", last.partition('class="notes-days"')[2])
        self.assertIn('<a href="/changes?site=/infra">いちばん新しい変更へ</a>', last)
        self.assertNotIn("これより前の変更", last)
        self.assertIn("2099-01-28new", call(self.portal, "/changes?site=/infra&before=x")[2])  # no day: the first page
        for page in ("/changes.atom?site=/infra",):  # what the feed links to is on the first page
            for day in set(re.findall(r"#d(2099-01-\d\d)", call(self.portal, page)[2])):
                self.assertIn(f'id="d{day}"', first)

    def test_this_repositorys_release_notes_are_well_formed(self):
        from homepage import changes

        data = json.loads((Path(homepage.HOME) / "changes.json").read_text(encoding="utf-8"))
        self.assertEqual(changes.problems(data), [])
        self.assertEqual(
            changes.problems({"changes": [{"day": "x", "kind": "new", "ja": "a"}]})[:2],
            [
                "1 番目: day は 2026-11-30 の形の日付です。",
                "1 番目: ko の文がありません。",
            ],
        )

    def test_the_name_is_drawn_across_the_page_and_each_site_has_a_look(self):
        self.write(
            self.config.read_text(encoding="utf-8")
            .replace('title = "サイト一覧"', 'title = "サイト一覧"\nheadline = "Hangar"')
            .replace('home_link = "own"', 'home_link = "own"\nbay = "console"\nsearch = "/#/ref?q={q}"')
        )
        page = call(self.portal, "/")[2]
        self.assertIn('<h1 class="wordmark"><span class="words">Hangar</span><svg ', page)
        self.assertIn(">HANGAR</text></svg></h1>", page)
        self.assertIn('<a class="brand" href="#top">Hangar</a>', page)
        self.assertIn('<section class="bay paper" id="news" aria-labelledby="news-name">', page)
        self.assertIn('<section class="bay console" id="infra" aria-labelledby="infra-name">', page)
        self.assertIn(
            '<input type="hidden" name="site" value="/infra"><input type="search" name="q" placeholder="CoreLab の中を検索"',
            page,
        )
        self.write(self.config.read_text(encoding="utf-8").replace('"Hangar"', '"読む場所"'))
        self.assertIn("<h1>読む場所</h1>", call(self.portal, "/")[2])  # not in the stencil's letters: big type
        self.write('[[site]]\nmount = "/infra"\nfolder = "Infra Game"\nname = "CoreLab"\nbay = "neon"\n')
        self.assertIn("bay は plain / paper / console / arena / label のどれかです。", call(self.portal, "/")[2])

    def test_mistakes_in_search_and_shortcuts_are_explained_to_the_owner(self):
        self.search_and_links(links_ko='["하나"]')
        self.assertIn("[ko] の links は、links と同じ数の名前を同じ順に並べます（2 個）", call(self.portal, "/")[2])
        for wrong in ('search = "/?q="', 'search = "https://example.com/?q={q}"', 'search = "/a b?q={q}"'):
            self.write(f'[[site]]\nmount = "/infra"\nfolder = "Infra Game"\nname = "CoreLab"\n{wrong}\n')
            self.assertIn("search はサイトの中のアドレス", call(self.portal, "/")[2], wrong)
        for wrong in ('links = [["使い方"]]', 'links = [["使い方", "help"]]', 'links = "/help"'):
            self.write(f'[[site]]\nmount = "/infra"\nfolder = "Infra Game"\nname = "CoreLab"\n{wrong}\n')
            self.assertIn("links は", call(self.portal, "/")[2], wrong)

    def test_which_commit_of_each_site_is_live(self):
        def commit(folder: Path, sha: str) -> None:
            (folder / ".git" / "refs" / "heads").mkdir(parents=True, exist_ok=True)
            (folder / ".git" / "HEAD").write_text("ref: refs/heads/master\n", encoding="utf-8")
            (folder / ".git" / "refs" / "heads" / "master").write_text(sha + "\n", encoding="utf-8")

        commit(self.game, "a" * 40)
        status, headers, body = call(self.portal, "/version.json")
        self.assertEqual(
            (status, headers["Content-Type"], headers["Cache-Control"]), (200, "application/json", "no-store")
        )
        found = json.loads(body)
        self.assertEqual(found["versions"]["/infra"], "a" * 40)  # a folder site: as it is on disk, at once
        self.assertEqual(found["versions"]["/news"], "")  # no folder known (the server gives it)
        self.assertRegex(found["versions"]["/"], "^([0-9a-f]{40})?$")  # this repository (a clone in CI)
        self.assertTrue(found["started"].endswith("+09:00"))
        commit(self.game, "b" * 40)
        self.assertEqual(json.loads(call(self.portal, "/version.json")[2])["versions"]["/infra"], "b" * 40)
        # New Home Page code counts once the server restarted into it.
        self.portal.commit = ("c" * 40, None)
        self.portal.restart_pending = lambda: True
        self.assertEqual(json.loads(call(self.portal, "/version.json")[2])["versions"]["/"], "c" * 40)
        # The owner sees the same, with when each arrived and the machine; a visitor never sees a hidden site.
        page = call(self.portal, "/")[2]
        self.assertIn('<th scope="row">CoreLab</th><td><code>bbbbbbb</code></td>', page)
        self.assertIn("新しいコードで再起動待ち", page)
        self.write('[[site]]\nmount = "/infra"\nfolder = "Infra Game"\nname = "CoreLab"\npublic = false\n')
        self.assertNotIn("/infra", json.loads(call(self.portal, "/version.json", host=PUBLIC)[2])["versions"])
        self.assertIn("/infra", json.loads(call(self.portal, "/version.json")[2])["versions"])

    def test_the_owners_box_is_in_the_owners_language_too(self):
        page = call(self.portal, "/", HTTP_COOKIE="lang=en-GB")[2]
        self.assertIn("<h2>For the owner</h2>", page)
        self.assertIn("Visitors never see this box.", page)
        self.assertNotIn("このPC", page)

    def test_the_list_can_be_put_on_a_phones_home_screen(self):
        self.write(self.config.read_text(encoding="utf-8").replace("title =", 'headline = "Hangar"\ntitle =', 1))
        page = call(self.portal, "/")[2]
        # asked for with cookies: without them Android names the app in the default language
        self.assertIn('<link rel="manifest" href="/portal.webmanifest" crossorigin="use-credentials">', page)
        status, headers, body = call(self.portal, "/portal.webmanifest", HTTP_COOKIE="lang=zh-TW")
        self.assertEqual((status, headers["Content-Type"]), (200, "application/manifest+json"))
        self.assertIn("Cookie", headers["Vary"])
        manifest = json.loads(body)
        self.assertEqual((manifest["lang"], manifest["start_url"]), ("zh-TW", "/"))
        self.assertEqual({manifest["name"], manifest["short_name"]}, {"Hangar"})
        self.assertEqual([icon["purpose"] for icon in manifest["icons"]], ["any", "any", "maskable"])
        for icon in manifest["icons"]:
            status, headers, picture = call(self.portal, icon["src"], raw=True)
            self.assertEqual((status, headers["Content-Type"]), (200, "image/png"), icon["src"])
            self.assertEqual(headers["Cache-Control"], homepage.web.IMMUTABLE)  # asked for at its version
            width, height = int.from_bytes(picture[16:20], "big"), int.from_bytes(picture[20:24], "big")
            self.assertEqual(f"{width}x{height}", icon["sizes"], icon["src"])
        self.assertIn("manifest-src 'self'", call(self.portal, "/")[1]["Content-Security-Policy"])

    def test_the_menu_of_the_home_screen_icon_holds_the_sites_a_visitor_sees(self):
        self.write("""
[[site]]
mount = "/infra"
folder = "Infra Game"
name = "CoreLab"
subtitle = "インフラ運用トレーニングゲーム"
icon = "/apple-touch-icon.png"

[site.en-GB]
subtitle = "Infrastructure operations training game"

[[site]]
mount = "/memo"
folder = "Memo"
name = "Memo"
public = false
""")
        asked = {"HTTP_COOKIE": "lang=en-GB"}
        menu = json.loads(call(self.portal, "/portal.webmanifest", host=PUBLIC, **asked)[2])["shortcuts"]
        self.assertEqual(
            menu[0],
            {
                "name": "CoreLab",
                "description": "Infrastructure operations training game",
                "url": "/infra/",
                "icons": [{"src": "/infra/apple-touch-icon.png", "sizes": "180x180", "type": "image/png"}],
            },
        )
        self.assertEqual([item["name"] for item in menu], ["CoreLab", "NewsBridge"])
        menu = json.loads(call(self.portal, "/portal.webmanifest", **asked)[2])["shortcuts"]
        self.assertEqual([(item["name"], item["icons"]) for item in menu][1:], [("Memo", []), ("NewsBridge", [])])
        self.write(self.config.read_text(encoding="utf-8").replace("/apple-touch-icon.png", "/icon.svg"))
        self.assertIn("icon はサイトの中の PNG", call(self.portal, "/")[2])

    def test_scroll_motion_begins_readable(self):
        """A picture of the whole page (an iPhone's "Full Page" screenshot) shows what was not scrolled to yet in the
        first state of its animation: the release notes were blank in it (2026-12-26). So what is tied to the scroll
        begins out of its place or smaller, never pale, cut away or behind a shutter."""
        tied = {}
        for file in homepage.PACKAGE.rglob("*.css"):
            css = file.read_text(encoding="utf-8")
            frames = dict(re.findall(r"@keyframes ([\w-]+) \{\n(.*?)\n\}", css, re.S))
            for rule in re.findall(r"\{([^{}]*animation-timeline: (?:view|scroll)\([^{}]*)\}", css):
                for used in re.findall(r"animation: ([\w-]+)", rule):
                    tied[used] = frames[used]
        self.assertGreater(len(tied), 3)
        for name, frame in tied.items():
            self.assertNotRegex(frame, r"opacity|clip-path|visibility|filter", name)
        self.assertRegex(tied["shutter-up"], r"\A  from \{\n    transform: translateY\(-102%\);")  # open
        # a bay that is a scroll container of its own would keep the page's scroll from its shutter
        self.assertIn("overflow: clip;", (homepage.PACKAGE / "floor.css").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
