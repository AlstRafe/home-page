"""The pictures of the download page (/app): each site as it looks in Hangar's window, in the four languages and
both themes, as WebP and AVIF 1200 and 480 pixels wide in homepage/shots/ (homepage/apppage.py shows them).

    python desktop/shots.py [list val y2 corelab news settings: only these again]

Run from Home Page with VALORANT-Project, y2-converter and "Infra Game" next to it (as desktop.yml checks them
out) and their requirements installed, plus Pillow and Node with Playwright (desktop/shots.js takes the pictures).
Nothing is anyone's: VAL Tracker shows its test server's made-up players (tests/ui/serve.py --desktop --real: the
game's real names and pictures, made-up accounts and matches), Y2 Converter a made-up video, CoreLab is itself,
and NewsBridge is the public site, as the app opens it."""

from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
OTHERS = ROOT.parent
sys.path[:0] = [str(ROOT), str(OTHERS / "VALORANT-Project" / "tests" / "ui"), str(OTHERS / "y2-converter")]

from PIL import Image, ImageDraw, ImageFilter

#: Where the page's pictures go, and their widths (homepage/apppage.py SHOT_WIDTHS).
OUT = ROOT / "homepage" / "shots"
WIDTHS = (1200, 480)
PORT = 5191


def thumbnail() -> str:
    """The made-up video's picture (a data: address, which Y2 Converter's page allows): dusk over hills."""
    width, height = 640, 360
    picture = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(picture)
    top, bottom = (36, 40, 92), (240, 150, 96)
    for y in range(height):
        share = y / height
        draw.line([(0, y), (width, y)], fill=tuple(round(a + (b - a) * share) for a, b in zip(top, bottom)))
    draw.ellipse((380, 150, 470, 240), fill=(255, 214, 150))
    for shade, base, rise in (((92, 62, 96), 250, 70), ((54, 38, 70), 290, 60), ((26, 20, 40), 330, 40)):
        points = [(0, height)] + [(x, base - rise * abs(((x / width) * 3) % 2 - 1)) for x in range(0, width + 1, 40)]
        draw.polygon([*points, (width, height)], fill=shade)
    picture = picture.filter(ImageFilter.GaussianBlur(0.6))
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


def server():
    """Hangar's own WSGI (homepage.desktop.compose) with the made-up VAL Tracker and Y2 Converter."""
    import serve as val_serve  # VALORANT-Project/tests/ui/serve.py
    from valtracker import desktop as shell
    from y2conv import core, jobs
    from y2conv import web as y2_web

    from homepage import desktop

    picture = thumbnail()

    def fetch(url: str) -> core.VideoInfo:
        return core.VideoInfo(
            "aaaaaaaaaaa",
            "Dusk over the hills · 4K",
            "Sample channel",
            1_142,
            picture,
            heights=[2160, 1440, 1080, 720, 480, 360],
            best_audio_kbps=129,
            sizes={2160: 1_450_000_000, 1440: 520_000_000, 1080: 98_000_000, 720: 41_000_000, 480: 18_000_000},
            audio_bytes=18_450_000,
        )

    real_app = y2_web.create_app

    def made_up_y2(**options):
        return real_app(runner=jobs.Jobs(Path(tempfile.mkdtemp()), fetch=fetch), **options)

    y2_web.create_app = made_up_y2
    shell.adopt(desktop.identity())  # VAL Tracker knows it is in Hangar (no "get Hangar" notice)
    return desktop.compose(Path(tempfile.mkdtemp()), val_serve.build(["--desktop", "--real"]))


class Newer:
    """``/shots/update``: from then on a newer build is out (with the newest lines of changes.json as its news), for
    the picture of the settings page."""

    def __init__(self, app):
        self.app, self.update = app, None

    def __call__(self, environ, start_response):
        if environ["PATH_INFO"] == "/shots/update":
            lines = json.loads((ROOT / "changes.json").read_text("utf-8"))["changes"][:3]
            keys = ("day", "kind", "pr")
            notes = [
                {
                    **{key: line[key] for key in keys},
                    "app": True,
                    "texts": {k: v for k, v in line.items() if k not in keys},
                }
                for line in lines
            ]
            page = "https://github.com/AlstRafe/home-page/releases/tag/app"
            self.update = {"commit": "b" * 40, "date": lines[0]["day"], "url": page, "ready": True, "notes": notes}
            start_response("204 No Content", [])
            return []
        self.app.val.config["VAL_UPDATE"] = self.update
        return self.app(environ, start_response)


def main() -> int:
    from waitress import create_server

    wsgi = create_server(Newer(server()), host="127.0.0.1", port=PORT, threads=16)
    threading.Thread(target=wsgi.run, daemon=True).start()
    # the list has what each site shows right now (the public site's, homepage/desktop.py Far): asked for at the first
    # look in a language, there at the next
    for _ in range(2):
        for lang in ("ja", "ko", "en-GB", "zh-TW"):
            look = Request(f"http://127.0.0.1:{PORT}/", headers={"Cookie": f"lang={lang}", "Accept": "text/html"})
            urlopen(look, timeout=30).close()
        time.sleep(6)
    with tempfile.TemporaryDirectory() as taken:
        subprocess.run(
            ["node", str(ROOT / "desktop" / "shots.js"), f"http://127.0.0.1:{PORT}", taken, *sys.argv[1:]], check=True
        )
        OUT.mkdir(exist_ok=True)
        for png in sorted(Path(taken).glob("*.png")):
            with Image.open(png) as picture:
                picture = picture.convert("RGB")
                for width in WIDTHS:
                    height = round(picture.height * width / picture.width)
                    small = picture.resize((width, height), Image.Resampling.LANCZOS)
                    small.save(OUT / f"{png.stem}-{width}.webp", "WEBP", quality=80, method=6)
                    # AVIF beside it (about a quarter smaller; the page offers it first, <picture>)
                    small.save(OUT / f"{png.stem}-{width}.avif", "AVIF", quality=55, speed=4)
    total = sum(path.stat().st_size for path in OUT.glob("*.*"))
    print(f"{len(list(OUT.glob('*.webp')))} pictures (WebP + AVIF), {total // 1024} KiB in {OUT.relative_to(ROOT)}")
    wsgi.close()
    return 0


if __name__ == "__main__":
    os.environ.setdefault("VAL_HENRIK_KEY", "")
    sys.exit(main())
