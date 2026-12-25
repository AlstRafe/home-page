"""What this VM's hardware really gives, measured once each time this file changes (setup.sh --sync runs it in the
background; the result is state/bench.json, which /_ops shows as ``diag.bench``). About 40 seconds, once the VM has
been quiet for a moment: the sites that start again after the same push would be measured with it.

The VM has an eighth of a CPU: the hypervisor stops it once it used its share, so a page that needs 100 ms of CPU
takes longer than that. How much longer, and from which length on, decides what is worth making faster:

- ``burst``: work of N ms at full speed, started after a pause as a visitor's request is: how long it really takes
- ``steady``: a loop that never stops: the share of the time it ran, how long it ran at a stretch, how long it was held
- ``pair``: the work two processes do at once, against one alone (2.0: the two CPUs have an allowance each)
- ``disk``: 4 KB reads at random places past every cache, one at a time and eight at once, reads of 1 MB one after
  another, and a write that must be on the disk (fsync): the boot volume is reached over the network

    python3 vmbench.py [OUT]      (default /srv/sites/state/bench.json)
"""

from __future__ import annotations

import json
import mmap
import os
import random
import sys
import tempfile
import threading
import time
from pathlib import Path

STATE = Path("/srv/sites/state")
#: Where big files with something in them are, read with O_DIRECT (only the time counts, the bytes are dropped). Not
#: /swapfile: what was never written there the kernel answers without the disk (8,000 MB/s, 2026-12-25).
BIG = (Path("/srv/sites/python"), Path("/var/log/journal"), Path("/var/lib/snapd/snaps"))
#: Loops of the smallest piece of work (about 0.3 ms here).
PIECE = 4000
BURSTS_MS = (2, 5, 10, 20, 40, 80, 160, 400)
ROUNDS = 5
#: Time between two bursts: long enough for the hypervisor to have forgotten the last one.
PAUSE = 0.4


def work(pieces: int) -> None:
    for _ in range(pieces):
        value = 0
        for number in range(PIECE):
            value ^= number * 7


def spread(values: list[float], digits: int = 2) -> dict:
    """The middle, the slow end and the slowest of some measured values."""
    kept = sorted(values)
    if not kept:
        return {}
    at = lambda share: round(kept[min(len(kept) - 1, int(share * len(kept)))], digits)  # noqa: E731
    return {"p50": at(0.5), "p90": at(0.9), "max": round(kept[-1], digits)}


def piece_ms(times: int = 400) -> float:
    """How long one piece takes at full speed: the fastest of many (none of them held)."""
    best = float("inf")
    for _ in range(times):
        began = time.perf_counter()
        work(1)
        best = min(best, time.perf_counter() - began)
    return best * 1000


def bursts(piece: float, sizes=BURSTS_MS, rounds: int = ROUNDS, pause: float = PAUSE) -> dict:
    """{"20": {"p50": ms, ...}}: how long work of 20 ms (at full speed) took after a pause."""
    found = {}
    for size in sizes:
        pieces = max(1, round(size / piece))
        taken = []
        for _ in range(rounds):
            time.sleep(pause)
            began = time.perf_counter()
            work(pieces)
            taken.append((time.perf_counter() - began) * 1000)
        found[str(size)] = spread(taken, 1)
    return found


def steady(seconds: float = 4.0, held: float = 0.0005) -> dict:
    """A loop that never stops for ``seconds``: every jump of the clock over ``held`` is time it did not run."""
    runs, gaps = [], []
    clock = time.perf_counter
    last = began = started = clock()
    while last - began < seconds:
        now = clock()
        if now - last > held:
            runs.append((last - started) * 1000)
            gaps.append((now - last) * 1000)
            started = now
        last = now
    return {
        "running_share": round(1 - sum(gaps) / 1000 / (last - began), 3),
        "stops_per_second": round(len(gaps) / (last - began), 1),
        "run_ms": spread(runs),
        "held_ms": spread(gaps),
    }


def _count(seconds: float) -> int:
    done, until = 0, time.perf_counter() + seconds
    while time.perf_counter() < until:
        work(1)
        done += 1
    return done


def pair(seconds: float = 4.0) -> dict:
    """The pieces done in ``seconds`` by one process, then by two at once."""
    if not hasattr(os, "fork"):  # Windows
        return {}
    alone = _count(seconds)
    time.sleep(1)
    reading, writing = os.pipe()
    child = os.fork()
    if child == 0:
        os.write(writing, str(_count(seconds)).encode())
        os._exit(0)
    mine = _count(seconds)
    os.close(writing)
    other = int(os.read(reading, 64) or 0)
    os.close(reading)
    os.waitpid(child, 0)
    return {"alone": alone, "both": mine + other, "gain": round((mine + other) / max(1, alone), 2)}


def biggest(folders=BIG, smallest: int = 4 << 20) -> list[Path]:
    """The files of at least ``smallest`` bytes under ``folders``, the biggest first."""
    found = []
    for folder in folders:
        for path in folder.rglob("*") if folder.is_dir() else []:
            try:
                if path.is_file() and not path.is_symlink() and path.stat().st_size >= smallest:
                    found.append((path.stat().st_size, path))
            except OSError:
                continue
    return [path for _, path in sorted(found, reverse=True)]


class Reader:
    """Reads files past every cache. Each thread that reads has one: O_DIRECT wants memory at a page's edge, which a
    mapping is."""

    def __init__(self, files: list[Path]):
        self.files = []
        for path in files:
            descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECT", 0))
            self.files.append((descriptor, os.fstat(descriptor).st_size))
        self.room = mmap.mmap(-1, 1 << 20)

    def read(self, descriptor: int, place: int, size: int) -> float:
        """The milliseconds one read took."""
        with memoryview(self.room) as whole, whole[:size] as part:
            began = time.perf_counter()
            os.preadv(descriptor, [part], place)
            return (time.perf_counter() - began) * 1000

    def anywhere(self, reads: int, size: int = 4096) -> list[float]:
        taken = []
        for _ in range(reads):
            descriptor, length = random.choice(self.files)
            taken.append(self.read(descriptor, random.randrange(length // size) * size, size))
        return taken

    def in_a_row(self, blocks: int) -> float:
        """MB/s of ``blocks`` MB, one after another."""
        left, began = blocks, time.perf_counter()
        for descriptor, length in self.files:
            for step in range(min(left, length >> 20)):
                self.read(descriptor, step << 20, 1 << 20)
                left -= 1
        return (blocks - left) / (time.perf_counter() - began)

    def close(self) -> None:
        for descriptor, _ in self.files:
            os.close(descriptor)
        self.room.close()


def at_once(files: list[Path], reads: int, readers: int = 8) -> float:
    """4 KB reads a second with ``readers`` at the same time."""
    each = [Reader(files) for _ in range(readers)]
    threads = [threading.Thread(target=reader.anywhere, args=(reads,)) for reader in each]
    began = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    seconds = time.perf_counter() - began
    for reader in each:
        reader.close()
    return readers * reads / seconds


def disk(folders=BIG, folder: Path = STATE, reads: int = 200, blocks: int = 48, writes: int = 15) -> dict:
    """Milliseconds of a 4 KB read and of a write with fsync, reads a second, MB/s of reads in a row."""
    found: dict = {}
    try:
        files = biggest(folders)[:12]
        reader = Reader(files)
        try:
            found["read_4k_ms"] = spread(reader.anywhere(reads))
            found["read_mb_per_s"] = round(reader.in_a_row(blocks), 1)
        finally:
            reader.close()
        found["reads_per_second_8"] = round(at_once(files, reads))
    except (OSError, ValueError, IndexError) as exc:
        found["error"] = f"{type(exc).__name__}: {exc}"
    try:
        with tempfile.TemporaryFile(dir=folder) as file:
            taken = []
            for _ in range(writes):
                file.write(b"x" * 4096)
                began = time.perf_counter()
                file.flush()
                os.fsync(file.fileno())
                taken.append((time.perf_counter() - began) * 1000)
        found["fsync_ms"] = spread(taken)
    except OSError as exc:
        found["fsync_error"] = f"{type(exc).__name__}: {exc.strerror}"
    return found


def idle_share(seconds: float) -> float:
    """The share of the CPUs' time that nothing used in the next ``seconds`` (1.0 where it cannot be read)."""

    def ticks() -> list[int]:
        try:
            return [int(value) for value in Path("/proc/stat").read_text(encoding="ascii").split("\n")[0].split()[1:9]]
        except OSError, ValueError:
            return []

    before = ticks()
    time.sleep(seconds)
    spent = [after - old for old, after in zip(before, ticks(), strict=False)]
    return spent[3] / sum(spent) if len(spent) > 3 and sum(spent) else 1.0


def wait_for_quiet(share: float = 0.93, step: float = 5.0, longest: float = 900.0) -> float:
    """Until the VM did next to nothing for ``step`` seconds, twice in a row; the seconds that took."""
    began, quiet = time.monotonic(), 0
    while quiet < 2 and time.monotonic() - began < longest:
        quiet = quiet + 1 if idle_share(step) >= share else 0
    return time.monotonic() - began


def measure() -> dict:
    waited = wait_for_quiet()
    piece = piece_ms()
    return {
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "waited_seconds": round(waited),
        "python": sys.version.split()[0],
        "piece_ms": round(piece, 4),
        "burst": bursts(piece),
        "steady": steady(),
        "pair": pair(),
        "disk": disk(),
    }


def main(argv: list[str]) -> int:
    out = Path(argv[0]) if argv else STATE / "bench.json"
    part = out.with_suffix(".part")
    part.write_text(json.dumps(measure(), indent=1), encoding="utf-8")
    part.replace(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
