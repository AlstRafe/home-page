"""What the server keeps ready: compressed copies (homepage/packed.py), the list, the pages it opens itself (warm.py)."""

from __future__ import annotations

import gc
import gzip
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_homepage import NEWS, PUBLIC, call  # noqa: E402

import homepage  # noqa: E402
from homepage import OWNER_KEY, VISITOR_KEY, common, ops, packed, warm, web  # noqa: E402

BODY = b"".join(b"var mission%d = 'the %d. of them';\n" % (number, number * number) for number in range(6000))
ZSTD = "gzip, deflate, br, zstd"


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)


class PackedTests(Folder):
    def setUp(self):
        super().setUp()
        self.made = 0
        for name, value in (("folder", self.tmp / "packed"), ("REST", 0.0), ("_files", packed.Recent(10**7))):
            patch = mock.patch.object(packed, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def make(self) -> bytes:
        self.made += 1
        return BODY

    def restart(self):
        packed._files = packed.Recent(10**7)

    def test_the_first_answer_is_quick_and_the_smallest_copy_outlives_a_restart(self):
        for how, unpack in (("gzip", gzip.decompress), ("zstd", web.zstd and web.zstd.decompress)):
            if unpack is None:  # Python before 3.14
                continue
            with self.subTest(how=how):
                first = packed.small("a.js", 1, self.make, how)
                self.assertEqual(unpack(first), BODY)
                self.assertTrue(packed.finish())
                small = packed.small("a.js", 1, lambda: self.fail("made again"), how)
                self.assertEqual(unpack(small), BODY)
                self.assertLess(len(small), len(first))
                self.assertLessEqual(
                    len(small), len(web.pack(BODY, how, "small")) * 1.02
                )  # slices cost next to nothing
                self.restart()
                with mock.patch.object(web, "pack", side_effect=AssertionError("packed again")):
                    self.assertEqual(packed.small("a.js", 1, self.make, how), small)
        self.assertEqual(packed.small("a.js", 1, self.make, ""), BODY)  # a browser that takes neither

    def test_a_changed_file_is_packed_again(self):
        packed.small("a.js", 1, self.make, "gzip")
        found = packed.small("a.js", 2, lambda: b"new " * 400, "gzip")
        self.assertTrue(packed.finish())  # the copy of what it was before does not take its place
        self.assertEqual(gzip.decompress(found), b"new " * 400)
        self.assertEqual(gzip.decompress(packed.small("a.js", 2, self.make, "gzip")), b"new " * 400)

    def test_a_copy_cut_short_is_not_sent_and_old_ones_go(self):
        packed.small("a.js", 1, self.make, "gzip")
        packed.finish()
        (copy,) = packed.folder.iterdir()
        copy.write_bytes(copy.read_bytes()[:-1000])
        self.restart()
        self.assertEqual(gzip.decompress(packed.small("a.js", 1, self.make, "gzip")), BODY)
        packed.finish()
        old = packed.folder / "0123.gzip"
        old.write_bytes(b"x")
        os.utime(old, (time.time() - packed.OLD_SECONDS - 60,) * 2)
        packed.small("b.js", 1, lambda: BODY[:9000], "gzip")
        packed.finish()
        self.assertFalse(old.exists())
        self.assertEqual(len(list(packed.folder.iterdir())), 2)

    def test_a_disk_that_cannot_be_written_costs_nothing_but_the_copy(self):
        packed.folder.write_bytes(b"a file, not a folder")
        self.assertEqual(gzip.decompress(packed.small("a.js", 1, self.make, "gzip")), BODY)
        self.assertTrue(packed.finish())

    def test_the_one_not_used_for_longest_goes_first(self):
        recent = packed.Recent(100)
        for name in "abc":
            recent.put(name, name.upper(), 30)
        recent.get("a")
        recent.put("d", "D", 30)
        self.assertEqual([recent.get(name) for name in "abcd"], ["A", None, "C", "D"])
        recent.put("e", "too big", 101)
        recent.put("a", "A2", 40)
        self.assertEqual((recent.get("e"), recent.get("a"), recent.size, len(recent)), (None, "A2", 100, 3))


class PagesTests(Folder):
    """A page that has not changed is neither given the shared parts nor compressed again (common.Layer)."""

    def site(self, tagged: bool = True):
        def app(environ, start_response):
            headers = [("Content-Type", "text/html; charset=utf-8"), *([("ETag", '"x"')] if tagged else [])]
            start_response("200 OK", headers)
            return [self.body]

        return common.Layer(app)

    def ask(self, layer, path="/val/", **headers):
        given = {"HTTP_SEC_FETCH_DEST": "document", "HTTP_ACCEPT_ENCODING": "gzip", **headers}
        return call(layer, path, host=PUBLIC, raw=True, **given)

    def test_it_is_made_once(self):
        self.body = b"<head><title>A</title></head>" + b"word " * 900
        layer = self.site()
        with mock.patch.object(web, "pack", wraps=web.pack) as pack:
            _, headers, body = self.ask(layer)
            again = self.ask(layer)
            self.assertEqual((again[1], again[2]), (headers, body))
            self.assertEqual(pack.call_count, 1)
            status, _, nothing = self.ask(layer, HTTP_IF_NONE_MATCH=headers["ETag"])
            self.assertEqual((status, nothing, pack.call_count), (304, b"", 1))
            self.ask(layer, HTTP_ACCEPT_ENCODING="")  # another encoding, another address: made for each
            self.ask(layer, "/val/maps")
            self.assertEqual(pack.call_count, 3)
        self.assertEqual(gzip.decompress(body).count(b"/_common/common.js"), 1)
        self.body = self.body.replace(b"word", b"text")
        status, changed, body = self.ask(layer, HTTP_IF_NONE_MATCH=headers["ETag"])
        self.assertEqual(status, 200)
        self.assertNotEqual(changed["ETag"], headers["ETag"])
        self.assertIn(b"text text", gzip.decompress(body))

    def test_the_first_answer_of_a_server_can_be_a_304(self):
        self.body = b"<head></head>" + b"word " * 900
        tag = self.ask(self.site())[1]["ETag"]
        layer = self.site()  # after a restart
        self.assertEqual(self.ask(layer, HTTP_IF_NONE_MATCH=tag)[0], 304)
        self.assertEqual(self.ask(layer, HTTP_IF_NONE_MATCH=tag)[0], 304)
        status, headers, body = self.ask(layer)
        self.assertEqual((status, int(headers["Content-Length"])), (200, len(body)))
        self.assertIn(b"word word", gzip.decompress(body))

    def test_a_page_without_a_tag_and_a_small_one(self):
        self.body = b"<head></head>" + b"word " * 900
        status, headers, _ = self.ask(self.site(tagged=False), HTTP_IF_NONE_MATCH='W/"abc"')
        self.assertEqual((status, "ETag" in headers), (200, False))
        self.body = b"<p>small</p>"
        layer = self.site()
        for _ in range(2):
            _, headers, body = self.ask(layer)
            self.assertEqual((body, headers.get("Content-Encoding")), (self.body, None))


class ListTests(Folder):
    """The list, kept as it was sent (Portal._front)."""

    def setUp(self):
        super().setUp()
        self.config = self.tmp / "sites.toml"
        self.write("はじめの説明")
        self.portal = homepage.build([NEWS], visitor_hosts=lambda host: host == PUBLIC, config=self.config)
        self.portal.front_seconds = 60.0

    def write(self, lead: str) -> None:
        self.config.write_text(f'title = "一覧"\nlead = "{lead}"\n', encoding="utf-8")

    def later(self, seconds: float):
        now = time.monotonic()
        return mock.patch.object(homepage.time, "monotonic", lambda: now + seconds)

    def test_it_is_made_once_for_each_kind_of_visitor(self):
        with mock.patch.object(self.portal, "index", wraps=self.portal.index) as index:
            for _ in range(3):
                visitor = call(self.portal, "/", host=PUBLIC)[2]
            self.assertEqual(index.call_count, 1)
            owner = call(self.portal, "/", host=PUBLIC, **{VISITOR_KEY: False, OWNER_KEY: True})[2]
            korean = call(self.portal, "/", host=PUBLIC, HTTP_COOKIE="lang=ko")[2]
            self.assertEqual(index.call_count, 3)
        self.assertNotIn("持ち主向け", visitor)
        self.assertIn("持ち主向け", owner)
        self.assertIn('lang="ko"', korean)

    def test_a_changed_file_shows_at_once_and_time_in_the_background(self):
        call(self.portal, "/", host=PUBLIC)
        self.write("次の説明")
        with self.later(homepage.CHECK_SECONDS + 1):
            self.assertIn("次の説明", call(self.portal, "/", host=PUBLIC)[2])
        with (
            self.later(100),  # older than front_seconds: this visitor gets the one there is
            mock.patch.object(self.portal, "index", return_value="made later") as index,
            mock.patch.object(homepage.threading, "Thread") as thread,
        ):
            self.assertIn("次の説明", call(self.portal, "/", host=PUBLIC)[2])
            self.assertIn("次の説明", call(self.portal, "/", host=PUBLIC)[2])
            self.assertEqual((index.call_count, thread.call_count), (0, 1))
            thread.call_args.kwargs["target"]()
            self.assertEqual(call(self.portal, "/", host=PUBLIC)[2], "made later")
        with self.later(1000), mock.patch.object(self.portal, "index", return_value="made now"):  # too old for anyone
            self.assertEqual(call(self.portal, "/", host=PUBLIC)[2], "made now")

    def test_any_name_reaches_the_server(self):
        for number in range(homepage.FRONTS + 5):
            call(self.portal, "/", host=f"n{number}.ts.net")
        self.assertLessEqual(len(self.portal._fronts), homepage.FRONTS)


class WarmTests(Folder):
    PAGE = (
        b'<head><link rel="stylesheet" href="/_common/common.css?v=1"></head><script src="_bundle/ab.js" defer></script>'
        b'<script src="js/a.js?v=2&amp;x"></script><img src="/news/pic?v=3"><a href="/infra/about">'
    )

    def setUp(self):
        super().setUp()
        self.asked = []

        def app(environ, start_response):
            path = environ["PATH_INFO"] + ("?" + environ["QUERY_STRING"] if environ["QUERY_STRING"] else "")
            how = web.packing(environ)
            self.asked.append((path, environ["HTTP_ACCEPT_LANGUAGE"], how, environ.get(OWNER_KEY)))
            if path == "/broken/":
                raise ValueError("no database")
            start_response("200 OK", [("Content-Type", "text/html"), ("Content-Encoding", how)])
            return [web.pack(self.PAGE, how)]

        self.app = app
        patch = mock.patch.object(warm.time, "sleep")
        patch.start()
        self.addCleanup(patch.stop)

    def warmer(self, *tops, **more):
        return warm.Warmer(self.app, PUBLIC, list(tops), own=lambda path: not path.startswith("/news/"), **more)

    def test_every_language_and_what_the_page_loads_in_both_encodings(self):
        self.warmer("/infra/", others=["/changes"]).first()
        pages = [asked for asked in self.asked if asked[0] in ("/infra/", "/changes")]
        self.assertEqual([lang for _, lang, _, _ in pages[:8]], [*homepage.i18n.LANGS] * 2)
        self.assertEqual(
            {asked[2] for asked in pages}, {web.packing({"HTTP_ACCEPT_ENCODING": e}) for e in warm.ENCODINGS}
        )
        loaded = [asked[0] for asked in self.asked if asked not in pages]
        times = 2 if web.zstd else 1
        self.assertEqual(loaded.count("/_common/common.css?v=1"), 2)
        self.assertEqual(loaded.count("/infra/_bundle/ab.js"), 2)
        self.assertEqual(loaded.count("/infra/js/a.js?v=2&x"), 2)
        self.assertNotIn("/news/pic?v=3", loaded)  # another process answers that one
        self.assertNotIn("/infra/about", loaded)
        self.assertEqual(len({asked[2] for asked in self.asked if "_bundle" in asked[0]}), times)

    def test_the_tops_again_for_the_owner_and_a_visitor(self):
        warmer = self.warmer("/", "/infra/")
        warmer.first()
        self.asked.clear()
        warmer.again()
        self.assertEqual({asked[0] for asked in self.asked}, {"/", "/infra/"})  # what they load was opened already
        self.assertEqual({asked[0] for asked in self.asked if asked[3]}, {"/"})  # the list, as its owner sees it too
        self.assertEqual({asked[1] for asked in self.asked}, {"ja"})
        warmer.again(everything=True)
        self.assertEqual({asked[1] for asked in self.asked}, set(homepage.i18n.LANGS))

    def test_the_pictures_on_the_tops_are_opened_every_round(self):
        page = (
            b'<img class="art" src="/infra/a/1?k=x&amp;s=m" alt=""><img src="/infra/b.png" loading="lazy">'
            b'<img src="https://example.org/c.png"><img src="/news/img/2"><img id="art" hidden>'
        )
        opened = ["/infra/a/1?k=x&s=m", "/infra/b.png", "/infra/on-the-list.webp"]
        with mock.patch.object(self, "PAGE", page):
            warmer = self.warmer("/infra/", shown=lambda: ["/infra/on-the-list.webp", "/infra/b.png"])
            warmer.first()
            self.assertEqual([asked[0] for asked in self.asked if asked[0] != "/infra/"], opened)
            self.asked.clear()
            clock = iter(range(0, 1000, 4))  # a site that has yet to make them: the round ends in time
            with mock.patch.object(warm.time, "monotonic", lambda: next(clock)):
                warmer.again()
        self.assertEqual([asked[0] for asked in self.asked if asked[0] != "/infra/"], opened[:1])

    def test_a_page_that_fails_is_said_once(self):
        warmer = self.warmer("/broken/")
        with mock.patch.object(sys, "stderr") as said:
            self.assertEqual(warmer.first(), ["/broken/"])
            warmer.again()
        self.assertEqual(sum("/broken/" in str(asked) for asked in said.write.call_args_list), 1)


class PauseTests(unittest.TestCase):
    def test_the_collectors_stops_are_measured(self):
        pauses = ops.Pauses()
        gc.callbacks.append(pauses)
        try:
            gc.collect()
        finally:
            gc.callbacks.remove(pauses)
        last = pauses.report()[-1]
        self.assertEqual(last["times"], 1)
        self.assertGreater(last["longest_ms"], 0)

    def test_what_settled_is_still_counted(self):
        before = ops.memory()["gc_objects"]
        gc.freeze()
        try:
            self.assertGreater(ops.memory()["gc_objects"], before * 0.9)
            self.assertGreater(gc.get_freeze_count(), 0)  # and stays settled
        finally:
            gc.unfreeze()


if __name__ == "__main__":
    unittest.main()
