"""Restart the sites' server when it stops answering (sites-watchdog.timer, root, every minute).

Asks http://127.0.0.1:5000/robots.txt (the cheapest page; the VM's Caddy is not in the way). Three
failed minutes in a row and the server is restarted with ``systemctl restart homepage.service``.
A server that just started (startup takes up to about 45 s on the small VM), or a deploy in progress
(sites-update.service running), is left alone and the count starts again. At most RESTARTS_PER_HOUR
restarts an hour, so a server that does not come back (a broken push) is not restarted forever; the
external check (.github/workflows/uptime.yml) then says so. Caddy is started again if it stopped.

What it did goes to the journal (``journalctl -u sites-watchdog``) and to state/watchdog.json,
which diag.py includes in /_ops. Standard library only (runs with the system Python).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

STATE = Path("/srv/sites/state/watchdog.json")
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


def load() -> dict:
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def save(state: dict) -> None:
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, STATE)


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
}


def check(unit: str, url: str, state: dict, deploying: bool) -> dict:
    age = unit_age(unit)
    problem = answers(url) if age is not None and age >= GRACE and not deploying else None
    state, action = step(state, time.time(), age, deploying, problem)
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
    sites = state.pop("sites", {}) if isinstance(state.get("sites"), dict) else {}
    state = check("homepage.service", URL, state, deploying)
    state["sites"] = {
        unit: check(unit, url, sites.get(unit) if isinstance(sites.get(unit), dict) else {}, deploying)
        for unit, url in SITES.items()
        if systemctl("is-enabled", unit) == "enabled"
    }
    save(state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
