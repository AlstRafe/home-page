"""アカウントのページ（保管場所は homepage/accounts.py、同期は homepage/accountsync.py）。一覧のプロセスだけが答える:

- ``/account``: 登録とログイン（ID とパスワード）。入ったあとは、同期の様子、端末の一覧、自分の履歴（見るだけ）、ID と
  パスワードの決め直し、退会
- ``/account/data.json``: 自分の記録の書き出し
- ``/_account/sync``: 同期（homepage/common/account.js から）
- ``/owner/users``・``/owner/log``: owner だけ。利用者（名前・仮のパスワード・停止・ログアウト・データを見る・削除・登録の開閉）と、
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
    "wrong": ("401 Unauthorized", "ID かパスワードが違います。"),
    "busy": ("429 Too Many Requests", "試した回数が多すぎます。少し待ってからもう一度どうぞ。"),
    "stopped": ("403 Forbidden", "このアカウントは管理者が止めています。"),
    "closed": ("403 Forbidden", "いまは新しいアカウントを作れません。"),
    "full": ("503 Service Unavailable", "いまは新しいアカウントを作れません。"),
    "id": ("400 Bad Request", "ID は、半角の英数字と「.」「_」「-」の 3〜20 文字で、英数字から始めてください。"),
    "taken": ("409 Conflict", "この ID はもう使われているか、使えないものです。ほかの ID にしてください。"),
    "short": ("400 Bad Request", "パスワードが短すぎます。{n} 文字以上にしてください。"),
    "long": ("400 Bad Request", "パスワードは 128 文字までです。"),
    "easy": ("400 Bad Request", "推測されやすいパスワードです。ほかのものにしてください。"),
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

    def alert(self, problem: str, least: int) -> str:
        words = PROBLEMS[problem][1] if problem in PROBLEMS else ""
        return f'<p class="problem" role="alert">{mark(self.text(words, n=least), self.lang)}</p>' if words else ""

    def sign(self, do: str, words: str, *, login: str = "", new: bool = False, least: int = 0, need: bool = True):
        """ID とパスワードのフォーム。``new``: 決めるとき（ブラウザが強いものを勧め、覚える）。``need``: ID が要る。"""
        password = "新しいパスワード" if do == "set" and login else "パスワード"
        return (
            f'<form method="post" action="/account" class="signin"><input type="hidden" name="do" value="{do}">'
            f'<label for="{do}-id">ID</label><input id="{do}-id" name="id" value="{html.escape(login)}"'
            f' maxlength="{accounts.LOGIN_MAX}" autocomplete="username" autocapitalize="none" autocorrect="off"'
            f' spellcheck="false"{" required" if need else ""}>'
            f'<label for="{do}-password">{self.say(password)}</label><input id="{do}-password" name="password" type="password"'
            f' maxlength="{accounts.PASSWORD_MAX}"'
            + (f' minlength="{least}" autocomplete="new-password"' if new else ' autocomplete="current-password"')
            + f' required><label class="choice" hidden><input type="checkbox" data-reveal="{do}-password">'
            f"<span>{self.say('パスワードを表示')}</span></label>"
            f'<button class="button" type="submit">{self.say(words)}</button></form>'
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


def _least(visitor: bool) -> int:
    """パスワードの長さ。owner になるアカウントは /owner のパスワードと同じだけ。"""
    return accounts.PASSWORD_MIN if visitor else owner_login.SHORTEST


def _account(page: Page, found, visitor: bool, problem: str = "", typed: str = "", at: str = ""):
    """``problem``: 送ったフォーム（``at``）を断ったわけ。``typed``: そこに入れた ID。"""
    if found is None:
        return _signed_out(page, visitor, problem, typed, at)
    return _signed_in(page, *found, visitor, problem, typed)


def _signed_out(page: Page, visitor: bool, problem: str, typed: str, at: str):
    say, store, least = page.say, page.store, _least(visitor)
    alert = page.alert(problem, least)
    if store.open or not visitor:
        new = (
            page.lead(
                "ID は半角の英数字と「.」「_」「-」で 3〜20 文字、パスワードは {n} 文字以上です。メールアドレスは要りません。",
                n=least,
            )
            + (alert if at == "new" else "")
            + page.sign("new", "アカウントを作る", login=typed if at == "new" else "", new=True, least=least)
            + page.lead(
                "このサイトの管理者は、預かった記録を見たり消したりできます。ログインの日時・IP アドレス・端末の種類は 1 年残します。400 日使わないアカウントは消えます。",
                "fine",
            )
        )
    else:
        new = page.lead("いまは新しいアカウントを作れません。")
    codes = store.codes
    old = (
        (alert if at == "login" else "")
        + page.sign("login", "ログイン", login=typed if at == "login" else "", need=not codes)
        + page.lead(
            "パスワードを忘れたら、ログイン中の端末のこのページで決め直せます。ログイン中の端末が無いときは、管理者に頼んでください。",
            "fine",
        )
        + (
            page.lead(
                "前の「合言葉コード」を持っている人は、ID を空けて、パスワードの欄にコードを入れてください。", "fine"
            )
            if codes
            else ""
        )
    )
    main = (
        f'<div class="notes-head"><h1>{say("アカウント")}</h1>'
        + page.lead(
            "ログインすると、保存した記事、CoreLab の進捗、VAL Tracker のお気に入りなどが、どの端末でも同じになります。ログインしなくても、すべてのサイトを今までどおり使えます。"
        )
        + '</div><div id="common-account" class="notes-days">'
        + "".join(
            page.part(heading, body)
            # 断ったフォームを上に: 開いてすぐ、わけが見える
            for heading, body in sorted(
                (("ログイン", old), ("はじめて使う", new)), key=lambda one: at == "new" and one[1] is old
            )
        )
        + "</div>"
    )
    return page.send(page.text("アカウント"), main, PROBLEMS[problem][0] if problem in PROBLEMS else "200 OK")


def _signed_in(page: Page, user, device, visitor: bool, problem: str = "", typed: str = ""):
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
    # ID とパスワード: 決めたあと、断ったとき、まだコードのアカウントのときは、いちばん上に出す
    done = page.environ.get("QUERY_STRING", "") == "done=set" and not problem
    least = _least(visitor and not owner)
    if done:
        said = f'<p class="ask" role="status">{mark(page.text("ID とパスワードを決めました。ほかの端末はログアウトしました。"), page.lang)}</p>'
    elif user["login"]:
        said = page.lead("変えると、ほかの端末はログアウトします。パスワードを忘れたときも、ここで決め直せます。")
    else:
        said = page.lead(
            "ログインが ID とパスワードに変わりました。ここで決めてください。決めるまでは、今までのコードで入れます。",
            "ask",
        )
    secret = page.part(
        "ID とパスワード",
        said
        + page.alert(problem, least)
        + page.sign("set", "変える" if user["login"] else "決める", login=typed or user["login"], new=True, least=least)
        + page.lead(
            "ID は半角の英数字と「.」「_」「-」で 3〜20 文字、パスワードは {n} 文字以上です。メールアドレスは要りません。",
            "fine",
            n=least,
        ),
    )
    first = done or bool(problem) or not user["login"]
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
                "このアカウントは owner です。このアカウントでログインした端末では、すべてのサイトのすべての機能が使えます。"
            )
        elif store.owner is not None and store.owner.ready:
            admin = page.lead(
                "この端末は owner としてログインしています。このアカウントを owner にすると、ほかの端末でも ID とパスワードだけで全権限になります。"
            ) + page.button("owner", "このアカウントを owner にする", quiet=False)
        admin = page.part("owner", admin + links)
    main = (
        f'<div class="notes-head"><h1>{e(user["name"] or user["login"]) or say("アカウント")}</h1></div>'
        f'<div id="common-account" class="notes-days"{data}>'
        + (secret if first else "")
        + page.part("記録の同期", sync)
        + admin
        + page.part("ログイン中の端末", f'<ul class="devices">{rows}</ul>')
        + page.part(
            "自分の履歴",
            page.lead("心当たりのないログインがあれば、パスワードを変えてください。")
            + page.own_log(user["id"], device["made"]),
        )
        + ("" if first else secret)
        + page.part("名前", rename)
        + page.part("ログアウト", leave)
        + page.part(
            "退会",
            page.lead("アカウントと、サーバーに預けた記録を消します。この端末の記録は残ります。")
            + page.button("delete", "退会する", sure="元に戻せないことを確かめました"),
        )
        + "</div>"
    )
    status = PROBLEMS[problem][0] if problem in PROBLEMS else "200 OK"
    return page.send(user["name"] or user["login"] or page.text("アカウント"), main, status)


def _give(page: Page, user, token: str) -> list[tuple[str, str]]:
    """ログインした端末への cookie。owner のアカウントなら、owner の cookie も。"""
    out = [accounts.set_cookie(page.environ, token)]
    store = page.store
    if store.is_owner(user) and page.environ.get("wsgi.url_scheme") == "https":
        out.append(store.owner.cookie(tag=store.device(token)["tag"]))
    return out


def _posted(page: Page, form: dict, found, visitor: bool):
    store, environ, do = page.store, page.environ, form.get("do", "")
    if do in ("new", "login"):
        if found is not None:
            return page.go("/account")
        login, password = form.get("id", ""), form.get("password", "")
        if do == "new":
            entered = store.create(login, password, environ, owner=not visitor)
        else:
            entered = store.login(login, password, environ)
        if isinstance(entered, str):
            if do == "login":  # ある ID なら、本人の履歴にも（打たれた文字は残さない: パスワードのこともある）
                store.record("busy" if entered == "busy" else f"account-{entered}", environ, store.by_login(login))
            return _account(page, None, visitor, entered, login[: accounts.LOGIN_MAX], do)
        user, token = entered
        store.record("account-new" if do == "new" else "account-login", environ, user)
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
    elif do == "set":
        owner = not visitor or store.is_owner(user)
        why = store.set_login(user["id"], form.get("id", ""), form.get("password", ""), owner, keep=device["id"])
        if why:
            return _account(page, found, visitor, why, form.get("id", "")[: accounts.LOGIN_MAX])
        store.record("account-password", environ, store.user(user["id"]))
        return page.go("/account?done=set")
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
        f'<li><p><a href="/owner/users?id={person["id"]}"><strong>{e(accounts.called(person))}</strong></a>'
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
        if user["login"]:
            rights = page.part(
                "パスワード",
                page.lead(
                    "忘れた人に渡す、仮のパスワードを作ります。今のパスワードは使えなくなり、全端末がログアウトします。"
                )
                + page.button("lend", "仮のパスワードを作る", fields=ident),
            )
        rights += page.part(
            "停止と削除",
            (
                page.button("start", "停止を解除する", fields=ident)
                if user["stopped"]
                else page.lead("止めると全端末がログアウトし、解除するまで入れません。記録は残ります。")
                + page.button("stop", "停止する", fields=ident)
            )
            + page.button("delete", "アカウントを削除する", fields=ident, sure="元に戻せないことを確かめました"),
        )
    identity = (
        f"ID <code>{e(user['login'])}</code>" if user["login"] else say("ID はまだ決めていません（コードで入る人）")
    )
    chips = ' <span class="chip">owner</span>' if mine else ""
    chips += f' <span class="chip warn">{say("停止中")}</span>' if user["stopped"] else ""
    main = (
        f'<div class="notes-head"><h1>{e(accounts.called(user))}{chips}</h1>'
        f"<p>{identity} · {say('作成')}: {ownerpage.stamp(user['made'])}</p>"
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
    return page.send(accounts.called(user), main)


def _lent(page: Page, user, password: str):
    """仮のパスワードを見せる（この 1 度だけ）。"""
    say, e = page.say, html.escape
    main = (
        f'<div class="notes-head"><h1>{say("仮のパスワード")}</h1>'
        + page.lead("このパスワードを本人に渡してください。見られるのはこの 1 度だけです。")
        + f"<p>ID <code>{e(user['login'])}</code></p>"
        f'<p class="code-shown"><code class="copy" id="code-shown">{e(password)}</code></p>'
        f'<p class="settings-row"><button type="button" class="button" data-copy="code-shown"'
        f' data-done="{say("コピーしました")}" aria-live="polite" hidden>{say("コピー")}</button>'
        f'<a class="button quiet" href="/owner/users?id={user["id"]}">{say("戻る")}</a></p>'
        + page.lead("本人がログインしたら、/account で自分のパスワードに変えてもらってください。", "fine")
        + "</div>"
    )
    return page.send(page.text("仮のパスワード"), main)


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
    elif do == "lend" and not mine and user["login"]:
        password = store.lend_password(ident)
        if not password:
            return page.go(f"/owner/users?id={ident}")
        store.record("admin-password", environ, user)
        return _lent(page, user, password)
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
    name = f"<p><strong>{e(accounts.called(person) if person else who)}</strong></p>" if who else ""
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
