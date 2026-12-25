"""A new version takes over from the running one without closing the site (the VM).

A restart was: stop, wait for systemd, load, make every page anew. Each deploy closed a site for 5 to 15 seconds, many
times a day, and whoever came first after it waited for cold caches (2026-12-25). Now the running server starts its
successor itself, hands it the listening sockets and goes on answering, while the successor loads and opens its first
pages. When that one says it is ready, systemd is told which process is the service from now on, and the old one
finishes its requests and ends. A version that does not start, or whose first page fails, never goes live.

A successor doubles its service's memory while it loads, so there is one at a time over all the servers (``LOCK``).

Only under systemd with ``NotifyAccess=main`` (deploy/systemd): anywhere else a restart is exit code 75
(homepage/server.py). Standard library only.
"""

from __future__ import annotations

import os
import select
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from homepage import HOME

#: What a successor finds in its environment: the listening sockets' numbers, and that of the pipe it says "ready" on.
SOCKETS, READY = "HOME_SOCKETS", "HOME_READY"
LOCK = HOME / "instance" / "handover.lock"
#: How long a successor may take, and how long one that failed is left alone unless something newer is there.
SECONDS, RETRY_SECONDS = 240.0, 600.0
#: How long systemd may take to read which process is the service (it reads its units again after a deploy).
TOLD_SECONDS = 60.0


def possible() -> bool:
    """Whether this server can hand over: systemd runs it, and listens to what it says."""
    return sys.platform == "linux" and bool(os.environ.get("NOTIFY_SOCKET"))


def taken() -> list[socket.socket]:
    """The listening sockets this server got from the one it takes over from; [] at any other start."""
    numbers = os.environ.pop(SOCKETS, "").split()
    for number in (*numbers, *os.environ.get(READY, "").split()):
        os.set_inheritable(int(number), False)  # this server's, not of the programs it starts
    return [socket.socket(fileno=int(number)) for number in numbers]


def ready() -> None:
    """The successor answers from now on: the one before it may go."""
    number = os.environ.pop(READY, "")
    if number:
        with open(int(number), "wb", buffering=0) as pipe:
            pipe.write(b"1")


def start(sockets: list[socket.socket], command: list[str] | None = None, lock: Path = LOCK) -> bool:
    """Starts the successor with these listening sockets and waits until it answers on them: whether it does."""
    import fcntl

    lock.parent.mkdir(parents=True, exist_ok=True)
    turn = os.open(lock, os.O_WRONLY | os.O_CREAT, 0o600)
    fcntl.flock(turn, fcntl.LOCK_EX)  # held until this process has ended, or below
    child = _child([sock.fileno() for sock in sockets], command or [sys.executable, *sys.orig_argv[1:]])
    if child is None:
        os.close(turn)
        return False
    _tell_systemd(child.pid)
    return True


def _child(numbers: list[int], command: list[str]) -> subprocess.Popen | None:
    """The successor, once it is ready; None when it ended before that, or was ended for taking too long."""
    read, write = os.pipe()
    environ = os.environ | {SOCKETS: " ".join(map(str, numbers)), READY: str(write)}
    try:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, env=environ, pass_fds=(*numbers, write))
    except OSError as exc:
        print(f"次の版を起動できませんでした: {exc}", file=sys.stderr, flush=True)
        os.close(read)
        return None
    finally:
        os.close(write)  # the successor's is the only one now: it closes when that one ends
    try:
        if select.select([read], [], [], SECONDS)[0] and os.read(read, 1):
            return child
    finally:
        os.close(read)
    child.kill()
    child.wait()
    return None


def _tell_systemd(pid: int) -> None:
    """``pid`` is the service's main process. Returns once systemd has read it: this process ending would end the
    service otherwise. (Should it never read it, that is a restart as they used to be.)"""
    read, write = os.pipe()
    try:
        _send(f"MAINPID={pid}".encode())
        _send(b"BARRIER=1", write)  # systemd closes its copy when it has read everything before it
    except OSError as exc:
        print(f"systemd に知らせられませんでした: {exc}", file=sys.stderr, flush=True)
    finally:
        os.close(write)
    select.select([read], [], [], TOLD_SECONDS)
    os.close(read)


def _send(message: bytes, *numbers: int) -> None:
    address = os.environ["NOTIFY_SOCKET"]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as systemd:
        systemd.connect("\0" + address[1:] if address.startswith("@") else address)
        socket.send_fds(systemd, [message], numbers)


def end_soon(code: int, seconds: float) -> None:
    """The process that handed over is not the service any more, so nobody would end it if its own end hung."""

    def end() -> None:
        time.sleep(seconds)
        os._exit(code)

    threading.Thread(target=end, name="end-soon", daemon=True).start()
