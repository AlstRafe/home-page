"""/_ops: the VM's state for maintenance, only with the token (homepage/ops.py, deploy/diag.py)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy"))
import diag
import vmbench
from test_homepage import PUBLIC, H, call

import homepage
from homepage import ops, ownerpage

TOKEN = "test-token"


def every_alert() -> list[str]:
    """A warning of each kind that deploy/diag.py writes, by its own code."""
    unit = "homepage-val.service"
    first = {"collected": "2026-12-17T10:00:00+0900", "system": {"unit_cpu": {unit: {"CPUUsageNSec": "0"}}}}
    second = {
        "collected": "2026-12-17T10:05:00+0900",
        "memory": {"MemAvailable": "30000 kB"},
        "disk_free_gb": 1.4,
        "units": {unit: {"MemoryCurrent": str(390 * 2**20), "MemoryHigh": str(400 * 2**20)}},
        "system": {
            "unit_cpu": {unit: {"CPUUsageNSec": str(60 * 10**9)}},
            "pressure": {"cpu": ["some avg10=1.00 avg60=1.00 avg300=55.00 total=1"]},
        },
    }
    with mock.patch.object(diag, "STRIKES", 1):
        alerts = diag.budgets(second, first)[0]
    with mock.patch.object(diag.urllib.request, "urlopen", side_effect=TimeoutError):
        return [*alerts, f"サイトのプロセスが答えません: {diag.local_sites()[2]}"]


class OpsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.diag = self.tmp / "diag.json"
        self.diag.write_text(json.dumps({"failed_units": ""}), encoding="utf-8")
        config = self.tmp / "sites.toml"
        config.write_text('title = "x"\n', encoding="utf-8")
        self.portal = homepage.build([], allowed_hosts=lambda host: host in (H, PUBLIC), config=config)
        self.token_file = self.tmp / "ops-token.sha256"
        self.token_file.write_text(hashlib.sha256(TOKEN.encode()).hexdigest() + "\n", encoding="ascii")
        patches = [
            mock.patch.object(ops, "TOKEN_FILE", self.token_file),
            mock.patch.object(ops, "DIAG", self.diag),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_state_with_the_token(self):
        status, headers, body = call(self.portal, "/_ops", host=PUBLIC, HTTP_AUTHORIZATION=f"Bearer {TOKEN}")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        answer = json.loads(body)
        self.assertEqual(answer["diag"], {"failed_units": ""})
        self.assertIn("pid", answer["server"])
        self.assertNotIn("memory", answer)

    def test_what_the_process_holds_on_request(self):
        status, _, body = call(self.portal, "/_ops?memory=1", host=PUBLIC, HTTP_AUTHORIZATION=f"Bearer {TOKEN}")
        self.assertEqual(status, 200)
        memory = json.loads(body)["memory"]
        self.assertGreater(memory["gc_objects"], 0)
        self.assertIn("dict", memory["types"])
        self.assertIsInstance(memory["containers"], dict)

    def test_where_the_cpu_goes_on_request(self):
        stop = threading.Event()

        def burn():
            while not stop.is_set():
                sum(range(1000))

        worker = threading.Thread(target=burn, name="burner", daemon=True)
        worker.start()
        self.addCleanup(stop.set)
        status, _, body = call(self.portal, "/_ops?profile=1", host=PUBLIC, HTTP_AUTHORIZATION=f"Bearer {TOKEN}")
        self.assertEqual(status, 200)
        found = json.loads(body)["profile"]
        self.assertGreaterEqual(found["samples"], 10)
        if Path("/proc/self/task").is_dir():
            self.assertGreater(found["thread_cpu_seconds"].get("burner", 0), 0.1)
        self.assertTrue(any("burn" in where for where in found["stacks"]["burner"]))

    def test_odd_query_values_are_ignored(self):
        self.assertEqual(ops.asked("profile=nan&memory=2"), {"memory": False, "profile": 0.0, "site": ""})
        self.assertEqual(ops.asked("profile=-5&site=/val/")["site"], "/val")
        self.assertEqual(ops.asked("profile=x")["profile"], 0.0)

    def test_an_unknown_site_is_404(self):
        status = call(self.portal, "/_ops?site=/nope", host=PUBLIC, HTTP_AUTHORIZATION=f"Bearer {TOKEN}")[0]
        self.assertEqual(status, 404)

    def test_requests_are_tallied_by_prefix_and_kind(self):
        tally = ops.Tally()
        tally.add({"PATH_INFO": "/val/player/a", "HTTP_USER_AGENT": "Mozilla/5.0 Googlebot"}, 0.5)
        tally.add({"PATH_INFO": "/val/player/b", "HTTP_USER_AGENT": "Mozilla/5.0 Firefox"}, 0.25)
        tally.add({"PATH_INFO": "/val/player/c", "HTTP_USER_AGENT": "Mozilla/5.0 Firefox"}, 1.0)
        rows = tally.report()["by_seconds"]
        self.assertEqual(rows["person /val/player"], [2, 1.25, 1.0])
        self.assertEqual(rows["crawler /val/player"], [1, 0.5, 0.5])
        self.assertEqual(tally.report()["agents"], {"Mozilla/5.0 Googlebot": 1}, "people's browsers are not listed")
        for index in range(ops.TALLY_KEYS + 5):
            tally.add({"PATH_INFO": f"/scan{index}", "HTTP_USER_AGENT": ""}, 0.0)
        self.assertLessEqual(len(tally._rows), ops.TALLY_KEYS + 1)

    def test_percentiles_statuses_and_errors(self):
        tally = ops.Tally()
        for index in range(100):
            tally.add(
                {"PATH_INFO": "/news/a", "HTTP_USER_AGENT": "Mozilla/5.0 Firefox"},
                0.004 if index < 90 else 3.0,
                "200 OK",
            )
        tally.add({"PATH_INFO": "/news/a", "HTTP_USER_AGENT": "Mozilla/5.0 Firefox"}, 0.1, "500 Internal Server Error")
        report = tally.report()
        detail = report["detail"]["person /news/a"]
        self.assertEqual(detail["p50"], 0.005)
        self.assertEqual(detail["p99"], 5.12)
        self.assertEqual(detail["status"], {"2xx": 100, "5xx": 1})
        self.assertEqual(report["people"]["count"], 101)
        try:
            raise KeyError("x")
        except KeyError as exc:
            with mock.patch("sys.stderr") as err:
                tally.error({"PATH_INFO": "/val/p/x", "REQUEST_METHOD": "GET"}, exc)
        # ほかの出力（Windows ではガベージコレクションの警告など）が先に来ることがある: 自分の 1 行を探す
        written = "".join(str(call.args[0]) for call in err.write.call_args_list)
        print(f"stderr during the error: {written!r}"[:400], file=sys.__stdout__)
        line = json.loads(next(part for part in written.splitlines() if part.startswith('{"event"')))
        self.assertEqual((line["event"], line["type"], line["path"]), ("error", "KeyError", "/val/p/x"))
        errors = tally.report()["errors"]
        self.assertEqual(errors["by_kind"], {"KeyError /val/p": 1})
        self.assertIn("test_percentiles_statuses_and_errors", errors["last"][0]["where"])
        self.assertEqual(ops.percentiles([0] * (len(ops.BUCKETS) + 1))["p95"], 0.0)

    def test_the_first_request_after_a_pause_is_tallied_apart(self):
        tally = ops.Tally()
        browser = {"PATH_INFO": "/news/", "HTTP_USER_AGENT": "Mozilla/5.0 Firefox"}
        with mock.patch.object(ops.time, "monotonic") as clock:
            clock.return_value = tally._latest + 10
            tally.add(browser, 0.1)
            clock.return_value += ops.IDLE_SECONDS + 5
            for own in ({"HTTP_USER_AGENT": "sites-watchdog"}, {"PATH_INFO": "/robots.txt"}):
                tally.add({**browser, **own}, 0.0)
            tally.add(browser, 0.3, "200 OK", 0.05, 12)
            tally.add(browser, 0.02, "200 OK", 0.01)
        report = tally.report()
        self.assertEqual(report["cold"]["count"], 1, "the checks of the VM itself are no visitors")
        self.assertEqual(report["cold"]["last"], [["/news/", 125, 0.3, 0.05, 12]])
        detail = report["detail"]["person /news/"]
        self.assertEqual((detail["cpu"], detail["disk_pages"]), (0.06, 12))

    def test_a_thread_counts_its_own_cpu(self):
        before = ops.used()
        until = ops.time.thread_time() + 0.05
        while ops.time.thread_time() < until:
            sum(range(500))
        self.assertGreater(ops.used()[0] - before[0], 0.03)

    def test_the_encrypted_backup_only_with_the_token(self):
        offsite = self.tmp / "offsite.tar.gz.age"
        with mock.patch.object(ops, "OFFSITE", offsite):
            self.assertEqual(call(self.portal, "/_ops/backup", HTTP_AUTHORIZATION=f"Bearer {TOKEN}")[0], 404)
            offsite.write_bytes(b"age-encryption.org/v1\nx")
            self.assertEqual(call(self.portal, "/_ops/backup")[0], 404)
            status, headers, body = call(self.portal, "/_ops/backup", raw=True, HTTP_AUTHORIZATION=f"Bearer {TOKEN}")
            self.assertEqual((status, body), (200, b"age-encryption.org/v1\nx"))
            self.assertEqual(headers["Cache-Control"], "no-store")

    def test_nothing_without_it(self):
        for header in ({}, {"HTTP_AUTHORIZATION": "Bearer wrong"}, {"HTTP_AUTHORIZATION": TOKEN}):
            self.assertEqual(call(self.portal, "/_ops", host=PUBLIC, **header)[0], 404)
        self.token_file.unlink()
        self.assertEqual(call(self.portal, "/_ops", HTTP_AUTHORIZATION=f"Bearer {TOKEN}")[0], 404)

    def test_a_new_token_ends_the_others_when_it_is_first_used(self):
        def asks(token):
            return call(self.portal, "/_ops", HTTP_AUTHORIZATION=f"Bearer {token}")[0]

        with mock.patch.object(ops, "_shown", ("", 0.0)):
            first, second, third = (ops.new_token(now=1000 + turn) for turn in range(3))
            self.assertNotIn(third, self.token_file.read_text())  # only its hash is kept
            self.assertEqual((asks(TOKEN), asks(first)), (200, 404))  # the one in use goes on; two new ones wait
            self.assertEqual([(one.made, one.used) for one in ops.tokens()], [(-1, -1), (1001, 0), (1002, 0)])
            self.assertEqual(ops.shown_token(now=1001 + ops.SHOWN_SECONDS), third)
            self.assertEqual(ops.shown_token(now=1002 + ops.SHOWN_SECONDS), "")
            self.assertEqual([asks(one) for one in (second, TOKEN, third, second)], [200, 404, 404, 200])
            self.assertEqual(ops.shown_token(now=1003), "")
            self.assertGreater(ops.tokens()[0].used, 1003)
            ops.new_token()
            ops.end_tokens()
            self.assertEqual((asks(second), ops.tokens(), ops.shown_token()), (404, [], ""))

    def test_the_last_check_for_the_owners_page(self):
        self.assertEqual(ops.last_check()["alerts"], [])
        self.diag.write_text(json.dumps({"alerts": ["x"], "backups": ["y 1 KB"], "heartbeat": "200", "units": {}}))
        os.utime(self.diag, (5000, 5000))
        self.assertEqual(ops.last_check(), {"at": 5000, "alerts": ["x"], "backups": ["y 1 KB"], "heartbeat": "200"})
        with mock.patch.object(Path, "read_text", side_effect=AssertionError("read again")):
            self.assertEqual(ops.last_check()["at"], 5000)
        for broken in ("[]", "{", '{"alerts": 5}'):
            self.diag.write_text(broken)
            self.assertEqual(ops.last_check(), {}, broken)
        self.diag.unlink()
        self.assertEqual(ops.last_check(), {})

    def test_a_missing_state_file_is_said(self):
        self.diag.unlink()
        answer = json.loads(call(self.portal, "/_ops", HTTP_AUTHORIZATION=f"Bearer {TOKEN}")[2])
        self.assertIn("FileNotFoundError", answer["diag_error"])


class DiagTests(unittest.TestCase):
    def test_budgets_need_two_runs_in_a_row(self):
        def state(collected, cpu_ns, memory="100000000", available="500000 kB"):
            return {
                "collected": collected,
                "memory": {"MemAvailable": available},
                "disk_free_gb": 10,
                "units": {"homepage-val.service": {"MemoryCurrent": memory, "MemoryHigh": str(400 * 2**20)}},
                "system": {
                    "unit_cpu": {"homepage-val.service": {"CPUUsageNSec": str(cpu_ns)}},
                    "pressure": {"cpu": ["some avg10=1.00 avg60=1.00 avg300=55.00 total=1"]},
                },
            }

        first = state("2026-12-17T10:00:00+0900", 0)
        second = state("2026-12-17T10:05:00+0900", 60 * 10**9, memory=str(390 * 2**20), available="30000 kB")
        alerts, strikes = diag.budgets(second, first)
        self.assertEqual(alerts, [])  # once is no alert
        second["budget_strikes"] = strikes
        third = state("2026-12-17T10:10:00+0900", 120 * 10**9, memory=str(390 * 2**20), available="30000 kB")
        alerts, _ = diag.budgets(third, second)
        self.assertEqual(len(alerts), 4, alerts)
        self.assertTrue(any("homepage-val.service の CPU 20%" in text for text in alerts))
        self.assertEqual(diag.budgets(state("x", 0), {})[0], [])

    def test_the_owners_page_says_every_alert_in_every_language(self):
        source = Path(diag.__file__).read_text(encoding="utf-8")
        alerts = every_alert()
        self.assertEqual(len(alerts), len(ownerpage.ALERTS), alerts)
        self.assertIn(alerts[-1].partition(": ")[0], source)
        for text in alerts:
            for lang in ("ko", "en-GB", "zh-TW"):
                said = ownerpage._alert(lang, text, {"homepage-val.service": "VAL Tracker"})
                self.assertNotRegex(said, "[ぁ-ヿ]|homepage-val", text)
                self.assertEqual(sorted(re.findall(r"\d[\d.]*", said)), sorted(re.findall(r"\d[\d.]*", text)), said)
        self.assertEqual(ownerpage._alert("ko", "新しい警告", {}), "新しい警告")

    def test_the_heartbeat_pings_and_says_fail_with_the_alerts(self):
        url = Path(tempfile.mkdtemp()) / "heartbeat-url"
        self.assertEqual(diag.heartbeat([], url), "off")
        url.write_text("http://insecure\n")
        self.assertEqual(diag.heartbeat([], url), "bad url")
        url.write_text("https://hc-ping.com/abc\n")
        answer = mock.MagicMock(status=200)
        answer.__enter__.return_value = answer
        with mock.patch.object(diag.urllib.request, "urlopen", return_value=answer) as opened:
            self.assertEqual(diag.heartbeat(["CPU"], url), "200 fail")
        self.assertEqual(opened.call_args.args[0].full_url, "https://hc-ping.com/abc/fail")

    def test_the_previous_boot_is_read_once_per_boot(self):
        kept = {"previous_boot": {"boot_id": "b1", "boots": ["kept"]}}
        with mock.patch.object(diag, "read", return_value="b1"), mock.patch.object(diag, "run") as run:
            self.assertEqual(diag.previous_boot(kept), kept["previous_boot"])
            run.assert_not_called()
        with mock.patch.object(diag, "read", return_value="b2"), mock.patch.object(diag, "run", return_value="x"):
            self.assertEqual(diag.previous_boot(kept)["boot_id"], "b2")

    def test_what_apt_changed_last(self):
        file = Path(tempfile.mkdtemp()) / "history.log"
        self.assertEqual(diag.upgrades(file), [])
        runs = [
            f"Start-Date: 2026-12-{day}  18:40:02\nUpgrade: libc6:amd64 (1, 2)\nEnd-Date: x" for day in range(10, 20)
        ]
        file.write_text("\n" + "\n\n".join(runs) + "\n", encoding="utf-8")
        found = diag.upgrades(file)
        self.assertEqual(len(found), 5)
        self.assertEqual(found[-1], "Start-Date: 2026-12-19  18:40:02 | Upgrade: libc6:amd64 (1, 2) | End-Date: x")

    def test_the_journal_is_read_from_the_last_cursor_only(self):
        now = 1_800_000_000.0
        stamp = diag.time.strftime("%Y-%m-%dT%H:%M:%S+00:00", diag.time.gmtime(now - 60))
        old_line = diag.time.strftime("%Y-%m-%dT%H:%M:%S+00:00", diag.time.gmtime(now - 2 * 86400)) + " h x: old"
        previous = {
            "journal_cursor": "c1",
            "units": {"caddy.service": {"journal": [old_line, f"{stamp} h caddy[1]: kept"]}},
            "errors_24h": [f"{stamp} h sshd[2]: kept error"],
        }
        asked = []

        def read(where, keep):
            asked.append(where)
            keep(
                {
                    "__REALTIME_TIMESTAMP": str(int(now * 1e6)),
                    "_SYSTEMD_UNIT": "caddy.service",
                    "PRIORITY": "3",
                    "MESSAGE": "new",
                    "_HOSTNAME": "h",
                    "SYSLOG_IDENTIFIER": "caddy",
                    "_PID": "1",
                }
            )
            keep(
                {
                    "__REALTIME_TIMESTAMP": str(int(now * 1e6)),
                    "UNIT": "homepage.service",
                    "PRIORITY": "6",
                    "MESSAGE": [83, 116, 97, 114, 116, 101, 100],
                    "_HOSTNAME": "h",
                    "SYSLOG_IDENTIFIER": "systemd",
                }
            )
            return "c2"

        with mock.patch.object(diag, "_read_journal", side_effect=read):
            found = diag.journal(previous, now)
        self.assertEqual(asked, ["--after-cursor=c1"])
        self.assertEqual(found["journal_cursor"], "c2")
        caddy = found["units"]["caddy.service"]
        self.assertEqual([line.rsplit(": ", 1)[1] for line in caddy], ["kept", "new"], "a line older than a day goes")
        self.assertTrue(found["units"]["homepage.service"][0].endswith("systemd: Started"))
        self.assertEqual(len(found["errors_24h"]), 2)

    def test_a_lost_cursor_reads_the_day_again(self):
        answers = iter([None, ""])
        with mock.patch.object(diag, "_read_journal", side_effect=lambda where, keep: next(answers)) as read:
            found = diag.journal({"journal_cursor": "gone", "errors_24h": ["2000-01-01T00:00:00 stale"]})
        self.assertEqual([call.args[0] for call in read.call_args_list], ["--after-cursor=gone", "--since=-24h"])
        self.assertEqual(found["errors_24h"], [])
        self.assertEqual(found["journal_cursor"], "gone", "no entries: the cursor stays")

    @unittest.skipIf(sys.platform == "win32", "a shell script stands in for journalctl")
    def test_journalctl_output_is_streamed_with_its_cursor(self):
        folder = Path(tempfile.mkdtemp())
        fake = folder / "journalctl"
        fake.write_text(
            '#!/bin/sh\necho \'{"MESSAGE":"a"}\'\necho \'not json\'\necho \'{"MESSAGE":"b"}\'\n'
            "echo '-- cursor: s=1;i=2'\n",
            encoding="utf-8",
        )
        fake.chmod(0o755)
        seen = []
        with mock.patch.dict(diag.os.environ, {"PATH": f"{folder}{diag.os.pathsep}{diag.os.environ['PATH']}"}):
            cursor = diag._read_journal("--since=-24h", seen.append)
        self.assertEqual(cursor, "s=1;i=2")
        self.assertEqual([entry["MESSAGE"] for entry in seen], ["a", "b"])

    def test_snaps_are_read_from_their_folders(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "core18" / "3267").mkdir(parents=True)
        (folder / "core18" / "current").symlink_to("3267")
        (folder / "bin").mkdir()
        self.assertEqual(diag.snaps(folder), ["core18 3267"])

    def test_each_service_says_where_its_memory_and_waiting_go(self):
        folder = Path(tempfile.mkdtemp())
        service = folder / "system.slice" / "homepage.service"
        service.mkdir(parents=True)
        for name, text in {
            "memory.stat": "anon 4096\nfile 8192\nother 1\npgmajfault 7\n",
            "memory.events": "high 3\noom 0\n",
            "memory.low": "58720256\n",
            "cpu.max": "max 100000\n",
            "cpu.stat": "usage_usec 2500000\nuser_usec 1\nthrottled_usec 400000\n",
            "io.stat": "8:0 rbytes=10 wbytes=20 rios=1 wios=2 dbytes=0\n8:16 rbytes=5 wbytes=0 rios=1 wios=0\n",
            "cpu.pressure": "some avg10=1.00 avg60=2.00 avg300=3.50 total=9\nfull avg10=0 avg60=0 avg300=0 total=0\n",
        }.items():
            (service / name).write_text(text, encoding="ascii")
        (folder / "upkeep.slice").mkdir()
        (folder / "upkeep.slice" / "cpu.stat").write_text("usage_usec 1000000\n", encoding="ascii")
        found = diag.cgroups(folder)
        self.assertEqual(list(found), ["system.slice", "homepage.service", "upkeep.slice"])
        self.assertEqual(found["upkeep.slice"]["cpu_seconds"], 1.0)
        one = found["homepage.service"]
        self.assertEqual((one["cpu_seconds"], one["held_seconds"]), (2.5, 0.4))
        self.assertEqual(one["memory"], {"anon": 4096, "file": 8192, "pgmajfault": 7})
        self.assertEqual(one["io"], {"rbytes": 15, "wbytes": 20, "rios": 2, "wios": 2})
        self.assertEqual(one["waiting"], {"cpu": "3.50"})
        self.assertEqual(one["limits"], {"cpu.max": "max 100000", "memory.low": "58720256"})
        self.assertEqual(diag.cgroups(folder / "none"), {})

    def test_all_units_are_asked_for_in_one_call(self):
        said = "Id=caddy.service\nMainPID=0\nActiveState=active\n\nId=gone.service\nActiveState=inactive"
        with mock.patch.object(diag, "run", return_value=said) as run:
            found = diag.shown(("caddy.service", "gone.service", "other.service"), "MainPID,ActiveState")
        run.assert_called_once()
        self.assertEqual(found["caddy.service"], {"MainPID": "0", "ActiveState": "active"})
        self.assertEqual(found["other.service"], {})
        self.assertEqual(diag.unit(found["gone.service"]), {"ActiveState": "inactive"})

    @unittest.skipUnless(Path("/proc/diskstats").exists(), "Linux")
    def test_disks_and_network_are_read(self):
        self.assertIn("disks", diag.storage())
        self.assertIn("Tcp.OutSegs", diag.network()["counted"])

    @unittest.skipUnless(hasattr(vmbench.os, "preadv"), "Linux")
    def test_the_bench_measures_every_part(self):
        folder = Path(tempfile.mkdtemp())
        big = folder / "big"
        big.write_bytes(bytes(3 << 20))
        self.assertEqual(vmbench.spread([3.0, 1.0, 2.0]), {"p50": 2.0, "p90": 3.0, "max": 3.0})
        self.assertEqual(vmbench.spread([]), {})
        self.assertIn("2", vmbench.bursts(1.0, sizes=(2,), rounds=1, pause=0))
        self.assertLessEqual(vmbench.steady(0.05)["running_share"], 1)
        self.assertGreater(vmbench.pair(0.05)["both"], 0)
        self.assertEqual(vmbench.biggest([folder, folder / "none"], 1 << 20), [big])
        self.assertLessEqual(vmbench.wait_for_quiet(share=0, step=0.01), 1)
        self.assertLess(vmbench.wait_for_quiet(share=2, step=0.01, longest=0.05), 1)  # a VM that is never quiet
        found = vmbench.disk([folder], folder, reads=3, blocks=1, writes=2)
        self.assertIn("p50", found["fsync_ms"])  # O_DIRECT is not taken by every file system: "error" then

    def test_a_database_is_read_whole_once_a_day(self):
        import sqlite3

        folder = Path(tempfile.mkdtemp())
        sqlite3.connect(folder / "a.sqlite3").execute("CREATE TABLE t (x)").connection.close()
        first = diag.databases(folder, now=1_000_000)
        self.assertEqual((first[0]["quick_check"], first[0]["checked"]), ("ok", 1_000_000))
        with mock.patch.object(diag.sqlite3, "connect") as connect:
            again = diag.databases(folder, first, now=1_000_300)
            connect.assert_not_called()
        self.assertEqual((again[0]["quick_check"], again[0]["checked"]), ("ok", 1_000_000))
        self.assertEqual(diag.databases(folder, again, now=1_000_000 + 90_000)[0]["checked"], 1_090_000)
        damaged = [{**first[0], "quick_check": "row 1 missing"}]
        self.assertEqual(diag.databases(folder, damaged, now=1_000_300)[0]["checked"], 1_000_300)

    def test_databases_names_a_file_that_is_not_sqlite(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "bad.sqlite3").write_bytes(b"not a database at all")
        import sqlite3

        sqlite3.connect(folder / "good.sqlite3").execute("CREATE TABLE t (x)").connection.close()
        found = {item["name"]: item for item in diag.databases(folder)}
        self.assertFalse(found["bad.sqlite3"]["sqlite_header"])
        self.assertEqual(found["good.sqlite3"]["quick_check"], "ok")

    def test_no_secret_value_is_kept(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "settings.json").write_text(
            json.dumps({"translation_source": "azure", "azure_region": "japaneast", "azure_api_key": "SECRET"}),
            encoding="utf-8",
        )
        found = diag.translation(folder)
        self.assertNotIn("SECRET", json.dumps(found))
        self.assertEqual(found["settings"]["translation_source"], "azure")

    def test_azure_key_is_read_from_the_plaintext_keyring(self):
        import base64

        coded = base64.encodebytes(b"k" * 84).decode()
        text = "[NewsHtmlReader]\nazure_5fapi_5fkey = \n" + "".join(f"\t{line}\n" for line in coded.splitlines())
        self.assertEqual(diag.azure_key(text), "k" * 84)
        self.assertEqual(diag.azure_key("[NewsHtmlReader]\n"), "")

    def test_probe_keeps_only_status_and_code_and_runs_hourly(self):
        import io
        import urllib.error

        body = io.BytesIO(json.dumps({"error": {"code": 401000, "message": "account details"}}).encode())
        error = urllib.error.HTTPError(diag.AZURE, 401, "Unauthorized", {}, body)
        with mock.patch.object(diag.urllib.request, "urlopen", side_effect=error) as opened:
            found = diag.azure_probe("SECRETKEY", "japaneast")
        self.assertEqual(found["with_region"], {"status": 401, "azure_code": 401000})
        self.assertNotIn("SECRETKEY", json.dumps(found))
        self.assertNotIn("account", json.dumps(found))
        self.assertEqual(opened.call_count, 2)
        recent = {"news_translation": {"azure_probe": {"at": diag.time.time(), "key_length": 1}}}
        with mock.patch.object(diag, "azure_key") as read:
            self.assertEqual(diag.probe({"settings": {}}, recent)["key_length"], 1)
        read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
