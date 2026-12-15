"""Hangar, the all-sites PC app (homepage/desktop.py), its build stamp (homepage/appbuild.py) and what the site
answers the app (/app/latest, /changes.json). Run: python -m unittest discover -s tests"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_homepage import call

import homepage
from homepage import appbuild, desktop

HOME = Path(__file__).resolve().parents[1]
#: The other sites' clones next to Home Page (as on the PC and the VM); CI has only Home Page.
OTHERS = HOME.parent
SITES = all(importlib.util.find_spec(name) for name in ("valtracker", "y2conv"))


def git(folder: Path, *args: str, when: int = 0) -> None:
    stamp = f"@{when} +0900"
    env = dict(os.environ, GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)
    subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True, env=env)


def repo(root: Path, name: str, path: str, when: int) -> None:
    """A clone ``name`` under ``root`` whose one commit (at ``when``) changed ``path``."""
    folder = root / name
    (folder / path).parent.mkdir(parents=True, exist_ok=True)
    (folder / path).write_text("x", encoding="utf-8")
    git(folder, "init", "-q")
    git(folder, "-c", "user.name=t", "-c", "user.email=t@example.com", "add", ".")
    git(folder, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x", when=when)


class ElsewhereTests(unittest.TestCase):
    def test_keeps_the_path_and_query(self):
        site = homepage.build([homepage.App("/news", "/news", desktop.Elsewhere("https://example.org/"), "N")])
        status, headers, _ = call(site, "/news/article/3?page=2")
        self.assertEqual(status, 302)
        self.assertEqual(headers["Location"], "https://example.org/news/article/3?page=2")


class CarryOverTests(unittest.TestCase):
    def test_val_trackers_own_app_data_comes_along_once(self):
        root = Path(tempfile.mkdtemp())
        old = root / "VAL Tracker"
        (old / "update").mkdir(parents=True)
        (old / "prefs.json").write_text("{}", encoding="utf-8")
        (old / "desktop.log").write_text("x", encoding="utf-8")
        target = root / "Hangar" / "val"
        target.parent.mkdir()
        self.assertTrue(desktop.carry_over(target, old))
        self.assertEqual(sorted(item.name for item in target.iterdir()), ["prefs.json"])
        (old / "prefs.json").write_text('{"new": 1}', encoding="utf-8")
        self.assertFalse(desktop.carry_over(target, old))  # Hangar's own folder is never overwritten
        self.assertEqual((target / "prefs.json").read_text(encoding="utf-8"), "{}")
        self.assertFalse(desktop.carry_over(root / "Hangar" / "other", None))


class StampTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def test_the_newest_commit_of_any_clone(self):
        repo(self.root, "Home Page", "homepage/x.py", 1_000)
        repo(self.root, "y2-converter", "y2conv/x.py", 3_000)
        repo(self.root, "Infra Game", "js/x.js", 2_000)
        found = appbuild.source(self.root)
        self.assertEqual(found["time"], 3_000)
        self.assertEqual(len(found["commit"]), 40)

    def test_files_outside_the_app_do_not_count(self):
        repo(self.root, "Home Page", "homepage/x.py", 1_000)
        repo(self.root, "y2-converter", "README.md", 3_000)
        self.assertEqual(appbuild.source(self.root)["time"], 1_000)

    def test_nothing_without_home_page(self):
        repo(self.root, "y2-converter", "y2conv/x.py", 3_000)
        self.assertIsNone(appbuild.source(self.root))

    def test_asked_again_only_after_a_while(self):
        read = mock.Mock(side_effect=[{"time": 1}, None, {"time": 2}])
        appbuild._kept.update(at=0.0, found=None)
        self.assertEqual(appbuild.latest(10.0, read), {"time": 1})
        self.assertEqual(appbuild.latest(10.0 + appbuild.KEPT - 1, read), {"time": 1})
        self.assertEqual(appbuild.latest(10.0 + appbuild.KEPT, read), {"time": 1})  # GitHub did not answer
        self.assertEqual(appbuild.latest(10.0 + 2 * appbuild.KEPT, read), {"time": 2})
        self.assertEqual(read.call_count, 3)
        appbuild._kept.update(at=0.0, found=None)

    def test_the_released_stamp(self):
        def answer(text):
            reply = mock.MagicMock()
            reply.__enter__.return_value.read.return_value = text
            return mock.patch.object(appbuild.urllib.request, "urlopen", return_value=reply)

        with answer(b"a" * 40 + b" 1765000000\n"):
            self.assertEqual(appbuild.released(), {"commit": "a" * 40, "time": 1765000000})
        with answer(b"<html>not found</html>"):
            self.assertIsNone(appbuild.released())
        with mock.patch.object(appbuild.urllib.request, "urlopen", side_effect=OSError):
            self.assertIsNone(appbuild.released())


class SiteAnswersTheAppTests(unittest.TestCase):
    def setUp(self):
        self.portal = homepage.build([])

    def test_app_latest(self):
        with mock.patch.object(appbuild, "latest", return_value={"commit": "a" * 40, "time": 5}):
            status, headers, body = call(self.portal, "/app/latest")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"commit": "a" * 40, "time": 5})
        self.assertIn("application/json", headers["Content-Type"])

    def test_download_page(self):
        with mock.patch.object(appbuild, "latest", return_value={"commit": "a" * 40, "time": 1765760400}):
            for lang in ("ja", "ko", "en-GB", "zh-TW"):
                status, _, body = call(self.portal, "/app", HTTP_COOKIE=f"lang={lang}")
                self.assertEqual(status, 200)
                self.assertIn(f'href="{desktop.ASSET}"', body)
                self.assertIn(f'lang="{lang}"', body)
        self.assertIn("2025", body)  # the released build's day
        self.assertIn('href="/app"', call(self.portal, "/")[2])  # the list links to it

    def test_download_page_shows_each_site_in_the_apps_window(self):
        from homepage import apppage

        shots = ["list", *(part[0] for part in apppage.PARTS)]
        for lang in ("ja", "ko", "en-GB", "zh-TW"):
            body = call(self.portal, "/app", HTTP_COOKIE=f"lang={lang}")[2]
            self.assertEqual(body.count('class="app-window"'), len(shots))
            for shot in shots:
                for theme in ("light", "dark"):
                    for width in apppage.SHOT_WIDTHS:
                        name = f"{shot}-{theme}-{lang}-{width}.webp"
                        self.assertTrue((apppage.SHOTS / name).is_file(), name)
                        self.assertIn(f"/app/shots/{name}?v=", body)
            self.assertNotIn(
                'alt=""', body.replace('<img src="/favicon.svg" alt=""', "")
            )  # every picture says what it is

    def test_app_pictures(self):
        from homepage import apppage

        name = "val-dark-en-GB-1200.webp"
        status, headers, body = call(self.portal, f"/app/shots/{name}", QUERY_STRING=f"v={apppage.shot_version(name)}")
        self.assertEqual((status, headers["Content-Type"]), (200, "image/webp"))
        self.assertIn("immutable", headers["Cache-Control"])
        for wrong in ("../portal.css", "val-dark-en-GB-1200.png", "nothing-dark-ja-1200.webp", "x/../og.png"):
            self.assertEqual(call(self.portal, f"/app/shots/{wrong}")[0], 404, wrong)

    def test_download_page_without_pictures(self):
        """Hangar's own copy of the portal carries no pictures (desktop.yml): its download page goes without them."""
        from homepage import apppage

        with mock.patch.object(apppage, "SHOTS", Path(tempfile.mkdtemp())):
            status, _, body = call(self.portal, "/app")
        self.assertEqual(status, 200)
        self.assertNotIn("app-window", body)
        self.assertIn("VAL Tracker", body)

    def test_changes_json_in_the_shape_the_app_reads(self):
        status, _, body = call(self.portal, "/changes.json")
        self.assertEqual(status, 200)
        lines = json.loads(body)["changes"]
        self.assertTrue(lines)
        for line in lines:
            self.assertRegex(line["day"], r"^\d{4}-\d\d-\d\d$")
            self.assertIn("ja", line)


@unittest.skipUnless(SITES, "VAL Tracker and Y2 Converter are not installed here")
class AppTests(unittest.TestCase):
    """The app's WSGI with every site, as the window serves it on 127.0.0.1."""

    def setUp(self):
        def val(environ, start_response):
            start_response("200 OK", [("Content-Type", "text/plain")])
            return [b"val " + environ["PATH_INFO"].encode()]

        self.app = desktop.compose(Path(tempfile.mkdtemp()), val)

    def test_every_site(self):
        self.assertEqual(call(self.app, "/")[0], 200)
        self.assertEqual(call(self.app, "/val/live")[2], "val /live")
        self.assertEqual(call(self.app, "/y2/api/health")[0], 200)
        status, headers, _ = call(self.app, "/news/")
        self.assertEqual((status, headers["Location"]), (302, desktop.PUBLIC + "/news/"))

    def test_the_owner_is_never_a_visitor(self):
        status, _, body = call(self.app, "/y2/")
        self.assertEqual(status, 200)
        self.assertNotIn("/owner", body)

    @unittest.skipUnless((OTHERS / "Infra Game" / "index.html").is_file(), "no Infra Game clone next to Home Page")
    def test_corelab(self):
        self.assertEqual(call(self.app, "/infra/")[0], 200)


if __name__ == "__main__":
    unittest.main()
