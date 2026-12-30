"""全サイト共通の部品（homepage/common.py・ogcard.py・push.py）: ページへの足し方、CSP、共有カード、設定ページ、通知。"""

from __future__ import annotations

import base64
import gzip
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from test_homepage import PUBLIC, call  # noqa: E402

import homepage  # noqa: E402
from homepage import common, notes, ogcard, push  # noqa: E402

try:
    from cryptography.hazmat.primitives.asymmetric import ec  # noqa: F401

    HAS_CRYPTO = True
except Exception:
    HAS_CRYPTO = False

PAGE = (
    "<!doctype html><html lang=ja><head><title>エージェント · VAL Tracker</title>"
    '<meta property="og:image" content="/val/static/og.png"><meta name="twitter:card" content="summary">'
    "</head><body>中身</body></html>"
)
CSP = "default-src 'none'; script-src 'sha256-abc'; style-src 'self'; img-src 'self'"


def site(body: str = PAGE, kind: str = "text/html; charset=utf-8", status: str = "200 OK", extra=()):
    def app(environ, start_response):
        data = body.encode()
        start_response(
            status,
            [("Content-Type", kind), ("Content-Length", str(len(data))), ("Content-Security-Policy", CSP), *extra],
        )
        return [data]

    return app


def page(app, path="/val/agents", **headers):
    return call(app, path, host=PUBLIC, raw=True, HTTP_SEC_FETCH_DEST="document", **headers)


class LayerTests(unittest.TestCase):
    def test_adds_the_parts_once_before_head_ends(self):
        layer = common.Layer(site())
        status, headers, body = page(layer)
        self.assertEqual(status, 200)
        text = body.decode()
        self.assertEqual(text.count("/_common/common.js"), 1)
        self.assertLess(text.index("/_common/early.js"), text.index("</head>"))
        self.assertEqual(int(headers["Content-Length"]), len(body))

        # the main server's layer gets the page from a site's process with the parts already in
        def done(environ, start_response):
            start_response("200 OK", [("Content-Type", "text/html")])
            return [body]

        _, _, twice = page(common.Layer(done))
        self.assertEqual(twice.decode().count("/_common/common.js"), 1)

    def test_the_owners_page_gets_the_parts_after_a_button_too_and_is_not_kept(self):
        layer = common.Layer(site(), keep=False)
        with mock.patch.object(ogcard, "ready", return_value=True):
            for method in ("GET", "POST"):
                text = call(layer, "/owner", method, host=PUBLIC, HTTP_SEC_FETCH_DEST="document")[2]
                self.assertEqual(text.count("/_common/common.js"), 1)
                self.assertNotIn(common.OG_PATH, text)
        self.assertEqual(len(layer._made), 0)
        others = call(common.Layer(site()), "/val/x", "POST", host=PUBLIC, HTTP_SEC_FETCH_DEST="document")[2]
        self.assertNotIn("/_common/", others)

    def test_the_search_stands_in_the_header_from_the_start(self):
        # put in by a script it moved the header's other buttons, a second or two after the page opened
        for theme in (
            '<button type="button" class="theme" id="theme" title="ダークモード">',
            '<button type="button" class="theme-toggle" id="theme-toggle">',
            '<button type="button" class="theme-btn" id="themeBtn">',
        ):
            header = f"<header><nav>一覧</nav>{theme}<svg></svg></button></header>"
            for status in ("200 OK", "404 NOT FOUND"):
                with self.subTest(theme, status=status):
                    text = page(common.Layer(site(PAGE.replace("中身", header), status=status)))[2].decode()
                    self.assertIn(f"</svg></button>{theme}", text)
                    self.assertEqual(text.count('class="common-find"'), 1)
                    again = page(common.Layer(site(text)))[2].decode()  # from a site's process, with the parts already
                    self.assertEqual(again.count('class="common-find"'), 1)
        self.assertNotIn("common-find", page(common.Layer(site()))[2].decode())  # a page without a header

    def test_csp_lets_the_parts_in(self):
        _, headers, _ = page(common.Layer(site()))
        policy = headers["Content-Security-Policy"]
        self.assertIn("script-src 'self' 'sha256-abc'", policy)
        self.assertIn("connect-src 'self'", policy)
        self.assertIn("worker-src 'self'", policy)
        self.assertEqual(common.widen("default-src 'self'"), "default-src 'self'")
        self.assertEqual(
            common.widen("default-src 'none'; connect-src 'none'"),
            "default-src 'none'; connect-src 'self'"
            + "; script-src 'self'; style-src 'self'; img-src 'self'; worker-src 'self'; manifest-src 'self'",
        )

    def test_leaves_other_answers_alone(self):
        for app, headers in (
            (site(kind="application/json"), {}),
            (site(status="304 Not Modified"), {}),
            (site(), {"HTTP_SEC_FETCH_DEST": "image"}),
            (site(extra=[("Content-Encoding", "gzip")]), {}),
        ):
            got = call(
                common.Layer(app), "/val/x", host=PUBLIC, raw=True, **{"HTTP_SEC_FETCH_DEST": "document", **headers}
            )
            self.assertNotIn(b"/_common/", got[2])

    def test_a_page_the_service_worker_asks_for_again_has_the_parts(self):
        opened = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
        for accept, parts in ((opened, True), ("text/html", False), ("*/*", False)):
            with self.subTest(accept):
                answer = call(common.Layer(site()), "/val/x", raw=True, HTTP_SEC_FETCH_DEST="empty", HTTP_ACCEPT=accept)
                self.assertEqual(common.MARK in answer[2], parts)

    def test_the_fetcher_of_a_pasted_link_gets_the_page_as_a_browser_does(self):
        # X, Discord, LINE and KakaoTalk ask for anything (*/*) and do not say that it is for a page
        for agent, parts in (
            ("Twitterbot/1.0", True),
            ("Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)", True),
            ("facebookexternalhit/1.1;line-poker/1.0", True),
            ("facebookexternalhit/1.1; kakaotalk-scrap/1.0; +https://devtalk.kakao.com/t/scrap/33984", True),
            ("curl/8.5.0", False),
            ("Mozilla/5.0 (compatible; GPTBot/1.2)", False),
        ):
            with self.subTest(agent):
                answer = call(common.Layer(site()), "/val/x", raw=True, HTTP_ACCEPT="*/*", HTTP_USER_AGENT=agent)
                self.assertEqual(common.MARK in answer[2], parts)

    def test_what_a_pasted_link_shows_is_complete(self):
        bare = (
            "<!doctype html><html><head><title>リリースノート · A &amp; B</title>"
            '<meta name="description" content="変わったこと &amp; 日付"></head><body>中身</body></html>'
        )
        text = page(common.Layer(site(bare)), "/changes?site=/val&kind=fix")[2].decode()
        for tag in (
            '<meta property="og:type" content="website">',
            '<meta property="og:title" content="リリースノート · A &amp; B">',
            '<meta property="og:description" content="変わったこと &amp; 日付">',
            f'<meta property="og:url" content="http://{PUBLIC}/changes?site=/val&amp;kind=fix">',
            '<meta property="og:site_name" content="A &amp; B">',
        ):
            self.assertEqual(text[: text.index("</head>")].count(tag), 1, tag)
        # what the page says itself stays, once
        said = PAGE.replace("</head>", '<meta property="og:title" content="自分の題名"></head>')
        text = page(common.Layer(site(said)))[2].decode()
        self.assertEqual(text.count('property="og:title"'), 1)
        self.assertIn('content="自分の題名"', text)
        # the same page at another address is not the one kept for the first
        layer = common.Layer(site(bare))
        for query in ("?site=/val", "?site=/news", ""):
            self.assertIn(f'content="http://{PUBLIC}/changes{query}"', page(layer, f"/changes{query}")[2].decode())

    def test_the_etag_is_that_of_the_page_with_the_parts(self):
        asked = {}

        def app(environ, start_response):
            asked.update(environ)
            start_response("200 OK", [("Content-Type", "text/html"), ("ETag", 'W/"own"'), ("Last-Modified", "x")])
            return [PAGE.encode()]

        layer = common.Layer(app)
        _, headers, _ = page(layer)
        tag = headers["ETag"]
        self.assertNotIn("own", tag)
        self.assertNotIn("Last-Modified", headers)
        # the page a script fetched before, without the parts, is not the one to show
        self.assertEqual(page(layer, HTTP_IF_NONE_MATCH='W/"own"', HTTP_IF_MODIFIED_SINCE="x")[0], 200)
        self.assertNotIn("HTTP_IF_NONE_MATCH", asked)
        self.assertNotIn("HTTP_IF_MODIFIED_SINCE", asked)
        status, headers, body = page(layer, HTTP_IF_NONE_MATCH=tag)
        self.assertEqual((status, body, headers["ETag"]), (304, b"", tag))
        self.assertNotIn("Content-Length", headers)
        with mock.patch.object(common, "tags", lambda: "<script src=/_common/common.js?v=new></script>"):
            self.assertEqual(page(layer, HTTP_IF_NONE_MATCH=tag)[0], 200)  # new parts, the same page of the site

    def test_a_missing_page_gets_the_parts_and_a_mark(self):
        status, headers, body = page(common.Layer(site(status="404 NOT FOUND")), path="/val/nope")
        text = body.decode()
        self.assertEqual(status, 404)
        self.assertIn('<meta name="common-error" content="404">', text)  # not kept in "recently viewed"
        self.assertEqual(text.count("/_common/common.js"), 1)
        self.assertIn("script-src 'self' 'sha256-abc'", headers["Content-Security-Policy"])
        self.assertIn('content="/val/static/og.png"', text)  # no card of a page that is not there
        self.assertNotIn("common-error", page(common.Layer(site()))[2].decode())

    def test_compresses_when_the_browser_takes_it(self):
        big = PAGE.replace("中身", "中身" * 2000)
        _, headers, body = page(common.Layer(site(big)), HTTP_ACCEPT_ENCODING="gzip")
        self.assertEqual(headers.get("Content-Encoding"), "gzip")
        self.assertIn(b"/_common/common.js", gzip.decompress(body))

    def test_serves_its_files(self):
        layer = common.Layer(site())
        for path in common.FILES:
            status, headers, body = call(layer, path, raw=True)
            self.assertEqual(status, 200, path)
            self.assertTrue(body)
        _, headers, _ = call(layer, "/sw.js", raw=True)
        self.assertEqual(headers["Service-Worker-Allowed"], "/")
        self.assertEqual(headers["Cache-Control"], "no-cache")  # a new worker must be found at once
        current = common.asset("common.js").partition("?")[2]
        _, headers, _ = call(layer, "/_common/common.js?" + current, raw=True)
        self.assertIn("immutable", headers["Cache-Control"])


#: The shared service worker, newly installed on a device that has the pages of NewsBridge's own worker too.
NEW_WORKER = """
  const names = new Set(["pages", "assets-0", "assets-1", "nb-kept", "nb-pages", "nb-shell"]), on = {};
  globalThis.caches = { keys: async () => [...names], delete: async (name) => names.delete(name) };
  globalThis.self = { addEventListener: (name, act) => (on[name] = act), registration: {}, clients: { claim() {} } };
  require(process.argv[1]);
  on.activate({ waitUntil: (work) => work.then(() => console.log(JSON.stringify([...names]))) });
"""


class WorkerTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node がない")
    def test_a_new_worker_leaves_what_a_site_keeps_on_the_device(self):
        """The caches of an address are one store for all its workers: NewsBridge keeps its saved articles there."""
        run = ["node", "-e", NEW_WORKER, str(ROOT / "homepage" / "common" / "sw.js")]
        left = json.loads(subprocess.run(run, capture_output=True, text=True, check=True).stdout)
        self.assertEqual(left, ["pages", "assets-1", "nb-kept", "nb-pages", "nb-shell"])


@unittest.skipUnless(ogcard.ready(), "Pillow か CJK フォントが無い")
class CardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        patches = [
            mock.patch.object(ogcard, "CACHE", self.tmp / "og"),
            mock.patch.object(ogcard, "KEY", self.tmp / "common.key"),
            mock.patch.object(ogcard, "FOLDER", self.tmp),
            mock.patch.object(ogcard, "_key", None),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_page_gets_a_card_of_its_title(self):
        layer = common.Layer(site())
        _, _, body = page(layer)
        text = body.decode()
        self.assertIn('content="summary_large_image"', text)
        self.assertEqual(text.count('property="og:image"'), 1)
        url = text.split('property="og:image" content="')[1].split('"')[0].replace("&amp;", "&")
        self.assertTrue(url.startswith(f"http://{PUBLIC}/_common/og.png?"))  # https behind Caddy (server.Public)
        target = url.removeprefix(f"http://{PUBLIC}")
        status, headers, png = call(layer, target, host=PUBLIC, raw=True)
        self.assertEqual((status, headers["Content-Type"]), (200, "image/png"))
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(call(layer, target.replace("k=", "k=0"), host=PUBLIC)[0], 404)  # a signature that fails
        self.assertEqual(call(layer, target, host="evil.example")[0], 404)  # another name on the picture

    def test_each_site_has_its_own_face(self):
        self.assertEqual(
            [ogcard.face_of(path) for path in ("/news/a/1", "/val/agents", "/survey", "/changes", "/newsy/x", "/")],
            ["/news", "/val", "/survey", "", "", ""],
        )
        drawn = {face: ogcard.render("リリースノート", "NewsBridge", "example.com", face) for face in ogcard.FACES}
        self.assertEqual(len(set(drawn.values())), len(ogcard.FACES))
        signature = ogcard.sign("a", "b", "h", "/news")
        self.assertIsNotNone(ogcard.card("a", "b", "h", signature, "/news"))
        self.assertIsNone(ogcard.card("a", "b", "h", signature, "/val"))  # the face is signed as well
        self.assertIsNone(ogcard.card("a", "b", "h", ogcard.sign("a", "b", "h", "/x"), "/x"))

    def test_a_site_top_keeps_its_own_picture(self):
        _, _, body = page(common.Layer(site()), path="/val/")
        self.assertIn(b'content="/val/static/og.png"', body)

    def test_an_article_keeps_its_own_photo(self):
        photo = '<meta property="og:image" content="https://x.example/news/media/a/1.webp">'
        article = PAGE.replace('<meta property="og:image" content="/val/static/og.png">', photo)
        self.assertIn(photo, page(common.Layer(site(article)), path="/news/a/1")[2].decode())
        for general in ("/val/static/og.png?v=04920f7afb", "https://x.example/news/static/icon-512.png"):
            with self.subTest(general):
                same = PAGE.replace("/val/static/og.png", general)
                text = page(common.Layer(site(same)), path="/news/map")[2].decode()
                self.assertNotIn(general, text)
                self.assertEqual(text.count('property="og:image"'), 1)

    def test_title_and_site_name(self):
        self.assertEqual(ogcard.split_title("エージェント · VAL Tracker"), ("エージェント", "VAL Tracker"))
        self.assertEqual(
            ogcard.split_title("CoreLab | インフラ運用トレーニングゲーム"),
            ("CoreLab", "インフラ運用トレーニングゲーム"),
        )
        self.assertEqual(ogcard.split_title("NewsBridge"), ("NewsBridge", ""))
        # the last separator is the site's, whatever stands in the title itself
        self.assertEqual(ogcard.split_title("Sage - what's new · VAL Tracker"), ("Sage - what's new", "VAL Tracker"))
        self.assertEqual(ogcard.split_title("停戦協議｜読み比べ | NewsBridge"), ("停戦協議", "NewsBridge · 読み比べ"))
        long = "A headline - and what follows the dash is no name of a site"
        self.assertEqual(ogcard.split_title(long), (long, ""))

    def test_long_titles_wrap_between_phrases(self):
        from PIL import ImageFont

        font = ImageFont.truetype(ogcard.fonts()[0], 64)
        rows = ogcard.wrap(
            "Kubernetes の Pod が CrashLoopBackOff を繰り返すとき、ログ・イベントのどこから見ればよいか", font, 1024, 3
        )
        self.assertLessEqual(len(rows), 3)
        self.assertTrue(all(font.getlength(row) <= 1024 + 64 for row in rows))
        self.assertFalse(any(row.startswith(("、", "。", "）")) for row in rows))
        many = ogcard.wrap("あ" * 400, font, 1024, 3)
        self.assertEqual(len(many), 3)
        self.assertTrue(many[-1].endswith("…"))


class PortalPartsTests(unittest.TestCase):
    def setUp(self):
        self.portal = homepage.build(visitor_hosts=lambda host: host == PUBLIC)

    def test_sites_for_the_search(self):
        status, _, body = call(self.portal, "/_common/sites.json", host=PUBLIC)
        self.assertEqual(status, 200)
        data = json.loads(body)
        mounts = [item["mount"] for item in data["sites"]]
        self.assertEqual(len(mounts), len(set(mounts)))
        for item in data["sites"]:
            self.assertTrue(item["name"])
            for _, path in item["links"]:
                self.assertTrue(path.startswith(item["mount"] + "/"), path)
        words = {path: words for _, path, words in data["pages"]}  # 画面には出ない、探すためのほかの言葉
        self.assertIn("文字サイズ", words["/settings"])
        self.assertTrue(all(item["called"] for item in data["sites"]))

    def test_settings_page(self):
        status, _, body = call(self.portal, "/settings", host=PUBLIC)
        self.assertEqual(status, 200)
        for part in ('name="text-size"', 'name="theme"', 'id="common-recent"', 'id="common-offline-clear"'):
            self.assertIn(part, body)
        self.assertIn('id="common-settings"', body)

    def test_the_owner_addresses_stay_out_of_reach_of_sites(self):
        for path in ("/settings", "/push/key", "/_common/sites.json"):
            self.assertIn(path, homepage.OWN)


@unittest.skipUnless(HAS_CRYPTO, "cryptography が無い")
class PushTests(unittest.TestCase):
    ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for name, value in (
            ("FOLDER", self.tmp),
            ("VAPID", self.tmp / "vapid.pem"),
            ("SUBSCRIPTIONS", self.tmp / "subs.json"),
            ("SEEN", self.tmp / "seen.json"),
        ):
            patch = mock.patch.object(push, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        from cryptography.hazmat.primitives.asymmetric import ec

        self.browser = ec.generate_private_key(ec.SECP256R1())
        self.auth = b"0123456789abcdef"
        self.keys = {
            "p256dh": push._b64(push._point(self.browser.public_key())),
            "auth": push._b64(self.auth),
        }
        self.portal = homepage.build(visitor_hosts=lambda host: host == PUBLIC)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def decrypt(self, body: bytes) -> bytes:
        """The browser's side of RFC 8291."""
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF

        salt, size, server = body[:16], body[20], body[21 : 21 + body[20]]
        sealed = body[21 + size :]
        shared = self.browser.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), server))
        mine = push._point(self.browser.public_key())
        ikm = HKDF(hashes.SHA256(), 32, self.auth, b"WebPush: info\0" + mine + server).derive(shared)
        cek = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\0").derive(ikm)
        nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\0").derive(ikm)
        plain = AESGCM(cek).decrypt(nonce, sealed, None)
        self.assertEqual(plain[-1:], b"\x02")
        return plain[:-1]

    def test_the_message_is_what_the_browser_can_read(self):
        sealed = push.encrypt(b'{"title":"x"}', self.keys["p256dh"], self.keys["auth"])
        self.assertEqual(self.decrypt(sealed), b'{"title":"x"}')

    def test_vapid_token_is_signed_by_the_public_key(self):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

        header = push._vapid_header(self.ENDPOINT)
        token = header.split("t=")[1].split(",")[0]
        head, body, signature = token.split(".")
        claims = json.loads(push._unb64(body))
        self.assertEqual(claims["aud"], "https://fcm.googleapis.com")
        raw = push._unb64(signature)
        key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push._unb64(push.public_key()))
        key.verify(
            encode_dss_signature(int.from_bytes(raw[:32]), int.from_bytes(raw[32:])),
            f"{head}.{body}".encode(),
            ec.ECDSA(hashes.SHA256()),
        )

    def subscribe(self, endpoint=ENDPOINT, sites=("/",), **headers):  # "/": the list itself, always there
        body = json.dumps(
            {"subscription": {"endpoint": endpoint, "keys": self.keys}, "sites": list(sites), "lang": "ko"}
        )
        return call(
            self.portal,
            "/push/subscribe",
            method="POST",
            host=PUBLIC,
            CONTENT_TYPE="application/json",
            CONTENT_LENGTH=str(len(body)),
            **{"wsgi.input": io.BytesIO(body.encode()), "HTTP_SEC_FETCH_SITE": "same-origin", **headers},
        )

    def test_subscribing(self):
        self.assertEqual(call(self.portal, "/push/key", host=PUBLIC)[0], 200)
        self.assertEqual(self.subscribe()[0], 200)
        self.assertEqual(push.subscriptions()[self.ENDPOINT]["sites"], ["/"])
        self.assertEqual(push.subscriptions()[self.ENDPOINT]["lang"], "ko")
        # not to any server: only the browsers' push services
        for endpoint in (
            "https://evil.example/x",
            "http://fcm.googleapis.com/x",
            "https://fcm.googleapis.com.evil.example/",
        ):
            self.assertEqual(self.subscribe(endpoint=endpoint)[0], 400, endpoint)
        self.assertEqual(self.subscribe(sites=("/nope",))[0], 400)
        self.assertEqual(self.subscribe(HTTP_SEC_FETCH_SITE="cross-site")[0], 400)
        self.assertEqual(call(self.portal, "/push/subscribe", host=PUBLIC)[0], 405)

    def test_new_release_note_lines_reach_who_chose_that_site(self):
        self.assertEqual(self.subscribe()[0], 200)
        val = notes.Source("/", lambda lang: "Hangar", None)
        line = {
            "day": date(2026, 12, 17),
            "kind": "new",
            "pr": [1],
            "texts": {"ja": "足しました", "ko": "추가했습니다"},
            "source": val,
        }
        self.assertEqual(push.news([line]), {})  # the first look only remembers
        newer = dict(line, texts={"ja": "`ls` を直しました", "ko": "`ls`를 고쳤습니다"})
        fresh = push.news([line, newer])
        self.assertEqual(list(fresh), ["/"])
        sent = []
        self.assertEqual(push.announce(fresh, lambda endpoint, entry, message: sent.append(message) or 201), 1)
        self.assertEqual(sent[0]["body"], "ls를 고쳤습니다")
        self.assertEqual(sent[0]["url"], "/changes")
        self.assertEqual(push.news([line, newer]), {})
        # a device that is gone (410) is forgotten
        push.announce(fresh, lambda *args: 410)
        self.assertEqual(push.subscriptions(), {})

    def test_sending_posts_an_encrypted_body(self):
        self.assertEqual(self.subscribe()[0], 200)
        seen = {}

        class Answer:
            status = 201

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def opener(request, timeout):
            seen["request"] = request
            return Answer()

        entry = push.subscriptions()[self.ENDPOINT]
        self.assertEqual(push.send(self.ENDPOINT, entry, {"title": "テスト"}, opener=opener), 201)
        request = seen["request"]
        self.assertEqual(request.get_header("Content-encoding"), "aes128gcm")
        self.assertTrue(request.get_header("Authorization").startswith("vapid t="))
        self.assertEqual(json.loads(self.decrypt(request.data)), {"title": "テスト"})


class KeyTests(unittest.TestCase):
    def test_base64url(self):
        self.assertEqual(push._unb64(push._b64(b"\xff\xfe")), b"\xff\xfe")
        self.assertNotIn("=", push._b64(base64.b64decode("AAAA")))


if __name__ == "__main__":
    unittest.main()
