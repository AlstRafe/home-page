"""The VM's state as one JSON file for /_ops (homepage/ops.py): run by sites-diag.timer as root every few
minutes, because only root reads every unit's journal. It only reads, and keeps no key or secret value:
of the News Site settings it names the translation provider and whether a key is set, nothing more.

    python3 diag.py [OUT]      (default /srv/sites/state/diag.json, readable by the sites account)
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path("/srv/sites")
NEWS = ROOT / "News Site" / "work" / "app" / "instance"
UNITS = (
    "homepage.service",
    "news-collector.service",
    "sites-backup.service",
    "sites-update.service",
    "sites-duckdns.service",
    "sites-keepalive.service",
    "caddy.service",
)
#: Lines of each journal part kept (newest last).
LINES = 80


def run(*command: str, timeout: float = 20) -> str:
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
        return (done.stdout + done.stderr).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return f"{type(exc).__name__}: {exc}"


def tail(text: str, lines: int = LINES) -> list[str]:
    return text.splitlines()[-lines:]


def memory() -> dict:
    found = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, _, value = line.partition(":")
            if key in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree", "Cached"):
                found[key] = value.strip()
    except OSError:
        pass
    return found


def unit(name: str) -> dict:
    fields = "ActiveState,SubState,Result,NRestarts,MainPID,MemoryCurrent,MemorySwapCurrent,ExecMainStartTimestamp"
    shown = dict(
        line.split("=", 1) for line in run("systemctl", "show", name, "-p", fields).splitlines() if "=" in line
    )
    pid = shown.get("MainPID", "0")
    if pid.isdigit() and pid != "0":
        try:
            status = Path(f"/proc/{pid}/status").read_text().splitlines()
            shown.update({k: v.strip() for k, _, v in (s.partition(":") for s in status) if k in ("VmRSS", "VmSwap")})
        except OSError:
            pass
    shown["journal"] = tail(
        run("journalctl", "-u", name, "--since", "-24h", "-o", "short-iso", "--no-pager", "-n", str(LINES))
    )
    return shown


def databases(folder: Path = NEWS) -> list[dict]:
    """Each SQLite file of News Site's instance/: size, age, whether it starts like SQLite, quick_check."""
    found = []
    for path in sorted(folder.glob("*.sqlite3")) if folder.is_dir() else []:
        item: dict = {"name": path.name}
        try:
            stat = path.stat()
            with path.open("rb") as file:
                head = file.read(16)
            item.update(bytes=stat.st_size, modified=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(stat.st_mtime)))
            item["sqlite_header"] = head == b"SQLite format 3\x00"
            item["head_hex"] = head.hex()
            if item["sqlite_header"]:
                # immutable: root は -shm などを作らない（作るとサイトの sites アカウントが書けなくなる）
                with sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True, timeout=5) as db:
                    item["quick_check"] = db.execute("PRAGMA quick_check").fetchone()[0]
        except (OSError, sqlite3.Error) as exc:
            item["error"] = f"{type(exc).__name__}: {exc}"
        found.append(item)
    return found


def translation(folder: Path = NEWS) -> dict:
    """The provider News Site translates with and whether a key is stored (never the key)."""
    found: dict = {}
    try:
        settings = json.loads((folder / "settings.json").read_text(encoding="utf-8"))
        found["settings"] = {
            key: value for key, value in settings.items() if "key" not in key.lower() and "translat" in key.lower()
        }
        found["settings"].update({k: v for k, v in settings.items() if k in ("azure_region", "translation_source")})
    except (OSError, ValueError) as exc:
        found["settings_error"] = f"{type(exc).__name__}: {exc}"
    store = ROOT / ".local" / "share" / "python_keyring" / "keyring_pass.cfg"
    try:
        names = [line.split("=", 1)[0].strip() for line in store.read_text().splitlines() if "=" in line]
        found["stored_secret_names"] = sorted(set(names))
    except OSError as exc:
        found["keyring_error"] = f"{type(exc).__name__}: {exc}"
    return found


def collect() -> dict:
    disk = shutil.disk_usage("/")
    return {
        "collected": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "uptime": run("uptime"),
        "memory": memory(),
        "disk_free_gb": round(disk.free / 1e9, 1),
        "failed_units": run("systemctl", "--failed", "--no-legend", "--plain"),
        "errors_24h": tail(run("journalctl", "-p", "err", "--since", "-24h", "-o", "short-iso", "--no-pager"), 120),
        "units": {name: unit(name) for name in UNITS},
        "news_databases": databases(),
        "news_translation": translation(),
        "backups": [
            f"{p.name} {p.stat().st_size // 1024} KB" for p in sorted((ROOT / "backup").glob("news-instance-*"))[-5:]
        ],
    }


def main(argv: list[str]) -> int:
    out = Path(argv[0]) if argv else ROOT / "state" / "diag.json"
    part = out.with_suffix(".part")
    part.write_text(json.dumps(collect(), ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        shutil.chown(part, "root", "sites")
    except (LookupError, OSError):
        pass
    os.chmod(part, 0o640)
    part.replace(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
