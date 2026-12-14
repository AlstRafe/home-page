"""/_ops: the VM's state for maintenance, only with the token (homepage/ops.py, deploy/diag.py)."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy"))
import diag
from test_homepage import PUBLIC, H, call

import homepage
from homepage import ops

TOKEN = "test-token"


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

    def test_nothing_without_it(self):
        for header in ({}, {"HTTP_AUTHORIZATION": "Bearer wrong"}, {"HTTP_AUTHORIZATION": TOKEN}):
            self.assertEqual(call(self.portal, "/_ops", host=PUBLIC, **header)[0], 404)
        self.token_file.unlink()
        self.assertEqual(call(self.portal, "/_ops", HTTP_AUTHORIZATION=f"Bearer {TOKEN}")[0], 404)

    def test_a_new_token_replaces_the_old_and_only_its_hash_is_kept(self):
        token = ops.new_token()
        self.assertNotIn(token, self.token_file.read_text())
        self.assertEqual(call(self.portal, "/_ops", HTTP_AUTHORIZATION=f"Bearer {TOKEN}")[0], 404)
        self.assertEqual(call(self.portal, "/_ops", HTTP_AUTHORIZATION=f"Bearer {token}")[0], 200)

    def test_a_missing_state_file_is_said(self):
        self.diag.unlink()
        answer = json.loads(call(self.portal, "/_ops", HTTP_AUTHORIZATION=f"Bearer {TOKEN}")[2])
        self.assertIn("FileNotFoundError", answer["diag_error"])


class DiagTests(unittest.TestCase):
    def test_the_previous_boot_is_read_once_per_boot(self):
        kept = {"previous_boot": {"boot_id": "b1", "boots": ["kept"]}}
        with mock.patch.object(diag, "read", return_value="b1"), mock.patch.object(diag, "run") as run:
            self.assertEqual(diag.previous_boot(kept), kept["previous_boot"])
            run.assert_not_called()
        with mock.patch.object(diag, "read", return_value="b2"), mock.patch.object(diag, "run", return_value="x"):
            self.assertEqual(diag.previous_boot(kept)["boot_id"], "b2")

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
