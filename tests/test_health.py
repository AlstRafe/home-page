"""稼働状況（/status・/status.json、homepage/health.py）と、その元の記録（deploy/watchdog.py の record）。"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "deploy"))
import watchdog  # noqa: E402
from test_homepage import NEWS, PUBLIC, call  # noqa: E402

import homepage  # noqa: E402
from homepage import health  # noqa: E402
from homepage.status import JST  # noqa: E402

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=JST).timestamp()
VAL = "homepage-val.service"


def history(minutes: int, down_from: int | None = None, unit: str = VAL) -> dict:
    """``minutes`` checks a minute apart up to NOW; from ``down_from`` minutes before NOW on, no answer."""
    data: dict = {}
    for back in range(minutes, 0, -1):
        problem = "TimeoutError: timed out" if down_from is not None and back <= down_from else None
        watchdog.record(data, unit, NOW - back * 60, problem, None if problem else 20)
    return data


class RecordTests(unittest.TestCase):
    def test_counts_per_jst_day_and_opens_an_outage_after_two_failed_minutes(self):
        data = history(10, down_from=3)
        item = data["units"][VAL]
        self.assertEqual(item["days"]["2026-12-07"], [7, 10, 140])
        self.assertEqual(
            item["last"], {"t": round(NOW - 60), "ok": False, "ms": None, "why": "TimeoutError: timed out"}
        )
        self.assertEqual(len(data["outages"]), 1)
        self.assertIsNone(data["outages"][0]["end"])
        self.assertEqual(data["outages"][0]["start"], round(NOW - 180))  # from the first failed minute
        watchdog.record(data, VAL, NOW, None, 15)
        self.assertEqual(data["outages"][0]["end"], round(NOW))
        self.assertNotIn("since", data["units"][VAL])

    def test_one_failed_minute_is_no_outage_and_old_days_go(self):
        data = history(5, down_from=1)
        watchdog.record(data, VAL, NOW, None, 10)
        self.assertEqual(data["outages"], [])
        for day in range(100):
            watchdog.record(data, VAL, NOW - day * 86400, None, 10)
        self.assertEqual(len(data["units"][VAL]["days"]), watchdog.KEEP_DAYS)

    def test_the_file_is_readable_by_the_sites_account(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        watchdog.save({"units": {}}, folder / "uptime.json", indent=None)
        self.assertEqual((folder / "uptime.json").stat().st_mode & 0o044, 0o044)


class HealthTests(unittest.TestCase):
    def test_states_now(self):
        main = health.Row("/", "Hangar", "/", health.MAIN)
        val = health.Row("/val", "VAL Tracker", "/val/", VAL)
        self.assertEqual(health.now_state(main, {}, NOW)["state"], "up")  # the process answering this page
        self.assertEqual(health.now_state(val, {}, NOW)["state"], "unknown")
        down = history(10, down_from=3)
        self.assertEqual(health.now_state(val, down, NOW)["state"], "down")
        self.assertEqual(health.now_state(val, down, NOW + 3600)["state"], "unknown")  # too old to say
        self.assertEqual(health.now_state(val, history(5), NOW)["state"], "up")

    def test_days_rate_and_reasons(self):
        found = health.days(history(10, down_from=3), VAL, datetime.fromtimestamp(NOW, JST).date())
        self.assertEqual(len(found), health.DAYS)
        self.assertEqual(found[-1][1:], (7, 10))
        self.assertEqual(health.rate(found), 0.7)
        self.assertIsNone(health.rate([]))
        self.assertEqual(health.why("en-GB", "HTTP 502"), "Error 502")
        self.assertEqual(health.why("ja", "inactive"), "サーバーが止まっていました")
        self.assertEqual(health.why("ja", "URLError: refused"), "つながりませんでした")
        self.assertEqual(health.length("ja", 3 * 3600 + 120), "3 時間 2 分")
        self.assertEqual(health._percent(0.99999), "99.99%")

    def test_broken_files_are_no_record(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        file = folder / "uptime.json"
        file.write_text('{"units": {"homepage-val.service": {"days": {"2026-12-07": ["x"]}, "last": 3}}, "outages": 7}')
        data = health.read(file)
        row = health.Row("/val", "VAL Tracker", "/val/", VAL)
        self.assertEqual(health.now_state(row, data, NOW)["state"], "unknown")
        self.assertEqual(health.outages(data, [row]), [])
        self.assertEqual(health.days(data, VAL, datetime.fromtimestamp(NOW, JST).date())[-1][1:], (0, 0))
        file.write_text("not json")
        self.assertEqual(health.read(file), {})
        self.assertEqual(health.read(folder / "none.json"), {})


class PortalStatusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.config = self.tmp / "sites.toml"
        self.config.write_text('title = "サイト一覧"\n\n[[site]]\napp = "news"\n', encoding="utf-8")
        remote = homepage.App("news", "/news", NEWS.app, "NewsBridge", folder=self.tmp, commit=lambda: ("c" * 40, None))
        self.portal = homepage.build([remote], config=self.config, visitor_hosts=lambda host: host == PUBLIC)
        self.data = history(10, down_from=3, unit="homepage-news.service")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_page_json_and_the_lists_down_note(self):
        with (
            mock.patch.object(health, "read", return_value=self.data),
            mock.patch.object(health.time, "time", return_value=NOW),
        ):
            status, headers, page = call(self.portal, "/status", host=PUBLIC)
            self.assertEqual(status, 200)
            self.assertIn("応答していないサイトがあります", page)
            self.assertIn('class="d ', page)
            self.assertEqual(page.count('class="health-row"'), 2)  # the list itself and NewsBridge
            _, _, page_en = call(self.portal, "/status", host=PUBLIC, HTTP_COOKIE="lang=en-GB")
            self.assertIn("A site is not answering", page_en)
            _, headers, body = call(self.portal, "/status.json", host=PUBLIC)
            report = json.loads(body)
            self.assertEqual(headers["Content-Type"], "application/json")
            self.assertEqual([s["state"] for s in report["sites"]], ["up", "down"])
            self.assertEqual(report["sites"][1]["commit"], "c" * 40)
            self.assertEqual(report["outages"][0]["sites"], ["NewsBridge"])
            _, _, index = call(self.portal, "/", host=PUBLIC)
            self.assertIn('class="down-note"', index)
            self.assertIn('href="/status"', index)

    def test_nothing_recorded(self):
        with mock.patch.object(health, "read", return_value={}):
            _, _, page = call(self.portal, "/status", host=PUBLIC)
            _, _, index = call(self.portal, "/", host=PUBLIC)
        self.assertIn("まだ記録がありません", page)
        self.assertNotIn('class="down-note"', index)

    def test_every_text_has_four_languages(self):
        for ja, texts in health.TEXTS.items():
            self.assertEqual(set(texts), {"ko", "en-GB", "zh-TW"}, ja)


if __name__ == "__main__":
    unittest.main()
