"""Every HTML answer of the portal passes the security header audit (deploy/headers.py), as a visitor gets it
under the public name (homepage.server.Public adds HSTS); deploy/livecheck.py runs the same audit live."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy"))
import headers as audit
from test_homepage import call

import homepage
from homepage import server
from homepage.owner import Owner

PUBLIC = "sites.duckdns.org"


class HeaderAuditTests(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "lab").mkdir()
        (folder / "lab" / "index.html").write_text("<!doctype html><title>x</title><h1>x</h1>", encoding="utf-8")
        config = folder / "sites.toml"
        config.write_text('[[site]]\nmount = "/infra"\nname = "CoreLab"\nfolder = "lab"\n', encoding="utf-8")
        portal = homepage.build([], allowed_hosts=lambda host: True, config=config)
        self.app = server.Public(portal, server.Hosts(["haruxera"], [PUBLIC]).visitor, owner=Owner(folder / "o.json"))

    def test_every_page_passes(self):
        for path in ("/", "/changes", "/status", "/app", "/owner", "/nowhere", "/offline.html", "/infra/"):
            status, headers, _ = call(self.app, path, host=PUBLIC, HTTP_ACCEPT="text/html")
            self.assertIn(status, (200, 404), path)
            self.assertEqual(audit.problems(headers), [], path)

    def test_the_audit_catches_loose_policies(self):
        good = {
            "Strict-Transport-Security": "max-age=31536000",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "same-origin",
            "Content-Security-Policy": "default-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        }
        self.assertEqual(audit.problems(good), [])
        loose = dict(good, **{"Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-eval' *"})
        found = audit.problems(dict(loose, Server="waitress/3.0"))
        self.assertTrue(any("'unsafe-eval'" in item for item in found))
        self.assertTrue(any("frame-ancestors" in item for item in found))
        self.assertTrue(any("Server" in item for item in found))
        self.assertTrue(audit.problems(dict(good, **{"Strict-Transport-Security": "max-age=60"})))


if __name__ == "__main__":
    unittest.main()
