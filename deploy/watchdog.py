"""Restart the sites' server when it stops answering (sites-watchdog.timer, root, every minute).

Asks http://127.0.0.1:5000/robots.txt (the cheapest page; the VM's Caddy is not in the way). Three
failed minutes in a row and the server is restarted with ``systemctl restart homepage.service``.
A server that just started (startup takes up to about 45 s on the small VM), or a deploy in progress
(sites-update.service running), is left alone and the count starts again. At most RESTARTS_PER_HOUR
restarts an hour, so a server that does not come back (a broken push) is not restarted forever; the
external check (.github/workflows/uptime.yml) then says so. Caddy is started again if it stopped.

What it did goes to the journal (``journalctl -u sites-watchdog``) and to state/watchdog.json,
which diag.py includes in /_ops. Every answer (or the lack of one) is also counted per JST day in
state/uptime.json, with the outages of two minutes and more: the public /status page (homepage/health.py)
reads it. Standard library only (runs with the system Python).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

STATE = Path("/srv/sites/state/watchdog.json")
UPTIME = Path("/srv/sites/state/uptime.json")
#: Days of counts kept in UPTIME (the page shows 90), and outages kept.
KEEP_DAYS = 92
KEEP_OUTAGES = 30
#: Failed checks in a row that make an outage (one a minute).
OUTAGE_FAILS = 2
JST = timezone(timedelta(hours=9))
URL = "http://127.0.0.1:5000/robots.txt"
#: Seconds one check may take. The VM stalls for a few seconds now and then; that is not "down".
TIMEOUT = 20
#: Failed checks in a row (one a minute) before a restart.
FAILS = 3
#: A server younger than this is still starting: not checked.
GRACE = 180
RESTARTS_PER_HOUR = 3


def answers(url: str = URL, timeout: float = TIMEOUT) -> str | None:
    """None when the server answered with a page, otherwise why not."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as answer:
            answer.read(1024)
            return None if answer.status == 200 else f"HTTP {answer.status}"
    except urllib.error.HTTPError as exc:
        return f"HTTP {exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return type(exc).__name__ if not str(exc) else f"{type(exc).__name__}: {exc}"[:200]


def systemctl(*args: str) -> str:
    done = subprocess.run(["systemctl", *args], capture_output=True, text=True, timeout=120, check=False)
    return done.stdout.strip()


def unit_age(name: str) -> float | None:
    """Seconds since the unit became active, or None when it is not active."""
    if systemctl("is-active", name) != "active":
        return None
    since = systemctl("show", name, "-p", "ActiveEnterTimestampMonotonic", "--value")
    try:
        return time.monotonic() - int(since) / 1e6
    except ValueError:
        return None


def load(path: Path = STATE) -> dict:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except OSError, ValueError:
        return {}


def save(state: dict, path: Path = STATE, indent: int | None = 1) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=indent), encoding="utf-8")
    os.chmod(tmp, 0o644)  # the sites' server reads uptime.json (the watchdog runs as root)
    os.replace(tmp, path)


def record(data: dict, unit: str, now: float, problem: str | None, ms: int | None) -> dict:
    """Count one check of ``unit`` in ``data`` (state/uptime.json; pure, for the tests).

    {"units": {unit: {"days": {"2026-12-07": [answered, checks, total ms of the answered]},
                      "last": {"t", "ok", "ms", "why"}, "fails": n, "since": t}},
     "outages": [{"unit", "start", "end" (None while it lasts), "why"}]}"""
    units = data.setdefault("units", {})
    item = units.setdefault(unit, {})
    days = item.setdefault("days", {})
    day = datetime.fromtimestamp(now, JST).date().isoformat()
    answered, checks, total = (days.get(day) or [0, 0, 0])[:3]
    ok = problem is None
    days[day] = [answered + ok, checks + 1, total + ((ms or 0) if ok else 0)]
    for old in sorted(days)[:-KEEP_DAYS]:
        del days[old]
    item["last"] = {"t": round(now), "ok": ok, "ms": ms if ok else None, "why": problem}
    outages = data.setdefault("outages", [])
    open_one = next((o for o in reversed(outages) if o.get("unit") == unit and o.get("end") is None), None)
    if ok:
        item["fails"] = 0
        item.pop("since", None)
        if open_one is not None:
            open_one["end"] = round(now)
    else:
        item["fails"] = int(item.get("fails", 0)) + 1
        item.setdefault("since", round(now))
        if item["fails"] >= OUTAGE_FAILS and open_one is None:
            outages.append({"unit": unit, "start": item["since"], "end": None, "why": problem})
    data["outages"] = outages[-KEEP_OUTAGES:]
    return data


def step(state: dict, now: float, age: float | None, deploying: bool, problem: str | None) -> tuple[dict, str]:
    """The next state and what to do: "ok", "wait", "count" or "restart" (pure, for the tests)."""
    state = {**state, "checked": now}
    restarts = [t for t in state.get("restarts", []) if isinstance(t, (int, float)) and now - t < 3600]
    state["restarts"] = restarts
    if deploying or age is None or age < GRACE:
        # 起動中・更新中・停止中（停止は systemd の Restart=always に任せる）は数えない
        state["fails"] = 0
        return state, "wait"
    if problem is None:
        state["fails"] = 0
        state.pop("problem", None)
        return state, "ok"
    state["fails"] = int(state.get("fails", 0)) + 1
    state["problem"] = problem
    if state["fails"] < FAILS:
        return state, "count"
    if len(restarts) >= RESTARTS_PER_HOUR:
        return state, "count"  # 再起動しても戻らない: 何度も繰り返さない（外からの監視が知らせる）
    state["fails"] = 0
    state["restarts"] = [*restarts, now]
    state["last_restart"] = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now)), "why": problem}
    return state, "restart"


#: The sites' own processes (homepage/split.py) and where each answers; checked the same way, each on its own.
SITES = {
    "homepage-news.service": "http://127.0.0.1:5001/robots.txt",
    "homepage-val.service": "http://127.0.0.1:5002/robots.txt",
    "homepage-y2.service": "http://127.0.0.1:5003/robots.txt",
}


def check(unit: str, url: str, state: dict, deploying: bool, uptime: dict | None = None) -> dict:
    age = unit_age(unit)
    eligible = age is not None and age >= GRACE and not deploying
    started = time.monotonic()
    problem = answers(url) if age is not None else "inactive"
    ms = round((time.monotonic() - started) * 1000)
    if uptime is not None and (eligible or problem is None or (age is None and not deploying)):
        # 起動中・更新中に答えないのは数えない（訪問者から見て止まっているのは、止まった・答えないとき）
        record(uptime, unit, time.time(), problem, ms)
    state, action = step(state, time.time(), age, deploying, problem if eligible else None)
    if action == "count":
        print(f"{unit} が答えません（{state['fails']} 回目）: {problem}", flush=True)
    elif action == "restart":
        print(f"{unit} が {FAILS} 分続けて答えないので再起動します: {problem}", flush=True)
        systemctl("restart", unit)
    return state


def main() -> int:
    if systemctl("is-active", "caddy.service") not in ("active", "activating", "reloading"):
        print("Caddy が止まっていたので起動します", flush=True)
        systemctl("start", "caddy.service")
    deploying = systemctl("is-active", "sites-update.service") in ("active", "activating")
    state = load()
    uptime = load(UPTIME)
    sites = state.pop("sites", {}) if isinstance(state.get("sites"), dict) else {}
    state = check("homepage.service", URL, state, deploying, uptime)
    state["sites"] = {
        unit: check(unit, url, sites.get(unit) if isinstance(sites.get(unit), dict) else {}, deploying, uptime)
        for unit, url in SITES.items()
        if systemctl("is-enabled", unit) == "enabled"
    }
    save(state)
    save(uptime, UPTIME, indent=None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
