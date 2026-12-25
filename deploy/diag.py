"""The VM's state as one JSON file for /_ops (homepage/ops.py): run by sites-diag.timer as root every few
minutes, because only root reads every unit's journal. It only reads, and keeps no key or secret value:
of the News Site settings it names the translation provider and whether a key is set, nothing more.
Once an hour it also asks Azure Translator whether the stored key is accepted (an empty text, which is
not charged) and keeps only the HTTP status and Azure's numeric error code.

    /srv/sites/python/python3 diag.py [OUT]      (default /srv/sites/state/diag.json, readable by the sites account)
"""

from __future__ import annotations

import base64
import configparser
import contextlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import deque
from pathlib import Path

ROOT = Path("/srv/sites")
NEWS = ROOT / "News Site" / "work" / "app" / "instance"
UNITS = (
    "homepage.service",
    "homepage-news.service",
    "homepage-val.service",
    "homepage-y2.service",
    "news-collector.service",
    "sites-backup.service",
    "sites-update.service",
    "sites-duckdns.service",
    "sites-keepalive.service",
    "sites-watchdog.service",
    "caddy.service",
)
#: Others whose CPU time is kept.
MORE_UNITS = (
    "sites-diag.service",
    "snap.oracle-cloud-agent.oracle-cloud-agent.service",
    "snap.oracle-cloud-agent.oracle-cloud-agent-updater.service",
    "apt-daily.service",
    "apt-daily-upgrade.service",
    "man-db.service",
    "snapd.service",
    "tailscaled.service",
    "ssh.service",
    "unattended-upgrades.service",
)
KEYRING = ROOT / ".local" / "share" / "python_keyring" / "keyring_pass.cfg"
AZURE = "https://api.cognitive.microsofttranslator.com/translate?api-version=3.0&to=ja"
#: Seconds between Azure key checks (the timer runs every 5 minutes).
PROBE_EVERY = 3600
#: Lines of each journal part kept (newest last).
LINES = 80
#: Error lines kept (the last 24 hours).
ERRORS = 120
DAY = 86400
#: 予算: each site process's CPU (share of one CPU, averaged between two runs, 5 minutes) and memory
#: (share of its unit's MemoryHigh). keepalive is left out: it burns CPU at night on purpose (Oracle's
#: idle reclaim), and the collector's hourly burst is its job.
CPU_BUDGET = {
    "homepage.service": 0.06,
    "homepage-news.service": 0.08,
    "homepage-val.service": 0.10,
    "homepage-y2.service": 0.08,
    "caddy.service": 0.04,
}
MEMORY_SHARE = 0.9
#: The whole VM: memory a new request can still get, free disk, and CPU waiting (PSI some avg300, %).
MIN_AVAILABLE_MB = 60
MIN_DISK_GB = 2.0
MAX_CPU_PRESSURE = 40.0
#: An over-budget reading counts after this many runs in a row (one slow run is no alert).
STRIKES = 2
#: 死活通知 (healthchecks.io などの dead man's switch): its ping URL, saved by the owner on /owner. Pinged every
#: run (``/fail`` with the alerts when there are any), so an e-mail comes when the VM stops pinging at all.
HEARTBEAT = ROOT / "state" / "heartbeat-url"
#: Fields journalctl hands over (the rest of each entry is never read).
FIELDS = "__REALTIME_TIMESTAMP,_SYSTEMD_UNIT,UNIT,PRIORITY,MESSAGE,_HOSTNAME,SYSLOG_IDENTIFIER,_PID"


def run(*command: str, timeout: float = 20) -> str:
    """A command's output. On timeout its whole process group is killed: a child left holding the pipe
    would otherwise keep the read waiting, and the timer starts no new run while one is still going."""
    try:
        with subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        ) as process:
            try:
                out, _ = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, 9)
                process.communicate()
                return f"timeout after {timeout} s"
        return (out or "").strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return f"{type(exc).__name__}: {exc}"


def tail(text: str, lines: int = LINES) -> list[str]:
    return text.splitlines()[-lines:]


def _line(entry: dict) -> str:
    """A journal entry as ``journalctl -o short-iso`` prints it."""
    stamp = int(entry.get("__REALTIME_TIMESTAMP") or 0) / 1e6
    message = entry.get("MESSAGE")
    if isinstance(message, list):  # bytes that are not UTF-8 come as a list of numbers
        message = bytes(value & 0xFF for value in message if isinstance(value, int)).decode("utf-8", "replace")
    who = entry.get("SYSLOG_IDENTIFIER") or "?"
    pid = f"[{entry['_PID']}]" if entry.get("_PID") else ""
    return f"{time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime(stamp))} {entry.get('_HOSTNAME', '')} {who}{pid}: {message}"


def _recent(lines: list, keep: int, now: float) -> list[str]:
    """The last ``keep`` lines of the last 24 hours (each starts with its UTC time)."""
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now - DAY))
    return [line for line in lines if isinstance(line, str) and line[:19] >= since][-keep:]


def journal(previous: dict, now: float | None = None) -> dict:
    """The units' journal lines and the errors of the last 24 hours, reading only what was written since
    the last run (its cursor): reading 24 hours of the 200 MB journal for each of 10 units every 5 minutes
    took this script 21 s and held the VM's I/O wait at 60-75 % (2026-12-14). The first run, or one whose
    cursor is gone (the journal was vacuumed), reads the 24 hours once."""
    now = time.time() if now is None else now
    old = previous.get("units") if isinstance(previous.get("units"), dict) else {}
    cursor = str(previous.get("journal_cursor") or "")
    for where in ([f"--after-cursor={cursor}"] if cursor else []) + ["--since=-24h"]:
        fresh = where.startswith("--since")
        units = {
            name: deque([] if fresh else (old.get(name) or {}).get("journal") or [], maxlen=LINES) for name in UNITS
        }
        errors = deque([] if fresh else previous.get("errors_24h") or [], maxlen=ERRORS)

        def keep(entry: dict, units=units, errors=errors) -> None:
            line = _line(entry)
            for name in {entry.get("_SYSTEMD_UNIT"), entry.get("UNIT")} & units.keys():
                units[name].append(line)
            if str(entry.get("PRIORITY", "6")).isdigit() and int(entry["PRIORITY"]) <= 3:
                errors.append(line)

        last = _read_journal(where, keep)
        if last is not None:
            return {
                "units": {name: _recent(list(lines), LINES, now) for name, lines in units.items()},
                "errors_24h": _recent(list(errors), ERRORS, now),
                "journal_cursor": last or cursor,
            }
    return {"units": {name: [] for name in UNITS}, "errors_24h": [], "journal_cursor": ""}


def _read_journal(where: str, keep, timeout: float = 60) -> str | None:
    """Hand each entry after ``where`` (a cursor or a time) to ``keep`` as it comes; the cursor of the
    last one ("" when there was none), or None when journalctl refused (a cursor that no longer exists)."""
    command = ["journalctl", "--no-pager", "-o", "json", f"--output-fields={FIELDS}", "--show-cursor", where]
    cursor, seen = "", False
    until = time.monotonic() + timeout
    try:
        with subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        ) as process:
            for raw in process.stdout or ():
                if raw.startswith("-- cursor: "):
                    cursor = raw[11:].strip()
                elif raw.startswith("{"):
                    try:
                        keep(json.loads(raw))
                        seen = True
                    except ValueError:
                        pass
                if time.monotonic() > until:  # a part of the journal is better than a run that never ends
                    os.killpg(process.pid, 9)
                    break
            code = process.wait()
    except OSError, subprocess.SubprocessError:
        return None
    return None if code != 0 and not seen else cursor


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


def shown(names, fields: str) -> dict[str, dict]:
    """``systemctl show`` of several units in one call (each call starts a process and wakes systemd: 32 of them every
    five minutes were most of what this script did): {unit: {field: value}}."""
    text = run("systemctl", "show", *names, "-p", f"Id,{fields}")
    blocks = [
        dict(line.split("=", 1) for line in block.splitlines() if "=" in line) for block in text.split("\n\n") if block
    ]
    by_id = {block.pop("Id", ""): block for block in blocks}
    return {name: by_id.get(name, {}) for name in names}


def unit(state: dict) -> dict:
    """What ``systemctl show`` said of a unit, with its main process's memory."""
    pid = state.get("MainPID", "0")
    if pid.isdigit() and pid != "0":
        try:
            status = Path(f"/proc/{pid}/status").read_text().splitlines()
            state.update({k: v.strip() for k, _, v in (s.partition(":") for s in status) if k in ("VmRSS", "VmSwap")})
        except OSError:
            pass
    return state


def databases(folder: Path = NEWS, previous: list | None = None, now: float | None = None) -> list[dict]:
    """Each SQLite file of News Site's instance/: size, age, whether it starts like SQLite, quick_check. That one reads
    the whole file, so it is made once a day (``checked``); an answer that was not "ok" is asked again every run."""
    now = time.time() if now is None else now
    known = {item.get("name"): item for item in previous or [] if isinstance(item, dict)}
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
            old = known.get(path.name) or {}
            if item["sqlite_header"] and old.get("quick_check") == "ok" and 0 <= now - old.get("checked", 0) < DAY:
                item.update(quick_check="ok", checked=old["checked"])
            elif item["sqlite_header"]:
                # immutable: root は -shm などを作らない（作るとサイトの sites アカウントが書けなくなる）
                with contextlib.closing(sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True, timeout=5)) as db:
                    item.update(quick_check=db.execute("PRAGMA quick_check").fetchone()[0], checked=round(now))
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
    store = configparser.ConfigParser(interpolation=None)
    try:
        store.read_string(KEYRING.read_text(encoding="utf-8"))
        found["stored_secret_names"] = sorted({name for section in store.sections() for name in store[section]})
    except (OSError, configparser.Error) as exc:
        found["keyring_error"] = f"{type(exc).__name__}: {exc}"
    return found


def azure_key(store_text: str) -> str:
    """News Site's Azure key from the keyrings.alt PlaintextKeyring file (base64 under NewsHtmlReader)."""
    store = configparser.ConfigParser(interpolation=None)
    store.read_string(store_text)
    raw = store.get("NewsHtmlReader", "azure_5fapi_5fkey", fallback="")
    return base64.b64decode("".join(raw.split())).decode("utf-8").strip() if raw.strip() else ""


def azure_probe(key: str, region: str) -> dict:
    """HTTP status and Azure's error code for one empty translation (free), with and without the region."""
    result: dict = {"key_length": len(key), "key_is_hex": all(c in "0123456789abcdefABCDEF" for c in key)}
    for label, with_region in (("with_region", True), ("without_region", False)):
        if label == "with_region" and not region:
            continue
        headers = {"Ocp-Apim-Subscription-Key": key, "Content-Type": "application/json"}
        if with_region:
            headers["Ocp-Apim-Subscription-Region"] = region
        request = urllib.request.Request(AZURE, data=b'[{"Text":""}]', headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                result[label] = {"status": response.status}
        except urllib.error.HTTPError as exc:
            code = None
            try:
                code = json.loads(exc.read(4096)).get("error", {}).get("code")
            except ValueError, AttributeError, OSError:
                pass
            # 本文のメッセージには契約の情報が入りうるので、数字のコードだけ残す
            result[label] = {"status": exc.code, "azure_code": code if isinstance(code, int) else None}
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            result[label] = {"error": type(exc).__name__}
    return result


def probe(found: dict, previous: dict) -> dict | None:
    """The hourly Azure key check; between checks the last result is kept."""
    old = previous.get("news_translation", {}).get("azure_probe")
    if isinstance(old, dict) and time.time() - old.get("at", 0) < PROBE_EVERY:
        return old
    if found.get("settings", {}).get("translation_source") == "relay":
        return None
    try:
        key = azure_key(KEYRING.read_text(encoding="utf-8"))
    except (OSError, configparser.Error, ValueError) as exc:
        return {"at": time.time(), "error": type(exc).__name__}
    if not key:
        return {"at": time.time(), "error": "no key"}
    return {"at": time.time(), **azure_probe(key, str(found.get("settings", {}).get("azure_region", "")).strip())}


def read(path: str) -> str:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def system() -> dict:
    """What tuning the VM needs: heaviest processes, memory/CPU pressure, swap traffic, kernel knobs, services."""
    vm = {}
    for line in read("/proc/vmstat").splitlines():
        key, _, value = line.partition(" ")
        if key in ("pswpin", "pswpout", "pgmajfault", "workingset_refault_anon", "workingset_refault_file"):
            vm[key] = int(value)
    cpu = read("/proc/stat").splitlines()[0].split()[1:] if read("/proc/stat") else []
    knobs = {}
    for name in (
        "vm/swappiness",
        "vm/vfs_cache_pressure",
        "vm/page-cluster",
        "vm/watermark_scale_factor",
        "vm/min_free_kbytes",
        "vm/dirty_background_bytes",
        "vm/dirty_bytes",
        "net/ipv4/tcp_congestion_control",
        "net/core/default_qdisc",
        "net/ipv4/tcp_slow_start_after_idle",
        "net/core/somaxconn",
        "net/core/rmem_max",
        "net/core/wmem_max",
        "net/ipv4/tcp_notsent_lowat",
    ):
        knobs[name] = read(f"/proc/sys/{name}")
    for name in ("enabled", "compressor", "zpool", "max_pool_percent", "shrinker_enabled"):
        knobs[f"zswap/{name}"] = read(f"/sys/module/zswap/parameters/{name}")
    knobs["lru_gen/enabled"] = read("/sys/kernel/mm/lru_gen/enabled")
    knobs["lru_gen/min_ttl_ms"] = read("/sys/kernel/mm/lru_gen/min_ttl_ms")
    knobs["thp"] = read("/sys/kernel/mm/transparent_hugepage/enabled")
    cpu_units = shown(UNITS + MORE_UNITS, "CPUUsageNSec,MemoryCurrent,ActiveState")
    return {
        "kernel": run("uname", "-r"),
        "nproc": run("nproc"),
        "cpu_stat": cpu,
        "pressure": {k: read(f"/proc/pressure/{k}").splitlines() for k in ("cpu", "memory", "io")},
        "vmstat": vm,
        "swaps": read("/proc/swaps").splitlines(),
        "knobs": knobs,
        "top_rss": tail(run("ps", "-eo", "pid,rss,pcpu,cputime,etime,comm,args", "--sort=-rss"), 400)[:25],
        "top_cpu": tail(run("ps", "-eo", "pid,rss,pcpu,cputime,etime,comm", "--sort=-cputime"), 400)[:15],
        "top_faults": tail(run("ps", "-eo", "pid,maj_flt,min_flt,etime,comm", "--sort=-maj_flt"), 400)[:12],
        "running_services": run(
            "systemctl", "list-units", "--type=service", "--state=running", "--no-legend", "--plain"
        ).splitlines(),
        "timers": run("systemctl", "list-timers", "--no-legend", "--plain").splitlines(),
        "unit_cpu": cpu_units,
        "journal_disk": run("journalctl", "--disk-usage"),
        "snaps": snaps(),
    }


#: Per service: what of its cgroup's files says where memory, disk reads and waiting go.
MEMORY_KEYS = (
    "anon",
    "file",
    "file_mapped",
    "kernel",
    "zswap",
    "zswapped",
    "workingset_refault_anon",
    "workingset_refault_file",
    "pgmajfault",
    "pgscan",
)


#: The limits that count at the moment (a changed unit file sets them on a running service with daemon-reload).
LIMITS = ("cpu.weight", "cpu.max", "memory.low", "memory.high", "memory.max", "io.max")


def _pairs(path: Path) -> dict[str, str]:
    return dict(line.split(" ", 1) for line in read(str(path)).splitlines() if " " in line)


def cgroup(folder: Path) -> dict:
    """One cgroup's counters since it was made. A slice's hold those of its services that ended as well."""
    pairs = _pairs(folder / "memory.stat")
    cpu = _pairs(folder / "cpu.stat")
    disk_io: dict = {}
    for line in read(str(folder / "io.stat")).splitlines():
        for part in line.split()[1:]:
            key, _, value = part.partition("=")
            if key in ("rbytes", "wbytes", "rios", "wios") and value.isdigit():
                disk_io[key] = disk_io.get(key, 0) + int(value)
    return {
        "cpu_seconds": round(int(cpu.get("usage_usec", 0)) / 1e6, 1),
        "held_seconds": round(int(cpu.get("throttled_usec", 0)) / 1e6, 1),
        "memory": {key: int(pairs[key]) for key in MEMORY_KEYS if pairs.get(key, "").isdigit()},
        "events": read(str(folder / "memory.events")).split(),
        "io": disk_io,
        "waiting": {
            kind: line.split("avg300=")[1].split()[0]
            for kind in ("cpu", "memory", "io")
            for line in read(str(folder / f"{kind}.pressure")).splitlines()[:1]
            if "avg300=" in line
        },
        "limits": {name: value for name in LIMITS if (value := read(str(folder / name)))},
    }


def cgroups(root: Path = Path("/sys/fs/cgroup")) -> dict:
    """The slices and each running service in them: CPU time, how long its CPUQuota held it, memory by kind, pages
    read back after they were dropped (refaults) and read from the disk (pgmajfault), bytes read and written, the
    share of the last five minutes its work stood waiting for CPU, memory and disk (PSI some avg300), its limits."""
    found = {}
    for part in ("system.slice", "upkeep.slice", "user.slice"):
        if (root / part).is_dir():
            found[part] = cgroup(root / part)
            found.update({item.name: cgroup(item) for item in sorted((root / part).glob("*.service"))})
    return found


def storage() -> dict:
    """The disks (reads, writes and the time they took since the boot), their queues' settings, how / is mounted,
    and whether anything uses iSCSI or multipath (their daemons hold 40 MB)."""
    disks = {}
    for line in read("/proc/diskstats").splitlines():
        fields = line.split()
        if len(fields) < 14 or not Path(f"/sys/block/{fields[2]}/device").exists():
            continue
        queue = f"/sys/block/{fields[2]}/queue"
        disks[fields[2]] = {
            "reads": int(fields[3]),
            "read_mb": int(fields[5]) // 2048,
            "read_ms": int(fields[6]),
            "writes": int(fields[7]),
            "written_mb": int(fields[9]) // 2048,
            "write_ms": int(fields[10]),
            "busy_ms": int(fields[12]),
            "settings": {
                name: read(f"{queue}/{name}")
                for name in ("scheduler", "read_ahead_kb", "nr_requests", "rotational", "write_cache", "wbt_lat_usec")
            },
        }
    return {
        "disks": disks,
        "root": [line for line in read("/proc/mounts").splitlines() if line.split()[1:2] == ["/"]],
        "iscsi_sessions": [item.name for item in Path("/sys/class/iscsi_session").glob("*")],
        "mapped": sorted(item.name for item in Path("/dev/mapper").glob("*")),
        "command_line": read("/proc/cmdline"),
    }


def network() -> dict:
    """TCP and UDP as the kernel counts them since the boot (sent again, connections it had no room for), and the
    route out (its window at the start, when set)."""
    counted: dict = {}
    for file, wanted in (
        ("/proc/net/snmp", {"Tcp": ("PassiveOpens", "OutSegs", "RetransSegs"), "Udp": ("InDatagrams", "RcvbufErrors")}),
        (
            "/proc/net/netstat",
            {"TcpExt": ("ListenOverflows", "ListenDrops", "TCPFastOpenPassive", "TCPTimeouts", "TCPLossProbes")},
        ),
    ):
        lines = read(file).splitlines()
        for names, values in zip(lines[::2], lines[1::2], strict=False):
            kind = names.partition(":")[0]
            row = dict(zip(names.split()[1:], values.split()[1:], strict=False))
            counted.update({f"{kind}.{name}": int(row[name]) for name in wanted.get(kind, ()) if name in row})
    return {"counted": counted, "route": run("ip", "-4", "route", "show", "default")}


def bench() -> dict:
    """What deploy/vmbench.py last measured (once per change of it)."""
    try:
        found = json.loads((ROOT / "state" / "bench.json").read_text(encoding="utf-8"))
    except OSError, ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def snaps(folder: Path = Path("/snap")) -> list[str]:
    """Each installed snap and the revision in use, from the folders: ``snap list`` asks snapd, which then
    stays awake (snapd used 4 h of CPU in 11 days, 2026-12-14)."""
    found = []
    for item in sorted(folder.iterdir()) if folder.is_dir() else []:
        current = item / "current"
        if current.is_symlink():
            found.append(f"{item.name} {os.readlink(current)}")
    return found


def watchdog() -> dict:
    """What deploy/watchdog (Go) last saw (failed checks in a row, restarts in the last hour)."""
    try:
        return json.loads((ROOT / "state" / "watchdog.json").read_text(encoding="utf-8"))
    except OSError, ValueError:
        return {}


def guarded(part) -> dict:
    """One part of the report; a failure there is reported instead of losing the whole file."""
    started = time.monotonic()
    try:
        found = part()
    except Exception as exc:  # noqa: BLE001 - the rest of the report still matters
        found = {"error": f"{type(exc).__name__}: {exc}"}
    found["seconds"] = round(time.monotonic() - started, 1)
    return found


#: Kernel lines that say why a boot ended badly (the VM hung for 2 days from 2026-12-02 01:30 JST and
#: only a reboot from the OCI console brought it back; the journal of that boot is what tells why).
TROUBLE = "Out of memory|oom-kill|Killed process|blocked for more than|hung_task|soft lockup|Kernel panic|BUG:"


def upgrades(path: Path = Path("/var/log/apt/history.log")) -> list[str]:
    """What apt last changed (Ubuntu's own updates too): when it began and ended, and the packages. A new library makes
    the servers start again (homepage/server.py)."""
    try:
        parts = path.read_text(encoding="utf-8", errors="replace").strip().split("\n\n")
    except OSError:
        return []
    return [" | ".join(line[:600] for line in part.splitlines()) for part in parts[-5:] if part]


def previous_boot(previous: dict | None = None) -> dict:
    """The boot before this one: when it started and ended, its kernel trouble lines and its last lines.
    It cannot change during a boot, so it is read once per boot (four journal scans every 5 minutes
    were most of this script's disk reads)."""
    boot = read("/proc/sys/kernel/random/boot_id")
    old = (previous or {}).get("previous_boot")
    if boot and isinstance(old, dict) and old.get("boot_id") == boot:
        return old
    return {
        "boot_id": boot,
        "boots": tail(run("journalctl", "--list-boots", "--no-pager"), 3),
        "kernel_trouble": tail(
            run("journalctl", "-b", "-1", "-k", "--grep", TROUBLE, "-o", "short-iso", "--no-pager"), 40
        ),
        "warnings": tail(run("journalctl", "-b", "-1", "-p", "warning", "-o", "short-iso", "--no-pager"), 40),
        "last": tail(run("journalctl", "-b", "-1", "-o", "short-iso", "--no-pager", "-n", "40"), 40),
    }


def versions() -> dict:
    """What the VM runs (every part should be the newest release) and how the last Python/Caddy switch went."""
    os_name = next(
        (
            line.split("=", 1)[1].strip('"')
            for line in read("/etc/os-release").splitlines()
            if line.startswith("PRETTY_NAME=")
        ),
        "",
    )
    return {
        "os": os_name,
        "python_sites": run(str(ROOT / "venv" / "bin" / "python"), "--version"),
        "python_venv": os.path.realpath(ROOT / "venv"),
        "python_system": run("/usr/bin/python3", "--version"),
        "caddy": (run("caddy", "version").splitlines() or [""])[-1],
        "python_failed": tail(read(str(ROOT / "state" / "python-failed")), 20),
        "caddy_failed": tail(read(str(ROOT / "state" / "caddy-failed")), 20),
    }


def _mb(value: str) -> float | None:
    return int(value) / 2**20 if value.isdigit() else None


def budgets(found: dict, previous: dict) -> tuple[list[str], dict]:
    """(alerts, strikes): what is over its budget now and has been for STRIKES runs in a row."""
    over: list[tuple[str, str]] = []
    now_cpu = (found.get("system") or {}).get("unit_cpu") or {}
    old_cpu = ((previous.get("system") or {}).get("unit_cpu")) or {}
    try:
        wall = time.mktime(time.strptime(found["collected"], "%Y-%m-%dT%H:%M:%S%z")) - time.mktime(
            time.strptime(previous["collected"], "%Y-%m-%dT%H:%M:%S%z")
        )
    except KeyError, TypeError, ValueError:
        wall = 0
    for name, budget in CPU_BUDGET.items():
        before = str((old_cpu.get(name) or {}).get("CPUUsageNSec", ""))
        after = str((now_cpu.get(name) or {}).get("CPUUsageNSec", ""))
        if wall > 60 and before.isdigit() and after.isdigit() and int(after) >= int(before):
            share = (int(after) - int(before)) / 1e9 / wall
            if share > budget:
                over.append((f"cpu {name}", f"{name} の CPU {share:.0%}（予算 {budget:.0%}）"))
    for name, info in (found.get("units") or {}).items():
        current, high = _mb(str(info.get("MemoryCurrent", ""))), _mb(str(info.get("MemoryHigh", "")))
        if current is not None and high and current > high * MEMORY_SHARE:
            over.append(
                (
                    f"memory {name}",
                    f"{name} のメモリ {current:.0f} MB（MemoryHigh {high:.0f} MB の {MEMORY_SHARE:.0%} 超）",
                )
            )
    available = str((found.get("memory") or {}).get("MemAvailable", "")).split()[0:1]
    if available and available[0].isdigit() and int(available[0]) / 1024 < MIN_AVAILABLE_MB:
        over.append(("memory vm", f"VM の空きメモリ {int(available[0]) / 1024:.0f} MB（{MIN_AVAILABLE_MB} MB 未満）"))
    if isinstance(found.get("disk_free_gb"), (int, float)) and found["disk_free_gb"] < MIN_DISK_GB:
        over.append(("disk", f"ディスクの空き {found['disk_free_gb']} GB（{MIN_DISK_GB} GB 未満）"))
    for line in ((found.get("system") or {}).get("pressure") or {}).get("cpu", [])[:1]:
        for part in line.split():
            if part.startswith("avg300="):
                value = float(part[7:])
                if value > MAX_CPU_PRESSURE:
                    over.append(("pressure cpu", f"CPU 待ち {value:.0f}%（5 分平均、{MAX_CPU_PRESSURE:.0f}% 超）"))
    old = previous.get("budget_strikes") if isinstance(previous.get("budget_strikes"), dict) else {}
    strikes = {key: int(old.get(key, 0)) + 1 for key, _ in over}
    return [text for key, text in over if strikes[key] >= STRIKES], strikes


def local_sites() -> list[str]:
    """Each site process on its own port, its cheapest page as the watchdog asks it (problems only)."""
    problems = []
    for port, path in ((5000, "/robots.txt"), (5001, "/robots.txt"), (5002, "/robots.txt"), (5003, "/robots.txt")):
        try:
            request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"User-Agent": "sites-diag"})
            with urllib.request.urlopen(request, timeout=20) as answer:
                if answer.status >= 500:
                    problems.append(f"{port}{path}: {answer.status}")
        except urllib.error.HTTPError as error:
            if error.code >= 500:
                problems.append(f"{port}{path}: {error.code}")
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            problems.append(f"{port}{path}: {type(error).__name__}")
    return problems


def heartbeat(alerts: list[str], path: Path = HEARTBEAT) -> str:
    """Pings the owner's dead man's switch (``/fail`` with the alerts when there are any). The result in a word."""
    try:
        url = path.read_text(encoding="utf-8").strip()
    except OSError:
        return "off"
    if not url.startswith("https://") or any(c.isspace() for c in url):
        return "bad url"
    target = url.rstrip("/") + ("/fail" if alerts else "")
    try:
        request = urllib.request.Request(target, data="\n".join(alerts).encode()[:9000], method="POST")
        with urllib.request.urlopen(request, timeout=15) as answer:
            return f"{answer.status}{' fail' if alerts else ''}"
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return f"{type(error).__name__}"


def collect(previous: dict | None = None) -> dict:
    previous = previous or {}
    disk = shutil.disk_usage("/")
    logs = journal(previous)
    states = shown(
        UNITS,
        "ActiveState,SubState,Result,NRestarts,MainPID,MemoryCurrent,MemoryHigh,MemorySwapCurrent,ExecMainStartTimestamp",
    )
    news_translation = translation()
    checked = probe(news_translation, previous)
    if checked:
        news_translation["azure_probe"] = checked
    found = {
        "collected": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "uptime": run("uptime"),
        "memory": memory(),
        "disk_free_gb": round(disk.free / 1e9, 1),
        "failed_units": run("systemctl", "--failed", "--no-legend", "--plain"),
        "errors_24h": logs["errors_24h"],
        "journal_cursor": logs["journal_cursor"],
        "units": {name: {**unit(state), "journal": logs["units"][name]} for name, state in states.items()},
        "previous_boot": previous_boot(previous),
        "news_databases": databases(previous=previous.get("news_databases")),
        "news_translation": news_translation,
        "watchdog": watchdog(),
        "versions": guarded(versions),
        "upgrades": upgrades(),
        "system": guarded(system),
        "services": guarded(cgroups),
        "storage": guarded(storage),
        "network": guarded(network),
        "bench": bench(),
        "backups": [
            f"{p.name} {p.stat().st_size // 1024} KB" for p in sorted((ROOT / "backup").glob("news-instance-*"))[-5:]
        ],
    }
    alerts, strikes = budgets(found, previous)
    down = local_sites()
    alerts += [f"サイトのプロセスが答えません: {item}" for item in down]
    found.update({"alerts": alerts, "budget_strikes": strikes, "heartbeat": heartbeat(alerts)})
    return found


def main(argv: list[str]) -> int:
    out = Path(argv[0]) if argv else ROOT / "state" / "diag.json"
    part = out.with_suffix(".part")
    try:
        previous = json.loads(out.read_text(encoding="utf-8"))
    except OSError, ValueError:
        previous = {}
    part.write_text(
        json.dumps(collect(previous if isinstance(previous, dict) else {}), ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    try:
        shutil.chown(part, "root", "sites")
    except LookupError, OSError:
        pass
    os.chmod(part, 0o640)
    part.replace(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
