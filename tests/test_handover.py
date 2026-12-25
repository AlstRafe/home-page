"""A new version takes over without closing the site (homepage/handover.py)."""

from __future__ import annotations

import http.client
import importlib.util
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from homepage import App, handover, i18n, server, split

#: A server of its own on homepage.server.serve: every answer names the version it read at its start, and its process.
SERVER = """
import os, sys, time
from pathlib import Path
sys.path.insert(0, {root!r})
from homepage import handover, server

here = Path(__file__).parent
version = (here / "version").read_text()
if version == "broken":
    raise ImportError("this version does not start")
handover.LOCK, handover.RETRY_SECONDS, server.LAST_SECONDS = here / "lock", 1.0, 0.2
if version == "stuck":
    time.sleep(60)

def app(environ, start_response):
    if environ["PATH_INFO"] == "/slow":
        time.sleep(0.5)
    body = f"{{version}} {{os.getpid()}}".encode()
    start_response("200 OK", [("Content-Type", "text/plain"), ("Content-Length", str(len(body)))])
    return [body]

def reason(rounds):
    now = (here / "version").read_text()
    return f"version {{now}}" if now not in ("", version) else None

raise SystemExit(server.serve(app, ["127.0.0.1"], int(sys.argv[1]), supervised=True, reason=reason, poll_seconds=0.05,
                              taken=handover.taken(), started=handover.ready))
"""


@unittest.skipUnless(sys.platform == "linux" and importlib.util.find_spec("waitress"), "Linux with waitress")
class HandoverTests(unittest.TestCase):
    """Real processes and a systemd that is only its socket."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "server.py").write_text(SERVER.format(root=str(ROOT)), encoding="utf-8")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.said: list[str] = []
        self.pids: set[int] = set()
        self.systemd = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.systemd.bind(str(self.folder / "notify"))
        self.listener = threading.Thread(target=self.listen, daemon=True)
        self.listener.start()
        self.addCleanup(self.end)

    def listen(self):
        while True:
            message, numbers, _, _ = socket.recv_fds(self.systemd, 1024, 4)
            if message == b"end":
                return
            self.said.append(message.decode())
            for number in numbers:
                os.close(number)  # systemd: "read"

    def end(self):
        for pid in self.pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if hasattr(self, "first"):
            self.first.wait(10)
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as to:
            to.sendto(b"end", str(self.folder / "notify"))
        self.listener.join(10)  # before its socket's number is another test's
        self.systemd.close()

    def version(self, name: str) -> None:
        (self.folder / "version.new").write_text(name, encoding="utf-8")
        (self.folder / "version.new").replace(self.folder / "version")

    def start(self, name: str, seconds: float = 20.0) -> None:
        self.version(name)
        self.first = subprocess.Popen(
            [sys.executable, "server.py", str(self.port)],
            cwd=self.folder,
            env=os.environ | {"NOTIFY_SOCKET": str(self.folder / "notify")},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.pids.add(self.first.pid)
        self.assertEqual(self.wait_for(name, seconds), self.first.pid)

    def ask(self, path: str = "/") -> tuple[str, int]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        connection.request("GET", path)
        name, pid = connection.getresponse().read().decode().split()
        connection.close()
        self.pids.add(int(pid))
        return name, int(pid)

    def wait_for(self, name: str, seconds: float = 20.0) -> int:
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            try:
                now, pid = self.ask()
                if now == name:
                    return pid
            except OSError:
                pass
            time.sleep(0.02)
        self.fail(f"{name} did not answer")

    def test_no_request_is_lost_while_the_next_version_takes_over(self):
        self.start("one")
        stop, answers, lost = threading.Event(), [], []

        def visitor(path):
            while not stop.is_set():
                try:
                    answers.append(self.ask(path)[0])
                except (OSError, http.client.HTTPException, ValueError) as exc:
                    lost.append(repr(exc))

        visitors = [threading.Thread(target=visitor, args=(path,)) for path in ("/", "/", "/slow")]
        for thread in visitors:
            thread.start()
        self.version("two")
        pid = self.wait_for("two")
        self.assertEqual(self.first.wait(15), server.RESTART_EXIT_CODE)  # the old one ends by itself
        stop.set()
        for thread in visitors:
            thread.join(10)
        self.assertEqual(lost, [])
        self.assertEqual(set(answers), {"one", "two"})
        self.assertEqual(self.said, [f"MAINPID={pid}", "BARRIER=1"])  # which process the service is now
        self.version("three")  # and so on: the sockets and the way to say it go along
        self.assertEqual(self.wait_for("three"), int(self.said[2].partition("=")[2]))

    def test_a_version_that_does_not_start_never_goes_live(self):
        self.start("one")
        self.version("broken")
        until = time.monotonic() + 2.5  # two tries
        while time.monotonic() < until:
            self.assertEqual(self.ask(), ("one", self.first.pid))
            time.sleep(0.05)
        self.assertEqual(self.said, [])
        self.version("two")  # the next one is tried at once
        self.wait_for("two")

    def test_a_version_that_takes_too_long_is_ended(self):
        self.version("stuck")
        ours = [sys.executable, str(self.folder / "server.py"), str(self.port)]
        with socket.create_server(("127.0.0.1", self.port)) as listening, mock.patch.object(handover, "SECONDS", 0.5):
            began = time.monotonic()
            self.assertFalse(handover.start([listening], ours, self.folder / "lock"))
            self.assertLess(time.monotonic() - began, 5)
            self.assertFalse(
                handover.start([listening], ["/nowhere/python"], self.folder / "lock")
            )  # nor one that is not there


class TakingOverTests(unittest.TestCase):
    """What a successor does before it says that it is ready (homepage/server.py main)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = Path(folder.name) / "sites.toml"
        self.config.write_text(
            '[server]\nport = 5099\nlisten = "local"\n[[site]]\nmount = "/shop"\npython = "Shop"\nentry = "shop:site"\n',
            encoding="utf-8",
        )
        self.did: list[str] = []
        self.status = "200 OK"

    def shop(self, environ, start_response):
        self.did.append("page")
        start_response(self.status, [("Content-Type", "text/html")])
        return [b"<!doctype html><title>x</title>"]

    def run_main(self, taken, sites=None) -> int:
        app = App(
            "/shop",
            "/shop",
            self.shop,
            "Shop",
            preview=lambda lang: self.did.append(f"preview {lang}"),
            ready=lambda seconds: self.did.append("ready"),
        )

        def serve(app, hosts, port, *, supervised, reason, taken, started):
            self.did.append("serve")
            started()
            return 0

        with (
            mock.patch.dict(os.environ, {"HOME_SUPERVISED": "1", "HOME_ONLY": "/shop"}),
            mock.patch.object(handover, "taken", return_value=taken),
            mock.patch.object(server, "load_python_sites", return_value=([app] if sites is None else sites, [])),
            mock.patch.object(server, "serve", serve),
            mock.patch.object(server, "settle"),
            mock.patch.object(server.packed, "folder", None),
            mock.patch.object(server.StaticFiles, "LOOK_SECONDS", 0.0),
            mock.patch.object(server.gc, "callbacks", []),
            mock.patch.object(server.warm.time, "sleep"),
            mock.patch.object(server.warm.threading, "Thread"),
            mock.patch.object(split, "key", return_value="k"),
            mock.patch.object(split, "write_info", side_effect=lambda site: self.did.append("live")),
            mock.patch.object(sys, "stderr"),
        ):
            return server.main(["--config", str(self.config)])

    def test_the_first_pages_come_before_the_visitors(self):
        self.assertEqual(self.run_main([object()]), 0)
        previews = [f"preview {lang}" for lang in i18n.LANGS]
        self.assertEqual([*dict.fromkeys(self.did)], ["page", "ready", *previews, "serve", "live"])

    def test_a_start_with_nothing_to_take_over_answers_at_once(self):
        self.assertEqual(self.run_main([]), 0)
        self.assertEqual(self.did, ["serve", "live"])

    def test_a_version_whose_first_page_fails_or_whose_site_is_missing_does_not_take_over(self):
        self.status = "500 Internal Server Error"
        self.assertEqual(self.run_main([object()]), 1)
        self.assertNotIn("serve", self.did)
        self.assertEqual(self.run_main([object()], sites=[]), 1)
        self.assertNotIn("serve", self.did)
        self.assertEqual(self.run_main([], sites=[]), 0)  # with none to go on, it says what is wrong instead

    def test_an_address_that_went_or_came_since(self):
        with (
            socket.create_server(("127.0.0.1", 0)) as kept,
            socket.create_server(("127.0.0.1", 0)) as gone,
        ):
            port = kept.getsockname()[1]
            self.assertEqual(server._sockets(["127.0.0.1"], port, [kept, gone]), [kept])
            self.assertEqual(gone.fileno(), -1)
            self.assertGreater(kept.fileno(), 0)
        made = server._sockets(["127.0.0.1"], port, [])
        self.assertEqual([sock.getsockname() for sock in made], [("127.0.0.1", port)])
        made[0].close()


if __name__ == "__main__":
    unittest.main()
