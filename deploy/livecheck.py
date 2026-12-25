"""Is the public site up, with every page a visitor needs? ``python deploy/livecheck.py [https://name] [--expect SHA]``

Asks the public address (the VM's own name, served by Caddy) for each site's front page and the files
link previews and phones use, the way a first-time visitor's browser would, and says what is missing
(and, as a warning, what was slow). The old address (Tailscale Funnel) must send pages there.
GitHub Actions runs it every few hours and after each push to master (.github/workflows/live.yml),
so a VM that stopped, a Funnel that went off or a deployment that broke a page shows up as a red
run (and GitHub's e-mail) instead of a visitor finding it. Standard library only.

``--expect SHA`` (after a push: the commit pushed) first waits until ``/version.json`` says that commit
of Home Page is live (the VM pulls master every minute and restarts into new code), so the pages are
checked as they are after the push, not before it, and not after a guessed pause. ``--site /val``
waits for that site's commit instead (another repository's workflow can use it the same way).
"""

from __future__ import annotations

import argparse
import gzip
import html
import json
import re
import sys
import time
import urllib.error
import urllib.request
import urllib.robotparser

import headers as headers_audit

BASE = "https://haruxera.duckdns.org"
#: The address the links people were sent use (Funnel): it answers a page with a redirect to BASE.
OLD = "https://haruxera.tail5d96b9.ts.net"
#: A page slower than this is reported as a warning, not a failure (the VM has 1/8 of a CPU, so a few
#: seconds happen now and then).
SLOW_SECONDS = 8.0
TIMEOUT = 30
TRIES = 3
#: After one address gave no answer at all (all TRIES failed), the next pages there are asked once with
#: this short timeout: when the VM itself is stopped every page would otherwise wait 3 × 30 s, and the
#: run is cancelled by its time limit before it can report (Uptime never opened its issue, 2026-12-02).
DOWN_TIMEOUT = 10
_down: set[str] = set()
#: What the portal's own pages must have. tests/test_deploy.py looks for it in the pages of the code: a redesign once
#: left this check red for a day, with an e-mail to the owner for every run.
OWN_PAGES = {
    "/": ("<h1", "/news/", "/infra/", "/val/", "/y2/"),
    "/app": ("Hangar-windows.zip",),
    "/status": ("<h1",),
}
#: How long --expect waits for the commit (a pull is at most a minute, a restart about one more).
WAIT_SECONDS = 8 * 60
WAIT_STEP = 10
#: How long the sites' own processes may take to follow (NewsBridge 30 s, VAL Tracker 60 s, Y2 Converter 90 s after the
#: list, then their start).
RESTART_SECONDS = 4 * 60
HEADERS = {"Accept": "text/html,*/*", "Accept-Encoding": "gzip", "Accept-Language": "ja", "User-Agent": "livecheck"}
#: How a page is asked for from the second visit on: by the site's service worker, not by the browser itself.
AGAIN = {"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8", "Sec-Fetch-Dest": "empty"}
#: How the fetcher of a pasted link asks (X, Discord, LINE): for anything, and not saying that it is for a page.
SHARED = {"Accept": "*/*", "User-Agent": "Twitterbot/1.0"}
#: The picture a pasted link shows, drawn from the page's title (homepage/ogcard.py).
CARD = "/_common/og.png?"
#: In the page for a site that is down (deploy/fallback/index.html).
DOWN_PAGE = "一時的に表示できません"
#: In every page of every site (homepage/common.py): the search across all sites, the text size.
PARTS = "/_common/common.js"


def fetch(url: str, more: dict[str, str] | None = None) -> tuple[int, dict, bytes, float]:
    """(status, headers, body, seconds), tried again after a pause when it fails (the VM may be busy).
    ``more``: request headers beside or instead of ``HEADERS``."""
    last: Exception | None = None
    host = url.split("://", 1)[-1].split("/", 1)[0]
    down = host in _down
    for attempt in range(1 if down else TRIES):
        start = time.monotonic()
        try:
            request = urllib.request.Request(url, headers=HEADERS | (more or {}))
            with urllib.request.urlopen(request, timeout=DOWN_TIMEOUT if down else TIMEOUT) as answer:
                body, status, headers = answer.read(), answer.status, dict(answer.headers)
        except urllib.error.HTTPError as error:
            body, status, headers = error.read(), error.code, dict(error.headers)
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            last = error
            if not down:
                time.sleep(5 * (attempt + 1))
            continue
        _down.discard(host)
        if headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        return status, headers, body, time.monotonic() - start
    _down.add(host)
    raise ConnectionError(f"{url}: {last}")


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # the redirect itself is the answer


def goes(url: str, expected: str) -> list[str]:
    """Whether ``url`` answers with a redirect to ``expected``."""
    opener = urllib.request.build_opener(_Stay)
    start = time.monotonic()
    try:
        opener.open(urllib.request.Request(url, headers=HEADERS), timeout=TIMEOUT)
        return [f"{url}: 転送されません"]
    except urllib.error.HTTPError as error:
        status, location = error.code, error.headers.get("Location", "")
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return [f"{url}: 答えがありません（{error}）"]
    print(f"{status} {time.monotonic() - start:5.2f}s      {url} -> {location}")
    if status not in (301, 302, 307, 308) or location != expected:
        return [f"{url}: {status} {location!r}（{expected} への転送のはず）"]
    return []


def moved(old: str, base: str, path: str = "/news/?q=check") -> list[str]:
    """Whether the old address sends a page to the same path at ``base``."""
    return goes(old + path, base + path)


def live_commit(base: str, site: str = "/") -> str:
    """The commit ``/version.json`` says is live for ``site`` ("" while it cannot tell)."""
    try:
        status, _, body, _ = fetch(base + "/version.json")
        return str(json.loads(body)["versions"].get(site, "")) if status == 200 else ""
    except ConnectionError, ValueError, KeyError, TypeError, AttributeError:
        return ""


def wait_for(
    base: str, commit: str, site: str = "/", limit: float = WAIT_SECONDS, step: float = WAIT_STEP
) -> list[str]:
    """Waits until ``commit`` of ``site`` is live (a problem when it is not after ``limit`` seconds)."""
    start = time.monotonic()
    while True:
        now = live_commit(base, site)
        seconds = time.monotonic() - start
        if now == commit:
            print(f"反映を確認: {site} は {commit[:7]}（{seconds:.0f} 秒待ちました）")
            return []
        if seconds >= limit:
            return [f"{site}: {commit[:7]} が {limit / 60:.0f} 分たっても反映されません（いま {now[:7] or '不明'}）"]
        print(f"待っています: {site} はまだ {now[:7] or '不明'}（{seconds:.0f} 秒）", flush=True)
        time.sleep(step)


def meta(page: str, name: str) -> str:
    found = re.search(rf'<meta (?:property|name)="{re.escape(name)}" content="([^"]*)"', page)
    return found.group(1) if found else ""


def check(base: str) -> list[str]:
    problems: list[str] = []

    def get(path: str, kind: str, *texts: str) -> tuple[dict, str]:
        try:
            status, headers, body, seconds = fetch(base + path)
        except ConnectionError as error:
            problems.append(f"{path}: 答えがありません（{error}）")
            return {}, ""
        mark = "遅い" if seconds > SLOW_SECONDS else "ok"
        print(f"{status} {seconds:5.2f}s {mark:4} {path}")
        if status != 200:
            problems.append(f"{path}: {status}")
        elif not headers.get("Content-Type", "").startswith(kind):
            problems.append(f"{path}: Content-Type {headers.get('Content-Type')}（{kind} のはず）")
        if seconds > SLOW_SECONDS:
            # a yellow note on the run (GitHub Actions reads this line), not a red run and an e-mail
            print(f"::warning::{path}: {seconds:.1f} 秒かかりました")
        text = body.decode("utf-8", "replace") if kind.startswith(("text/", "application/")) else ""
        for needed in texts:
            if needed not in text:
                problems.append(f"{path}: {needed!r} がありません")
        return headers, text

    headers, page = get("/", "text/html", *OWN_PAGES["/"])
    # セキュリティヘッダの監査 (deploy/headers.py): every site's front page and the portal's own pages
    audited = {"/": headers}
    for path in ("/news/", "/infra/", "/val/", "/y2/", "/changes", "/status", "/survey", "/app", "/account", "/owner"):
        try:
            status, found, _, _ = fetch(base + path)
        except ConnectionError:
            continue  # get() below reports the page itself
        if status == 200:
            audited[path] = found
    for path, found in audited.items():
        problems += [f"{path}: {item}" for item in headers_audit.problems(found, https=base.startswith("https:"))]
    sites = (("/infra/", "CoreLab"), ("/val/", "VAL Tracker"))
    for path, text in (("/", page), *((path, get(path, "text/html", name)[1]) for path, name in sites)):
        image = meta(text, "og:image")
        if not image.startswith(base + "/"):
            problems.append(f"{path}: og:image が公開アドレスの完全な URL ではありません（{image!r}）")
        elif text:
            get(image[len(base) :], "image/png")
    get("/apple-touch-icon.png", "image/png")
    get("/news/", "text/html", "NewsBridge")
    get("/news/manifest.webmanifest", "application/")
    _, version = get("/news/api/version", "application/json", '"version"')
    print(f"News Site: {version.strip()}")
    # VAL Tracker's agents and their pictures come from valorant-api.com and media.valorant-api.com through
    # the VM (saved there once fetched): no pictures means the VM could not reach them.
    _, agents = get("/val/agents", "text/html", "/val/media/")
    picture = re.search(r'src="(/val/media/[^"]+)"', agents)
    if picture:
        get(picture.group(1), "image/")  # a WebP once the smaller picture is made
    # Y2 Converter: the page leads to the PC app (it converts only there), and the app's download page
    get("/y2/", "text/html", 'href="/app"')
    get("/y2/api/health", "application/json", '"ok":true')
    get("/app", "text/html", *OWN_PAGES["/app"])
    _, robots = get("/robots.txt", "text/plain", "User-agent")
    problems += sitemap_problems(base, robots)
    problems += parts_problems(base)
    problems += card_problems(base)
    # What runs (for --expect), the list as a phone app, and a card's search box (Riot IDs carry a #).
    get("/version.json", "application/json", '"versions"')
    get("/portal.webmanifest", "application/manifest+json", '"icons"')
    # The VM's own minute-by-minute view (watchdog → state/uptime.json → /status): a site it saw down
    get("/status", "text/html", *OWN_PAGES["/status"])
    _, report = get("/status.json", "application/json", '"sites"')
    try:
        down = [item["mount"] for item in json.loads(report)["sites"] if item.get("state") == "down"]
    except ValueError, KeyError, TypeError:
        down = []
    for mount in down:
        print(f"::warning::/status.json: VM の見張りから見て {mount} が答えていません")
    problems += goes(base + "/search?site=/val&q=Name%23JP1", "/val/search?q=Name%23JP1")
    return problems


def lacks_parts(base: str, path: str, more: dict[str, str]) -> bool:
    try:
        status, _, body, _ = fetch(base + path, more)
    except ConnectionError:
        return False  # check() reports the page itself
    return status == 200 and PARTS.encode() not in body


def parts_problems(base: str, limit: float = RESTART_SECONDS, step: float = WAIT_STEP) -> list[str]:
    """The sites whose pages come without the parts all sites share, on the first visit or on a later one (NewsBridge
    lost them on nearly every later visit until 2026-12-25, and no check opened a page twice), or as the fetchers of a
    pasted link get them (none had them until 2026-12-25). The sites' own processes follow a new version one after
    another, so a page without them is asked again for ``limit`` seconds."""
    start = time.monotonic()
    paths = ("/", "/news/", "/infra/", "/val/", "/y2/")
    visits = (("最初に", {}), ("2 回目からの", AGAIN), ("貼ったリンクを読みに来るものの", SHARED))
    left = [(path, visit, more) for path in paths for visit, more in visits]
    while left := [one for one in left if lacks_parts(base, one[0], one[2])]:
        if time.monotonic() - start >= limit:
            break
        print(f"待っています: 共通の部品がまだない所 {len(left)}", flush=True)
        time.sleep(step)
    return [f"{path}: {visit}開き方で、共通の部品（全サイト検索、文字の大きさ）がありません" for path, visit, _ in left]


def card_problems(base: str) -> list[str]:
    """Whether a pasted link shows a picture of its own page's title: the server needs Pillow and the font for it, and
    leaves the sites' own pictures in the pages without a word when one is missing."""
    try:
        _, _, body, _ = fetch(base + "/changes", SHARED)
        image = html.unescape(meta(body.decode("utf-8", "replace"), "og:image"))
        if not image.startswith(base + CARD):
            return [f"/changes: 貼ったリンクに出る絵が、題名の入ったカードではありません（{image!r}）"]
        status, headers, _, _ = fetch(image, SHARED)
    except ConnectionError as error:
        return [f"/changes: 貼ったリンクに出る絵を確かめられません（{error}）"]
    kind = headers.get("Content-Type", "")
    return [] if (status, kind) == (200, "image/png") else [f"{CARD}…: 共有カードの絵が出ません（{status} {kind}）"]


def down_page_problems(base: str, limit: float = 90.0, step: float = WAIT_STEP) -> list[str]:
    """Whether Caddy can read the page for a site that is down; it shows it at /_down at any time (deploy/Caddyfile).
    From 2026-12-17 to 12-25 it could not and would have sent an empty 502, and no check looked. A push that changes
    Caddy's settings reaches Caddy about a minute after the servers, hence ``limit``."""
    start = time.monotonic()
    while True:
        try:
            status, _, body, _ = fetch(base + "/_down")
        except ConnectionError:
            return []  # check() reports it
        if status == 503 and DOWN_PAGE in body.decode("utf-8", "replace"):
            return []
        if time.monotonic() - start >= limit:
            return [f"/_down: サイトが止まったときの案内ページを Caddy が出せません（{status}、{len(body)} バイト）"]
        time.sleep(step)


def sitemap_problems(base: str, robots: str) -> list[str]:
    """robots.txt names /sitemap.xml, and every address there answers 200 and may be read by crawlers."""
    if f"Sitemap: {base}/sitemap.xml" not in robots:
        return [f"/robots.txt: Sitemap: {base}/sitemap.xml がありません"]
    try:
        status, _, body, _ = fetch(base + "/sitemap.xml")
        urls = re.findall(r"<loc>([^<]+)</loc>", body.decode("utf-8", "replace")) if status == 200 else []
    except ConnectionError as error:
        return [f"/sitemap.xml: {error}"]
    if not urls:
        return ["/sitemap.xml: アドレスがありません"]
    rules = urllib.robotparser.RobotFileParser()
    rules.parse(robots.splitlines())
    found = []
    for url in urls:
        url = html.unescape(url)
        if not url.startswith(base + "/"):
            found.append(f"/sitemap.xml: {url} は公開アドレスではありません")
        elif not rules.can_fetch("Googlebot", url):
            found.append(f"/sitemap.xml: {url} は robots.txt で禁止されています")
        else:
            try:
                status = fetch(url)[0]
            except ConnectionError:
                status = 0
            if status != 200:
                found.append(f"/sitemap.xml: {url} が {status}")
    return found


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python deploy/livecheck.py")
    parser.add_argument("base", nargs="?", default=BASE, help=f"公開アドレス（既定: {BASE}）")
    parser.add_argument("--expect", default="", help="先にこのコミットの反映を待つ（push のあと: github.sha）")
    parser.add_argument("--site", default="/", help='--expect のサイト（既定: "/" = Home Page）')
    args = parser.parse_args(argv)
    base = (args.base or BASE).rstrip("/")
    problems = wait_for(base, args.expect, args.site) if args.expect else []
    problems += check(base)
    if base == BASE:
        problems += moved(OLD, base)
        problems += down_page_problems(base)
    if problems:
        print("\n問題:\n" + "\n".join(f"- {p}" for p in problems))
        return 1
    print("\nすべて ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
