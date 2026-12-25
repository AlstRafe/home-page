"""A site's pictures sent again from memory (homepage/pictures.py).
Run: python -m unittest discover -s tests"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from test_homepage import call

from homepage import App, build, pictures


class PicturesTests(unittest.TestCase):
    def setUp(self):
        self.asked: list[str] = []
        self.headers = {
            "Content-Type": "image/webp",
            "Cache-Control": "public, max-age=2592000",
            "ETag": '"a1"',
            "Expires": "Sun, 24 Jan 2027 06:50:12 GMT",
            "X-Content-Type-Options": "nosniff",
        }
        self.status, self.body = "200 OK", b"RIFF" + b"x" * 5000
        self.portal = build([App("/shop", "/shop", self.shop, "Shop")])
        self.portal.pictures = pictures.Pictures()

    def shop(self, environ, start_response):
        self.asked.append(environ["PATH_INFO"])
        start_response(self.status, [*self.headers.items(), ("Content-Length", str(len(self.body)))])
        return iter([self.body[:100], self.body[100:]])

    def get(self, path: str = "/shop/a.webp", **environ):
        return call(self.portal, path, raw=True, **environ)

    def test_a_picture_is_asked_of_its_site_once(self):
        first, again = self.get(), self.get()
        self.assertEqual(self.asked, ["/a.webp"])
        self.assertEqual((first[0], first[2]), (200, self.body))
        self.assertEqual((again[0], again[2]), (200, self.body))
        self.assertEqual(again[1]["X-Content-Type-Options"], "nosniff")
        self.assertEqual(again[1]["Content-Length"], str(len(self.body)))
        self.assertNotIn("Expires", again[1])  # it was counted from the first answer
        self.get("/shop/b.webp")
        self.assertEqual(self.asked, ["/a.webp", "/b.webp"])

    def test_a_browser_that_has_it_is_told_so(self):
        self.get()
        status, headers, body = self.get(HTTP_IF_NONE_MATCH='"a1"')
        self.assertEqual((status, body), (304, b""))
        self.assertEqual(headers["ETag"], '"a1"')
        self.assertNotIn("Content-Length", headers)
        self.assertEqual(self.get(HTTP_IF_NONE_MATCH='"other"')[0], 200)
        self.assertEqual(len(self.asked), 1)

    def test_what_is_not_the_same_for_everybody_or_may_change_is_asked_again(self):
        for name, value in (
            ("Cache-Control", "private, max-age=2592000"),
            ("Cache-Control", "public, max-age=60"),  # VAL Tracker's original, until the small one is made
            ("Cache-Control", "no-store"),
            ("Content-Type", "text/html"),
            ("Set-Cookie", "a=b"),
            ("Vary", "Cookie"),
            ("Content-Encoding", "gzip"),
        ):
            with self.subTest(name=name, value=value), mock.patch.dict(self.headers, {name: value}):
                self.asked.clear()
                self.assertEqual(self.get(f"/shop/{value}")[2], self.body)
                self.get(f"/shop/{value}")
                self.assertEqual(len(self.asked), 2)
        self.asked.clear()
        self.status = "404 Not Found"
        self.get("/shop/none.webp")
        self.get("/shop/none.webp")
        self.status = "200 OK"
        self.get("/shop/part.webp", HTTP_RANGE="bytes=0-9")
        self.get("/shop/part.webp")
        self.assertEqual(len(self.asked), 4)
        self.body = b"x" * (pictures.LARGEST + 1)
        self.get("/shop/large.webp")
        self.get("/shop/large.webp")
        self.assertEqual(len(self.asked), 6)

    def test_after_a_while_the_site_is_asked_again(self):
        self.get()
        with mock.patch.object(pictures.time, "monotonic", return_value=pictures.time.monotonic() + pictures.SECONDS):
            self.get()
        self.assertEqual(len(self.asked), 2)

    def test_crawlers_are_still_held_to_robots_txt(self):
        self.portal.disallow["/shop"] = ["/shop/"]
        self.assertEqual(self.get()[0], 200)
        self.assertEqual(self.get(HTTP_USER_AGENT="Mozilla/5.0 (compatible; GPTBot/1.2)")[0], 403)

    def test_only_the_server_keeps_them(self):
        self.portal.pictures = None
        self.get()
        self.get()
        self.assertEqual(len(self.asked), 2)


if __name__ == "__main__":
    unittest.main()
