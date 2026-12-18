"""Which Hangar build is the newest (the all-sites PC app, homepage/desktop.py).

The app is made from four repositories (desktop.yml checks them out side by side, as on the VM): a commit that
changes any of their app files makes a new build. Its stamp is the newest such commit, "<commit> <time>"
(valtracker/BUILD in the build, the file VAL Tracker's shell reads).

A change in another repository does not start this repository's build by itself (GitHub's own token cannot), so
desktop.yml also runs on a schedule and builds only when the stamp differs from the released one. That is why the
public site answers /app/latest with the stamp of the build actually on the release (Hangar-build.txt), not with
the newest commit: the app offers an update only once it can be downloaded, and its update checks the zip holds
that stamp (valtracker/update.py).

    python -m homepage.appbuild <file>      the build's stamp (desktop.yml), from the clones next to Home Page
    python -m homepage.appbuild --released  the released stamp, or nothing (desktop.yml: is a build needed?)
    python -m homepage.appbuild --packs <dist/Hangar> <out>   the differential update (Hangar-files.json + packs)

Differential update (valtracker/update.py ``delta``): every file of the built app with its sha256, in small zips
grouped by where it sits (Hangar.exe alone, each folder of _internal alone, the loose files of _internal together).
A pack is named by the hash of what it holds, so an unchanged group keeps its name. The app downloads only the
packs holding files that differ from its own: a change in the sites' code is a few MB instead of the whole zip.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

#: The stamp of the build on the release "app" (desktop.yml puts it next to the zip).
RELEASED = "https://github.com/AlstRafe/home-page/releases/download/app/Hangar-build.txt"
STAMP = re.compile(r"([0-9a-f]{40}) ([0-9]{1,12})")

#: Folder next to Home Page -> the paths in it the app is built from.
SOURCES = {
    "Home Page": ("homepage", "desktop", "sites.toml", ".github/workflows/desktop.yml"),
    "VALORANT-Project": ("valtracker", "requirements.txt", "requirements-desktop.txt"),
    "y2-converter": ("y2conv", "requirements.txt"),
    "Infra Game": ("index.html", "css", "js", "apple-touch-icon.png", "og.png", "portal.json"),
}
#: The site reads its clones again at most this often.
KEPT = 300.0
_kept: dict = {"at": 0.0, "found": None}
_lock = threading.Lock()


def _last(folder: Path, paths: tuple) -> tuple[str, int] | None:
    try:
        done = subprocess.run(  # fixed arguments
            ["git", "-C", str(folder), "log", "-1", "--format=%H %ct", "--", *paths],
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
    except OSError, subprocess.SubprocessError:
        return None
    parts = done.stdout.split()
    if len(parts) != 2 or len(parts[0]) != 40 or not parts[1].isdigit():
        return None
    return parts[0], int(parts[1])


def source(root: Path) -> dict | None:
    """The newest commit that changed the app in the clones under ``root`` (the folder holding Home Page):
    {"commit", "time"}, or None when Home Page itself has no history here."""
    found = {name: _last(root / name, paths) for name, paths in SOURCES.items()}
    if found["Home Page"] is None:
        return None
    commit, when = max((item for item in found.values() if item), key=lambda item: item[1])
    return {"commit": commit, "time": when}


def released(timeout: float = 10.0) -> dict | None:
    """The released build's stamp {"commit", "time"}, or None (no release yet, or GitHub not reachable)."""
    request = urllib.request.Request(RELEASED, headers={"User-Agent": "Hangar-site"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:  # a fixed https address
            text = answer.read(200).decode("ascii", "replace").strip()
    except urllib.error.HTTPError as e:  # no release yet (404)
        e.close()
        return None
    except OSError, ValueError:
        return None
    found = STAMP.fullmatch(text)
    return {"commit": found[1], "time": int(found[2])} if found else None


def latest(now: float | None = None, read=released, wait: bool = True) -> dict | None:
    """released() asked again at most every KEPT seconds (a failed ask keeps the last answer): /app/latest.
    ``wait=False`` (the download page): answer what is known now and ask GitHub on the side."""
    now = time.monotonic() if now is None else now
    with _lock:
        stale = not _kept["at"] or now - _kept["at"] >= KEPT
        if stale:
            _kept["at"] = now
        found = _kept["found"]
    if stale:
        if not wait:
            threading.Thread(target=_ask, args=(read,), name="appbuild", daemon=True).start()
            return found
        _ask(read)
    with _lock:
        return _kept["found"]


def _group(name: str) -> str:
    """Which pack a file of the app goes in (its path from the app's folder, with /)."""
    parts = name.split("/")
    if len(parts) == 1:
        return parts[0]
    if parts[0] == "_internal" and len(parts) > 2:
        return "_internal/" + parts[1]
    return parts[0] + "/"


def packs(app: Path, out: Path, commit: str) -> dict:
    """Write the packs and Hangar-files.json for the built app in ``app`` into ``out``: the manifest."""
    import zipfile

    out.mkdir(parents=True, exist_ok=True)
    groups: dict[str, list[tuple[str, str, int]]] = {}
    for path in sorted(p for p in app.rglob("*") if p.is_file()):
        name = path.relative_to(app).as_posix()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        groups.setdefault(_group(name), []).append((name, digest, path.stat().st_size))
    files, made = {}, {}
    for _, members in sorted(groups.items()):
        key = hashlib.sha256("".join(f"{n}:{d}\n" for n, d, _ in members).encode()).hexdigest()[:20]
        pack = f"pack-{key}.zip"
        target = out / pack
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as file:
            for name, _, _ in members:
                info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                file.writestr(info, (app / name).read_bytes())
        made[pack] = [hashlib.sha256(target.read_bytes()).hexdigest(), target.stat().st_size]
        for name, digest, size in members:
            files[name] = [digest, size, pack]
    manifest = {"commit": commit, "files": files, "packs": made}
    (out / "Hangar-files.json").write_text(json.dumps(manifest, separators=(",", ":")), "utf-8")
    return manifest


def _ask(read) -> None:
    answer = read()
    if answer:
        with _lock:
            _kept["found"] = answer


if __name__ == "__main__":
    if sys.argv[1:2] == ["--packs"] and len(sys.argv) == 4:
        built = Path(sys.argv[2])
        commit = (built / "_internal" / "valtracker" / "BUILD").read_text("ascii").split()[0]
        found = packs(built, Path(sys.argv[3]), commit)
        sizes = sorted(found["packs"].values(), key=lambda item: -item[1])
        print(f"{len(found['files'])} files in {len(found['packs'])} packs; largest {[s for _, s in sizes[:5]]} B")
        sys.exit(0)
    if sys.argv[1:] == ["--released"]:
        stamp = released()
        print(f"{stamp['commit']} {stamp['time']}" if stamp else "")
        sys.exit(0)
    stamp = source(Path(__file__).resolve().parents[2])
    if not stamp or len(sys.argv) != 2:
        sys.exit("No commit found for the app's files (clones with their history are needed).")
    Path(sys.argv[1]).write_text(f"{stamp['commit']} {stamp['time']}", encoding="ascii")
    print(f"{stamp['commit']} {stamp['time']}")
