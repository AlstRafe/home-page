"""Who is asking, by the User-Agent, and robots.txt kept for crawlers.

Every page is ``noindex`` (server.Public), so a crawler gains nothing from the sites' pages, but on the
VM's eighth of a CPU each player or match page it walks costs seconds (2026-12-14: crawlers were 42 of
50 VAL player-page requests in 3 minutes, up to 32 s each). A self-declared crawler asking for an
address that robots.txt disallows gets a short 403 instead of the page. Link-preview fetchers (a link
pasted into Discord, X, LINE...) are not crawlers here: they fetch the one page someone shared.
"""

from __future__ import annotations

import re

#: Words in the User-Agent of a crawler (case-insensitive).
CRAWLER = re.compile(r"bot\b|bot/|crawl|spider|slurp|scrap|fetcher|archiver|bytespider|petalbot|semrush|ahrefs", re.I)
#: Fetchers that make the card of a link someone pasted: they read a page once, as a person would. They ask with
#: ``Accept: */*`` and name neither a language nor what the page is for (no ``Sec-Fetch-Dest``).
PREVIEW = re.compile(
    r"discordbot|twitterbot|slackbot|slack-imgproxy|facebookexternalhit|facebot|kakaotalk|telegrambot|whatsapp|"
    r"linkedinbot|skypeuripreview|line/|linespider|embedly|summalybot|mastodon|bluesky|cardyb|redditbot|applebot",
    re.I,
)
#: The ones of them that keep to robots.txt: they may read every page there (Portal.robots).
POLITE = ("Twitterbot", "facebookexternalhit", "LinkedInBot", "Discordbot")
#: How a browser's name begins. Anything else is a program (curl, the server's own warm-up, the live check): counted
#: apart, never blocked.
BROWSER = re.compile(r"(Mozilla|Opera)/", re.I)


def kind(agent: str) -> str:
    """``preview``, ``crawler``, ``script`` or ``person`` (an empty User-Agent is a script)."""
    if PREVIEW.search(agent):
        return "preview"
    if CRAWLER.search(agent):
        return "crawler"
    return "person" if BROWSER.match(agent) else "script"


def language(environ) -> str:
    """What ``Accept-Language`` would say of a preview fetcher whose readers have one language ("" for the rest):
    a link pasted into KakaoTalk is read in Korean, and its fetcher does not say so."""
    if environ.get("HTTP_ACCEPT_LANGUAGE", "").strip():
        return ""
    return "ko" if "kakaotalk" in environ.get("HTTP_USER_AGENT", "").lower() else ""


def _pattern(rule: str) -> re.Pattern:
    """A robots.txt path rule as a regular expression: ``*`` any characters, ``$`` the end, else a prefix."""
    anchored = rule.endswith("$")
    body = ".*".join(re.escape(part) for part in rule.rstrip("$").split("*"))
    return re.compile(body + ("$" if anchored else ""))


_compiled: dict[str, re.Pattern] = {}


def disallowed(target: str, rules) -> bool:
    """Whether robots.txt's ``Disallow`` rules (full paths, as in /robots.txt) cover ``target``
    (the path, with ``?query`` when there is one)."""
    for rule in rules:
        pattern = _compiled.get(rule)
        if pattern is None:
            pattern = _compiled[rule] = _pattern(rule)
        if pattern.match(target):
            return True
    return False


def blocked(environ, rules, client: str | None = None) -> bool:
    """A crawler asking for an address the rules disallow (``client``: ``kind()`` of it, if known already)."""
    if not rules or (client or kind(environ.get("HTTP_USER_AGENT", ""))) != "crawler":
        return False
    path = environ.get("SCRIPT_NAME", "") + environ.get("PATH_INFO", "")
    query = environ.get("QUERY_STRING", "")
    return disallowed(path + ("?" + query if query else ""), rules)
