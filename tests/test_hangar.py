"""Hangar の /hangar/（homepage/hangar.py）: 設定、ブックマーク、通知の種類、レポート、バックアップ、確認、
ウィンドウ、差分更新の packs（appbuild.packs）。Run: python -m unittest discover -s tests"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from homepage import appbuild, hangar


def ask(app, path, method="GET", body=None, **environ):
    data = json.dumps(body).encode() if body is not None else b""
    env = {
        "PATH_INFO": path,
        "REQUEST_METHOD": method,
        "QUERY_STRING": "",
        "CONTENT_TYPE": "application/json" if body is not None else "",
        "CONTENT_LENGTH": str(len(data)),
        "wsgi.input": io.BytesIO(data),
        **environ,
    }
    seen = {}
    out = b"".join(app(env, lambda status, headers: seen.update(status=status, headers=dict(headers))))
    return int(seen["status"][:3]), seen["headers"], out


class Autostart:
    possible = True

    def __init__(self):
        self.state = False

    def on(self):
        return self.state

    def set(self, on):
        self.state = on
        return True


class HangarTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.opened = []
        self.brought = []
        shell = SimpleNamespace(
            open_window=lambda page, mini=False: self.opened.append((page, mini)) or True,
            BRING=[self.brought.append],
            WINDOW=[object()],
        )
        self.autostart = Autostart()
        val = SimpleNamespace(config={"VAL_AUTOSTART": self.autostart, "VAL_BUILD": {"commit": "a" * 40}})
        self.app = hangar.Hangar(self.folder, shell=shell, val=val, site="https://example.invalid")

    def test_pages_in_every_language(self):
        for lang, words in (("ja", "設定"), ("en-GB", "Settings"), ("ko", "설정"), ("zh-TW", "設定")):
            status, headers, body = ask(self.app, "/", HTTP_COOKIE=f"lang={lang}")
            self.assertEqual(status, 200)
            self.assertIn(f"<h1>{words}</h1>", body.decode())
            self.assertIn(f'lang="{lang}"', body.decode())
        self.assertEqual(ask(self.app, "/mini")[0], 200)
        self.assertEqual(ask(self.app, "/nothing")[0], 404)
        self.assertEqual(ask(self.app, "/", HTTP_SEC_FETCH_SITE="cross-site")[0], 403)

    def test_every_word_is_translated(self):
        for ja, langs in hangar.WORDS.items():
            self.assertEqual(set(langs), {"ko", "en-GB", "zh-TW"}, ja)
            for text in langs.values():
                self.assertNotRegex(text, r"[\u3040-\u30ff]", ja)  # かな が残っていない
        source = Path(hangar.__file__).read_text("utf-8")
        import re

        for used in re.findall(r'(?:t|say\(lang, |item\("[a-z0-9]+", )\("([^"]*[\u3040-\u30ff][^"]*)"', source):
            self.assertIn(used, hangar.WORDS, used)

    def test_prefs_notifications_and_autostart(self):
        self.assertTrue(self.app.store.allowed("y2"))
        state = json.loads(ask(self.app, "/api/prefs", "POST", {"notify_y2": False, "other": True})[2])
        self.assertFalse(state["prefs"]["notify_y2"])
        self.assertNotIn("other", state["prefs"])
        self.assertFalse(self.app.store.allowed("y2"))
        self.assertTrue(self.app.store.allowed("match"))
        self.assertTrue(self.app.store.allowed("unknown"))
        # VAL Tracker のほしいスキンの通知（kind="shop"）: ほかと同じに、ページの印で止められる
        page = ask(self.app, "/", HTTP_COOKIE="lang=en-GB")[2].decode()
        for kind in hangar.KINDS:
            self.assertIn(f'data-pref="notify_{kind}"', page)
        self.assertTrue(self.app.store.allowed("shop"))
        ask(self.app, "/api/prefs", "POST", {"notify_shop": False})
        self.assertFalse(self.app.store.allowed("shop"))
        state = json.loads(ask(self.app, "/api/autostart", "POST", {"on": True})[2])
        self.assertEqual(state["autostart"], {"possible": True, "on": True})
        self.assertEqual(ask(self.app, "/api/autostart", "POST", {"on": "yes"})[0], 400)
        # フォームや別のサイトからは来ない
        status = ask(self.app, "/api/prefs", "POST", None, CONTENT_TYPE="application/x-www-form-urlencoded")[0]
        self.assertEqual(status, 415)

    def test_every_part_of_the_settings_is_in_the_list(self):
        import re

        page = ask(self.app, "/")[2].decode()
        parts = [part for _, part in hangar.Hangar.PARTS]
        self.assertEqual(re.findall(r'<section[^>]* id="([a-z]+)"', page), parts)
        for part in parts:
            self.assertIn(f'href="#{part}"', page)

    def test_the_bar_says_whether_an_update_is_ready(self):
        """The button is always there; only its words and look change."""
        config = self.app.val.config
        bar = json.loads(ask(self.app, "/api/bar", HTTP_COOKIE="lang=en-GB")[2])
        self.assertEqual((bar["update"]["state"], bar["update"]["label"], bar["lang"]), ("", "Updates", "en-GB"))
        config["VAL_UPDATE"] = {
            "commit": "b" * 40,
            "date": "2026-12-31",
            "url": "https://example.invalid/app",
            "ready": True,
            "notes": [{"kind": "new", "texts": {"ja": "新しいこと", "en-GB": "Something new"}}],
        }
        bar = json.loads(ask(self.app, "/api/bar", HTTP_COOKIE="lang=ja")[2])
        self.assertEqual((bar["update"]["state"], bar["update"]["label"]), ("ready", "アップデートあり"))
        update = json.loads(ask(self.app, "/api/state", HTTP_COOKIE="lang=en-GB")[2])["update"]
        self.assertEqual(update["notes"], [{"kind": "new", "text": "Something new"}])
        # an app that can't replace itself (run from the source): where to get it
        self.assertEqual((update["button"], update["page"]), ("", "https://example.invalid/app"))
        self.assertEqual(ask(self.app, "/api/update", "POST", {"do": "look"})[0], 400)  # nothing to ask with

    def test_looking_for_an_update(self):
        class Updater:
            possible = True

            def __init__(self):
                self.asked, self.pressed, self.answer = 0, [], None

            def look(self):
                self.asked += 1
                if isinstance(self.answer, Exception):
                    raise self.answer
                return self.answer

            def press(self, force=False):
                self.pressed.append(force)

            def state(self):
                return {"state": "idle", "problem": "", "done": 0, "total": 0}

        updater = self.app.val.config["VAL_UPDATER"] = Updater()
        said = lambda do: json.loads(ask(self.app, "/api/update", "POST", {"do": do})[2])["update"]  # noqa: E731
        self.assertTrue(said("look")["canlook"])
        self.assertEqual(updater.asked, 1)
        updater.answer = OSError("offline")
        offline = said("look")
        self.assertTrue(offline["failed"])
        self.assertIn("インターネット", offline["said"])
        updater.answer = {"commit": "b" * 40, "ready": False}
        self.assertIn("準備中", said("look")["said"])
        said("start")
        said("force")
        self.assertEqual(updater.pressed, [False, True])
        self.assertEqual(ask(self.app, "/api/update", "POST", {"do": "else"})[0], 400)

    def test_other_sites_open_in_the_usual_browser(self):
        opened = []
        self.app.browse = lambda url: opened.append(url) or True
        self.assertEqual(ask(self.app, "/api/outside", "POST", {"url": "https://github.com/x/y#z"})[0], 200)
        for bad in (
            "file:///C:/Windows/system32/calc.exe",
            "javascript:1",
            "/val/",
            "ms-settings:",
            "",
            None,
            "https://",
        ):
            self.assertEqual(ask(self.app, "/api/outside", "POST", {"url": bad})[0], 400, bad)
        self.assertEqual(opened, ["https://github.com/x/y#z"])
        self.app.browse = lambda url: False
        self.assertEqual(ask(self.app, "/api/outside", "POST", {"url": "https://github.com/"})[0], 409)

    def test_the_language_of_the_settings_is_kept(self):
        status, headers, _ = ask(self.app, "/", QUERY_STRING="lang=en-GB", SCRIPT_NAME="/hangar")
        self.assertIn(status, (302, 303))
        self.assertEqual(headers["Location"], "/hangar/")
        self.assertIn("lang=en-GB", headers["Set-Cookie"])

    def test_bookmarks(self):
        ask(self.app, "/api/bookmark", "POST", {"title": "Live", "page": "/val/live"})
        ask(self.app, "/api/bookmark", "POST", {"title": "Y2", "page": "/y2/"})
        ask(self.app, "/api/bookmark", "POST", {"title": "Live again", "page": "/val/live"})
        self.assertEqual(
            [(b["title"], b["page"]) for b in self.app.store.bookmarks()], [("Live again", "/val/live"), ("Y2", "/y2/")]
        )
        for bad in ("https://evil.example/", "//evil.example/", "/hangar/api/restore", "javascript:x"):
            self.assertEqual(ask(self.app, "/api/bookmark", "POST", {"page": bad})[0], 400, bad)
        ask(self.app, "/api/bookmark", "POST", {"page": "/y2/", "remove": True})
        self.assertEqual([b["page"] for b in self.app.store.bookmarks()], ["/val/live"])

    def test_windows(self):
        self.assertEqual(ask(self.app, "/api/window", "POST", {"page": "/val/", "mini": False})[0], 200)
        self.assertEqual(ask(self.app, "/api/window", "POST", {"page": "/hangar/mini", "mini": True})[0], 200)
        self.assertEqual(ask(self.app, "/api/window", "POST", {"page": "https://x.example/"})[0], 400)
        self.assertEqual(self.opened, [("/val/", False), ("/hangar/mini", True)])
        ask(self.app, "/api/bring", "POST", {"page": "/y2/"})
        self.assertEqual(self.brought, ["/y2/"])

    def test_backup_and_restore(self):
        (self.folder / "val").mkdir()
        (self.folder / "val" / "settings.json").write_text('{"henrik_key": "HDEV-x"}', "utf-8")
        (self.folder / "desktop.log").write_text("log", "utf-8")
        ask(self.app, "/api/bookmark", "POST", {"title": "Live", "page": "/val/live"})
        status, headers, body = ask(self.app, "/api/backup")
        self.assertIn("attachment", headers["Content-Disposition"])
        saved = json.loads(body)
        self.assertEqual(set(saved["files"]), {"val/settings.json", "hangar/bookmarks.json"})
        (self.folder / "val" / "settings.json").write_text("{}", "utf-8")
        ask(self.app, "/api/bookmark", "POST", {"page": "/val/live", "remove": True})
        answer = json.loads(ask(self.app, "/api/restore", "POST", saved)[2])
        self.assertEqual(sorted(answer["restored"]), ["hangar/bookmarks.json", "val/settings.json"])
        self.assertIn("HDEV-x", (self.folder / "val" / "settings.json").read_text("utf-8"))
        self.assertEqual(len(self.app.store.bookmarks()), 1)
        # 知らないファイル・形の違うものは書かない
        bad = {"hangar_backup": 1, "files": {"../../evil.json": {}, "desktop.log": {}}}
        self.assertEqual(ask(self.app, "/api/restore", "POST", bad)[0], 400)
        self.assertEqual(ask(self.app, "/api/restore", "POST", {"files": {}})[0], 400)
        self.assertFalse((self.folder.parent / "evil.json").exists())

    def test_checkup_report_and_startup(self):
        items = hangar.checkup(
            self.folder, self.folder, "https://x", self.autostart, self.folder / "tools", reach=lambda s: False
        )
        keys = {item["key"]: item["state"] for item in items}
        self.assertEqual((keys["data"], keys["app"], keys["internet"], keys["autostart"]), ("ok", "ok", "warn", "info"))
        self.assertEqual(self.app.problems(), 0)
        self.app.store.write(
            "checkup.json",
            {
                "at": 1,
                "items": [{"key": "data", "state": "bad", "said": "書き込めません。", "name": "データのフォルダー"}],
            },
        )
        self.assertEqual(self.app.problems(), 1)
        state = json.loads(ask(self.app, "/api/state", HTTP_COOKIE="lang=en-GB")[2])
        self.assertEqual(state["checkup"]["items"][0]["said"], "Not writable.")
        home = str(Path.home())
        (self.folder / "desktop.log").write_text(
            f"Hangar: start: serving after 120 ms\nHangar: start: window shown after 1640 ms\n"
            f"path {home}\\x puuid 0b1e2c3d-1111-2222-3333-444455556666 token=abc.def\n",
            "utf-8",
        )
        text = ask(self.app, "/api/report")[2].decode()
        self.assertNotIn(home, text)
        self.assertNotIn("0b1e2c3d", text)
        self.assertNotIn("abc.def", text)
        self.assertIn("[bad] data", text)
        self.assertEqual(hangar.startup(self.folder), {"serving": 120, "window": 1640})
        self.assertIn("attachment", ask(self.app, "/api/report", QUERY_STRING="save=1")[1]["Content-Disposition"])


class PacksTests(unittest.TestCase):
    def test_packs_group_the_app_and_keep_unchanged_names(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            app = root / "Hangar"
            for path, body in {
                "Hangar.exe": b"exe",
                "_internal/python.dll": b"dll",
                "_internal/homepage/portal.css": b"css",
                "_internal/valtracker/BUILD": b"c" * 40 + b" 1",
            }.items():
                (app / path).parent.mkdir(parents=True, exist_ok=True)
                (app / path).write_bytes(body)
            first = appbuild.packs(app, root / "one", "c" * 40)
            (app / "_internal/homepage/portal.css").write_bytes(b"css changed")
            second = appbuild.packs(app, root / "two", "c" * 40)
            self.assertEqual(len(first["packs"]), 4)
            changed = {f["_internal/homepage/portal.css"][2] for f in (first["files"], second["files"])}
            self.assertEqual(len(changed), 2)
            self.assertEqual(first["files"]["_internal/python.dll"][2], second["files"]["_internal/python.dll"][2])
            pack = second["files"]["_internal/homepage/portal.css"][2]
            with zipfile.ZipFile(root / "two" / pack) as file:
                self.assertEqual(file.read("_internal/homepage/portal.css"), b"css changed")
            manifest = json.loads((root / "two" / "Hangar-files.json").read_text("utf-8"))
            self.assertEqual(manifest["commit"], "c" * 40)


if __name__ == "__main__":
    unittest.main()
