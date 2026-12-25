"""Crawlers keep to robots.txt (homepage/crawlers.py): who counts as one, how rules match, and the 403.
Run: python -m unittest discover -s tests"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from homepage import crawlers

GOOGLE = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
GPT = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.2; +https://openai.com/gptbot)"
DISCORD = "Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)"
CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0 Safari/537.36"
RULES = ["/val/m/", "/val/p/*/part", "/val/p/*?", "/val/crosshair?", "/val/end$"]


class CrawlerTests(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(crawlers.kind(GOOGLE), "crawler")
        self.assertEqual(crawlers.kind(GPT), "crawler")
        self.assertEqual(crawlers.kind("Mozilla/5.0 (compatible; AhrefsBot/7.0)"), "crawler")
        self.assertEqual(crawlers.kind(DISCORD), "preview")
        self.assertEqual(crawlers.kind("facebookexternalhit/1.1"), "preview")
        self.assertEqual(crawlers.kind("kakaotalk-scrap/1.0"), "preview")
        self.assertEqual(crawlers.kind("Mozilla/5.0 (compatible; SummalyBot/5.2.0)"), "preview")  # Misskey
        for name in crawlers.POLITE:
            self.assertEqual(crawlers.kind(f"{name}/1.0"), "preview", name)
        self.assertEqual(crawlers.kind(CHROME), "person")
        self.assertEqual(crawlers.kind("curl/8.5.0"), "script")
        self.assertEqual(crawlers.kind("sites-warmup"), "script")  # the server's own, and no visitor who waits
        self.assertEqual(crawlers.kind(""), "script")
        self.assertEqual(crawlers.kind("Mozilla/5.0 (iPhone) Mobile/15E148 Line/14.0"), "preview")

    def test_rules_match_as_robots_txt_says(self):
        self.assertTrue(crawlers.disallowed("/val/m/abc", RULES))
        self.assertTrue(crawlers.disallowed("/val/p/name-tag/part", RULES))
        self.assertTrue(crawlers.disallowed("/val/p/name-tag?q=1", RULES))
        self.assertTrue(crawlers.disallowed("/val/crosshair?code=0", RULES))
        self.assertTrue(crawlers.disallowed("/val/end", RULES))
        self.assertFalse(crawlers.disallowed("/val/end/more", RULES))
        self.assertFalse(crawlers.disallowed("/val/p/name-tag", RULES))
        self.assertFalse(crawlers.disallowed("/val/crosshair", RULES))
        self.assertFalse(crawlers.disallowed("/val/x.m/", RULES), "a dot is no wildcard")

    def test_only_crawlers_are_blocked(self):
        environ = {"SCRIPT_NAME": "", "PATH_INFO": "/val/m/abc", "QUERY_STRING": ""}
        self.assertTrue(crawlers.blocked(dict(environ, HTTP_USER_AGENT=GPT), RULES))
        for agent in (DISCORD, CHROME, "curl/8", ""):
            self.assertFalse(crawlers.blocked(dict(environ, HTTP_USER_AGENT=agent), RULES), agent)
        self.assertFalse(crawlers.blocked(dict(environ, HTTP_USER_AGENT=GPT), []))
        self.assertTrue(
            crawlers.blocked(dict(environ, PATH_INFO="/m/abc", SCRIPT_NAME="/val", HTTP_USER_AGENT=GPT), RULES)
        )


if __name__ == "__main__":
    unittest.main()
