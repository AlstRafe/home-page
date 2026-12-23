"""robots.txt and /sitemap.xml agree: every listed address answers 200, crawlers may read it, robots.txt names
the sitemap, and nothing robots.txt disallows is listed (homepage: Portal.robots, Portal.sitemap)."""

from __future__ import annotations

import sys
import tempfile
import unittest
import urllib.robotparser
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_homepage import PUBLIC, call

import homepage

ROOT = Path(__file__).resolve().parents[1]


class SitemapTests(unittest.TestCase):
    def setUp(self):
        self.portal = homepage.build([], allowed_hosts=lambda host: True, config=ROOT / "sites.toml")

    def test_robots_names_the_sitemap_and_every_listed_page_may_be_read_and_answers(self):
        status, headers, robots = call(self.portal, "/robots.txt", host=PUBLIC, **{homepage.VISITOR_KEY: True})
        self.assertEqual(status, 200)
        lines = robots.splitlines()
        sitemaps = [line.split(":", 1)[1].strip() for line in lines if line.startswith("Sitemap:")]
        self.assertEqual(sitemaps, [f"http://{PUBLIC}/sitemap.xml"])
        parser = urllib.robotparser.RobotFileParser()
        parser.parse(lines)
        for line in lines:  # each rule is a path, nothing else
            if line.startswith(("Allow:", "Disallow:")):
                self.assertTrue(line.split(":", 1)[1].strip().startswith("/"), line)
        status, headers, body = call(self.portal, "/sitemap.xml", host=PUBLIC, **{homepage.VISITOR_KEY: True})
        self.assertEqual((status, headers["Content-Type"]), (200, "application/xml"))
        tree = ET.fromstring(body.encode())
        namespace = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
        self.assertEqual(tree.tag, f"{namespace}urlset")
        urls = [node.text for node in tree.iter(f"{namespace}loc")]
        self.assertIn(f"http://{PUBLIC}/", urls)
        self.assertEqual(len(urls), len(set(urls)))
        for url in urls:
            self.assertTrue(parser.can_fetch("Googlebot", url), f"{url} is disallowed by robots.txt")
            self.assertTrue(url.startswith(f"http://{PUBLIC}/"), url)
        for url in urls:  # the portal's own pages answer here (the sites' own fronts are their repositories' tests)
            path = url.removeprefix(f"http://{PUBLIC}")
            if path in ("/", "/survey", "/changes", "/status", "/app"):
                self.assertEqual(call(self.portal, path, host=PUBLIC, **{homepage.VISITOR_KEY: True})[0], 200, path)


class SimilarTests(unittest.TestCase):
    def test_a_typo_gets_the_addresses_it_looks_like(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "lab").mkdir()
        (folder / "lab" / "index.html").write_text("<!doctype html><title>x</title>", encoding="utf-8")
        config = folder / "sites.toml"
        config.write_text('[[site]]\nmount = "/infra"\nname = "CoreLab"\nfolder = "lab"\n', encoding="utf-8")
        portal = homepage.build([], allowed_hosts=lambda host: True, config=config)
        page = call(portal, "/inffra/learn", HTTP_ACCEPT="text/html", HTTP_ACCEPT_LANGUAGE="en-GB")[2]
        self.assertIn("Did you mean", page)
        self.assertIn('href="/infra/learn"', page)
        page = call(portal, "/chnages", HTTP_ACCEPT="text/html")[2]
        self.assertIn('href="/changes"', page)
        self.assertNotIn("もしかして", call(portal, "/zzzzzz", HTTP_ACCEPT="text/html")[2])


if __name__ == "__main__":
    unittest.main()
