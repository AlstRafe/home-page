"""The security headers every HTML page must carry, as one audit: ``problems(headers)``.

Used by deploy/livecheck.py on every site's pages of the public address (Live site, every 6 hours and after
each push) and by tests/test_headers.py on the portal's own answers in CI, so a page that loses a header, or a
policy that is loosened (eval, any script origin, framing), turns a run red. Standard library only.
"""

from __future__ import annotations

import re

#: HSTS at least this long (half a year), as browsers' preload rules ask.
HSTS_SECONDS = 15_552_000


def _directives(policy: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for part in policy.split(";"):
        words = part.split()
        if words:
            found.setdefault(words[0].lower(), words[1:])
    return found


def problems(headers: dict, https: bool = True) -> list[str]:
    """What is missing or too loose in one HTML answer's headers (names in any case)."""
    have = {name.lower(): value for name, value in headers.items()}
    found: list[str] = []
    if https:
        match = re.search(r"max-age=(\d+)", have.get("strict-transport-security", ""))
        if not match or int(match.group(1)) < HSTS_SECONDS:
            found.append(f"Strict-Transport-Security が無いか短い（max-age {HSTS_SECONDS} 以上のはず）")
    if have.get("x-content-type-options", "").lower() != "nosniff":
        found.append("X-Content-Type-Options: nosniff がありません")
    if not have.get("referrer-policy"):
        found.append("Referrer-Policy がありません")
    policy = have.get("content-security-policy", "")
    if not policy:
        found.append("Content-Security-Policy がありません")
        return found
    csp = _directives(policy)
    scripts = csp.get("script-src", csp.get("default-src", []))
    for loose in ("'unsafe-eval'", "*", "http:", "https:", "data:"):
        if loose in scripts:
            found.append(f"CSP の script-src に {loose}")
    if "'unsafe-inline'" in scripts and not any(item.startswith(("'sha", "'nonce-")) for item in scripts):
        found.append("CSP の script-src に 'unsafe-inline'（ハッシュも nonce もなし）")
    if "frame-ancestors" not in csp and have.get("x-frame-options", "").upper() not in ("DENY", "SAMEORIGIN"):
        found.append("CSP の frame-ancestors も X-Frame-Options もありません")
    if "base-uri" not in csp:
        found.append("CSP に base-uri がありません")
    objects = csp.get("object-src", csp.get("default-src", []))
    if objects not in (["'none'"], ["'self'"]):
        found.append("CSP の object-src が 'none' でも 'self' でもありません")
    if have.get("x-powered-by"):
        found.append(f"X-Powered-By: {have['x-powered-by']}（使っているものを教えない）")
    if re.search(r"/\d", have.get("server", "")):
        found.append(f"Server: {have['server']}（版を教えない）")
    return found
