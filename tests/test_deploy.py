"""The cloud server's Python helpers (deploy/): moving News Site's data from the PC and the daily backup.
Run: python -m unittest discover -s tests"""

from __future__ import annotations

import calendar
import io
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy"))
import backup
import import_news_data
import keepalive
import livecheck
import migrate
import uptime

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from test_homepage import PUBLIC, call

import homepage

PC_ARTICLES = r"C:\Users\someone\Documents\Claude\News Site\work\app\articles"


def make_pc(folder: Path) -> Path:
    """A PC's Home Page with News Site beside it, as sites.toml names it."""
    (folder / "Home Page").mkdir(parents=True)
    (folder / "Home Page" / "sites.toml").write_text(
        '[[site]]\nmount = "/news"\npython = "../News Site/work/app"\nentry = "newsreader.hosting:site"\n',
        encoding="utf-8",
    )
    app = folder / "News Site" / "work" / "app"
    (app / "instance").mkdir(parents=True)
    (app / "articles" / "NAVER NEWS").mkdir(parents=True)
    (app / "articles" / "NAVER NEWS" / "a.html").write_text("<p>a</p>", encoding="utf-8")
    instance = app / "instance"
    (instance / "settings.json").write_text(
        json.dumps({"library_dir": PC_ARTICLES, "start_at_logon": True, "provider": "azure"})
    )
    (instance / "collector.json").write_text(json.dumps({"library_root": PC_ARTICLES}))
    for name in ("collector-task.json", "hosted.json", "server-task.json"):
        (instance / name).write_text("{}")
    (instance / "collector.lock").write_bytes(b"\0")
    (instance / "secret_key").write_bytes(b"k" * 32)
    db = sqlite3.connect(instance / "library.sqlite3")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, title TEXT)")
    db.execute("INSERT INTO articles (title) VALUES ('kept')")
    db.commit()
    db.close()
    return app


class FakeKeyring(types.ModuleType):
    def __init__(self):
        super().__init__("keyring")
        self.saved = {}

    def set_password(self, service, name, value):
        self.saved[(service, name)] = value


class MoveDataTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.pc_app = make_pc(self.folder / "pc")
        self.archive = self.folder / "news-data.tar.gz"
        with (
            mock.patch.object(migrate, "HOME", self.folder / "pc" / "Home Page"),
            mock.patch.object(migrate, "read_secrets", return_value={"azure_api_key": "secret-1"}),
        ):
            self.assertEqual(migrate.news_app(), self.pc_app.resolve())
            migrate.pack(migrate.news_app(), self.archive)

    def tearDown(self):
        import shutil

        shutil.rmtree(self.folder, ignore_errors=True)

    def test_the_archive_has_the_data_and_none_of_the_windows_records(self):
        with tarfile.open(self.archive) as tar:
            names = set(tar.getnames())
        self.assertIn("instance/library.sqlite3", names)
        self.assertIn("instance/settings.json", names)
        self.assertIn("articles/NAVER NEWS/a.html", names)
        self.assertIn("secrets.json", names)
        for name in ("collector-task.json", "hosted.json", "server-task.json", "collector.lock"):
            self.assertNotIn(f"instance/{name}", names)

    def test_a_missing_pc_folder_falls_back_to_the_articles_beside_the_app(self):
        self.assertEqual(migrate.library_folder(self.pc_app), self.pc_app / "articles")

    def test_the_server_takes_it_in_and_keeps_what_it_had(self):
        app = self.folder / "srv" / "app"
        (app / "instance").mkdir(parents=True)
        (app / "instance" / "settings.json").write_text("{}")
        keyring = FakeKeyring()
        with mock.patch.dict(sys.modules, {"keyring": keyring}):
            code = import_news_data.main([str(self.archive), str(app), str(self.folder / "srv" / "backup")])
        self.assertEqual(code, 0)
        settings = json.loads((app / "instance" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(
            (settings["library_dir"], settings["start_at_logon"], settings["provider"]), ("", False, "azure")
        )
        self.assertEqual(
            json.loads((app / "instance" / "collector.json").read_text())["library_root"],
            str((app / "articles").resolve()),
        )
        self.assertTrue((app / "articles" / "NAVER NEWS" / "a.html").is_file())
        db = sqlite3.connect(app / "instance" / "library.sqlite3")
        self.assertEqual(db.execute("SELECT title FROM articles").fetchall(), [("kept",)])
        db.close()
        self.assertFalse((app / "instance" / "secrets.json").exists())
        self.assertFalse((app / ".import").exists())
        self.assertEqual(keyring.saved, {("NewsHtmlReader", "azure_api_key"): "secret-1"})
        kept = list((self.folder / "srv" / "backup").glob("before-import-*/instance/settings.json"))
        self.assertEqual(len(kept), 1)


class BackupTest(unittest.TestCase):
    def test_a_copy_a_day_and_only_the_newest_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            instance = make_pc(Path(folder) / "pc") / "instance"
            target = Path(folder) / "backup"
            for stamp in ("20260101-000000", "20260102-000000", "20260103-000000"):
                (target / f"news-instance-{stamp}.tar.gz").parent.mkdir(exist_ok=True)
                (target / f"news-instance-{stamp}.tar.gz").write_bytes(b"old")
            self.assertEqual(backup.main([str(instance), str(target), "2"]), 0)
            kept = sorted(path.name for path in target.glob("news-instance-*.tar.gz"))
            self.assertEqual(len(kept), 2)
            self.assertEqual(kept[0], "news-instance-20260103-000000.tar.gz")
            with tarfile.open(target / kept[1]) as tar:
                names = set(tar.getnames())
                self.assertIn("instance/library.sqlite3", names)
                self.assertNotIn("instance/collector.lock", names)
                safe = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}  # Python 3.11.4 and later
                tar.extract("instance/library.sqlite3", folder, **safe)
            db = sqlite3.connect(Path(folder) / "instance" / "library.sqlite3")
            self.assertEqual(db.execute("SELECT title FROM articles").fetchall(), [("kept",)])
            db.close()

    def test_the_accounts_are_in_it_too(self):
        with tempfile.TemporaryDirectory() as folder:
            instance = make_pc(Path(folder) / "pc") / "instance"
            (Path(folder) / "state").mkdir()
            db = sqlite3.connect(Path(folder) / "state" / "accounts.sqlite3")
            db.executescript("PRAGMA journal_mode=WAL; CREATE TABLE users (id); INSERT INTO users VALUES ('a')")
            self.assertEqual(backup.main([str(instance), str(Path(folder) / "backup")]), 0)
            db.close()
            (made,) = (Path(folder) / "backup").glob("news-instance-*.tar.gz")
            with tarfile.open(made) as tar:
                copy = Path(folder) / "copy.sqlite3"
                copy.write_bytes(tar.extractfile("state/accounts.sqlite3").read())
            db = sqlite3.connect(copy)
            self.assertEqual(db.execute("SELECT id FROM users").fetchall(), [("a",)])
            db.close()

    def test_a_failed_copy_leaves_nothing_behind_and_keep_0_still_keeps_the_new_one(self):
        with tempfile.TemporaryDirectory() as folder:
            instance = make_pc(Path(folder) / "pc") / "instance"
            target = Path(folder) / "backup"
            with mock.patch.object(backup.sqlite3, "connect", side_effect=backup.sqlite3.OperationalError("locked")):
                with self.assertRaises(backup.sqlite3.OperationalError):
                    backup.main([str(instance), str(target)])
            self.assertEqual([path.name for path in target.iterdir()], [])  # no .part, no temporary folder
            self.assertEqual(backup.main([str(instance), str(target), "0"]), 0)
            self.assertEqual(len(list(target.glob("news-instance-*.tar.gz"))), 1)

    def test_a_file_that_is_not_a_database_is_kept_as_it_is_and_old_parts_go(self):
        with tempfile.TemporaryDirectory() as folder:
            instance = make_pc(Path(folder) / "pc") / "instance"
            broken = b"xxxxxe format 3\x00" + b"\x00" * 100  # VM の translation_cache.sqlite3 の形
            (instance / "translation_cache.sqlite3").write_bytes(broken)
            target = Path(folder) / "backup"
            target.mkdir()
            (target / "news-instance-20261117-043431.tar.part").write_bytes(b"half")
            self.assertEqual(backup.main([str(instance), str(target)]), 0)
            self.assertEqual(list(target.glob("*.part")), [])
            (made,) = target.glob("news-instance-*.tar.gz")
            with tarfile.open(made) as tar:
                self.assertEqual(tar.extractfile("instance/translation_cache.sqlite3").read(), broken)
                self.assertIn("instance/library.sqlite3", tar.getnames())


class KeepaliveTest(unittest.TestCase):
    def test_the_busy_loop_steps_aside_whenever_anything_else_wants_a_cpu(self):
        loads = iter(["0.10 0.20 0.30 3/180 4242\n"] * 3 + ["0.10 0.20 0.30 1/180 4242\n"] * 1000)
        with (
            mock.patch("builtins.open", side_effect=lambda *a, **k: io.StringIO(next(loads))),
            mock.patch.object(keepalive, "YIELD", 0.01),
            mock.patch.object(keepalive.time, "sleep") as slept,
        ):
            keepalive.busy(0.05, cpus=1)
        self.assertEqual(slept.call_count, 3)  # once for each look that found the sites busy
        with mock.patch("builtins.open", side_effect=OSError):
            self.assertFalse(keepalive.others_running())  # no /proc (not Linux): just work
        with mock.patch("builtins.open", side_effect=lambda *a, **k: io.StringIO("0 0 0 2/180 1\n")):
            self.assertFalse(keepalive.others_running(own=2))  # its two workers alone
            self.assertTrue(keepalive.others_running(own=1))

    def test_it_works_only_during_the_night_hours(self):
        at = lambda hour, minute=0: calendar.timegm((2026, 11, 2, hour, minute, 0))
        night = keepalive.hours(keepalive.NIGHT)
        self.assertEqual(night, {18, 19})  # 03:00-05:00 in Japan
        self.assertEqual(keepalive.work_seconds(at(17, 59), night), 0)
        self.assertEqual(keepalive.work_seconds(at(18), night), 2 * 3600)
        self.assertEqual(keepalive.work_seconds(at(19, 30), night), 1800)
        self.assertEqual(keepalive.work_seconds(at(20), night), 0)
        self.assertEqual(keepalive.work_seconds(at(0, 30), keepalive.hours("23-1")), 1800)
        self.assertEqual(keepalive.hours(""), set())  # never
        self.assertEqual(keepalive.hours("night"), set())


class LivecheckTest(unittest.TestCase):
    def answers(self, *bodies):
        """fetch() answering /version.json with these bodies in turn (None: the VM does not answer)."""
        said = iter(bodies)

        def fetch(url):
            body = next(said)
            if body is None:
                raise ConnectionError(url)
            return (200, {}, json.dumps(body).encode(), 0.1) if isinstance(body, dict) else (404, {}, b"", 0.1)

        return mock.patch.object(livecheck, "fetch", fetch)

    def test_after_a_push_it_waits_until_the_pushed_commit_is_live(self):
        old, new = {"versions": {"/": "a" * 40, "/val": "c" * 40}}, {"versions": {"/": "b" * 40}}
        # before this code was deployed (404), during the restart (no answer), the old code, then the new
        with self.answers("missing", None, old, new), mock.patch("sys.stdout", io.StringIO()) as out:
            self.assertEqual(livecheck.wait_for("https://x", "b" * 40, step=0), [])
        self.assertIn("反映を確認: / は bbbbbbb", out.getvalue())
        with self.answers(old), mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(livecheck.wait_for("https://x", "c" * 40, "/val", step=0), [])
        with self.answers(old, old), mock.patch("sys.stdout", io.StringIO()):
            problems = livecheck.wait_for("https://x", "b" * 40, limit=0, step=0)
        self.assertEqual(problems, ["/: bbbbbbb が 0 分たっても反映されません（いま aaaaaaa）"])

    def test_a_later_visit_without_the_shared_parts_is_reported(self):
        """The search and the text size, on the first visit and when the site's service worker asks for the page."""
        page = f'<script src="{livecheck.PARTS}?v=1"></script>'.encode()

        def fetch(url, more=None):
            lost = url.endswith("/news/") and more == livecheck.AGAIN
            return 200, {}, b"<p>" if lost else page, 0.1

        with mock.patch.object(livecheck, "fetch", fetch):
            problems = livecheck.parts_problems("https://x", limit=0)
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("/news/: 2 回目から"), problems)

    def test_a_site_that_restarts_a_minute_later_is_asked_again(self):
        page = f'<script src="{livecheck.PARTS}?v=1"></script>'.encode()
        asked = []

        def fetch(url, more=None):
            asked.append(url)
            old = url.endswith("/val/") and asked.count(url) <= 6  # the three visits of the first two rounds
            return 200, {}, b"<p>" if old else page, 0.1

        with mock.patch.object(livecheck, "fetch", fetch), mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(livecheck.parts_problems("https://x", limit=60, step=0), [])
        self.assertEqual((asked.count("https://x/val/"), asked.count("https://x/news/")), (9, 3))

    def test_a_pasted_link_without_a_picture_of_its_title_is_reported(self):
        def answers(image: str, picture: tuple[int, dict]):
            def fetch(url, more=None):
                self.assertEqual(more, livecheck.SHARED)
                if url == "https://x/changes":
                    return 200, {}, f'<meta property="og:image" content="{image}">'.encode(), 0.1
                self.assertEqual(url, "https://x/_common/og.png?t=a&k=b")
                return *picture, b"", 0.1

            return mock.patch.object(livecheck, "fetch", fetch)

        card, drawn = "https://x/_common/og.png?t=a&amp;k=b", (200, {"Content-Type": "image/png"})
        with answers(card, drawn):
            self.assertEqual(livecheck.card_problems("https://x"), [])
        for image, picture in (("https://x/og.png?v=1", drawn), (card, (404, {"Content-Type": "text/plain"}))):
            with self.subTest(image), answers(image, picture):
                self.assertEqual(len(livecheck.card_problems("https://x")), 1)

    def test_the_page_for_a_site_that_is_down_is_looked_at(self):
        page = livecheck.DOWN_PAGE.encode()
        # Caddy gets its new settings a moment after the servers
        answers = [(502, {}, b"", 0.1), (503, {}, b"", 0.1), (503, {}, page, 0.1)]
        with mock.patch.object(livecheck, "fetch", side_effect=answers):
            self.assertEqual(livecheck.down_page_problems("https://x", limit=60, step=0), [])
        with mock.patch.object(livecheck, "fetch", side_effect=answers[1:2]):
            problems = livecheck.down_page_problems("https://x", limit=0)
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("/_down: "), problems)

    def test_the_portals_pages_have_what_it_looks_for(self):
        config = Path(tempfile.mkdtemp()) / "sites.toml"
        self.addCleanup(shutil.rmtree, config.parent, ignore_errors=True)
        config.write_text("", encoding="utf-8")
        mounts = [text.strip("/") for text in livecheck.OWN_PAGES["/"] if text.startswith("/")]
        sites = [homepage.App(name, f"/{name}", lambda environ, start: [b""], name.title()) for name in mounts]
        portal = homepage.build(sites, allowed_hosts=lambda host: True, config=config)
        for path, texts in livecheck.OWN_PAGES.items():
            status, _, page = call(portal, path, host=PUBLIC, **{homepage.VISITOR_KEY: True})
            self.assertEqual((status, [text for text in texts if text not in page]), (200, []), path)


if __name__ == "__main__":
    unittest.main()


class WatchdogTest(unittest.TestCase):
    """The watchdog is Go (deploy/watchdog/, its own tests there); the unit runs the binary for the machine."""

    def test_the_unit_runs_a_committed_binary_for_each_architecture(self):
        unit = (ROOT / "deploy" / "systemd" / "sites-watchdog.service").read_text("utf-8")
        start = re.search(r'^ExecStart="/srv/sites/Home Page/(deploy/bin/watchdog-)%a"$', unit, re.M)
        self.assertIsNotNone(start)
        for arch in ("x86-64", "arm64"):  # systemd's %a on the VM shapes setup.sh knows (uv: x86_64, aarch64)
            binary = ROOT / f"{start[1]}{arch}"
            with self.subTest(arch):
                self.assertTrue(binary.is_file())
                self.assertEqual(binary.read_bytes()[:4], b"\x7fELF")


class UnitsTest(unittest.TestCase):
    """The limits in deploy/systemd and tune.sh that only work together."""

    UNITS = ROOT / "deploy" / "systemd"

    @staticmethod
    def values(text: str, name: str) -> list[str]:
        return re.findall(rf"^{name}=(.*)$", text, re.M)

    def test_the_slice_grants_what_its_services_ask_to_keep(self):
        # memory.low of a service counts only as far as the slice above has it too
        tune = (ROOT / "deploy" / "tune.sh").read_text("utf-8")
        granted = int(re.search(r"^drop_in system\.slice .*MemoryLow=(\d+)M", tune, re.M)[1])
        asked = int(re.search(r"^drop_in caddy\.service .*MemoryLow=(\d+)M", tune, re.M)[1])
        for file in self.UNITS.glob("homepage*.service"):
            low, high = (
                int(self.values(file.read_text("utf-8"), name)[0][:-1]) for name in ("MemoryLow", "MemoryHigh")
            )
            self.assertLess(low, high, file.name)
            asked += low
        self.assertLessEqual(asked, granted)
        self.assertLessEqual(granted, 500, "half of the VM's 952 MB at most: the kernel and the upkeep need the rest")

    def test_upkeep_leaves_the_cpu_to_the_pages(self):
        slices = {file.name: self.values(file.read_text("utf-8"), "Slice") for file in self.UNITS.glob("*.service")}
        upkeep = {name for name, found in slices.items() if found == ["upkeep.slice"]}
        self.assertEqual(
            upkeep,
            {"news-collector.service", "sites-backup.service", "sites-diag.service", "sites-duckdns.service"}
            | {"sites-update.service"},
        )
        quota = self.values((self.UNITS / "upkeep.slice").read_text("utf-8"), "CPUQuota")
        self.assertLessEqual(int(quota[0].rstrip("%")), 25)

    def test_the_daily_work_is_done_in_japans_night(self):
        # the VM's clock is UTC: a time without its zone is nine hours later than it reads
        tune = (ROOT / "deploy" / "tune.sh").read_text("utf-8")
        times = dict(re.findall(r'^at_night (\S+) "(.+)"$', tune, re.M))
        self.assertIn("apt-daily-upgrade", times)
        self.assertIn("' Asia/Tokyo", tune)
        backup = self.values((self.UNITS / "sites-backup.timer").read_text("utf-8"), "OnCalendar")[0]
        times["sites-backup"] = backup.removesuffix(" Asia/Tokyo")
        for name, when in times.items():
            self.assertRegex(when, r"^(Mon )?\*-\*-\* 0[34]:\d\d$", name)

    def test_caddy_can_read_what_it_serves_itself(self):
        # /srv/sites is closed to its account: it has only what a mount shows it (until 2026-12-25 it had nothing)
        setup = (ROOT / "deploy" / "setup.sh").read_text("utf-8")
        shown = {}
        for file in self.UNITS.glob("*.mount"):
            what, where, options = (self.values(file.read_text("utf-8"), n)[0] for n in ("What", "Where", "Options"))
            shown[where] = what
            self.assertEqual(file.stem, where.strip("/").replace("/", "-"), "systemd wants the unit named after it")
            self.assertEqual(options, "bind,ro")
            self.assertIn(file.name, setup)
        caddy = (ROOT / "deploy" / "Caddyfile").read_text("utf-8")
        self.assertEqual(set(re.findall(r"^\s*root \* (.+)$", caddy, re.M)), set(shown))
        page = shown["/run/sites/fallback"].removeprefix("/srv/sites/Home Page/") + "/index.html"
        self.assertIn(livecheck.DOWN_PAGE, (ROOT / page).read_text("utf-8"))

    @unittest.skipIf(sys.platform == "win32", "bash")
    def test_only_what_a_service_starts_with_restarts_it(self):
        """setup.sh needs_start: a changed limit or comment reaches a running service without a restart."""
        setup = (ROOT / "deploy" / "setup.sh").read_text("utf-8")
        function = setup[setup.index("needs_start() {") :].split("\n}\n", 1)[0] + "\n}\n"
        folder = Path(tempfile.mkdtemp())
        unit = (self.UNITS / "homepage-news.service").read_text("utf-8")
        for name, text in {
            "same": unit,
            "limits": unit.replace("MemoryHigh=360M", "MemoryHigh=240M\nCPUQuota=90%").replace("# ", "# x "),
            "handover": unit.replace("NotifyAccess=main\n", ""),
            "port": unit.replace("HOME_PORT=5001", "HOME_PORT=5009"),
        }.items():
            (folder / name).write_text(text, encoding="utf-8", newline="\n")
        script = (
            function
            + "for name in same limits handover port missing; do needs_start same $name && echo $name; done; true"
        )
        done = subprocess.run(["bash", "-c", script], cwd=folder, capture_output=True, text=True, check=True)
        self.assertEqual(done.stdout.split(), ["port", "missing"], done.stderr)


class UptimeTest(unittest.TestCase):
    def test_after_an_address_gave_no_answer_the_next_pages_are_asked_once_and_briefly(self):
        calls = []

        def urlopen(request, timeout):
            calls.append((request.full_url, timeout))
            raise TimeoutError("timed out")

        with (
            mock.patch.object(livecheck.urllib.request, "urlopen", urlopen),
            mock.patch.object(livecheck.time, "sleep"),
            mock.patch.object(livecheck, "_down", set()),
        ):
            lines, down = uptime.pages("https://example.org")
        self.assertEqual(down, list(uptime.PAGES))
        self.assertEqual(
            [t for _, t in calls],
            [livecheck.TIMEOUT] * livecheck.TRIES + [livecheck.DOWN_TIMEOUT] * (len(uptime.PAGES) - 1),
        )

    def test_a_page_that_does_not_answer_is_down_and_a_slow_one_is_not(self):
        def fetch(url):
            if url.endswith("/val/"):
                raise ConnectionError(url)
            return 200, {}, b"", 12.0 if url.endswith("/news/") else 0.2

        with mock.patch.object(uptime.livecheck, "fetch", fetch):
            lines, down = uptime.pages("https://example.org")
        self.assertEqual(down, ["/val/"])
        self.assertTrue(any("/news/" in line and "遅い" in line for line in lines))

    def test_japan_counts_only_when_globalping_answered(self):
        with mock.patch.object(uptime, "_json", side_effect=OSError):
            self.assertEqual(uptime.japan("example.org")[1:], (None, False))
        answers = iter(
            [
                {"id": "m1"},
                {
                    "status": "finished",
                    "results": [
                        {"probe": {"city": "Tokyo"}, "result": {"statusCode": 200, "timings": {"total": 9000}}},
                        {"probe": {"city": "Tokyo"}, "result": {"statusCode": 200, "timings": {"total": 7000}}},
                        {"probe": {"city": "Osaka"}, "result": {"status": "failed"}},
                    ],
                },
            ]
        )
        with (
            mock.patch.object(uptime, "_json", side_effect=lambda *a: next(answers)),
            mock.patch.object(uptime.time, "sleep"),
        ):
            lines, ms, all_failed = uptime.japan("example.org")
        self.assertEqual((ms, all_failed, len(lines)), (8000, False, 3))
