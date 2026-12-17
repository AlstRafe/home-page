"""負荷試験: many clients at once against a running server, then the percentiles and the failures.

    python deploy/loadtest.py http://127.0.0.1:5000 [--clients 16] [--seconds 20] [--p95 1.0] [--paths / /infra/]

Each client keeps one connection (as a browser does) and asks the paths in turn. Exit 1 when an answer was
not 2xx/3xx, a connection failed, or the slowest 5 % took longer than ``--p95`` seconds: CI runs it against the
portal on every push (.github/workflows/ci.yml, job Load), so a change that makes the list slow under load or
breaks it with many requests at once shows as a red run. Standard library only.
"""

from __future__ import annotations

import argparse
import http.client
import statistics
import sys
import threading
import time
from collections import Counter
from urllib.parse import urlsplit

PATHS = ("/", "/infra/", "/changes", "/status", "/robots.txt", "/sitemap.xml", "/portal.css", "/nowhere")
HEADERS = {"Accept": "text/html,*/*", "Accept-Encoding": "gzip", "Accept-Language": "ja", "User-Agent": "loadtest"}


def client(base: str, paths, until: float, times: list[float], failures: Counter, lock: threading.Lock) -> None:
    parts = urlsplit(base)
    make = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = make(parts.hostname, parts.port, timeout=30)
    index = 0
    while time.monotonic() < until:
        path = paths[index % len(paths)]
        index += 1
        began = time.monotonic()
        try:
            connection.request("GET", path, headers=HEADERS)
            answer = connection.getresponse()
            answer.read()
            ok = answer.status < 400 or (path == "/nowhere" and answer.status == 404)
            if answer.getheader("Connection", "").lower() == "close":
                connection.close()
        except (OSError, http.client.HTTPException) as error:
            connection.close()
            with lock:
                failures[f"{path}: {type(error).__name__}"] += 1
            continue
        took = time.monotonic() - began
        with lock:
            times.append(took)
            if not ok:
                failures[f"{path}: {answer.status}"] += 1
    connection.close()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python deploy/loadtest.py")
    parser.add_argument("base")
    parser.add_argument("--clients", type=int, default=16)
    parser.add_argument("--seconds", type=float, default=20.0)
    parser.add_argument("--p95", type=float, default=1.0, help="これより遅いと失敗（秒）")
    parser.add_argument("--paths", nargs="*", default=list(PATHS))
    args = parser.parse_args(argv)
    times: list[float] = []
    failures: Counter = Counter()
    lock = threading.Lock()
    until = time.monotonic() + args.seconds
    workers = [
        threading.Thread(target=client, args=(args.base.rstrip("/"), args.paths, until, times, failures, lock))
        for _ in range(args.clients)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    if not times:
        print("答えが 1 つもありませんでした", failures)
        return 1
    times.sort()
    cut = statistics.quantiles(times, n=100)
    p50, p95, p99 = cut[49], cut[94], cut[98]
    print(
        f"{len(times)} 件（{len(times) / args.seconds:.0f} 件/秒、{args.clients} 並列）"
        f" p50 {p50 * 1000:.0f} ms  p95 {p95 * 1000:.0f} ms  p99 {p99 * 1000:.0f} ms  最長 {times[-1] * 1000:.0f} ms"
    )
    bad = sum(failures.values())
    for what, count in failures.most_common(10):
        print(f"失敗: {what} ×{count}")
    if p95 > args.p95:
        print(f"p95 が {p95:.2f} 秒（{args.p95} 秒まで）")
    return 1 if bad or p95 > args.p95 else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
