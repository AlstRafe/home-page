"""``/_ops``: the VM's state for maintenance from outside (a Claude cloud session can reach only HTTPS).

Answers only a request with ``Authorization: Bearer <token>`` whose SHA-256 is in ``TOKEN_FILE``.
The owner makes the token on /owner (signed in): only its hash is kept on the VM, so the token is in no
repository and passes through no chat. A new token does not end the one in use: that one goes on until the
new one is used for the first time, so one press of a button never cuts off whoever watches the VM.
Anything else is the portal's ordinary 404, so the address says nothing about itself. It only reads: what
deploy/diag.py (root, every few minutes) last wrote to ``state/diag.json``, plus this server process's own
memory right now. Nothing can be run through it.

Query (any mix): ``memory=1`` (what this process holds), ``profile=N`` (N seconds, at most 60, of
which threads burn CPU and where: /proc per thread plus sampled stacks), ``site=/val`` (the same,
answered by that site's own process, homepage/split.py). Every answer carries ``requests``: what this
process was asked since it started, by address prefix, with the time spent and its percentiles
(p50/p95/p99), the CPU and the pages read from the disk, the answers by status class, ``cold`` (the first request
after two idle minutes: what a visitor of a small site mostly gets), and ``errors``: the exceptions by kind and address with
the last few tracebacks (each one also goes to the journal as one JSON line, ``"event": "error"``).
"""

from __future__ import annotations

import bisect
import gc
import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time
import traceback
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs

from homepage import crawlers

try:  # what the kernel counts per thread (Linux only)
    import resource
except ImportError:  # Windows
    resource = None

STATE = Path(__file__).resolve().parents[2] / "state"
#: The maintenance tokens, beside owner.json, one a line: SHA-256 (hex), when it was made and when it was first used
#: (0: not yet). The one in use first, then those made since. No file: /_ops is off.
TOKEN_FILE = STATE / "ops-token.sha256"
#: So many new tokens that nobody has used yet are good at the same time (a second press, a page read again).
TOKENS_WAITING = 2
#: How long /owner goes on showing a new token: a phone reads the page again when its owner comes back from the app
#: the token is saved in.
SHOWN_SECONDS = 600.0
#: deploy/backup.py's newest copy, encrypted (only the owner's PC can read it): /_ops/backup hands it out.
OFFSITE = STATE.parent / "backup" / "offsite.tar.gz.age"
#: Where deploy/diag.py writes.
DIAG = STATE / "diag.json"
#: An answer at most this big (the journal parts are cut by diag.py already).
MAX_BYTES = 2 * 1024 * 1024
#: ``profile=N`` samples the stacks this often. The sampling thread's own CPU is reported apart
#: ("(profile)"), so the numbers of the others are theirs.
SAMPLE_SECONDS = 0.05
PROFILE_LIMIT = 60
#: Kernel clock ticks per second, for /proc/<pid>/task/<tid>/stat's utime and stime.
TICKS = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
#: Distinct address prefixes counted at most (scanners make up endless paths).
TALLY_KEYS = 200
#: Upper ends (seconds) of the buckets the percentiles are read from: 5 ms, 10 ms ... about 82 s,
#: doubling (a percentile is the bucket's upper end, at most twice the true value: enough to see
#: "p95 0.08 s" turn into "p95 5 s"). Constant memory per prefix, a bisect per request.
BUCKETS = tuple(0.005 * 2**step for step in range(15))
#: The last tracebacks kept for /_ops (the journal has them all).
ERRORS_KEPT = 20
#: A request that comes after this long without one is a visitor who finds the server cold: tallied apart ("cold").
IDLE_SECONDS = 120.0
#: Clients of the VM itself: they neither wake a server for a visitor nor are one.
OWN_AGENTS = ("sites-watchdog", "sites-diag", "sites-warmup")


def used() -> tuple[float, int]:
    """(CPU seconds, pages read from the disk) of this thread so far: before and after a request they say whether
    it computed, waited for memory that had been put away, or waited for something else."""
    if resource is None or not hasattr(resource, "RUSAGE_THREAD"):
        return time.thread_time(), 0
    now = resource.getrusage(resource.RUSAGE_THREAD)
    return now.ru_utime + now.ru_stime, now.ru_majflt


@dataclass(frozen=True)
class Token:
    """A maintenance token as the VM knows it. ``made`` and ``used`` (its first use) in seconds since 1970; a line
    from before 2026-12-25 is the hash alone: made at -1 (not known), and in use."""

    hash: str
    made: int = -1
    used: int = -1


_token_lock = threading.Lock()
#: The newest token itself and until when it is shown (in memory only: a restart forgets it).
_shown = ("", 0.0)


def tokens() -> list[Token]:
    """The maintenance tokens that work now: the one in use, then those waiting for their first use."""
    try:
        lines = TOKEN_FILE.read_text(encoding="ascii").splitlines()
    except OSError, UnicodeDecodeError:
        return []
    found = []
    for line in lines:
        known, *times = line.split() or [""]
        if known:
            found.append(Token(known, *(int(word) if word.isdecimal() else -1 for word in times[:2])))
    return found


def _keep(kept: list[Token]) -> None:
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    part = TOKEN_FILE.with_suffix(".part")
    part.write_text("".join(f"{one.hash} {one.made} {one.used}\n" for one in kept), encoding="ascii")
    os.chmod(part, 0o600)
    part.replace(TOKEN_FILE)


def new_token(now: float | None = None) -> str:
    """A new maintenance token. Only its hash is written. What is in use goes on until this one is first used."""
    global _shown
    now = time.time() if now is None else now
    token = secrets.token_urlsafe(32)
    with _token_lock:
        known = tokens()
        waiting = [one for one in known if not one.used]
        waiting.append(Token(hashlib.sha256(token.encode()).hexdigest(), int(now), 0))
        _keep([*(one for one in known if one.used), *waiting[-TOKENS_WAITING:]])
        _shown = token, now + SHOWN_SECONDS
    return token


def shown_token(now: float | None = None) -> str:
    """The token just made, for /owner: for ``SHOWN_SECONDS`` or until it is used, then ""."""
    now = time.time() if now is None else now
    token, until = _shown
    if not token or now >= until:
        return ""
    made = hashlib.sha256(token.encode()).hexdigest()
    return token if any(one.hash == made and not one.used for one in tokens()) else ""


def end_tokens() -> None:
    """No token works from now on."""
    global _shown
    with _token_lock:
        TOKEN_FILE.unlink(missing_ok=True)
        _shown = "", 0.0


def allowed(environ) -> bool:
    """Whether the request carries a maintenance token. The first use of a new one ends all the others."""
    global _shown
    header = environ.get("HTTP_AUTHORIZATION", "")
    if not header.startswith("Bearer "):
        return False
    given = hashlib.sha256(header[7:].strip().encode("utf-8", "replace")).hexdigest()
    with _token_lock:
        found = next((one for one in tokens() if hmac.compare_digest(given, one.hash)), None)
        if found is not None and not found.used:
            try:
                _keep([Token(found.hash, found.made, int(time.time()))])
            except OSError:
                pass  # the token is right all the same
            _shown = "", 0.0
    return found is not None


#: diag.py's last run as last_check() gave it, and the file it was read from.
_checked: tuple = (None, {})


def last_check() -> dict:
    """What /owner shows of deploy/diag.py's last run: ``at`` (seconds since 1970), ``alerts``, ``backups`` and
    ``heartbeat``, or {} without one. The file is long: read again only when diag.py wrote it anew."""
    global _checked
    try:
        info = DIAG.stat()
        stamp = DIAG, info.st_mtime_ns, info.st_size
        if _checked[0] != stamp:
            found = json.loads(DIAG.read_text(encoding="utf-8"))
            lists = {key: [str(one) for one in found.get(key) or []] for key in ("alerts", "backups")}
            _checked = stamp, {"at": info.st_mtime, "heartbeat": str(found.get("heartbeat", "")), **lists}
    except OSError, ValueError, AttributeError, TypeError:
        return {}
    return _checked[1]


def _process() -> dict:
    """This server's own memory and threads (/proc/self/status; empty where there is no /proc)."""
    found: dict = {"pid": os.getpid()}
    try:
        for line in Path("/proc/self/status").read_text(encoding="ascii", errors="replace").splitlines():
            key, _, value = line.partition(":")
            if key in ("VmRSS", "VmHWM", "VmSwap", "VmSize", "Threads"):
                found[key] = value.strip()
    except OSError:
        pass
    if resource is not None:
        now = resource.getrusage(resource.RUSAGE_SELF)
        found.update(cpu_seconds=round(now.ru_utime + now.ru_stime, 1), disk_pages=now.ru_majflt)
    if PAUSES in gc.callbacks:
        found["gc_pauses"] = PAUSES.report()
    return found


#: Packages whose module-level containers ``memory()`` measures (the sites' own code).
OWN_PACKAGES = ("homepage", "newsreader", "valtracker", "corelab")


def memory() -> dict:
    """What this process holds, to find what grows (``/_ops?memory=1``; a few seconds of CPU):
    live objects by type, Python's own allocator in use, and the biggest module-level containers
    of the sites' code (caches). RSS far above ``allocated`` means freed memory not returned."""
    settled = gc.get_freeze_count() > 0  # server.settle: what was loaded at the start is out of the collector's sight
    gc.unfreeze()
    gc.collect()
    objects = gc.get_objects()
    types = Counter(type(item).__name__ for item in objects)
    containers = []
    for name, module in list(sys.modules.items()):
        if not name.startswith(OWN_PACKAGES):
            continue
        for attribute, value in list(vars(module).items()):
            if isinstance(value, (dict, list, set, tuple)) and not attribute.startswith("__"):
                try:
                    size = len(value)
                except TypeError:
                    continue
                if size >= 50:
                    containers.append((size, f"{name}.{attribute}"))
    containers.sort(reverse=True)
    found = {
        "gc_objects": len(objects),
        "allocated_blocks": sys.getallocatedblocks(),
        "types": dict(types.most_common(25)),
        "containers": {label: size for size, label in containers[:30]},
        "threads": sorted(thread.name for thread in threading.enumerate()),
        "lists": _lists(objects),
    }
    del objects
    if settled:
        gc.freeze()
    return found


def percentiles(counts: list[int]) -> dict:
    """{"p50": s, "p95": s, "p99": s} from bucket counts (BUCKETS, plus one more for anything slower)."""
    total = sum(counts)
    found = {}
    for name, share in (("p50", 0.5), ("p95", 0.95), ("p99", 0.99)):
        if not total:
            found[name] = 0.0
            continue
        wanted, seen = share * total, 0
        for index, count in enumerate(counts):
            seen += count
            if seen >= wanted:
                found[name] = BUCKETS[index] if index < len(BUCKETS) else round(BUCKETS[-1] * 2, 1)
                break
    return found


def log(event: str, **fields) -> None:
    """One JSON line in the journal (stderr), so the VM's errors can be counted and searched by field
    (``journalctl -u homepage -o cat | grep '"event": "error"'``)."""
    line = {"event": event, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **fields}
    # one write, its line end too: print() writes that by itself, and another thread's text could come in between
    sys.stderr.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
    sys.stderr.flush()


class Tally:
    """What this process is asked: per address prefix (two path segments) and kind of client
    (homepage.crawlers.kind), how many, how many seconds until the answer started (total, longest and
    the percentiles), how many answers of each status class, and which non-browser User-Agents asked
    most; plus the exceptions (``error``). A dict update under a lock per request."""

    def __init__(self) -> None:
        self.started = time.time()
        self._lock = threading.Lock()
        self._rows: dict[str, list] = defaultdict(lambda: [0, 0.0, 0.0, [0] * (len(BUCKETS) + 1), Counter(), 0.0, 0])
        self._agents: Counter = Counter()
        self._all = [0] * (len(BUCKETS) + 1)  # people's requests only: what a visitor waits
        self._errors: Counter = Counter()
        self._last: deque = deque(maxlen=ERRORS_KEPT)
        self._latest = time.monotonic()  # when somebody last asked
        self._cold = [0] * (len(BUCKETS) + 1)  # the first request after IDLE_SECONDS
        self._cold_last: deque = deque(maxlen=20)

    def add(self, environ, seconds: float, status: str = "", cpu: float = 0.0, faults: int = 0) -> None:
        path = environ.get("SCRIPT_NAME", "") + environ.get("PATH_INFO", "")
        prefix = "/".join(path.split("/")[:3]) or "/"
        agent = environ.get("HTTP_USER_AGENT", "")
        who = crawlers.kind(agent)
        key = f"{who} {prefix[:60]}"
        bucket = bisect.bisect_left(BUCKETS, seconds)
        with self._lock:
            if key not in self._rows and len(self._rows) >= TALLY_KEYS:
                key = f"{who} (other)"
            row = self._rows[key]
            row[0] += 1
            row[1] += seconds
            row[2] = max(row[2], seconds)
            row[3][bucket] += 1
            row[4][(status[:1] or "?") + "xx"] += 1
            row[5] += cpu
            row[6] += faults
            if not agent.startswith(OWN_AGENTS) and path != "/robots.txt":
                now = time.monotonic()
                idle, self._latest = now - seconds - self._latest, now
                if idle >= IDLE_SECONDS:
                    self._cold[bucket] += 1
                    self._cold_last.append([path[:60], round(idle), round(seconds, 3), round(cpu, 3), faults])
            if who == "person":
                self._all[bucket] += 1
            if who != "person" and (agent[:120] in self._agents or len(self._agents) < TALLY_KEYS):
                self._agents[agent[:120]] += 1

    def error(self, environ, exc: BaseException) -> None:
        """An exception a request raised: counted by kind and address, the last few kept with their
        traceback's tail, and one JSON line to the journal."""
        path = environ.get("SCRIPT_NAME", "") + environ.get("PATH_INFO", "")
        prefix = "/".join(path.split("/")[:3]) or "/"
        kind = f"{type(exc).__module__}.{type(exc).__qualname__}".removeprefix("builtins.")
        frames = traceback.extract_tb(exc.__traceback__)[-3:]
        where = " < ".join(f"{Path(frame.filename).stem}:{frame.name}:{frame.lineno}" for frame in reversed(frames))
        entry = {
            "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "method": environ.get("REQUEST_METHOD", "GET"),
            "path": path[:200],
            "type": kind,
            "message": str(exc)[:300],
            "where": where,
        }
        with self._lock:
            key = f"{kind} {prefix[:60]}"
            if key in self._errors or len(self._errors) < TALLY_KEYS:
                self._errors[key] += 1
            self._last.append(entry)
        log("error", **entry)

    def report(self) -> dict:
        with self._lock:
            rows = sorted(self._rows.items(), key=lambda item: -item[1][1])
            agents = self._agents.most_common(20)
            people = list(self._all)
            errors = self._errors.most_common(30)
            last = list(self._last)
            cold, cold_last = list(self._cold), list(self._cold_last)
        return {
            "since": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(self.started)),
            # [count, total s, longest s]: kept in this shape (scripts read it); the rest is in "detail"
            "by_seconds": {
                key: [count, round(total, 2), round(most, 2)] for key, (count, total, most, *_) in rows[:40]
            },
            "detail": {
                key: {**percentiles(buckets), "status": dict(statuses), "cpu": round(cpu, 3), "disk_pages": faults}
                for key, (_, _, _, buckets, statuses, cpu, faults) in rows[:40]
            },
            "people": {"count": sum(people), **percentiles(people)},
            # The first request after IDLE_SECONDS without one: [address, idle s, answer s, its CPU s, pages from the disk]
            "cold": {"count": sum(cold), **percentiles(cold), "last": cold_last},
            "agents": dict(agents),
            "errors": {"by_kind": dict(errors), "last": last},
        }


#: This process's requests (server.Guard adds each).
TALLY = Tally()


class Pauses:
    """How long the garbage collector stopped this process (homepage/server.py puts it in gc.callbacks): per
    generation how often, how long in all, and the longest."""

    def __init__(self) -> None:
        self._began = 0.0
        self.rows = [[0, 0.0, 0.0] for _ in gc.get_stats()]

    def __call__(self, phase: str, info: dict) -> None:
        if phase == "start":
            self._began = time.perf_counter()
            return
        row, took = self.rows[info["generation"]], time.perf_counter() - self._began
        row[0], row[1], row[2] = row[0] + 1, row[1] + took, max(row[2], took)

    def report(self) -> list[dict]:
        return [
            {"times": times, "seconds": round(total, 3), "longest_ms": round(longest * 1000, 1)}
            for times, total, longest in self.rows
        ]


PAUSES = Pauses()


def _thread_ticks() -> dict[int, int]:
    """CPU ticks (user + system) each of this process's threads used so far, by native thread id."""
    found: dict[int, int] = {}
    try:
        tasks = list(Path("/proc/self/task").iterdir())
    except OSError:
        return found
    for task in tasks:
        try:
            fields = (task / "stat").read_text(encoding="ascii").rpartition(")")[2].split()
            found[int(task.name)] = int(fields[11]) + int(fields[12])
        except OSError, ValueError, IndexError:
            continue
    return found


def _where(frame, depth: int = 6) -> tuple:
    """A stack from the innermost frame outwards, ``depth`` frames, as (code, line) pairs: cheap to take
    50 times a second for every thread; ``_say`` makes it text once, at the end."""
    parts = []
    while frame is not None and len(parts) < depth:
        parts.append((frame.f_code, frame.f_lineno))
        frame = frame.f_back
    return tuple(parts)


def _say(where: tuple) -> str:
    return " < ".join(f"{Path(code.co_filename).stem}:{code.co_name}:{line}" for code, line in where)


def profile(seconds: float) -> dict:
    """For ``seconds``: each thread's CPU (from the kernel, so waiting is not counted) and its commonest
    stacks (sampled). A thread with CPU and one stack is the one to fix; stacks of threads with no CPU
    are where they wait. Without /proc (Windows) every thread's stacks are shown."""
    seconds = max(1.0, min(float(seconds), PROFILE_LIMIT))
    me = threading.get_ident()
    names = {thread.ident: thread.name for thread in threading.enumerate()}
    natives = {thread.native_id: thread.name for thread in threading.enumerate() if thread.native_id}
    stacks: dict[str, Counter] = defaultdict(Counter)
    before, clock, wall = _thread_ticks(), time.process_time(), time.monotonic()
    samples = 0
    until = wall + seconds
    while time.monotonic() < until:
        for ident, frame in sys._current_frames().items():
            if ident != me:
                stacks[names.get(ident, str(ident))][_where(frame)] += 1
        samples += 1
        time.sleep(SAMPLE_SECONDS)
    after, clock, wall = _thread_ticks(), time.process_time() - clock, time.monotonic() - wall
    for thread in threading.enumerate():
        names.setdefault(thread.ident, thread.name)
        if thread.native_id:
            natives.setdefault(thread.native_id, thread.name)
    natives[threading.get_native_id()] = "(profile)"
    cpu: Counter = Counter()
    for tid, ticks in after.items():
        cpu[natives.get(tid, f"tid {tid}")] += (ticks - before.get(tid, 0)) / TICKS
    return {
        "seconds": round(wall, 1),
        "process_cpu_seconds": round(clock, 2),
        "samples": samples,
        "thread_cpu_seconds": {name: round(used, 2) for name, used in cpu.most_common() if used > 0},
        "stacks": {
            name: {_say(where): count for where, count in found.most_common(5)}
            for name, found in sorted(stacks.items(), key=lambda item: -cpu.get(item[0], 0))
            if not cpu or cpu.get(name, 0) > 0 or name.startswith(("waitress", "summaries", "activity", "archive"))
        },
    }


def _describe(item) -> str:
    """One line on what an object is (type, size, a few keys), never its values."""
    kind = type(item).__name__
    if isinstance(item, dict):
        keys = [str(key)[:30] for key in list(item)[:4]]
        return f"dict[{len(item)}] keys={keys}"
    if isinstance(item, (list, tuple, set)):
        first = type(next(iter(item))).__name__ if len(item) else "-"
        return f"{kind}[{len(item)}] of {first}"
    if hasattr(item, "__qualname__"):
        return f"{kind} {getattr(item, '__module__', '')}.{item.__qualname__}"
    return f"{kind} {type(item).__module__}"


def _lists(objects: list) -> dict:
    """Where the lists are: by (length, first item's type), and who holds a few of the commonest kind
    (two steps up the referrers), to name the cache that keeps them."""
    lists = [item for item in objects if type(item) is list]
    shapes = Counter(
        f"len {len(item) if len(item) < 10 else '10+'} of {type(item[0]).__name__ if item else '-'}" for item in lists
    )
    common = shapes.most_common(1)[0][0] if shapes else ""
    sample = [
        item
        for item in lists
        if f"len {len(item) if len(item) < 10 else '10+'} of {type(item[0]).__name__ if item else '-'}" == common
    ][:: max(1, len(lists) // 500)][:4]
    holders = []
    skip = {id(objects), id(lists), id(sample)}
    for item in sample:
        chain: list[list[str]] = []
        current = item
        for _ in range(3):
            parents = [p for p in gc.get_referrers(current) if id(p) not in skip and type(p).__name__ != "frame"]
            skip.add(id(parents))
            if not parents:
                break
            chain.append([_describe(parent) for parent in parents[:3]])
            current = parents[0]
        holders.append(chain)
    del sample, lists
    return {"shapes": dict(shapes.most_common(12)), "holders": holders}


def asked(query: str) -> dict:
    """``memory=1&profile=20&site=/val`` -> {"memory": True, "profile": 20.0, "site": "/val"}."""
    found = parse_qs(query)
    try:
        seconds = float(found.get("profile", ["0"])[0])
    except ValueError:
        seconds = 0.0
    return {
        "memory": found.get("memory", [""])[0] == "1",
        "profile": seconds if seconds == seconds and seconds > 0 else 0.0,  # NaN is no number of seconds
        "site": found.get("site", [""])[0].rstrip("/"),
    }


def report(with_memory: bool = False, profile_seconds: float = 0.0, with_diag: bool = True) -> bytes:
    """The JSON answer: the last diag.json (and how old it is) and this process now."""
    diag = DIAG
    answer: dict = {"now": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "server": _process(), "requests": TALLY.report()}
    if profile_seconds:
        answer["profile"] = profile(profile_seconds)
    if with_memory:
        answer["memory"] = memory()
    if not with_diag:
        return json.dumps(answer, ensure_ascii=False, indent=1).encode("utf-8")
    try:
        raw = diag.read_bytes()[:MAX_BYTES]
        answer["diag_age_seconds"] = round(time.time() - diag.stat().st_mtime)
        answer["diag"] = json.loads(raw)
    except (OSError, ValueError) as exc:
        answer["diag_error"] = f"{type(exc).__name__}: {exc}"
    return json.dumps(answer, ensure_ascii=False, indent=1).encode("utf-8")
