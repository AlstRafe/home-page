"""日本語の漏れ: ko / en-GB / zh-TW で開いた portal のページに日本語（かな、ko と en-GB では漢字も）が出ないこと。

描画したページの見える文字（本文、title・aria-label・placeholder・alt、<title>）を調べる。言語メニューの
「日本語」「中文」はその言語自身の名前なので除く。zh-TW では繁体字（Big5）に無い漢字（簡体字・新字体）も漏れとみなす。リリースノートは他言語の用語を引用することがあるので
（「'政策'·'指令碼'」など）かなだけを見る。ほかに、コードの中の訳す文（text(lang, "…") と say("…")）すべてに
3 言語の訳があること、sites.toml と changes.json の文がそろっていることも確かめる。"""

from __future__ import annotations

import ast
import io
import itertools
import json
import re
import shutil
import sys
import tempfile
import tomllib
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "deploy"))
from test_health import NOW, history  # noqa: E402
from test_homepage import PUBLIC, call  # noqa: E402
from test_ops import every_alert  # noqa: E402

import homepage  # noqa: E402
from homepage import accountpages, accounts, accountsync, health, i18n, ops, ownerpage, server, split  # noqa: E402

OTHERS = ("ko", "en-GB", "zh-TW")
KANA = re.compile(r"[぀-ヿ]")  # ひらがな・カタカナ（「・」「ー」も）
HAN = re.compile(r"[㐀-鿿]")
MENU_NAMES = ("日本語", "中文")


def in_big5(char: str) -> bool:
    try:
        char.encode("cp950")
    except UnicodeEncodeError:
        return False
    return True


class Visible(HTMLParser):
    """The text a visitor reads: the body's words, the attributes read out or shown, and the <title>."""

    ATTRIBUTES = ("title", "aria-label", "placeholder", "alt")

    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.found: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1
        for name, value in attrs:
            if value and name in self.ATTRIBUTES:
                self.found.append(value)
            if tag == "meta" and name == "content" and value and dict(attrs).get("name") == "description":
                self.found.append(value)

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.found.append(data.strip())


def leaks(page: str, lang: str, kana_only: bool = False) -> list[str]:
    reader = Visible()
    reader.feed(page)
    bad = []
    for words in reader.found:
        for name in MENU_NAMES:
            words = words.replace(name, "")
        if (
            KANA.search(words)
            or (not kana_only and lang != "zh-TW" and HAN.search(words))
            or (lang == "zh-TW" and not all(in_big5(char) for char in HAN.findall(words)))
        ):
            bad.append(words)
    return bad


SITES = """
title = "サイト一覧"
headline = "Hangar"
lead = "小さなサイトの入口です。"
about = "個人の試験的な公開です。"
points = ["登録不要", "無料"]

[ko]
title = "사이트 목록"
lead = "작은 사이트의 입구입니다."
about = "개인의 시험적인 공개입니다."
points = ["가입 불필요", "무료"]

[en-GB]
title = "All sites"
lead = "The way into a few small sites."
about = "A personal experiment."
points = ["No sign-up", "Free"]

[zh-TW]
title = "網站列表"
lead = "幾個小網站的入口。"
about = "個人試驗性公開。"
points = ["免註冊", "免費"]

[[site]]
mount = "/infra"
folder = "Infra Game"
name = "CoreLab"
subtitle = "インフラ運用トレーニングゲーム"
headline = "壊れたサーバーを直す"
description = "ブラウザの中のターミナルで直すゲームです。"
facts = [["28", "ミッション"], ["無料", "インストール不要"]]
preview = "portal.json"
search = "/#/ref?q={q}"
search_hint = "コマンドを検索"
links = [["ラーニング", "/#/learn"], ["コマンド辞典", "/#/ref"]]
open = "遊んでみる"

[site.ko]
subtitle = "인프라 운영 트레이닝 게임"
headline = "고장 난 서버를 고친다"
description = "브라우저 속 터미널에서 고치는 게임입니다."
facts = [["28", "미션"], ["무료", "설치 불필요"]]
search_hint = "명령어 검색"
links = ["학습", "명령어 사전"]
open = "해 보기"

[site.en-GB]
subtitle = "Infrastructure operations training game"
headline = "Fix broken servers"
description = "A game where you fix things in a terminal in your browser."
facts = [["28", "missions"], ["Free", "Nothing to install"]]
search_hint = "Search commands"
links = ["Learning", "Command reference"]
open = "Try it"

[site.zh-TW]
subtitle = "基礎架構維運訓練遊戲"
headline = "修好壞掉的伺服器"
description = "在瀏覽器裡的終端機修東西的遊戲。"
facts = [["28", "個任務"], ["免費", "免安裝"]]
search_hint = "搜尋指令"
links = ["學習", "指令辭典"]
open = "試試看"
"""

PREVIEW = {
    "title": {"ja": "すぐ遊べるミッション", "ko": "바로 할 수 있는 미션", "en-GB": "Missions", "zh-TW": "馬上玩的任務"},
    "items": [[{"ja": "ディスクが一杯", "ko": "디스크가 꽉 참", "en-GB": "Disk full", "zh-TW": "磁碟已滿"}, "/#/m/1"]],
}


class LeakTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        game = self.tmp / "Infra Game"
        game.mkdir()
        (game / "index.html").write_text("<!doctype html><title>CoreLab</title><p>x</p>", encoding="utf-8")
        (game / "portal.json").write_text(json.dumps(PREVIEW, ensure_ascii=False), encoding="utf-8")
        shutil.copy(ROOT / "changes.json", game / "changes.json")
        self.config = self.tmp / "sites.toml"
        self.config.write_text(SITES, encoding="utf-8")
        self.portal = homepage.build(
            [],
            allowed_hosts=lambda host: host in ("localhost", PUBLIC),
            visitor_hosts=lambda host: host == PUBLIC,
            config=self.config,
        )
        data = history(10, down_from=3, unit="homepage.service")
        data["outages"] = [{"unit": "homepage.service", "start": NOW - 7200, "end": NOW - 6000, "why": "HTTP 502"}]
        patches = (
            mock.patch.object(health, "read", return_value=data),
            mock.patch.object(health.time, "time", return_value=NOW),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def check(self, path: str, host: str = PUBLIC, kana_only: bool = False, status: int = 200, app=None):
        for lang in OTHERS:
            with self.subTest(path=path, host=host, lang=lang):
                got, _, page = call(
                    app or self.portal, path, host=host, HTTP_COOKIE=f"lang={lang}", HTTP_ACCEPT="text/html"
                )
                self.assertEqual(got, status)
                self.assertIn(f'<html lang="{lang}"', page)
                self.assertEqual(leaks(page, lang, kana_only), [])
                # a place for a line break is for texts on the page: in a label it would be read out
                self.assertEqual(re.findall(r'\s[\w-]+="[^"<>]*<wbr>[^"]*"', page), [])

    def test_the_list_for_visitors_and_for_the_owner(self):
        self.check("/")
        self.check("/", host="localhost")  # the owner's box at the bottom too

    def test_status_and_release_notes(self):
        self.check("/status")
        self.check("/survey")
        self.check("/changes", kana_only=True)
        self.check("/changes?kind=fix&site=/infra", kana_only=True)
        self.check("/app")
        self.check("/settings")

    def test_error_pages(self):
        self.check("/nope", status=404)
        self.check("/infra/nope", status=404)

        def broken(environ, start_response):
            raise RuntimeError("bug")

        guard = server.Guard(broken)
        with mock.patch("sys.stderr", io.StringIO()):
            self.check("/x", app=guard, status=500)
        remote = split.Remote("/val", 9, None, "s")
        with mock.patch.object(split, "WAIT_SECONDS", 0.0):
            self.check("/val/", app=remote, status=503)

    def test_owner_login_page(self):
        public = server.Public(self.portal, lambda host: host == PUBLIC)
        self.check("/owner", app=public)
        for problem, (status, _) in ownerpage.SIGN_IN_PROBLEMS.items():

            def answer(environ, start_response, problem=problem):
                return ownerpage.owner_page(environ, start_response, "form", problem, wait=90)

            self.check(f"/owner?{problem}", app=answer, status=int(status[:3]))

    def test_the_owners_page_whatever_it_says(self):
        log = [
            {
                "at": NOW - 60 * turn,
                "do": do,
                "user": "",
                "name": "owner",
                "ip": "203.0.113.4",
                "host": "",
                "device": "Safari / iPhone",
                "memo": "",
                "times": 1 + turn,
            }
            for turn, do in enumerate(ownerpage.HISTORY_WORDS)
        ]
        old, used, new = ops.Token("a"), ops.Token("b", NOW - 900, NOW - 600), ops.Token("c", NOW, 0)
        said = [f"/owner?done={code}&at={int(NOW)}" for code in ownerpage.SAID]
        looks = [([], "", []), ([old], "off", log), ([used], "200", log), ([new], "200 fail", log)]
        looks += [([used, new], "404", log)] * (len(said) - len(looks))
        checks = [{}, {"at": NOW, "alerts": every_alert(), "backups": []}]
        checks += [
            {"at": NOW - 3600, "backups": [f"news-instance-2026{day}-030000.tar.gz 9 KB"]} for day in (1101, 1206)
        ]
        for path, (tokens, last, rows), checked in zip(said, looks, itertools.cycle(checks)):

            def answer(environ, start_response, last=last, rows=rows):
                heartbeat = {"host": "hc-ping.com" if last else "", "last": last}
                overview = {**self.portal.overview(environ), "problems": [], "pending": True}
                return ownerpage.owner_page(
                    environ,
                    start_response,
                    "in",
                    "",
                    rows,
                    heartbeat,
                    since=NOW,
                    overview=overview,
                    users=(3, not last),
                )

            with (
                mock.patch.object(ops, "last_check", return_value=checked),
                mock.patch.object(ops, "tokens", return_value=tokens),
                mock.patch.object(ops, "shown_token", return_value="secret" if new in tokens else ""),
            ):
                self.check(path, app=answer)
                page = call(answer, path, host=PUBLIC)[2]
                self.assertEqual(page.count('id="said"'), 0 if "=token&" in path else 1, path)

    def test_the_pages_of_the_accounts(self):
        """アカウント（homepage/accountpages.py）: だれでも見るページと、owner だけの管理のページ。"""
        store = self.portal.accounts = accounts.Store(self.tmp / "accounts.sqlite3")
        self.addCleanup(store.close)
        for problem, (status, _) in accountpages.PROBLEMS.items():
            page = accountpages.Page(self.portal, store, {}, None)

            def answer(environ, start_response, problem=problem, page=page):
                page.environ, page.start, page.lang = environ, start_response, i18n.chosen(environ)
                return accountpages._account(page, None, True, problem, "somebody", "new")

            self.check(f"/account?{problem}", app=answer, status=int(status[:3]))
        self.check("/account")
        user, token = store.create("somebody", "a horse and a battery", {"REMOTE_ADDR": "203.0.113.4"})
        for action in ownerpage.HISTORY_WORDS:
            store.record(action, {"REMOTE_ADDR": "203.0.113.4", "HTTP_USER_AGENT": "curl/8"}, user)
        accountsync.exchange(store, user["id"], {"put": {"val.me": [0, "{}"], "recent": [0, "[]"]}})

        def signed_in(environ, start_response):
            environ["HTTP_COOKIE"] += f"; user={token}"
            return self.portal(environ, start_response)

        self.check("/account", app=signed_in)
        self.check("/account", app=signed_in, host="localhost")
        self.check("/account?done=set", app=signed_in)

        def lent(environ, start_response):
            return accountpages._lent(accountpages.Page(self.portal, store, environ, start_response), user, "ABCD")

        self.check("/owner/users", app=lent, host="localhost")
        for path in ("/owner/users", f"/owner/users?id={user['id']}", "/owner/log", f"/owner/log?user={user['id']}"):
            self.check(path, host="localhost")
        store.db().execute("UPDATE users SET login = ''")  # 合言葉コードのころのアカウント
        self.check("/account")
        self.check("/account", app=signed_in)
        self.check(f"/owner/users?id={user['id']}", host="localhost")
        store.set_option("signup", "closed")
        store.stop(user["id"])
        self.check("/account")
        self.check("/owner/users", host="localhost")
        self.check(f"/owner/users?id={user['id']}", host="localhost")

    def test_shared_parts_are_in_the_language(self):
        """全サイト共通の部品: 横断検索のサイト一覧（/_common/sites.json）と、各サイトのページに足すスクリプトの文。"""
        for lang in OTHERS:
            _, _, body = call(self.portal, "/_common/sites.json", host=PUBLIC, HTTP_COOKIE=f"lang={lang}")
            data = json.loads(body)
            words = json.dumps(
                [data["home"], data["pages"], [site["hint"] for site in data["sites"]]], ensure_ascii=False
            )
            self.assertFalse(KANA.search(words), (lang, words))
        script = (ROOT / "homepage" / "common" / "common.js").read_text(encoding="utf-8")
        for lang in OTHERS:
            start = script.index(f"    {json.dumps(lang)}: {{")
            block = script[start : script.index("\n    },", start)]
            self.assertFalse(KANA.search(block), lang)
            if lang == "zh-TW":
                for name in i18n.NAMES.values():  # 言語の名前はそれぞれの言葉で
                    block = block.replace(name, "")
                block.encode("cp950")  # 繁體字だけ（簡体字・日本の新字体を使わない）

    def test_manifest_is_in_the_language(self):
        for lang in OTHERS:
            _, _, body = call(self.portal, "/portal.webmanifest", host=PUBLIC, HTTP_COOKIE=f"lang={lang}")
            manifest = json.loads(body)
            words = " ".join(str(manifest.get(key, "")) for key in ("name", "short_name", "description"))
            self.assertFalse(KANA.search(words), (lang, words))


class SourceTests(unittest.TestCase):
    def test_every_text_in_the_code_has_three_translations(self):
        """text(lang, "…") / say("…") with Japanese: a missing entry shows Japanese to every visitor."""
        missing = []
        for file in sorted((ROOT / "homepage").glob("*.py")):
            for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                args = node.args[1:2] if name == "text" else node.args[:1] if name == "say" else []
                for arg in args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and KANA.search(arg.value):
                        if set(i18n.TEXTS.get(arg.value, {})) != set(OTHERS):
                            missing.append(f"{file.name}:{node.lineno} {arg.value}")
        self.assertEqual(missing, [])

    def test_sites_toml_has_every_text_in_every_language(self):
        data = tomllib.loads((ROOT / "sites.toml").read_text(encoding="utf-8"))
        for lang in OTHERS:
            for key in homepage.PAGE_TEXTS:
                if key in data and key != "headline":
                    self.assertIn(key, data.get(lang, {}), (lang, key))
            for site in data["site"]:
                own = site.get(lang, {})
                for key in homepage.SITE_TEXTS:
                    if key in site and KANA.search(json.dumps(site[key], ensure_ascii=False)):
                        self.assertIn(key, own, (site["mount"], lang, key))
                for key, value in own.items():
                    self.assertFalse(KANA.search(json.dumps(value, ensure_ascii=False)), (site["mount"], lang, key))

    def test_release_notes_have_every_language_without_japanese(self):
        for line in json.loads((ROOT / "changes.json").read_text(encoding="utf-8"))["changes"]:
            for lang in OTHERS:
                self.assertTrue(line.get(lang), (line["ja"], lang))
                self.assertFalse(KANA.search(line[lang]), (lang, line[lang]))


if __name__ == "__main__":
    unittest.main()
