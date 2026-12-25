"""A site's pictures, sent again from memory.

For each picture News Site asks its database, the article and the disk, and VAL Tracker the disk: 3 to 5 ms of the VM's
CPU, for up to 60 pictures on a page that itself takes 5 (2026-12-25). Whoever opens such a page used up the VM's
allowance (50 ms in every 100) with its pictures alone. A picture that its site calls public for a day or longer is the
same for everybody (what any shared cache may keep, RFC 9111), so the next one who asks gets it from here.

Standard library only.
"""

from __future__ import annotations

import re
import time

from homepage import packed

#: Bytes of them in each server process, and of one (a small one has 5 to 70 KB; an original is asked for seldom).
LIMIT, LARGEST = 6 * 1024 * 1024, 150 * 1024
#: After this long the site is asked again: it may have another picture under that address since.
SECONDS = 3600.0
DAY = 86400
_AGE = re.compile(r"\bmax-age=(\d+)")
#: What a kept picture is known by.
_ADDRESS = ("wsgi.url_scheme", "HTTP_HOST", "SCRIPT_NAME", "PATH_INFO", "QUERY_STRING")


class Pictures:
    def __init__(self) -> None:
        self._kept = packed.Recent(LIMIT)

    def answer(self, app, environ, start_response):
        """What ``app`` answers, or the picture it answered with before."""
        if environ.get("REQUEST_METHOD") != "GET" or "HTTP_RANGE" in environ:
            return app(environ, start_response)
        key = tuple(environ.get(name, "") for name in _ADDRESS)
        kept = self._kept.get(key)
        if kept is not None and time.monotonic() < kept[0]:
            _, headers, tag, body = kept
            if tag and tag in environ.get("HTTP_IF_NONE_MATCH", ""):
                start_response("304 Not Modified", [item for item in headers if item[0].lower() not in _OF_THE_BODY])
                return [b""]
            start_response("200 OK", list(headers))
            return [body]
        said: dict = {}

        def noted(status, headers, exc_info=None):
            said["status"], said["headers"] = status, headers
            return start_response(status, headers, exc_info) if exc_info else start_response(status, headers)

        answer = app(environ, noted)
        if not said or not _keepable(said["status"], said["headers"]):
            return answer
        try:
            body = b"".join(answer)
        finally:
            close = getattr(answer, "close", None)
            if close:
                close()
        # Expires is a moment of that answer: Cache-Control says the same and counts from now
        headers = [item for item in said["headers"] if item[0].lower() not in ("expires", "date")]
        tag = next((value for name, value in headers if name.lower() == "etag"), "")
        self._kept.put(key, (time.monotonic() + SECONDS, headers, tag, body), len(body) + 2000)
        return [body]


_OF_THE_BODY = frozenset({"content-length", "content-type", "content-disposition", "accept-ranges"})


def _keepable(status: str, headers) -> bool:
    found = {name.lower(): value for name, value in headers}
    cache = found.get("cache-control", "").lower()
    age = _AGE.search(cache)
    return (
        status.startswith("200")
        and found.get("content-type", "").startswith("image/")
        and "public" in cache
        and age is not None
        and int(age[1]) >= DAY
        and found.get("content-length", "").isdigit()
        and int(found["content-length"]) <= LARGEST
        and not {"set-cookie", "vary", "content-encoding"} & found.keys()
    )
