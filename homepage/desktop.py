"""Hangar: every site in one Windows app (Hangar.exe, built by .github/workflows/desktop.yml from desktop/Hangar.py).

The owner's decision (2026-12-15): YouTube refuses the VM (and Cloudflare WARP) as a bot, so Y2 Converter
converts on each person's own PC and line, inside one app that also holds the other sites. The app is the
site list (this package) on 127.0.0.1 in an app window, with:

- VAL Tracker at /val, signed in through this PC's Riot Client as in its own app (valtracker.desktop: the
  window, the priorities that leave the CPU and GPU to VALORANT, one copy at a time, the update button). The
  shell is VAL Tracker's: ``valtracker.desktop.adopt`` gives it this app's name, data folder and release.
- Y2 Converter at /y2: converts here, for the PC's owner (no visitor limits), files in the app's data folder.
  Its ffmpeg and yt-dlp run as children of the app, so they too give way to a game (below-normal priority).
- CoreLab at /infra: the same files as the site (the build puts the Infra Game folder next to sites.toml).
- NewsBridge at /news: the public site (its collector and article store live on the VM), opened in the window.

Data: %LOCALAPPDATA%\\Hangar (HANGAR_HOME elsewhere): VAL Tracker in ``val``, Y2 Converter's files in ``y2``.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from homepage import App, build

NAME = "Hangar"
#: The public site: where the app asks for its newest build and release notes, and where NewsBridge is.
PUBLIC = "https://haruxera.duckdns.org"
REPOSITORY = "https://github.com/AlstRafe/home-page"
#: The GitHub release every master build replaces (desktop.yml).
RELEASE = "app"
ASSET = f"{REPOSITORY}/releases/download/{RELEASE}/Hangar-windows.zip"
PAGE = f"{REPOSITORY}/releases/tag/{RELEASE}"
#: What the build's --check asks (path, status, Host): every site answers here, nothing answers another name.
CHECKS = (
    ("/", 200, None),
    ("/val/", 200, None),
    ("/val/live/state", 200, None),
    ("/val/settings", 200, None),
    ("/y2/", 200, None),
    ("/y2/api/health", 200, None),
    ("/infra/", 200, None),
    ("/", 403, "rebound.example"),
)


def bundle() -> Path | None:
    """The built app's files (PyInstaller), or None when run from the clones."""
    found = getattr(sys, "_MEIPASS", None)
    return Path(found) if found else None


def config() -> Path:
    """sites.toml: next to this package in a clone, in the app's bundle (``Home Page/sites.toml``) when built."""
    built = bundle()
    if built:
        return built / "Home Page" / "sites.toml"
    return Path(__file__).resolve().parent.parent / "sites.toml"


def _own_folders() -> None:
    """In the build every package sits at the top of the bundle, where each repository would read its own
    changes.json from the same place. The build puts them in folders named as the clones (desktop.yml), and the
    release notes are read there: Home Page's and Y2 Converter's here, VAL Tracker's at the top (its own app's
    place, which its shell reads)."""
    built = bundle()
    if not built:
        return
    from y2conv import web as y2_web

    import homepage

    homepage.HOME = built / "Home Page"
    y2_web.ROOT = built / "y2-converter"


class Elsewhere:
    """A site that lives only on the public server (NewsBridge): its address there, path and query kept."""

    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def __call__(self, environ, start_response):
        path = environ.get("SCRIPT_NAME", "") + (environ.get("PATH_INFO", "") or "/")
        query = environ.get("QUERY_STRING", "")
        target = self.base + path + (f"?{query}" if query else "")
        start_response("302 Found", [("Location", target), ("Cache-Control", "no-store"), ("Content-Length", "0")])
        return [b""]


class Served:
    """What the shell serves (valtracker.desktop.serve wraps ``wsgi_app``): the portal with every site."""

    def __init__(self, wsgi):
        self.wsgi_app = wsgi

    def __call__(self, environ, start_response):
        return self.wsgi_app(environ, start_response)


def apps(folder: Path, val) -> list[App]:
    """The sites the app runs itself, and NewsBridge as a link to the public site."""
    # Y2 Converter fetches ffmpeg and deno here at the first conversion (y2conv/tools.py), not in the download
    os.environ.setdefault("Y2CONV_TOOLS", str(folder / "y2-tools"))
    from y2conv import NAME as Y2_NAME
    from y2conv.web import create_app as y2_app

    return [
        App("/val", "/val", val, "VAL Tracker"),
        App("/y2", "/y2", y2_app(mount="/y2", work=folder / "y2", mode="pc"), Y2_NAME),
        App("/news", "/news", Elsewhere(PUBLIC), "NewsBridge"),
    ]


def compose(folder: Path, val) -> Served:
    """The app's WSGI: the site list and every site, for this PC's owner only (127.0.0.1, never a visitor)."""
    _own_folders()
    portal = build(apps(folder, val), allowed_hosts=None, visitor_hosts=lambda host: False, config=config())
    return Served(portal)


def identity():
    from valtracker import desktop

    return desktop.Identity(
        name=NAME,
        mutex="Local\\Hangar.Desktop",
        home_env="HANGAR_HOME",
        first_page="/",
        site=PUBLIC,
        asset=ASSET,
        top=NAME,
        exe=f"{NAME}.exe",
        page=PAGE,
        run_name=NAME,
        agent="Hangar-desktop",
        mount="/val",
        val_folder="val",
        compose=compose,
        checks=CHECKS,
    )


def carry_over(target: Path, source: Path | None) -> bool:
    """At the first start, VAL Tracker's own app's settings, accounts and lists come along: its data folder is
    copied (the old app keeps its own) into Hangar's VAL Tracker folder, unless that exists already. Logs and
    update leftovers stay behind. True when copied."""
    if source is None or target.exists() or not source.is_dir():
        return False
    staged = target.with_name(target.name + ".copying")
    shutil.rmtree(staged, ignore_errors=True)
    try:
        shutil.copytree(source, staged, ignore=shutil.ignore_patterns("*.log", "update", "*.old"))
        staged.rename(target)
    except OSError:
        shutil.rmtree(staged, ignore_errors=True)
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    from valtracker import desktop

    desktop.adopt(identity())
    local = os.environ.get("LOCALAPPDATA")
    carry_over(desktop.data_folder() / "val", Path(local) / "VAL Tracker" if local else None)
    return desktop.main(argv)


if __name__ == "__main__":
    sys.exit(main())
