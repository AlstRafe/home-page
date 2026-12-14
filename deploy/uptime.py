"""Is the public site answering right now? ``python deploy/uptime.py [--out result.json]``

The quick check that .github/workflows/uptime.yml runs every 15 minutes (livecheck.py is the full one
after each push). Asks each site's front page from the GitHub runner, each tried 3 times (the VM may
be busy or restarting for a few seconds), and asks Globalping's probes in Tokyo for / to see how long
a visitor in Japan waits (no key needed; when Globalping does not answer it is only left out).

Exit 1 = some page did not answer at all (the workflow then opens an issue, which GitHub notifies the
owner of; the next good run closes it). Slow pages are reported but are not "down".
Standard library only.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request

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
    }
    print("\n".join(result["lines"]))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as file:
            json.dump(result, file, ensure_ascii=False)
    return 1 if down else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
