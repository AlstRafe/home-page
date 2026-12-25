"""アカウントのページ（保管場所は homepage/accounts.py、同期は homepage/accountsync.py）。一覧のプロセスだけが答える:

- ``/account``: コードを作る・入る。入ったあとは、同期の様子、端末の一覧、自分の履歴（見るだけ）、コードの作り直し、退会
- ``/account/data.json``: 自分の記録の書き出し
- ``/_account/sync``: 同期（homepage/common/account.js から）
- ``/owner/users``・``/owner/log``: owner だけ。利用者（名前・停止・ログアウト・データを見る・削除・登録の開閉）と、
  全員の履歴（確認・メモ・削除）。ほかの人には「無いページ」

フォームはふつうの POST で、JavaScript なしでも動く（同期だけは要る）。
"""

from __future__ import annotations

import html
import json
import time
from urllib.parse import parse_qs, urlencode

from homepage import accounts, accountsync, i18n, ownerpage, web
from homepage import owner as owner_login
from homepage.phrases import mark

OWNER_PATHS = ("/owner/users", "/owner/log")
PATHS = ("/account", "/account/data.json", "/_account/sync", *OWNER_PATHS)
FORM_BYTES = 32 * 1024
LOG_SHOWN = 20
LOG_PAGE = 50
#: 試したあとの言葉と、答えの状態
PROBLEMS = {
    "wrong": ("401 Unauthorized", "コードが違います。16 文字をもう一度確かめてください。"),
    "busy": ("429 Too Many Requests", "試した回数が多すぎます。少し待ってからもう一度どうぞ。"),
    "stopped": ("403 Forbidden", "このアカウントは管理者が止めています。"),
    "closed": ("403 Forbidden", "いまは新しいアカウントを作れません。"),
    "full": ("503 Service Unavailable", "いまは新しいアカウントを作れません。"),
}


class Page:
    """1 つの要求: 言語と、よく使う部品。"""

    def __init__(self, portal, store, environ, start_response) -> None:
        self.portal, self.store, self.environ, self.start = portal, store, environ, start_response
        self.lang = i18n.chosen(environ)

    def text(self, ja: str, **values) -> str:
        return i18n.text(self.lang, ja, **values)

    def say(self, ja: str, **values) -> str:
        return html.escape(self.text(ja, **values))

    def lead(self, ja: str, kind: str = "lead", **values) -> str:
        return f'<p class="{kind}">{mark(self.text(ja, **values), self.lang)}</p>'

    def send(self, title: str, main: str, status: str = "200 OK", extra=()):
        from homepage import pages

        brand = self.portal._title(self.environ)
        body = pages.shell(
            self.lang,
            "/",
            f"{html.escape(title)} · {html.escape(brand)}",
            main,
            brand=brand,
            body="notes settings account",
            here="account" if self.environ.get("PATH_INFO") == "/account" else "",
            head='<meta name="robots" content="noindex">',
        )
        return pages.send(
            self.start,
            "text/html; charset=utf-8",
            body.encode(),
            "no-store",
            vary=True,
            status=status,
            environ=self.environ,
            extra=[("Accept-CH", owner_login.HINTS), *extra],
            form=True,
        )

    def go(self, where: str, *extra):
        self.start(
            "303 See Other", [("Location", where), ("Content-Length", "0"), ("Cache-Control", "no-store"), *extra]
        )
        return [b""]

    def bare(self, status: str):
        return web.plain(self.start, status, status.encode())

    def form(self) -> dict[str, str] | None:
        """このサイトのページから送られたフォーム（ほかのサイトからなら None）。"""
        environ = self.environ
        origin = environ.get("HTTP_ORIGIN")
        here = f"{environ.get('wsgi.url_scheme', 'http')}://{environ.get('HTTP_HOST', '')}"
        if environ.get("HTTP_SEC_FETCH_SITE", "same-origin") not in ("same-origin", "none") or (
            origin is not None and origin != here
        ):
            return None
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            return None
        if not 0 <= length <= FORM_BYTES:
            return None
        body = environ["wsgi.input"].read(length).decode("utf-8", "replace") if length else ""
        found = parse_qs(body, keep_blank_values=True)
        self.picked = found.get("pick", [])
        return {name: given[0] for name, given in found.items()}

    # -- 部品 ---------------------------------------------------------------------------------------

    def part(self, heading: str, body: str, ident: str = "") -> str:
        ident = f' id="{ident}"' if ident else ""
        return f'<section class="notes-day settings-part"{ident}><h2>{mark(self.text(heading), self.lang)}</h2><div>{body}</div></section>'

    def button(self, do: str, words: str, *, quiet: bool = True, fields: str = "", action: str = "", sure: str = ""):
        """1 つのことをするフォーム。``sure``: 印を付けないと送れない確認。"""
        check = (
            f'<label class="choice"><input type="checkbox" name="sure" required><span>{self.say(sure)}</span></label>'
            if sure
            else ""
        )
        where = f' action="{html.escape(action)}"' if action else ""
        return (
            f'<form method="post"{where} class="settings-row"><input type="hidden" name="do" value="{do}">{fields}{check}'
            f'<button type="submit" class="button{" quiet" if quiet else ""}">{self.say(words)}</button></form>'
        )

    def table(self, rows) -> str:
        """全員の履歴（/owner/log）: 選ぶ印とメモの欄つき。"""
        e = html.escape
        lines = []
        for row in rows:
            entry, person = row["id"], ""
            if row["name"] or row["user"]:
                person = e(row["name"] or row["user"])
                if row["user"]:
                    person = f'<a href="/owner/log?{e(urlencode({"user": row["user"]}))}">{person}</a>'
                person = f'<span class="who">{person}</span>'
            host = f'<span class="host">{e(row["host"])}</span>' if row["host"] else ""
            refused = ' class="refused"' if row["do"] in accounts.REFUSED else ""
            lines.append(
                f'<tr{refused}><td class="pick"><label><input type="checkbox" name="pick" value="{entry}"'
                f' aria-label="{self.say("この行を選ぶ")}"></label></td>'
                f"<td>{ownerpage.stamp(row['at'])}</td><td><b>{ownerpage.action(self.lang, row)}</b>{person}</td>"
                f"<td><code>{e(row['ip'] or '-')}</code>{host}</td><td>{e(row['device'])}</td>"
                f'<td><input name="memo-{entry}" value="{e(row["memo"])}" maxlength="{accounts.MEMO_MAX}"'
                f' placeholder="{self.say("メモ")}" aria-label="{self.say("メモ")}" autocomplete="off"></td></tr>'
            )
        heads = ("選ぶ", "日時（日本時間）", "操作", "IP アドレス", "端末", "メモ")
        head = "".join(f'<th scope="col">{self.say(words)}</th>' for words in heads)
        return f'<table class="history"><thead><tr>{head}</tr></thead><tbody>{"".join(lines)}</tbody></table>'

    def own_log(self, user_id: str, since: float) -> str:
        """本人に見せる履歴。owner がしたことは、したことだけ（owner の IP アドレスと端末は見せない）。``since``: この端末が
        ログインした時刻。"""
        rows = [
            {**row, "ip": "", "host": "", "device": "owner"} if row["do"].startswith("admin-") else row
            for row in map(dict, self.store.log(user_id, LOG_SHOWN))
        ]
        return ownerpage.log(self.lang, rows, since, self.environ)


def _whole(text: str | None) -> int:
    """アドレスやフォームの番号（番号でなければ 0。どの行も指さない）。"""
    return int(text) if text and text.isascii() and text.isdecimal() and len(text) < 16 else 0


def route(portal, environ, start_response, path: str, visitor: bool):
    """このモジュールのアドレスへの答え（``visitor``: owner の端末ではない）。"""
    store = portal.accounts
    page = Page(portal, store, environ, start_response)
    if store is None or (visitor and path in OWNER_PATHS):
        return portal._missing(environ, start_response, visitor)
    if path == "/_account/sync":
        return _sync(page)
    method = environ.get("REQUEST_METHOD", "GET")
    if method not in ("GET", "HEAD", "POST") or (method == "POST" and path == "/account/data.json"):
        return page.bare("405 Method Not Allowed")
    form = None
    if method == "POST":
        form = page.form()
        if form is None:
            return page.bare("403 Forbidden")
    found = store.session(environ)
    if path == "/account":
        return _posted(page, form, found, visitor) if form is not None else _account(page, found, visitor)
    if path == "/account/data.json":
        return _export(page, found)
    asked = {name: given[0] for name, given in parse_qs(environ.get("QUERY_STRING", "")).items()}
    if path == "/owner/users":
        return _users_posted(page, form, found) if form is not None else _users(page, asked)
    return _log_posted(page, form, asked) if form is not None else _log(page, asked)


# -- /_account/sync ---------------------------------------------------------------------------------------


def _json(page: Page, status: str, data: dict, *extra):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8", "replace")
    how = web.packing(page.environ) if len(body) >= web.GZIP_MIN else ""
    body = web.pack(body, how)
    page.start(
        status,
        [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
            *([("Content-Encoding", how)] if how else []),
            *extra,
        ],
    )
    return [body]


def _sync(page: Page):
    from homepage import common

    if page.environ.get("REQUEST_METHOD") != "POST":
        return _json(page, "405 Method Not Allowed", {"error": "method"})
    found = page.store.session(page.environ)
    if found is None:
        return _json(page, "401 Unauthorized", {"error": "signed-out"})
    body = common.read_json(page.environ, accountsync.BODY_BYTES)
    if body is None:
        return _json(page, "400 Bad Request", {"error": "body"})
    page.store.sweep(time.time())
    return _json(page, "200 OK", accountsync.exchange(page.store, found[0]["id"], body))


# -- /account ---------------------------------------------------------------------------------------------


def _account(page: Page, found, visitor: bool, problem: str = "", typed: str = ""):
    if found is None:
        return _signed_out(page, visitor, problem, typed)
    return _signed_in(page, *found, visitor)


def _signed_out(page: Page, visitor: bool, problem: str, name: str):
    say = page.say
    status, message = PROBLEMS.get(problem, ("200 OK", ""))
    alert = f'<p class="problem" role="alert">{mark(page.text(message), page.lang)}</p>' if message else ""
    making = problem in ("closed", "full")
    if page.store.open or not visitor:
        new = (
            page.lead(
                "メールアドレスもパスワードも要りません。作ると「合言葉コード」が 1 つ出るので、それを控えてください。"
            )
            + '<form method="post" class="signin"><input type="hidden" name="do" value="new">'
            f'<label for="account-name">{say("名前（なくてもよい）")}</label>'
            f'<input id="account-name" name="name" maxlength="{accounts.NAME_MAX}" autocomplete="nickname" value="{html.escape(name)}">'
            f'<button class="button" type="submit">{say("アカウントを作る")}</button></form>'
            + page.lead(
                "このサイトの管理者は、預かった記録を見たり消したりできます。ログインの日時・IP アドレス・端末の種類は 1 年残します。400 日使わないアカウントは消えます。",
                "fine",
            )
        )
    else:
        new = page.lead("いまは新しいアカウントを作れません。")
    old = (
        f'{"" if making else alert}<form method="post" class="signin"><input type="hidden" name="do" value="login">'
        '<input type="text" name="username" value="Hangar" autocomplete="username" class="visually-hidden" tabindex="-1" aria-hidden="true">'
        f'<label for="account-code">{say("合言葉コード（16 文字）")}</label>'
        '<input id="account-code" name="code" type="password" autocomplete="current-password" autocapitalize="characters"'
        ' spellcheck="false" required>'
        f'<button class="button" type="submit">{say("ログイン")}</button></form>'
        + page.lead("大文字と小文字、間の「-」は、どちらでも入れます。", "fine")
    )
    main = (
        f'<div class="notes-head"><h1>{say("アカウント")}</h1>'
        + page.lead(
            "ログインすると、保存した記事、CoreLab の進捗、VAL Tracker のお気に入りなどが、どの端末でも同じになります。ログインしなくても、すべてのサイトを今までどおり使えます。"
        )
        + f'{alert if making else ""}</div><div id="common-account" class="notes-days">'
        + page.part("コードを持っている", old)
        + page.part("はじめて使う", new)
        + "</div>"
    )
    return page.send(page.text("アカウント"), main, status)


def _signed_in(page: Page, user, device, visitor: bool):
    say, store, e = page.say, page.store, html.escape
    owner = store.is_owner(user)
    words = {
        "id": user["id"],
        "busy": page.text("合わせています…"),
        "done": page.text("この端末の記録とアカウントの記録は同じです。"),
        "failed": page.text("つながりませんでした。この端末の記録はそのまま使えます。"),
    }
    data = "".join(f' data-{key}="{e(value)}"' for key, value in words.items())
    other = (
        '<div id="account-other" class="notice" hidden>'
        + page.lead("この端末には、前に別のアカウントで使っていた記録があります。どうしますか？", "ask")
        + f'<p class="settings-row"><button type="button" class="button" data-pick="replace">{say("消して、このアカウントの記録に入れ替える")}</button>'
        f'<button type="button" class="button quiet" data-pick="join">{say("このアカウントに足す")}</button></p></div>'
    )
    sync = (
        f'{other}<p id="account-state" class="said" role="status"></p>'
        f"<noscript><p>{say('記録を合わせるには JavaScript が要ります。')}</p></noscript>"
        f'<p class="settings-row"><button type="button" class="button quiet" id="account-again">{say("いま合わせる")}</button>'
        f'<a class="button quiet" href="/account/data.json" download>{say("記録を書き出す")}</a></p>'
        + page.lead(
            "保存した記事・既読・単語帳、CoreLab の進捗、VAL Tracker のお気に入りと目標、診断の結果などを合わせます。ダークモード・文字の大きさ・言語は端末ごとのままです。",
            "fine",
        )
    )
    rows = "".join(
        f"<li><p><strong>{e(item['name'])}</strong>"
        + (f' <span class="chip">{say("この端末")}</span>' if item["id"] == device["id"] else "")
        + f"<br>{say('最後に使った日時')}: {ownerpage.stamp(item['seen'], False)}<br><code>{e(item['ip'])}</code></p>"
        + (
            ""
            if item["id"] == device["id"]
            else page.button(
                "device",
                "この端末をログアウト",
                fields=f'<input type="hidden" name="device" value="{item["id"]}">',
            )
        )
        + "</li>"
        for item in store.devices(user["id"])
    )
    code = page.lead(
        "コードを忘れたときや、だれかに知られたかもしれないときに。前のコードは使えなくなり、ほかの端末はログアウトします。"
    ) + page.button("code", "新しいコードを作る")
    rename = (
        '<form method="post" class="signin"><input type="hidden" name="do" value="name">'
        f'<label for="account-name">{say("名前（なくてもよい）")}</label>'
        f'<input id="account-name" name="name" maxlength="{accounts.NAME_MAX}" value="{e(user["name"])}" autocomplete="nickname">'
        f'<button class="button quiet" type="submit">{say("保存")}</button></form>'
    )
    leave = (
        '<form method="post" class="settings-row" id="account-out"><input type="hidden" name="do" value="logout">'
        f'<label class="choice"><input type="checkbox" name="wipe" value="1"><span>{say("この端末の記録も消す")}</span></label>'
        f'<button type="submit" class="button">{say("ログアウト")}</button></form>'
        + page.lead("消さなければ、ログアウトしたあともこの端末の記録はそのまま使えます。", "fine")
    )
    admin = ""
    if not visitor:
        links = (
            f'<p class="settings-row"><a class="button quiet" href="/owner">{say("持ち主のページ")}</a>'
            f'<a class="button quiet" href="/owner/users">{say("利用者の管理")}</a>'
            f'<a class="button quiet" href="/owner/log">{say("全員の履歴")}</a></p>'
        )
        if owner:
            admin = page.lead(
                "このアカウントは owner です。このコードで入った端末では、すべてのサイトのすべての機能が使えます。"
            )
        elif store.owner is not None and store.owner.ready:
            admin = page.lead(
                "この端末は owner としてログインしています。このアカウントを owner にすると、ほかの端末でもコードだけで全権限になります。"
            ) + page.button("owner", "このアカウントを owner にする", quiet=False)
        admin = page.part("owner", admin + links)
    main = (
        f'<div class="notes-head"><h1>{e(user["name"]) or say("アカウント")}</h1></div>'
        f'<div id="common-account" class="notes-days"{data}>'
        + page.part("記録の同期", sync)
        + admin
        + page.part("ログイン中の端末", f'<ul class="devices">{rows}</ul>')
        + page.part(
            "自分の履歴",
            page.lead("心当たりのないログインがあれば、新しいコードを作ってください。")
            + page.own_log(user["id"], device["made"]),
        )
        + page.part("合言葉コード", code)
        + page.part("名前", rename)
        + page.part("ログアウト", leave)
        + page.part(
            "退会",
            page.lead("アカウントと、サーバーに預けた記録を消します。この端末の記録は残ります。")
            + page.button("delete", "退会する", sure="元に戻せないことを確かめました"),
        )
        + "</div>"
    )
    return page.send(user["name"] or page.text("アカウント"), main)


def _code_page(page: Page, code: str, user, extra=()):
    """コードを見せる（この 1 度だけ）。フォームを送ると、ブラウザがコードをパスワードとして覚えるか聞く。"""
    say, e = page.say, html.escape
    shown = accounts.spaced(code)
    main = (
        f'<div class="notes-head"><h1>{say("合言葉コード")}</h1>'
        + page.lead("このコードを控えてください。見られるのはこの 1 度だけです。")
        + f'<p class="code-shown"><code class="copy" id="code-shown">{e(shown)}</code></p>'
        f'<p class="settings-row"><button type="button" class="button quiet" data-copy="code-shown"'
        f' data-done="{say("コピーしました")}" aria-live="polite" hidden>{say("コピー")}</button></p>'
        + page.lead(
            "ほかの端末では、/account でこのコードを入れるとログインできます。コードを知っている人はだれでも入れるので、人に見せないでください。"
        )
        + '<form method="post" class="signin"><input type="hidden" name="do" value="kept">'
        f'<input type="text" name="username" value="{e(user["name"] or "Hangar")}" autocomplete="username" class="visually-hidden" tabindex="-1" aria-hidden="true" readonly>'
        f'<input type="password" name="code" value="{e(shown)}" autocomplete="new-password" class="visually-hidden" tabindex="-1" aria-hidden="true" readonly>'
        f'<button class="button" type="submit">{say("控えました")}</button></form>'
        + page.lead("ブラウザに保存するか聞かれたら、保存しておくと次から選ぶだけで入れます。", "fine")
        + f'</div><div id="common-account" data-id="{e(user["id"])}"></div>'
    )
    return page.send(page.text("合言葉コード"), main, "200 OK", extra)


def _give(page: Page, user, token: str) -> list[tuple[str, str]]:
    """ログインした端末への cookie。owner のアカウントなら、owner の cookie も。"""
    out = [accounts.set_cookie(page.environ, token)]
    store = page.store
    if store.is_owner(user) and page.environ.get("wsgi.url_scheme") == "https":
        out.append(store.owner.cookie(tag=store.device(token)["tag"]))
    return out


def _posted(page: Page, form: dict, found, visitor: bool):
    store, environ, do = page.store, page.environ, form.get("do", "")
    if do == "kept":
        return page.go("/account")
    if do in ("new", "login") and found is not None:
        return page.go("/account")
    if do == "new":
        name = accounts.clean_text(form.get("name"), accounts.NAME_MAX)
        made = store.create(name, environ, owner=not visitor)
        if isinstance(made, str):
            return _account(page, None, visitor, made, name)
        user, code, token = made
        store.record("account-new", environ, user)
        return _code_page(page, code, user, _give(page, user, token))
    if do == "login":
        entered = store.login(form.get("code", ""), environ)
        if isinstance(entered, str):
            store.record("busy" if entered == "busy" else f"account-{entered}", environ)
            return _account(page, None, visitor, entered)
        user, token = entered
        store.record("account-login", environ, user)
        return page.go("/account", *_give(page, user, token))
    if found is None:
        return page.go("/account")
    user, device = found
    if do == "logout":
        store.record("account-logout", environ, user)
        store.sign_out(user["id"], device["id"])
        gone = [accounts.set_cookie(environ, "")]
        if store.is_owner(user):
            gone.append(owner_login.Owner.forget())
        return page.go("/account", *gone)
    if do == "device" and _whole(form.get("device")):
        store.sign_out(user["id"], _whole(form["device"]))
        store.record("account-device", environ, user)
    elif do == "name":
        store.rename(user["id"], form.get("name", ""))
        store.record("account-name", environ, store.user(user["id"]))
    elif do == "code":
        code = store.renew_code(user["id"], device["id"])
        store.record("account-code", environ, user)
        return _code_page(page, code, user)
    elif do == "owner" and not visitor and store.owner is not None and store.owner.ready:
        store.make_owner(user["id"])
        store.record("account-owner", environ, user)
    elif do == "delete" and form.get("sure"):
        store.record("account-delete", environ, user)
        owned = store.is_owner(user)
        store.delete(user["id"])
        gone = [accounts.set_cookie(environ, "")]
        return page.go("/account", *gone, *([owner_login.Owner.forget()] if owned else []))
    return page.go("/account")


def _export(page: Page, found):
    if found is None:
        return page.go("/account")
    user, _ = found
    page.store.record("account-export", page.environ, user)
    body = json.dumps(accountsync.export(page.store, user["id"]), ensure_ascii=False, indent=1)
    page.start(
        "200 OK",
        [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body.encode("utf-8", "replace")))),
            ("Content-Disposition", 'attachment; filename="hangar-data.json"'),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
        ],
    )
    return [body.encode("utf-8", "replace")]


# -- /owner/users -----------------------------------------------------------------------------------------


def _kilobytes(size: int) -> str:
    return f"{size / 1024:.1f} KB"


def _users(page: Page, asked: dict):
    store, say, e = page.store, page.say, html.escape
    if asked.get("id"):
        user = store.user(asked["id"])
        return _user(page, user) if user else page.go("/owner/users")
    people = store.users()
    rows = "".join(
        f'<li><p><a href="/owner/users?id={person["id"]}"><strong>{e(person["name"] or person["id"])}</strong></a>'
        + (' <span class="chip">owner</span>' if store.is_owner(person) else "")
        + (f' <span class="chip warn">{say("停止中")}</span>' if person["stopped"] else "")
        + f"<br>{say('最後に使った日時')}: {ownerpage.stamp(person['seen'], False)}"
        f" · {say('端末 {n} 台', n=person['devices'])} · {_kilobytes(person['size'])}</p></li>"
        for person in people
    )
    door = (
        page.button("close", "新規登録を止める")
        if store.open
        else page.button("open", "新規登録を受け付ける", quiet=False)
    )
    main = (
        f'<div class="notes-head"><h1>{say("利用者の管理")}</h1>'
        f'<p class="settings-row"><a class="button quiet" href="/owner">{say("持ち主のページ")}</a>'
        f'<a class="button quiet" href="/owner/log">{say("全員の履歴")}</a></p></div><div class="notes-days">'
        + page.part(
            "利用者",
            f"<p>{say('{n} 人（上限 {most} 人）', n=len(people), most=accounts.USERS_MAX)}</p>"
            + (f'<ul class="devices">{rows}</ul>' if rows else ""),
        )
        + page.part(
            "新規登録",
            page.lead(
                "いまは、だれでもアカウントを作れます。"
                if store.open
                else "いまは、owner の端末でだけアカウントを作れます。"
            )
            + door,
        )
        + "</div>"
    )
    return page.send(page.text("利用者の管理"), main)


def _user(page: Page, user):
    """1 人のページ。開くと預かった記録の中身が見えるので、見たことも履歴に残す。"""
    store, say, e = page.store, page.say, html.escape
    store.record("admin-view", page.environ, user)
    ident = f'<input type="hidden" name="id" value="{user["id"]}">'
    devices = "".join(
        f"<li><p><strong>{e(item['name'])}</strong><br>{say('最後に使った日時')}: {ownerpage.stamp(item['seen'], False)}"
        f"<br><code>{e(item['ip'])}</code></p>"
        + page.button(
            "device", "この端末をログアウト", fields=f'{ident}<input type="hidden" name="device" value="{item["id"]}">'
        )
        + "</li>"
        for item in store.devices(user["id"])
    )
    records = "".join(
        f"<details><summary>{e(accountsync.site_of(key))}: <code>{e(key.removeprefix('cookie:'))}</code>"
        f" · {_kilobytes(len(value.encode('utf-8', 'replace')))} · {ownerpage.stamp(at, False)}</summary>"
        f"<pre>{e(_pretty(key, value))}</pre>"
        + page.button("forget", "この記録を消す", fields=f'{ident}<input type="hidden" name="key" value="{e(key)}">')
        + "</details>"
        for key, value, at in accountsync.held(store, user["id"])
    )
    mine = store.is_owner(user)
    name = (
        f'<form method="post" class="signin"><input type="hidden" name="do" value="name">{ident}'
        f'<label for="account-name">{say("名前（なくてもよい）")}</label>'
        f'<input id="account-name" name="name" maxlength="{accounts.NAME_MAX}" value="{e(user["name"])}" autocomplete="off">'
        f'<button class="button quiet" type="submit">{say("保存")}</button></form>'
    )
    rights = ""
    if not mine:  # owner のアカウントは、本人の /account で
        rights = page.part(
            "停止と削除",
            (
                page.button("start", "停止を解除する", fields=ident)
                if user["stopped"]
                else page.lead("止めると全端末がログアウトし、解除するまで入れません。記録は残ります。")
                + page.button("stop", "停止する", fields=ident)
            )
            + page.button("delete", "アカウントを削除する", fields=ident, sure="元に戻せないことを確かめました"),
        )
    chips = ' <span class="chip">owner</span>' if mine else ""
    chips += f' <span class="chip warn">{say("停止中")}</span>' if user["stopped"] else ""
    main = (
        f'<div class="notes-head"><h1>{e(user["name"] or user["id"])}{chips}</h1>'
        f"<p>ID <code>{user['id']}</code> · {say('作成')}: {ownerpage.stamp(user['made'])}</p>"
        f'<p class="settings-row"><a class="button quiet" href="/owner/users">{say("利用者の管理")}</a>'
        f'<a class="button quiet" href="/owner/log?user={user["id"]}">{say("この人の履歴")}</a></p></div><div class="notes-days">'
        + page.part("名前", name)
        + page.part(
            "ログイン中の端末",
            f'<ul class="devices">{devices}</ul>' + page.button("signout", "全端末をログアウト", fields=ident)
            if devices
            else f"<p>{say('まだ記録がありません。')}</p>",
        )
        + page.part("預かっている記録", records or f"<p>{say('まだ記録がありません。')}</p>")
        + rights
        + "</div>"
    )
    return page.send(user["name"] or user["id"], main)


def _pretty(key: str, value: str) -> str:
    try:
        text = json.dumps(accountsync.read(key, value), ensure_ascii=False, indent=1)
    except ValueError:
        text = value
    text = text.encode("utf-8", "replace").decode()
    return text if len(text) <= 20000 else text[:20000] + "\n…"


def _users_posted(page: Page, form: dict, found):
    store, environ, do = page.store, page.environ, form.get("do", "")
    if do in ("open", "close"):
        store.set_option("signup", "open" if do == "open" else "closed")
        store.record(f"admin-{do}", environ)
        return page.go("/owner/users")
    user = store.user(form.get("id", ""))
    if user is None:
        return page.go("/owner/users")
    ident, mine = user["id"], store.is_owner(user)
    if do == "name":
        store.rename(ident, form.get("name", ""))
        user = store.user(ident)
    elif do == "signout":
        store.sign_out(ident)
    elif do == "device" and _whole(form.get("device")):
        store.sign_out(ident, _whole(form["device"]))
        do = "signout"
    elif do == "forget" and form.get("key") in accountsync.KEYS:
        accountsync.forget(store, ident, form["key"])
    elif do in ("stop", "start") and not mine:
        store.stop(ident, do == "stop")
    elif do == "delete" and not mine and form.get("sure"):
        store.record("admin-delete", environ, user)
        store.delete(ident)
        return page.go("/owner/users")
    else:
        return page.go(f"/owner/users?id={ident}")
    store.record(f"admin-{do}", environ, user)
    return page.go(f"/owner/users?id={ident}")


# -- /owner/log -------------------------------------------------------------------------------------------


def _log(page: Page, asked: dict):
    store, say, e = page.store, page.say, html.escape
    who = asked.get("user") or None
    before = _whole(asked.get("before"))
    rows = store.log(who, LOG_PAGE + 1, before)
    more, rows = len(rows) > LOG_PAGE, rows[:LOG_PAGE]
    here = {**({"user": who} if who else {}), **({"before": before} if before else {})}
    older = ""
    if more:
        link = urlencode({**({"user": who} if who else {}), "before": rows[-1]["id"]})
        older = f'<a class="button quiet" href="/owner/log?{e(link)}">{say("もっと前")}</a>'
    newest = f'<a class="button quiet" href="/owner/log">{say("全員の履歴")}</a>' if here else ""
    table = f"<p>{say('まだ記録がありません。')}</p>"
    if rows:
        table = page.table(rows)
        table = (
            f'<form method="post" action="/owner/log?{e(urlencode(here))}">{table}'
            f'<p class="settings-row"><button type="submit" class="button" name="do" value="memo">{say("メモを保存")}</button>'
            f'<button type="submit" class="button quiet" name="do" value="drop">{say("選んだ行を消す")}</button>{older}</p></form>'
        )
        table += page.button(
            "clear",
            "この人の履歴を全部消す" if who else "全員の履歴を全部消す",
            action=f"/owner/log?{urlencode({'user': who} if who else {})}",
            sure="元に戻せないことを確かめました",
        )
    person = store.user(who) if who else None
    title = page.text("この人の履歴") if who else page.text("全員の履歴")
    name = f"<p><strong>{e((person['name'] if person else '') or who)}</strong></p>" if who else ""
    main = (
        f'<div class="notes-head"><h1>{e(title)}</h1>{name}'
        + page.lead(
            "日時は秒まで、IP アドレスは全桁です。IP アドレスが「-」の行は、正しく取れていなかったころの分です。1 年たったものは自動で消えます。"
        )
        + f'<p class="settings-row"><a class="button quiet" href="/owner">{say("持ち主のページ")}</a>'
        f'<a class="button quiet" href="/owner/users">{say("利用者の管理")}</a>{newest}</p></div>{table}'
    )
    return page.send(title, main)


def _log_posted(page: Page, form: dict, asked: dict):
    store, do = page.store, form.get("do", "")
    who = asked.get("user") or None
    if do == "memo":
        shown = {str(row["id"]): row["memo"] for row in store.log(who, LOG_PAGE, _whole(asked.get("before")))}
        for name, memo in form.items():
            entry = name.removeprefix("memo-")
            if entry in shown and entry != name and memo != shown[entry]:
                store.note(int(entry), memo)
    elif do == "drop":
        store.drop_log([_whole(entry) for entry in page.picked])
    elif do == "clear" and form.get("sure"):
        store.drop_log(user=who, everything=who is None)
        return page.go("/owner/log")
    where = urlencode({key: asked[key] for key in ("user", "before") if asked.get(key)})
    return page.go("/owner/log" + (f"?{where}" if where else ""))
