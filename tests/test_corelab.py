"""CoreLab のサーバー側（homepage/corelab.py）: 同期コードと解き方の比較。"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from test_homepage import call  # noqa: E402

import homepage  # noqa: E402
from homepage import corelab  # noqa: E402


class Store(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "c.sqlite3"

    def tearDown(self):
        corelab._opened.pop(self.path).close()
        self.dir.cleanup()

    def test_a_code_keeps_and_returns_the_data(self):
        status, r = corelab.sync({"op": "new", "data": {"a": 1}}, self.path, now=100)
        self.assertEqual(status, "200 OK")
        code = r["code"]
        self.assertRegex(code, r"^[A-HJ-NP-Z2-9]{12}$")
        self.assertEqual(corelab.sync({"op": "get", "code": code}, self.path, now=200)[1]["data"], {"a": 1})
        self.assertEqual(corelab.sync({"op": "put", "code": code, "data": {"b": 2}}, self.path, now=300)[0], "200 OK")
        self.assertEqual(corelab.sync({"op": "get", "code": code}, self.path, now=400)[1]["data"], {"b": 2})
        corelab.sync({"op": "drop", "code": code}, self.path, now=500)
        self.assertEqual(
            corelab.sync({"op": "get", "code": code}, self.path, now=600), ("404 Not Found", {"error": "missing"})
        )

    def test_unused_codes_go_after_90_days(self):
        code = corelab.sync({"op": "new", "data": {}}, self.path, now=0)[1]["code"]
        self.assertEqual(
            corelab.sync({"op": "get", "code": code}, self.path, now=corelab.KEEP_SECONDS - 1)[0], "200 OK"
        )
        later = 2 * corelab.KEEP_SECONDS
        self.assertEqual(corelab.sync({"op": "get", "code": code}, self.path, now=later)[0], "404 Not Found")

    def test_bad_requests(self):
        for body in ({}, {"op": "new"}, {"op": "new", "data": []}, {"op": "get", "code": "abc"}, {"op": "x"}):
            self.assertEqual(corelab.sync(body, self.path)[0], "400 Bad Request", body)
        big = {"op": "new", "data": {"x": "a" * (corelab.SYNC_BYTES + 1)}}
        self.assertEqual(corelab.sync(big, self.path)[0], "413 Content Too Large")
        with mock.patch.object(corelab, "CODES_MAX", 1):
            corelab.sync({"op": "new", "data": {}}, self.path)
            self.assertEqual(corelab.sync({"op": "new", "data": {}}, self.path)[1], {"error": "full"})

    def test_runs_are_counted_without_arguments(self):
        self.assertEqual(corelab.runs("basics-01", self.path)[1], {"n": 0})
        for lines, route in ((5, ["ls", "cat", "grep"]), (7, ["ls", "grep"]), (9, ["ls", "cat", "grep"])):
            ok = corelab.add_run(
                {"mission": "basics-01", "lines": lines, "seconds": lines * 10, "route": route}, self.path
            )
            self.assertEqual(ok[0], "200 OK")
        r = corelab.runs("basics-01", self.path)[1]
        self.assertEqual(r["n"], 3)
        self.assertEqual(r["lines"]["median"], 7)
        self.assertEqual(r["seconds"]["median"], 70)
        self.assertEqual(dict(map(tuple, r["commands"])), {"ls": 100, "grep": 100, "cat": 67})
        self.assertEqual(r["routes"], [{"route": ["ls", "cat", "grep"], "n": 2}])
        for bad in (
            {"mission": "Basics", "lines": 1, "seconds": 1, "route": []},
            {"mission": "basics-01", "lines": 0, "seconds": 1, "route": []},
            {"mission": "basics-01", "lines": 1, "seconds": 1, "route": ["echo hunter2 secret"]},
            {"mission": "basics-01", "lines": 1, "seconds": 1, "route": ["Password1"]},
            {"mission": "basics-01", "lines": True, "seconds": 1, "route": []},
        ):
            self.assertEqual(corelab.add_run(bad, self.path)[0], "400 Bad Request", bad)

    def test_only_the_newest_runs_are_kept(self):
        with mock.patch.object(corelab, "RUNS_PER_MISSION", 3):
            for i in range(1, 6):
                corelab.add_run({"mission": "m", "lines": i, "seconds": 1, "route": []}, self.path)
        self.assertEqual(corelab.runs("m", self.path)[1]["lines"]["median"], 4)  # 3, 4, 5 are left
        self.assertEqual(corelab.runs("m", self.path)[1]["n"], 3)


class Routes(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(corelab, "PATH", Path(self.dir.name) / "c.sqlite3")
        self.patch.start()
        self.app = homepage.build()

    def tearDown(self):
        con = corelab._opened.pop(corelab.PATH, None)
        if con:
            con.close()
        self.patch.stop()
        self.dir.cleanup()

    def post(self, path, data, **headers):
        body = json.dumps(data).encode()
        return call(
            self.app,
            path,
            "POST",
            CONTENT_TYPE="application/json",
            CONTENT_LENGTH=str(len(body)),
            **{"wsgi.input": io.BytesIO(body)},
            **headers,
        )

    def test_sync_and_runs_over_http(self):
        status, headers, body = self.post("/_corelab/sync", {"op": "new", "data": {"progress": {}}})
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        code = json.loads(body)["code"]
        status, _, body = self.post("/_corelab/sync", {"op": "get", "code": code})
        self.assertEqual(json.loads(body)["data"], {"progress": {}})
        self.assertEqual(
            self.post("/_corelab/runs", {"mission": "k8s-01", "lines": 3, "seconds": 40, "route": ["kubectl get"]})[0],
            200,
        )
        status, _, body = call(self.app, "/_corelab/runs?mission=k8s-01")
        self.assertEqual(json.loads(body)["commands"], [["kubectl get", 100]])

    def test_other_sites_cannot_post(self):
        status, _, _ = self.post("/_corelab/sync", {"op": "new", "data": {}}, HTTP_SEC_FETCH_SITE="cross-site")
        self.assertEqual(status, 400)
        self.assertEqual(call(self.app, "/_corelab/sync")[0], 405)


if __name__ == "__main__":
    unittest.main()
