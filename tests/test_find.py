"""全サイト横断の検索（homepage/find.py）: 答えの集め方と順番、フォルダのサイトの一覧、検索のページと Ctrl+K の中身、
404 の欄。実行: python -m unittest discover -s tests"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from test_homepage import NEWS, PUBLIC, H, call  # noqa: E402

import homepage  # noqa: E402
from homepage import common, find, i18n, split  # noqa: E402

LISTED = [
    {
        "t": {"ja": "ディスクがいっぱい", "ko": "디스크가 가득 참"},
        "p": "/#/m/1",
        "n": {"ja": "ミッション"},
        "k": "df du",
    },
    {"t": "df", "p": "/#/ref/df", "n": "ディスクの空き"},
    {"t": "dfs", "p": "/#/ref/dfs"},
    {"p": "/no-title"},
    {"t": "外", "p": "https://example.com/df"},
]


class FindTests(unittest.TestCase):
    def setUp(self):
        find.forget()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.game = self.tmp / "Infra Game"
        self.game.mkdir()
        (self.game / "index.html").write_text("<!doctype html><title>CoreLab</title><body></body>", encoding="utf-8")
        (self.game / "find.json").write_text(json.dumps(LISTED), encoding="utf-8")
        self.answer = lambda words, lang: [(f"{lang}: {words}", "/a/1", "NHK · 3 時間前")]
        self.config = self.tmp / "sites.toml"
        self.config.write_text(
            """
[[site]]
app = "news"
search = "/?q={q}"
search_hint = "記事を検索"
links = [["今日のまとめ", "/digest"]]

[[site]]
mount = "/infra"
folder = "Infra Game"
name = "CoreLab"
search = "/#/search?q={q}"
find = "find.json"
public = false

[[site]]
app = "val"
search = "/search?q={q}"
takes = '^[^#]{2,20}#[^#\\s]{2,6}$'

[[site]]
app = "y2"
search = "/?u={q}"
takes = '^https?://(www\\.)?youtube\\.com/\\S+$'
""",
            encoding="utf-8",
        )
        val = replace(NEWS, key="val", mount="/val", name="VAL Tracker", legacy=())
        self.portal = homepage.build(
            [
                replace(NEWS, find=lambda words, lang: self.answer(words, lang)),
                replace(val, find=lambda words, lang: [("アセント", "/maps/ascent")] if "ア" in words else []),
                replace(val, key="y2", mount="/y2", name="Y2 Converter", find=None),
            ],
            allowed_hosts=lambda host: host in (H, PUBLIC),
            visitor_hosts=lambda host: host == PUBLIC,
            config=self.config,
        )
        self.assertEqual(self.portal.problems, [])

    def json(self, words: str, host: str = H, lang: str = "ja") -> dict:
        status, headers, body = call(
            self.portal, "/_common/find.json?q=" + quote(words), host=host, HTTP_COOKIE=f"lang={lang}"
        )
        self.assertEqual((status, headers["Content-Type"]), (200, "application/json"))
        self.assertIn("private", headers["Cache-Control"])  # 見えるサイトは人により違う
        return json.loads(body)

    # -- フォルダのサイトの一覧 -------------------------------------------------------------------------

    def test_a_folders_list_is_searched_here(self):
        file = self.game / "find.json"
        # 題名の当てはまるものが先（同じ → 言葉で始まる → 含む・ほかの言葉）
        self.assertEqual([row[0] for row in find.in_file(file, "DF", "ja")], ["df", "dfs", "ディスクがいっぱい"])
        # ひとことは言語ごとの表でも 1 つの文でもよい。無い言語は日本語
        self.assertEqual(find.in_file(file, "가득", "ko"), [("디스크가 가득 참", "/#/m/1", "ミッション")])
        self.assertEqual(find.in_file(file, "ディスク df", "ja")[0][1], "/#/m/1")  # どの言葉も含むもの
        self.assertEqual(find.in_file(file, "例", "ja"), [])
        file.write_text(json.dumps([{"t": "例", "p": "/x"}]), encoding="utf-8")
        self.assertEqual(find.in_file(file, "例", "ja"), [("例", "/x", "")])  # 書き換わったら読み直す

    def test_a_whole_word_comes_first_and_kana_do_not_matter(self):
        file = self.game / "find.json"
        rows = ["CKAD 対策", "CKA 対策", "Dimension", "Ion", "バンダル", "ジェット"]
        file.write_text(json.dumps([{"t": title, "p": "/x"} for title in rows]), encoding="utf-8")
        titles = lambda words: [row[0] for row in find.in_file(file, words, "ja")]  # noqa: E731
        self.assertEqual(titles("cka"), ["CKA 対策", "CKAD 対策"])
        self.assertEqual(titles("ion"), ["Ion"])  # 英数字は語の頭だけ
        self.assertEqual((titles("じぇっと"), titles("ヴァンダル")), (["ジェット"], ["バンダル"]))

    def test_the_list_must_be_inside_the_folder(self):
        text = self.config.read_text(encoding="utf-8")
        self.config.write_text(text.replace('find = "find.json"', 'find = "../secret.json"'), encoding="utf-8")
        self.portal._checked = 0.0
        call(self.portal, "/")
        self.assertTrue(any("find" in problem for problem in self.portal.problems), self.portal.problems)

    # -- 集め方 --------------------------------------------------------------------------------------

    def test_every_site_answers_in_the_visitors_language(self):
        found = self.json("디스크", lang="ko")
        self.assertEqual([site["mount"] for site in found["sites"]], ["/infra", "/news"])  # 題名が当てはまる順
        self.assertEqual(found["sites"][0]["items"], [["디스크가 가득 참", "/infra/#/m/1", "ミッション"]])
        self.assertEqual(found["sites"][1]["items"], [["ko: 디스크", "/news/a/1", "NHK · 3 時間前"]])

    def test_words_a_site_takes_as_they_are_come_first(self):
        found = self.json("Name#JP1")
        self.assertEqual((found["sites"][0]["mount"], found["sites"][0]["direct"]), ("/val", True))
        found = self.json("https://www.youtube.com/watch?v=abc")
        self.assertEqual((found["sites"][0]["mount"], found["sites"][0]["direct"]), ("/y2", True))
        # Y2 はほかの言葉では出ない（中を探せないので）
        self.assertNotIn("/y2", [site["mount"] for site in self.json("df")["sites"]])

    def test_a_private_site_is_not_searched_for_visitors(self):
        self.assertIn("/infra", [site["mount"] for site in self.json("df")["sites"]])
        self.assertNotIn("/infra", [site["mount"] for site in self.json("df", host=PUBLIC)["sites"]])
        self.assertNotIn("CoreLab", call(self.portal, "/search?q=df", host=PUBLIC)[2])

    def test_one_letter_is_not_searched(self):
        self.assertEqual(self.json("a")["sites"], [])
        self.assertEqual(self.json("   ")["sites"], [])

    def test_a_site_that_fails_or_answers_oddly_is_left_out(self):
        def broken(words, lang):
            raise OSError("down")

        self.answer = broken
        self.assertEqual([site["mount"] for site in self.json("df")["sites"]], ["/infra"])
        self.assertEqual(
            find.clean(
                [
                    ("a", "/a"),
                    ("b", "https://evil.example"),
                    ("", "/c"),
                    "text",
                    ("d", "/d", 3),
                    (1, "/e"),
                    ("f", "/f", "x"),
                ]
            ),
            [("a", "/a", ""), ("d", "/d", ""), ("f", "/f", "x")],
        )
        self.assertEqual(find.clean({"a": 1}), [])
        self.assertEqual(len(find.clean([(str(n), "/x") for n in range(99)])), find.ITEMS)

    def test_a_slow_site_does_not_hold_the_page(self):
        going = threading.Event()
        self.addCleanup(going.set)
        self.answer = lambda words, lang: going.wait(20) and []
        with mock.patch.object(find, "WAIT", 0.2):
            began = time.monotonic()
            found = self.json("df")
        self.assertLess(time.monotonic() - began, 5)
        self.assertEqual([site["mount"] for site in found["sites"]], ["/infra"])

    def test_the_same_words_are_asked_once(self):
        asked = []
        self.answer = lambda words, lang: asked.append(words) or [("台風", "/a/1")]
        for words in ("台風", "台風", " 台風 "):
            self.assertEqual(len(self.json(words)["sites"]), 1)
        self.assertEqual(asked, ["台風"])

    # -- 検索のページ --------------------------------------------------------------------------------

    def test_the_page_lists_what_each_site_has(self):
        status, headers, page = call(self.portal, "/search?q=" + quote("ディスク"))
        self.assertEqual(status, 200)
        self.assertIn("form-action 'self'", headers["Content-Security-Policy"])
        self.assertIn('<meta name="robots" content="noindex">', page)
        self.assertIn('value="ディスク"', page)
        self.assertIn('href="/infra/#/m/1"', page)
        self.assertIn('href="/news/a/1"', page)
        self.assertIn('href="/infra/#/search?q=%E3%83%87%E3%82%A3%E3%82%B9%E3%82%AF"', page)  # そのサイトで続き
        self.assertIn('href="/val/search?q=%E3%83%87%E3%82%A3%E3%82%B9%E3%82%AF"', page)  # 見つからないサイトも検索へ
        self.assertNotIn('href="/y2/?u=', page)

    def test_the_page_finds_pages_too(self):
        page = call(self.portal, "/search?q=" + quote("まとめ"))[2]
        self.assertIn('href="/news/digest"', page)
        self.assertIn('href="/survey"', page)  # 一覧のページ: 診断のまとめ

    def test_words_are_shown_as_text(self):
        page = call(self.portal, "/search?q=" + quote('"><script>alert(1)</script>'))[2]
        self.assertNotIn("<script>alert", page)

    def test_nothing_found_and_nothing_asked(self):
        self.answer = lambda words, lang: []
        page = call(self.portal, "/search?q=zzzz")[2]
        self.assertIn("見つかりません", page)
        self.assertIn('href="/news/?q=zzzz"', page)
        page = call(self.portal, "/search")[2]
        self.assertIn("autofocus", page)
        self.assertIn("記事を<wbr>検索", page)  # どのサイトが何を受け取るか

    def test_the_page_in_every_language(self):
        japanese = call(self.portal, "/search?q=zzzz")[2]
        for lang in ("ko", "en-GB", "zh-TW"):
            page = call(self.portal, "/search?q=zzzz", HTTP_COOKIE=f"lang={lang}")[2]
            self.assertIn(f'<html lang="{lang}">', page)
            for said in ("見つかりません", "全サイトを検索", "で検索"):
                self.assertNotIn(said, page, lang)
            self.assertNotEqual(page, japanese)

    def test_a_missing_page_offers_the_search(self):
        status, headers, page = call(self.portal, "/nope", host=PUBLIC, HTTP_ACCEPT="text/html")
        self.assertEqual(status, 404)
        self.assertIn('action="/search"', page)
        self.assertIn("form-action 'self'", headers["Content-Security-Policy"])

    # -- ほかのプロセスのサイト --------------------------------------------------------------------------

    def test_a_site_in_a_process_of_its_own(self):
        child = split.FromMain(None, None, [replace(NEWS, find=lambda words, lang: [(words, "/a", lang)])], "k")
        status, _, body = call(child, "/_home/find?lang=ko&q=" + quote("C++ 台風", safe=""), HTTP_X_HOME_SPLIT="k")
        self.assertEqual((status, json.loads(body)), (200, [["C++ 台風", "/a", "ko"]]))

        def broken(words, lang):
            raise ValueError

        child = split.FromMain(None, None, [replace(NEWS, find=broken)], "k")
        self.assertEqual(call(child, "/_home/find?q=x", HTTP_X_HOME_SPLIT="k")[2], "[]")


class PaletteTests(unittest.TestCase):
    """Ctrl+K の欄と初めての案内（homepage/common/common.js）へ渡すもの。"""

    def setUp(self):
        self.portal = homepage.build(visitor_hosts=lambda host: host == PUBLIC)

    def sites(self, lang: str) -> dict:
        return json.loads(call(self.portal, "/_common/sites.json", host=PUBLIC, HTTP_COOKIE=f"lang={lang}")[2])

    def test_the_first_visits_words_in_every_language(self):
        japanese = self.sites("ja")["tour"]
        self.assertEqual(len(japanese), len(common.TOUR))
        for lang in ("ko", "en-GB", "zh-TW"):
            told = self.sites(lang)["tour"]
            self.assertEqual(len(told), len(japanese))
            for (title, body), (title_ja, body_ja) in zip(told, japanese, strict=True):
                self.assertNotEqual((title, body), (title_ja, body_ja), lang)
                self.assertNotRegex(body, "[ぁ-んァ-ヶ]{2}(?<!日本語)", lang)

    def test_line_break_marks_are_not_markup(self):
        self.assertEqual(common.broken("台風が接近", "ja"), "台風が\u200b接近")
        self.assertNotIn("<", common.broken("A & B <x>", "ja").replace("<x>", ""))
        self.assertEqual(common.broken("Disk is full", "en-GB"), "Disk is full")

    def test_the_new_words_are_translated(self):
        for text in ("全サイトを検索", "見つかりません", "入れられるもの", "ページ", "ほかのサイト"):
            for lang in ("ko", "en-GB", "zh-TW"):
                self.assertTrue(i18n.text(lang, text))


if __name__ == "__main__":
    unittest.main()
