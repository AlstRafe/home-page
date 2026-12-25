"""How the portal answers: headers every answer carries, gzip, redirects, addresses, and its own files.

Shared by the index and the portal's pages (homepage/__init__.py, homepage/pages.py) and the folder
sites (homepage/static.py). Nothing here knows about sites.toml.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import time
from email.utils import formatdate
from pathlib import Path
from urllib.parse import quote

try:  # Python 3.14+: Zstandard in the standard library (the VM's Python; older ones send gzip only)
    from compression import zstd
except ImportError:  # pragma: no cover - Python before 3.14
    zstd = None

PACKAGE = Path(__file__).resolve().parent
#: What every page of the portal says about itself, the same as News Site's pages (newsreader/web/security.py).
SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "same-origin"),
    ("X-Frame-Options", "DENY"),
    ("Cross-Origin-Opener-Policy", "same-origin"),
    ("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
)
#: For a file asked for at its current version (``?v=``): a new version has a new address.
IMMUTABLE = "public, max-age=31536000, immutable"
#: Text answers from this size up are sent gzipped to browsers that take it.
GZIP_MIN = 1024


def stamp(path: Path) -> tuple:
    """(modification time, size) of a file, or () when it is not there."""
    try:
        info = path.stat()
    except OSError:
        return ()
    return (info.st_mtime_ns, info.st_size)


_files: dict[Path, tuple[tuple, bytes]] = {}
#: A file that changed this short a time ago is read again the next time, as git does: a second change within one
#: step of the clock (16 ms on Windows) keeps its time, and the name of a commit is always equally long.
YOUNG_NS = 1_000_000_000


def read(path: Path) -> bytes:
    """A file of this package, read again only when it changed (so design edits show without a restart)."""
    now = stamp(path)
    cached = _files.get(path)
    if cached and cached[0] == now:
        return cached[1]
    try:
        body = path.read_bytes()
    except OSError:
        body = b""
    if not now or time.time_ns() - now[0] > YOUNG_NS:
        _files[path] = (now, body)
    return body


def short(value: tuple) -> str:
    """A file's version for its address (``?v=``): from its modification time and size."""
    return hashlib.sha1(repr(value).encode()).hexdigest()[:10]


def version(path: Path) -> str:
    now = stamp(path)
    return short(now) if now else "0"


def asset(name: str, home: str = "/") -> str:
    """The address of a file of this package at its current version (``/portal.css?v=...``)."""
    return f"{home}{name}?v={version(PACKAGE / name)}"


_integrity: dict[Path, tuple[tuple, str]] = {}


def integrity(name: str) -> str:
    """Subresource Integrity of a file of this package (``sha384-…``), made again only when it changed: the
    browser uses the file only if it is exactly this one (a cache or proxy that altered it is refused)."""
    path = PACKAGE / name
    now = stamp(path)
    kept = _integrity.get(path)
    if kept and kept[0] == now:
        return kept[1]
    value = "sha384-" + base64.b64encode(hashlib.sha384(read(path)).digest()).decode()
    _integrity[path] = (now, value)
    return value


def http_date(mtime_ns: int) -> str:
    return formatdate(mtime_ns / 1_000_000_000, usegmt=True)


def wsgi_text(value: str) -> str:
    """A path from the WSGI environ as text: servers give its bytes as latin-1 (PEP 3333), the
    address has them in UTF-8 (``/写真.png``). Anything else (not UTF-8, or text already) stays as it is."""
    try:
        return value.encode("latin-1").decode("utf-8")
    except UnicodeError:
        return value


def url_path(path: str, safe: str = "/") -> str:
    """A WSGI path (PEP 3333: the request's bytes as latin-1) %-quoted for a Location header or a link.
    Text that is not latin-1 (not from a WSGI server) is sent as UTF-8."""
    try:
        raw = path.encode("latin-1")
    except UnicodeEncodeError:
        raw = path.encode("utf-8")
    return quote(raw, safe=safe)


def address(environ) -> str:
    """The full address of this request, without its query (``https://name/infra/``)."""
    host = environ.get("HTTP_HOST", "") or environ.get("SERVER_NAME", "")
    path = url_path(environ.get("SCRIPT_NAME", "") + environ.get("PATH_INFO", ""))
    return f"{environ.get('wsgi.url_scheme', 'http')}://{host}{path}"


def takes_gzip(environ) -> bool:
    return packing(environ) != ""


def packing(environ) -> str:
    """How text is sent to this browser: "zstd" (about a fifth smaller than gzip for the same scripts and
    styles; Chrome, Edge and Firefox), "gzip" or "" (as it is). An encoding with q=0 counts as refused."""
    taken = set()
    for part in environ.get("HTTP_ACCEPT_ENCODING", "").lower().split(","):
        name, _, params = part.partition(";")
        q = params.strip().removeprefix("q=").strip() if params.strip().startswith("q=") else "1"
        try:
            if float(q) > 0:
                taken.add(name.strip())
        except ValueError:
            taken.add(name.strip())
    if zstd is not None and "zstd" in taken:
        return "zstd"
    return "gzip" if "gzip" in taken or "*" in taken else ""


#: How hard ``pack`` tries: "fast" for the first answer with a big file, "page" for one made for this request, "small" for
#: what is kept and sent many times (homepage/packed.py makes it in the background: CoreLab's 2.8 MB take the VM 4 s).
LEVELS = {
    "fast": {"zstd": 3, "gzip": 1},
    "page": {"zstd": 6, "gzip": 6},
    "small": {"zstd": 17, "gzip": 9},
}


def pack(body: bytes, how: str, level: str = "page") -> bytes:
    """``body`` in the encoding ``packing()`` chose (LEVELS)."""
    if how == "zstd":
        return zstd.compress(body, level=LEVELS[level][how])
    if how == "gzip":
        return gzip.compress(body, compresslevel=LEVELS[level][how], mtime=0)
    return body


def plain(start_response, status: str, body: bytes):
    start_response(
        status,
        [
            ("Content-Type", "text/plain; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("X-Content-Type-Options", "nosniff"),
        ],
    )
    return [body]


def found(start_response, location: str, extra=()):
    """302 to ``location``, an address that is quoted already."""
    start_response("302 Found", [("Location", location), ("Content-Length", "0"), *extra])
    return [b""]


def redirect(start_response, target: str, environ, extra=()):
    """302 to ``target`` (a WSGI path, %-quoted here) with the request's query."""
    query = environ.get("QUERY_STRING", "")
    return found(start_response, url_path(target, safe="/:@!$&'()*+,;=") + (f"?{query}" if query else ""), extra)
