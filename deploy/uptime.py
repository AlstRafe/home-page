"""Is the public site answering right now? ``python deploy/uptime.py [--out result.json]``

The quick check that .github/workflows/uptime.yml runs every 15 minutes (livecheck.py is the full one
after each push). Asks each site's front page from the GitHub runner, each tried 3 times (the VM may
be busy or restarting for a few seconds), and asks Globalping's probes in Tokyo for / to see how long
a visitor in Japan waits (no key needed; when Globalping does not answer it is only left out).

With ``OPS_TOKEN`` in the environment (the Actions secret: ``Bearer …`` as /owner showed it, or the token
alone) it also reads /_ops: the VM's own alerts (deploy/diag.py budgets: CPU, memory, disk, a site process
that does not answer), a diag.json that stopped being written, and requests that raised. They go to
``alerts`` (the workflow keeps a second issue for them), never to "down".

Exit 1 = some page did not answer at all (the workflow then opens an issue, which GitHub notifies the
owner of; the next good run closes it). Slow pages are reported but are not "down".
Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import UTC, datetime, timedelta

import livecheck

PAGES = ("/robots.txt", "/", "/news/", "/infra/", "/val/", "/y2/")
GLOBALPING = "https://api.globalping.io/v1/measurements"
#: A visitor in Japan waiting longer than this (median of the probes) is reported as slow.
SLOW_MS = 8000


def pages(base: str) -> tuple[list[str], list[str]]:
    """(lines to print, pages that did not answer)."""
    lines, down = [], []
    for path in PAGES:
        try:
            status, _, _, seconds = livecheck.fetch(base + path)
        except ConnectionError as exc:
            lines.append(f"✗ {path}: 答えなし（{exc}）")
            down.append(path)
            continue
        mark = "✓" if status == 200 else "✗"
        lines.append(f"{mark} {path}: {status} {seconds:.2f}s{' （遅い）' if seconds > livecheck.SLOW_SECONDS else ''}")
        if status != 200:
            down.append(path)
    return lines, down


def _json(url: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        return json.loads(answer.read())


def japan(host: str, probes: int = 3) -> tuple[list[str], int | None, bool]:
    """(lines, median total ms, every probe failed) for / from Globalping's probes in Japan.
    When Globalping itself does not answer: (a note, None, False), so that is never "down"."""
    try:
        made = _json(
            GLOBALPING,
            {
                "type": "http",
                "target": host,
                "locations": [{"country": "JP", "limit": probes}],
                "measurementOptions": {"protocol": "HTTPS", "request": {"path": "/", "method": "GET"}},
            },
        )
        for _ in range(12):
            time.sleep(5)
            result = _json(f"{GLOBALPING}/{made['id']}")
            if result.get("status") != "in-progress":
                break
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as exc:
        return [f"（Globalping に聞けませんでした: {type(exc).__name__}）"], None, False
    lines, totals = [], []
    for item in result.get("results", []):
        probe, answer = item.get("probe", {}), item.get("result", {})
        total = answer.get("timings", {}).get("total")
        where = f"{probe.get('city', '?')} {str(probe.get('network', ''))[:20]}"
        if answer.get("statusCode") == 200 and isinstance(total, (int, float)):
            totals.append(int(total))
            lines.append(f"日本 {where}: {total / 1000:.2f}s")
        else:
            lines.append(f"日本 {where}: 失敗（{answer.get('status')} {answer.get('statusCode')}）")
    return lines, (int(statistics.median(totals)) if totals else None), bool(lines) and not totals


#: diag.json older than this (the timer writes it every 5 minutes) means the VM's own checks stopped.
DIAG_STALE_SECONDS = 20 * 60
#: The sites that run in processes of their own (homepage/split.py; /_ops?site=...).
SITE_PROCESSES = ("/news", "/val", "/y2")


def vm_alerts(base: str, token: str) -> list[str]:
    """What /_ops says is wrong inside the VM ([] when it cannot be read: the pages say whether it is up)."""
    if not token:
        return []
    header = token if token.startswith("Bearer ") else f"Bearer {token}"

    def read(query: str) -> dict | None:
        request = urllib.request.Request(
            base + "/_ops" + query, headers={"Authorization": header, "User-Agent": "uptime"}
        )
        with urllib.request.urlopen(request, timeout=30) as answer:
            found = json.loads(answer.read())
        return found if isinstance(found, dict) else None

    try:
        report = read("") or {}
    except urllib.error.HTTPError as error:
        return [
            f"/_ops が {error.code} を返しました（OPS_TOKEN が古い？ /owner で作り直して Actions の secret を更新）"
        ]
    except urllib.error.URLError, TimeoutError, OSError, ValueError:
        return []
    lasts = list(((report.get("requests") or {}).get("errors") or {}).get("last") or [])
    for site in SITE_PROCESSES:  # each site's own process keeps its own count (homepage/split.py)
        try:
            lasts += ((((read(f"?site={site}") or {}).get("requests") or {}).get("errors") or {}).get("last")) or []
        except urllib.error.URLError, TimeoutError, OSError, ValueError:
            continue
    alerts = [str(item) for item in (report.get("diag") or {}).get("alerts", [])]
    age = report.get("diag_age_seconds")
    if isinstance(age, (int, float)) and age > DIAG_STALE_SECONDS:
        alerts.append(f"VM の点検（sites-diag.timer）が {age // 60:.0f} 分止まっています")
    if "diag_error" in report:
        alerts.append(f"VM の点検結果が読めません: {report['diag_error']}")
    recent = Counter()
    for entry in lasts:
        try:
            at = datetime.strptime(str(entry["at"]), "%Y-%m-%dT%H:%M:%S%z")
        except KeyError, ValueError:
            continue
        if datetime.now(UTC) - at < timedelta(hours=1):
            recent[f"{entry.get('type', '?')} {str(entry.get('path', ''))[:60]}"] += 1
    if recent:  # the last hour only: an old one closes the issue again
        alerts.append(
            "この 1 時間のサーバーの例外: " + ", ".join(f"{key} ×{count}" for key, count in recent.most_common(5))
        )
    return alerts


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--base", default=livecheck.BASE)
    parser.add_argument("--out", help="write the result as JSON here (for the workflow)")
    args = parser.parse_args(argv)
    lines, down = pages(args.base)
    jp_lines, jp_ms, jp_down = japan(args.base.split("://", 1)[-1].rstrip("/"))
    if jp_down:
        down.append("日本からの /")
    slow = jp_ms is not None and jp_ms > SLOW_MS
    result = {
        "down": down,
        "slow": slow,
        "japan_ms": jp_ms,
        "at": time.strftime("%Y-%m-%d %H:%M JST", time.gmtime(time.time() + 9 * 3600)),
        "lines": lines + jp_lines,
        "alerts": vm_alerts(args.base, os.environ.get("OPS_TOKEN", "").strip()),
    }
    result["lines"] += [f"⚠ {item}" for item in result["alerts"]]
    print("\n".join(result["lines"]))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as file:
            json.dump(result, file, ensure_ascii=False)
    return 1 if down else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
