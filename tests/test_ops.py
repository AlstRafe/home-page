"""/_ops: the VM's state for maintenance, only with the token (homepage/ops.py, deploy/diag.py)."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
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
