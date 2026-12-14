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
#: Fetchers that make the card of a link someone pasted: they read a page once, as a person would.
PREVIEW = re.compile(
    r"discordbot|twitterbot|slackbot|slack-imgproxy|facebookexternalhit|facebot|telegrambot|whatsapp|"
    r"linkedinbot|skypeuripreview|line/|linespider|embedly|mastodon|bluesky|cardyb|redditbot|applebot",
    re.I,
)
#: Clients that are programs, not browsers (no crawler word): counted apart, never blocked.
SCRIPT = re.compile(r"^(curl|wget|python|go-http|java/|okhttp|node|axios|libwww|httpclient)", re.I)


def kind(agent: str) -> str:
    """``preview``, ``crawler``, ``script`` or ``person`` (an empty User-Agent is a script)."""
    if not agent.strip():
        return "script"
    if PREVIEW.search(agent):
        return "preview"
    if CRAWLER.search(agent):
        return "crawler"
    if SCRIPT.search(agent):
        return "script"
    return "person"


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
