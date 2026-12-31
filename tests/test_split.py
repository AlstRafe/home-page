"""Each Python site in a process of its own (homepage/split.py): the main server's stand-in hands a request
over with everything in it, the site's process trusts the visitor/owner flags only with the shared key,
and the list gets the site's name, texts and preview. Run: python -m unittest discover -s tests"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from wsgiref.simple_server import WSGIRequestHandler, make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from homepage import ACCOUNT_KEY, OWNER_KEY, VISITOR_KEY, App, split


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


def echo(environ, start_response):
    """What the site's process saw."""
    length = int(environ.get("CONTENT_LENGTH") or 0)
    seen = {
        "method": environ["REQUEST_METHOD"],
        "path": environ.get("SCRIPT_NAME", "") + environ.get("PATH_INFO", ""),
        "query": environ.get("QUERY_STRING", ""),
        "body": environ["wsgi.input"].read(length).decode() if length else "",
        "host": environ.get("HTTP_HOST"),
        "cookie": environ.get("HTTP_COOKIE"),
        "visitor": environ.get(VISITOR_KEY),
        "owner": environ.get(OWNER_KEY),
        "account": environ[ACCOUNT_KEY]() if ACCOUNT_KEY in environ else None,
        "scheme": environ.get("wsgi.url_scheme"),
        "key": environ.get("HTTP_X_HOME_SPLIT"),
        "flags": environ.get("HTTP_X_HOME_FLAGS"),
        "through": environ.get("through"),
    }
    body = json.dumps(seen).encode()
    start_response("201 Created", [("Content-Type", "application/json"), ("X-Site", "val")])
    return [body]


class SplitTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.secret = split.key(self.folder / "split.key")
        self.app = App(
            "/val",
            "/val",
            echo,
            "VAL Tracker",
            "stats",
            disallow=("/api/",),
            preview=lambda lang: {"items": [(f"in {lang}", "/x")]},
        )

        def public(environ, start_response):  # the site's own Public: requests that came straight from Caddy
            return echo(dict(environ, through="public"), start_response)

        child = split.FromMain(public, echo, [self.app], self.secret)
        self.server = make_server("127.0.0.1", 0, child, handler_class=Quiet)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        split.write_info(self.app, self.folder / "info")
        self.remote = split.Remote("/val", self.server.server_port, None, self.secret, info_folder=self.folder / "info")

    def through_main(self, **environ):
        base = {
            "REQUEST_METHOD": "GET",
            "SCRIPT_NAME": "/val",
            "PATH_INFO": "/p/a b",
            "QUERY_STRING": "",
            "HTTP_HOST": "haruxera.duckdns.org",
            "wsgi.input": io.BytesIO(b""),
        }
        base.update(environ)
        said = {}

        def start_response(status, headers, exc_info=None):
            said["status"], said["headers"] = status, dict(headers)

        body = b"".join(self.remote(base, start_response))
        return said, json.loads(body)

    def test_parse(self):
        self.assertEqual(split.parse("/news=5001 /val=5002 bad /x=99999"), {"/news": 5001, "/val": 5002})
        self.assertEqual(split.parse(None), {})

    def test_the_key_is_made_once(self):
        self.assertEqual(split.key(self.folder / "split.key"), self.secret)
        self.assertGreater(len(self.secret), 30)

    def test_a_request_is_handed_over_whole(self):
        said, seen = self.through_main(
            REQUEST_METHOD="POST",
            QUERY_STRING="q=1",
            CONTENT_TYPE="application/x-www-form-urlencoded",
            CONTENT_LENGTH="7",
            HTTP_COOKIE="lang=ko",
            **{"wsgi.input": io.BytesIO(b"a=1&b=2"), VISITOR_KEY: True, OWNER_KEY: False},
        )
        self.assertEqual(said["status"], "201 Created")
        self.assertEqual(said["headers"]["X-Site"], "val")
        self.assertEqual(seen["method"], "POST")
        self.assertEqual(seen["path"], "/val/p/a b")
        self.assertEqual((seen["query"], seen["body"], seen["cookie"]), ("q=1", "a=1&b=2", "lang=ko"))
        self.assertEqual(seen["host"], "haruxera.duckdns.org")
        self.assertEqual((seen["visitor"], seen["owner"], seen["scheme"]), (True, False, "https"))
        self.assertIsNone(seen["key"], "the key never reaches the site")
        self.assertIsNone(seen["flags"])
        self.assertIsNone(seen["through"], "with the key: the flags the main server decided")

    def test_the_owner_signed_in_on_the_public_name(self):
        _, seen = self.through_main(**{VISITOR_KEY: False, OWNER_KEY: True})
        self.assertEqual((seen["visitor"], seen["owner"], seen["account"]), (False, True, None))

    def test_whose_account_it_is_comes_along(self):
        for owner in (False, True):
            _, seen = self.through_main(**{VISITOR_KEY: not owner, OWNER_KEY: owner, ACCOUNT_KEY: lambda: "ab12"})
            self.assertEqual((seen["visitor"], seen["owner"], seen["account"]), (not owner, owner, "ab12"))
        _, seen = self.through_main(**{VISITOR_KEY: True, OWNER_KEY: False, ACCOUNT_KEY: lambda: ""})
        self.assertEqual((seen["visitor"], seen["account"]), (True, None))

    def test_the_owners_own_names_carry_no_flags(self):
        _, seen = self.through_main(HTTP_HOST="127.0.0.1:5000")
        self.assertIsNone(seen["visitor"])
        self.assertIsNone(seen["through"])

    def test_flags_without_the_key_are_ignored(self):
        import http.client

        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        connection.request("GET", "/val/x", headers={"X-Home-Flags": "0,1", "X-Home-Split": "guess"})
        seen = json.loads(connection.getresponse().read())
        connection.close()
        self.assertEqual(seen["through"], "public", "a visitor's request through Caddy")
        self.assertIsNone(seen["flags"])
        self.assertIsNone(seen["key"])

    def test_the_list_gets_the_sites_texts_and_preview(self):
        entry = self.remote.app_entry()
        self.assertEqual((entry.name, entry.subtitle, entry.disallow), ("VAL Tracker", "stats", ("/api/",)))
        self.assertEqual(entry.preview("ko"), {"items": [["in ko", "/x"]]})
        self.assertEqual(entry.commit(), ("", None))
        before = split.listing_stamp(["/val"], self.folder / "info")
        split.write_info(App("/val", "/val", echo, "VAL", "stats"), self.folder / "info")
        self.assertNotEqual(split.listing_stamp(["/val"], self.folder / "info"), before)

    def test_the_sites_process_knows_its_picture_on_the_list(self):
        site = App("/val", "/val", echo, "VAL", preview=lambda lang: {"image": f"/art/{lang}.webp", "items": []})
        child = split.FromMain(echo, echo, [site], self.secret)
        self.assertEqual(child.preview("ko")["image"], "/art/ko.webp")
        self.assertEqual(list(child.shown.values()), ["/val/art/ko.webp"])
        site.preview = lambda lang: {}
        child.preview("ko")
        self.assertEqual(len(child.shown), 1)  # the list keeps the last one too

    def test_the_sites_process_measures_itself_for_ops(self):
        answer = json.loads(self.remote.ops("profile=1&memory=1"))
        self.assertIn("pid", answer["server"])
        self.assertGreaterEqual(answer["profile"]["samples"], 10)
        self.assertIn("gc_objects", answer["memory"])
        self.assertNotIn("diag", answer, "diag.json is the main server's answer")

    def test_ops_needs_the_key(self):
        import http.client

        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        connection.request("GET", "/_home/ops?profile=1")
        seen = json.loads(connection.getresponse().read())
        connection.close()
        self.assertEqual(seen["through"], "public", "without the key it is an ordinary address")

    def test_a_site_that_is_down_answers_503(self):
        self.server.shutdown()
        self.server.server_close()
        remote = split.Remote("/val", self.server.server_port, None, self.secret, info_folder=self.folder / "info")
        said = {}
        original = split.WAIT_SECONDS
        split.WAIT_SECONDS = 0.3
        self.addCleanup(setattr, split, "WAIT_SECONDS", original)

        def ask(**environ):
            return b"".join(
                remote(
                    {"REQUEST_METHOD": "GET", "PATH_INFO": "/val/", "wsgi.input": io.BytesIO(), **environ},
                    lambda status, headers, exc_info=None: said.update(status=status, headers=dict(headers)),
                )
            ).decode()

        body = ask()  # a script's call: two words
        self.assertEqual(said["status"], "503 Service Unavailable")
        self.assertEqual(said["headers"]["Retry-After"], "30")
        self.assertEqual(body, "Service Unavailable")
        # a browser: the page in the visitor's language (it was Japanese for everyone)
        body = ask(HTTP_ACCEPT="text/html", HTTP_COOKIE="lang=en-GB")
        self.assertIn("Restarting", body)
        self.assertIn('<html lang="en-GB">', body)
        self.assertIn("再起動中", ask(HTTP_ACCEPT="text/html", HTTP_COOKIE="lang=ja"))


if __name__ == "__main__":
    unittest.main()
