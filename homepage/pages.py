"""The portal's own small pages (404, 500) and what every page of it carries: the frame, the light/dark script and
button."""

from __future__ import annotations

import base64
import hashlib
import html

from homepage import i18n, packed, web
from homepage.phrases import mark

#: Light or dark: the device's setting until the visitor picks one with the button in the header
#: (automatic -> light -> dark), the same choice News Site and CoreLab read (localStorage "theme": the
#: sites share one origin). Inline in <head>, so the page is painted in it from the start; the CSP
#: allows exactly this script, by its hash. Phone toolbars follow a forced choice too: the page's two theme-color
#: tags (light, dark; before this script) say its colours.
#: It also closes the language menu on a click elsewhere or Escape (back on its button), as the sites do.
THEME_SCRIPT = (
    '(function(){var d=document,r=d.documentElement,o=["auto","light","dark"],c={};'
    'function get(){try{var t=localStorage.getItem("theme");return o.indexOf(t)>0?t:"auto"}'
    'catch(e){return r.getAttribute("data-theme")||"auto"}}'
    'function set(t){if(t==="auto")r.removeAttribute("data-theme");else r.setAttribute("data-theme",t);'
    "var a=d.querySelectorAll('meta[name=\"theme-color\"]');"
    'a.forEach(function(m){var k=m.media.indexOf("dark")<0?"light":"dark";c[k]=c[k]||m.content});'
    'a.forEach(function(m){m.content=c[t==="auto"?(m.media.indexOf("dark")<0?"light":"dark"):t]})}'
    "set(get());"
    'd.addEventListener("DOMContentLoaded",function(){var b=d.getElementById("theme");'
    'if(b)b.addEventListener("click",function(){var t=o[(o.indexOf(get())+1)%3];'
    'try{if(t==="auto")localStorage.removeItem("theme");else localStorage.setItem("theme",t)}catch(e){}set(t)});'
    'var l=d.querySelector("details.lang");if(l){d.addEventListener("click",function(e){if(!l.contains(e.target))l.open=false});'
    'l.addEventListener("keydown",function(e){if(e.key==="Escape"&&l.open){l.open=false;l.querySelector("summary").focus()}})}});'
    'addEventListener("storage",function(e){if(e.key==="theme"||e.key===null)set(get())})})();'
)
THEME_HASH = "'sha256-" + base64.b64encode(hashlib.sha256(THEME_SCRIPT.encode()).digest()).decode() + "'"


def headers(
    content_type: str, length: int, cache: str, form: bool = False, scripts: bool = False
) -> list[tuple[str, str]]:
    """The portal's own answers: nothing but its own styles and pictures, and the theme script
    (by its hash). ``form``: the page sends a form to its own address (the owner's login, the cards' search).
    ``scripts``: the page runs the portal's own script files (診断のまとめ)."""
    own = "'self' " if scripts else ""
    action = "'self'" if form else "'none'"
    return [
        ("Content-Type", content_type),
        ("Content-Length", str(length)),
        ("Cache-Control", cache),
        (
            "Content-Security-Policy",
            f"default-src 'none'; script-src {own}{THEME_HASH}; style-src 'self'; img-src 'self'; font-src 'self'; "
            f"manifest-src 'self'; base-uri 'none'; form-action {action}; frame-ancestors 'none'",
        ),
        *web.SECURITY_HEADERS,
    ]


def send(
    start_response,
    content_type: str,
    body: bytes,
    cache: str,
    vary: bool = False,
    status: str = "200 OK",
    environ=None,
    extra=(),
    form: bool = False,
    scripts: bool = False,
    file: tuple | None = None,
):
    """``vary``: the answer is in the visitor's language. ``environ``: gzipped when the browser takes it
    (a page that fits the first packets of a new connection arrives a round trip sooner). ``file``: (its name, its
    stamp) when the body is a file as it is, compressed once per change of it."""
    how = web.packing(environ) if environ is not None and len(body) >= web.GZIP_MIN else ""
    body = packed.small(file[0], file[1], lambda: body, how) if file and how else web.pack(body, how)
    answer = headers(content_type, len(body), cache, form, scripts)
    if how:
        answer.append(("Content-Encoding", how))
    varies = [*(["Accept-Encoding"] if environ is not None else []), *(["Cookie", "Accept-Language"] if vary else [])]
    if varies:
        answer.append(("Vary", ", ".join(varies)))
    start_response(status, [*answer, *extra])
    return [body]


#: The pages' background (portal.css --bg), light and dark.
PAPER = ("#b9beba", "#191c1b")


def theme_colours(light: str, dark: str) -> str:
    return "".join(
        f'<meta name="theme-color" content="{colour}" media="(prefers-color-scheme: {scheme})">'
        for scheme, colour in (("light", light), ("dark", dark))
    )


def theme_button(lang: str) -> str:
    """The header's light/dark button (THEME_SCRIPT makes it work): the words and icon of each
    state are all here, and the stylesheet shows the current one (<html data-theme>), so the
    page is right from its first paint."""
    icons = {
        "auto": '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor"/>',
        "light": '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2.5M12 19v2.5M4.6 4.6l1.8 1.8M17.6 17.6l1.8 1.8'
        'M2.5 12H5M19 12h2.5M4.6 19.4l1.8-1.8M17.6 6.4l1.8-1.8"/>',
        "dark": '<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>',
    }
    states = {"auto": "自動", "light": "オフ", "dark": "オン"}
    e = html.escape
    spans = "".join(
        f'<span class="t-{key}"><svg viewBox="0 0 24 24" aria-hidden="true">{icons[key]}</svg>'
        f'<span class="words">{e(i18n.text(lang, "ダークモード {state}", state=i18n.text(lang, state)))}</span></span>'
        for key, state in states.items()
    )
    title = e(i18n.text(lang, "ダークモード: 自動 → オフ → オン"))
    return f'<button type="button" class="theme" id="theme" title="{title}">{spans}</button>'


def page_links(lang: str, home: str, here: str = "") -> str:
    """The bar's links: the portal's own pages, the one shown now (``here``) marked."""
    links = (
        ("account", "アカウント"),
        ("changes", "リリースノート"),
        ("survey", "診断"),
        ("app", "PC アプリ"),
        ("status", "稼働状況"),
    )
    rows = "".join(
        f'<li><a href="{html.escape(home)}{path}"{' aria-current="page"' if path == here else ""}>'
        f"{html.escape(i18n.text(lang, words))}</a></li>"
        for path, words in links
    )
    return f'<nav class="pages" aria-label="Hangar"><ul>{rows}</ul></nav>'


def stencil(text: str) -> str:
    """A short Latin name in stencil letters stretched to the width of its box (an SVG text: any window, no script;
    floor.css has the font). The box is the letters themselves: capitals 0.8 em tall fill its height (245px), and the
    text starts a little to the left and runs a little over, by the blank that its first and last letters carry, so
    that the ink meets the margins."""
    return (
        '<svg viewBox="0 0 1000 200" preserveAspectRatio="none" aria-hidden="true">'
        f'<text x="-16" y="198" textLength="1024" lengthAdjust="spacingAndGlyphs">{html.escape(text.upper())}</text></svg>'
    )


def shell(
    lang: str,
    home: str,
    title: str,
    main: str,
    *,
    brand: str = "",
    body: str = "notes",
    head: str = "",
    foot: bool = True,
    here: str = "",
    colours: tuple[str, str] = PAPER,
    styles: tuple[str, ...] = (),
) -> str:
    """Every portal page besides the index (release notes, status, 404, 500, the owner's login) in one frame: the
    bar with the list's name, the theme and the language; the main part; the way back at the foot. ``title``,
    ``main`` and ``head`` (more of ``<head>``) are HTML already; ``brand`` is the list's name (else 「サイト一覧」);
    ``here`` is the page's own address among the bar's links (page_links); ``colours``: its background, light and
    dark, for the phone's toolbar; ``styles``: its own stylesheets (files of this package), after the common one;
    ``foot``: False for pages whose main part ends with the way back already (404, 500, login)."""
    e = html.escape
    back = e(i18n.text(lang, "サイト一覧"))
    return (
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<meta name="color-scheme" content="light dark">{theme_colours(*colours)}<script>{THEME_SCRIPT}</script>'
        f"<title>{title}</title>{head}"
        f'<link rel="icon" href="{e(home)}favicon.svg" type="image/svg+xml">'
        + "".join(
            f'<link rel="stylesheet" href="{e(web.asset(name, home))}" integrity="{web.integrity(name)}">'
            for name in ("portal.css", *styles)
        )
        + f'</head><body class="{body}"><header class="ln"><a class="brand" href="{e(home)}">{e(brand) or back}</a>{page_links(lang, home, here)}'
        f'<div class="tools">{theme_button(lang)}{i18n.menu(lang)}</div></header><main>{main}</main>'
        + (
            f'<footer class="foot"><div><p><a class="back" href="{e(home)}"><span class="arrow-back" aria-hidden="true">'
            f"←</span>{back}</a></p></div></footer>"
            if foot
            else ""
        )
        + "</body></html>"
    )


def small_page(lang: str, home: str, title: str, main: str, brand: str = "") -> bytes:
    """A page of the portal besides the index (404, 500, the owner's login): the common frame, not indexed. Its main
    part ends with the way back, so the frame's foot does not say it again."""
    head = '<meta name="robots" content="noindex">'
    return shell(lang, home, title, main, brand=brand, body="missing", head=head, foot=False).encode()


#: The two answers for when something went wrong on our side: (heading, what to do).
TROUBLE = {
    "500": (
        "問題が起きました",
        "このページを表示する途中で、サーバー側に問題が起きました。少し待ってから、もう一度開いてください。",
    ),
    "503": ("ただいま再起動中です", "数十秒で戻ります。少し待ってから、もう一度開いてください。"),
}


def server_error(environ, start_response, code: str = "500", exc_info=None):
    """500 (a bug: something raised) or 503 (a site's process is restarting), in the visitor's language
    for browsers and two words for the rest, as not_found. Never cached; 503 says when to come back.
    exc_info: given when the failure came after the answer had begun (start_response re-raises then)."""
    status = "500 Internal Server Error" if code == "500" else "503 Service Unavailable"
    extra = [("Retry-After", "30")] if code == "503" else []
    if "text/html" not in environ.get("HTTP_ACCEPT", ""):
        body = status[4:].encode()
        start_response(
            status,
            [
                ("Content-Type", "text/plain; charset=utf-8"),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"),
                *extra,
            ],
            exc_info,
        )
        return [body]
    lang = i18n.chosen(environ)
    e = html.escape
    home = environ.get("homepage.home", "/")
    heading, lead = (i18n.text(lang, words) for words in TROUBLE[code])
    main = (
        f'<p class="date">{e(i18n.text(lang, "エラー {status}", status=code))}</p><h1>{mark(heading, lang)}</h1>'
        f'<p class="lead">{mark(lead, lang)}</p><p class="go"><a class="back" href="{e(home)}">'
        f'<span class="arrow-back" aria-hidden="true">←</span>{e(i18n.text(lang, "サイト一覧"))}</a></p>'
    )
    body = small_page(lang, home, e(heading), main, environ.get("homepage.title", ""))
    start_response(status, [*headers("text/html; charset=utf-8", len(body), "no-store"), *extra], exc_info)
    return [body]


def not_found(environ, start_response, site: str = "", others=(), similar=(), find: str = ""):
    """404: a page in the visitor's language with the way back for browsers, two words for the rest.
    site: the name of the site the address is under (a link to its top comes first).
    others: (name, address) of the sites the visitor may have meant (on the list's own addresses).
    similar: (name, address) of addresses close to the one asked for, shown first as 「もしかして」.
    find: the search field over every site (HTML, homepage/find.py)."""
    if "text/html" not in environ.get("HTTP_ACCEPT", ""):
        return web.plain(start_response, "404 Not Found", b"Not Found")
    lang = i18n.chosen(environ)
    e = html.escape
    home = environ.get("homepage.home", environ.get("SCRIPT_NAME", "") + "/")
    arrow = '<span class="arrow-back" aria-hidden="true">←</span>'
    links = f'<a class="open" href="{e(home)}">{arrow}{e(i18n.text(lang, "サイト一覧"))}</a>'
    if site:
        top = e(environ.get("SCRIPT_NAME", "") + "/")
        links = (
            f'<a class="open" href="{top}">{e(i18n.text(lang, "{name} のトップへ", name=site))}</a>'
            f'<a class="back" href="{e(home)}">{arrow}{e(i18n.text(lang, "サイト一覧"))}</a>'
        )
    heading = i18n.text(lang, "ページが見つかりません")
    main = (
        f'<p class="date">{e(i18n.text(lang, "エラー {status}", status=404))}</p><h1>{mark(heading, lang)}</h1>'
        f'<p class="lead">{mark(i18n.text(lang, "アドレスが変わったか、なくなった可能性があります。"), lang)}</p>'
        f'<p class="go">{links}</p>'
    )
    if similar:
        main += (
            f'<h2>{e(i18n.text(lang, "もしかして"))}</h2><nav class="others" aria-label="{e(i18n.text(lang, "もしかして"))}"><ul>'
            + "".join(
                f'<li><a href="{e(href)}">{e(name)} <code>{e(href)}</code><span aria-hidden="true">›</span></a></li>'
                for name, href in similar
            )
            + "</ul></nav>"
        )
    main += find
    if others:
        main += (
            f'<nav class="others" aria-label="{e(i18n.text(lang, "サイトへ移動"))}"><ul>'
            + "".join(
                f'<li><a href="{e(href)}">{e(name)}<span aria-hidden="true">›</span></a></li>' for name, href in others
            )
            + "</ul></nav>"
        )
    return send(
        start_response,
        "text/html; charset=utf-8",
        small_page(lang, home, e(heading), main, environ.get("homepage.title", "")),
        "no-cache",
        vary=True,
        status="404 Not Found",
        environ=environ,
        form=bool(find),
    )
