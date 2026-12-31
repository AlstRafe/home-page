"""Hangar（全サイトの PC アプリ）だけのページと API: /hangar/ の下（homepage/desktop.Served が答える）。

- /hangar/            アプリの設定: この PC の確認（初回の起動で自動）、困ったときのレポート（コピー・保存）、
                      Windows 起動時に開く、起動にかかった時間、通知の種類ごとのオン・オフ、ウィンドウ（新しい・ミニ）、
                      ブックマーク、設定のバックアップと復元
- /hangar/mini        ミニウィンドウ（いつも手前の小さなウィンドウ。ゲームが前面の間はそのモニターから消える）
- /hangar/api/...     上のページが使うもの（JSON。ほかのサイトのページからは呼べない: same-origin の fetch だけ）

データ: アプリのデータフォルダーの hangar/（prefs.json、bookmarks.json、checkup.json）。"""

from __future__ import annotations

import contextlib
import json
import os
import platform
import re
import shutil
import sys
import threading
import time
from html import escape
from pathlib import Path
from urllib.parse import parse_qs

from homepage import i18n

#: 通知の種類（valtracker.desktop.notify の kind）と、持ち主が選ぶまでの値。
KINDS = ("match", "shop", "y2", "update")
PREFS = {f"notify_{kind}": True for kind in KINDS}
#: ブックマークの数の上限。
BOOKMARKS_MAX = 100
#: バックアップに入るもの（データフォルダーからのパス）。どれも小さな JSON。ログ・キャッシュ・ウィンドウの中身は入れない。
BACKUP = (
    "hangar/prefs.json",
    "hangar/bookmarks.json",
    "val/settings.json",
    "val/loadout_sets.json",
    "y2/prefs.json",
    "y2/watch.json",
    "y2/made.json",
    "window.json",
)
BACKUP_BYTES = 4 * 1024 * 1024
#: レポートに入れるログの行数（それぞれの最後から）。
LOG_LINES = 200
#: 起動にかかった時間（desktop.log の行）。
STARTED = re.compile(r"start: (serving|window shown) after (\d+) ms")

WORDS = {
    "PC アプリの設定": {"ko": "PC 앱 설정", "en-GB": "PC app settings", "zh-TW": "PC 應用程式設定"},
    "この PC の確認": {"ko": "이 PC 확인", "en-GB": "Checks on this PC", "zh-TW": "這台 PC 的檢查"},
    "もう一度確かめる": {"ko": "다시 확인", "en-GB": "Check again", "zh-TW": "再檢查一次"},
    "初めて起動したときに自動で確かめました。": {
        "ko": "처음 실행할 때 자동으로 확인했습니다.",
        "en-GB": "Checked automatically when the app first started.",
        "zh-TW": "第一次啟動時已自動檢查。",
    },
    "困ったとき": {"ko": "문제가 있을 때", "en-GB": "If something goes wrong", "zh-TW": "遇到問題時"},
    "確認の結果とアプリのログを 1 つの文にします。名前・フォルダーの場所・ID は消してあります。": {
        "ko": "확인 결과와 앱 로그를 하나의 글로 만듭니다. 이름·폴더 위치·ID는 지웠습니다.",
        "en-GB": "Puts the check results and the app's logs into one text. Names, folder paths and IDs are removed.",
        "zh-TW": "將檢查結果與應用程式記錄整理成一段文字。名稱、資料夾位置與 ID 已移除。",
    },
    "レポートをコピー": {"ko": "보고서 복사", "en-GB": "Copy the report", "zh-TW": "複製報告"},
    "レポートを保存": {"ko": "보고서 저장", "en-GB": "Save the report", "zh-TW": "儲存報告"},
    "コピーしました": {"ko": "복사했습니다", "en-GB": "Copied", "zh-TW": "已複製"},
    "アカウント": {"ko": "계정", "en-GB": "Account", "zh-TW": "帳號"},
    "ログインすると、保存した記事、CoreLab の進捗、VAL Tracker のお気に入りなどが、ブラウザやスマホと同じになります。": {
        "ko": "로그인하면 저장한 기사, CoreLab 진행 상황, VAL Tracker 즐겨찾기 등이 브라우저나 휴대폰과 같아집니다.",
        "en-GB": "Sign in and your saved articles, CoreLab progress, VAL Tracker favourites and more are the same as in your browser and on your phone.",
        "zh-TW": "登入後，儲存的文章、CoreLab 進度、VAL Tracker 的最愛等，會與瀏覽器和手機上的一致。",
    },
    "アカウントを開く": {"ko": "계정 열기", "en-GB": "Open the account page", "zh-TW": "開啟帳號頁面"},
    "起動": {"ko": "시작", "en-GB": "Start-up", "zh-TW": "啟動"},
    "Windows の起動時に開く（タスクバーに最小化）": {
        "ko": "Windows 시작 시 열기(작업 표시줄에 최소화)",
        "en-GB": "Open when Windows starts (minimised to the taskbar)",
        "zh-TW": "Windows 啟動時開啟（最小化到工作列）",
    },
    "前回の起動: ページまで {serving} 秒、ウィンドウまで {window} 秒": {
        "ko": "지난 시작: 페이지까지 {serving}초, 창까지 {window}초",
        "en-GB": "Last start: pages ready in {serving} s, window in {window} s",
        "zh-TW": "上次啟動：頁面 {serving} 秒、視窗 {window} 秒",
    },
    "通知": {"ko": "알림", "en-GB": "Notifications", "zh-TW": "通知"},
    "ほかのアプリにいる間だけ出ます。ゲームが前面の間は出ません。": {
        "ko": "다른 앱을 쓰는 동안에만 표시됩니다. 게임이 앞에 있을 때는 표시되지 않습니다.",
        "en-GB": "Shown only while you are in another app, never while the game is in front.",
        "zh-TW": "只在使用其他應用程式時顯示。遊戲在前景時不顯示。",
    },
    "試合が見つかったとき（VAL Tracker）": {
        "ko": "경기를 찾았을 때(VAL Tracker)",
        "en-GB": "When a match is found (VAL Tracker)",
        "zh-TW": "找到比賽時（VAL Tracker）",
    },
    "ほしいスキンがストアに出たとき（VAL Tracker）": {
        "ko": "위시리스트의 스킨이 상점에 나왔을 때(VAL Tracker)",
        "en-GB": "When a skin on your wishlist is in the store (VAL Tracker)",
        "zh-TW": "願望清單中的造型出現在商店時（VAL Tracker）",
    },
    "変換が終わったとき（Y2 Converter）": {
        "ko": "변환이 끝났을 때(Y2 Converter)",
        "en-GB": "When a conversion ends (Y2 Converter)",
        "zh-TW": "轉換完成時（Y2 Converter）",
    },
    "新しいバージョンが出たとき": {
        "ko": "새 버전이 나왔을 때",
        "en-GB": "When a new version is out",
        "zh-TW": "有新版本時",
    },
    "ウィンドウ": {"ko": "창", "en-GB": "Windows", "zh-TW": "視窗"},
    "新しいウィンドウ": {"ko": "새 창", "en-GB": "New window", "zh-TW": "新視窗"},
    "ミニウィンドウ": {"ko": "미니 창", "en-GB": "Mini window", "zh-TW": "迷你視窗"},
    "ミニウィンドウはいつも手前に出ますが、ゲームが前面の間はそのモニターから消えます（ほかのモニターなら残ります）。リンクは Ctrl か中ボタンのクリックで新しいウィンドウに開きます。": {
        "ko": "미니 창은 항상 위에 표시되지만, 게임이 앞에 있는 동안에는 그 모니터에서 사라집니다(다른 모니터라면 남습니다). 링크는 Ctrl 또는 가운데 버튼 클릭으로 새 창에서 열립니다.",
        "en-GB": "The mini window stays on top, but leaves the game's monitor while the game is in front (it stays on another monitor). Ctrl-click or middle-click a link to open it in a new window.",
        "zh-TW": "迷你視窗會一直在最上層，但遊戲在前景時會從該螢幕消失（在其他螢幕則保留）。按住 Ctrl 或用中鍵點連結，即可在新視窗開啟。",
    },
    "ブックマーク": {"ko": "북마크", "en-GB": "Bookmarks", "zh-TW": "書籤"},
    "どのページでも Ctrl+D で加えます。Ctrl+K で開けます。": {
        "ko": "어느 페이지에서나 Ctrl+D로 추가하고 Ctrl+K로 엽니다.",
        "en-GB": "Press Ctrl+D on any page to add it, and Ctrl+K to open one.",
        "zh-TW": "在任何頁面按 Ctrl+D 加入，按 Ctrl+K 開啟。",
    },
    "まだありません。": {"ko": "아직 없습니다.", "en-GB": "None yet.", "zh-TW": "目前沒有。"},
    "外す": {"ko": "제거", "en-GB": "Remove", "zh-TW": "移除"},
    "設定のバックアップ": {"ko": "설정 백업", "en-GB": "Back up settings", "zh-TW": "設定備份"},
    "設定・アカウント・一覧（ブックマーク、Y2 の保存先と見回り、作ったもの）を 1 つのファイルにします。API キーも入るので、人に渡さないでください。": {
        "ko": "설정·계정·목록(북마크, Y2 저장 위치와 지켜보기, 만든 파일)을 하나의 파일로 만듭니다. API 키도 들어가므로 다른 사람에게 주지 마세요.",
        "en-GB": "Puts your settings, accounts and lists (bookmarks, Y2 folders and watched playlists, what you made) into one file. It includes your API key, so don't share it.",
        "zh-TW": "將設定、帳號與清單（書籤、Y2 儲存位置與追蹤、已製作的檔案）存成一個檔案。其中包含 API 金鑰，請勿交給他人。",
    },
    "バックアップを保存": {"ko": "백업 저장", "en-GB": "Save a backup", "zh-TW": "儲存備份"},
    "バックアップから戻す": {"ko": "백업에서 복원", "en-GB": "Restore a backup", "zh-TW": "從備份還原"},
    "戻しました。アプリを開き直すと、すべてに効きます。": {
        "ko": "복원했습니다. 앱을 다시 열면 모두 적용됩니다.",
        "en-GB": "Restored. Reopen the app for everything to take effect.",
        "zh-TW": "已還原。重新開啟應用程式後全部生效。",
    },
    "このファイルは Hangar のバックアップではありません。": {
        "ko": "이 파일은 Hangar 백업이 아닙니다.",
        "en-GB": "This file isn't a Hangar backup.",
        "zh-TW": "這個檔案不是 Hangar 的備份。",
    },
    "保存しました": {"ko": "저장했습니다", "en-GB": "Saved", "zh-TW": "已儲存"},
    "VAL Tracker": {"ko": "VAL Tracker", "en-GB": "VAL Tracker", "zh-TW": "VAL Tracker"},
    "変換": {"ko": "변환", "en-GB": "Conversions", "zh-TW": "轉換"},
    "変換中 {running} · 待ち {waiting}": {
        "ko": "변환 중 {running} · 대기 {waiting}",
        "en-GB": "Converting {running} · waiting {waiting}",
        "zh-TW": "轉換中 {running} · 等待 {waiting}",
    },
    "アプリで開く": {"ko": "앱에서 열기", "en-GB": "Open in the app", "zh-TW": "在應用程式中開啟"},
    "試合中": {"ko": "경기 중", "en-GB": "In a match", "zh-TW": "比賽中"},
    "ゲームの外": {"ko": "게임 밖", "en-GB": "Not in a match", "zh-TW": "不在比賽中"},
    "サイト一覧": {"ko": "사이트 목록", "en-GB": "All sites", "zh-TW": "網站列表"},
    # この PC の確認
    "Windows": {"ko": "Windows", "en-GB": "Windows", "zh-TW": "Windows"},
    "ウィンドウの部品（WebView2）": {
        "ko": "창 구성 요소(WebView2)",
        "en-GB": "Window engine (WebView2)",
        "zh-TW": "視窗元件（WebView2）",
    },
    ".NET Framework": {"ko": ".NET Framework", "en-GB": ".NET Framework", "zh-TW": ".NET Framework"},
    "データのフォルダー": {"ko": "데이터 폴더", "en-GB": "Data folder", "zh-TW": "資料夾"},
    "ディスクの空き": {"ko": "디스크 여유 공간", "en-GB": "Free disk space", "zh-TW": "磁碟可用空間"},
    "アプリのフォルダー（更新）": {
        "ko": "앱 폴더(업데이트)",
        "en-GB": "App folder (updates)",
        "zh-TW": "應用程式資料夾（更新）",
    },
    "インターネット": {"ko": "인터넷", "en-GB": "Internet", "zh-TW": "網際網路"},
    "Riot Client": {"ko": "Riot Client", "en-GB": "Riot Client", "zh-TW": "Riot Client"},
    "Windows の起動時に開く": {
        "ko": "Windows 시작 시 열기",
        "en-GB": "Open when Windows starts",
        "zh-TW": "Windows 啟動時開啟",
    },
    "Y2 Converter の変換の道具": {
        "ko": "Y2 Converter 변환 도구",
        "en-GB": "Y2 Converter's tools",
        "zh-TW": "Y2 Converter 的轉換工具",
    },
    "書き込めます": {"ko": "쓸 수 있습니다", "en-GB": "Writable", "zh-TW": "可寫入"},
    "書き込めません。アプリをほかのフォルダーに移してください（ドキュメントなど）。": {
        "ko": "쓸 수 없습니다. 앱을 다른 폴더(문서 등)로 옮겨 주세요.",
        "en-GB": "Not writable. Move the app to another folder (Documents, for example).",
        "zh-TW": "無法寫入。請將應用程式移到其他資料夾（例如文件）。",
    },
    "書き込めません。": {"ko": "쓸 수 없습니다.", "en-GB": "Not writable.", "zh-TW": "無法寫入。"},
    "{size} GB 空いています": {"ko": "{size} GB 남음", "en-GB": "{size} GB free", "zh-TW": "可用 {size} GB"},
    "{size} GB しか空いていません。動画の変換と更新には 1 GB 以上が必要です。": {
        "ko": "{size} GB밖에 남지 않았습니다. 동영상 변환과 업데이트에는 1 GB 이상이 필요합니다.",
        "en-GB": "Only {size} GB free. Video conversions and updates need at least 1 GB.",
        "zh-TW": "只剩 {size} GB。影片轉換與更新需要 1 GB 以上。",
    },
    "つながります": {"ko": "연결됩니다", "en-GB": "Connected", "zh-TW": "已連線"},
    "公開サイトにつながりません。NewsBridge と更新の確認が使えません。": {
        "ko": "공개 사이트에 연결되지 않습니다. NewsBridge와 업데이트 확인을 쓸 수 없습니다.",
        "en-GB": "Can't reach the public site. NewsBridge and update checks won't work.",
        "zh-TW": "無法連到公開網站。NewsBridge 與更新檢查無法使用。",
    },
    "入っています": {"ko": "설치되어 있습니다", "en-GB": "Installed", "zh-TW": "已安裝"},
    "見つかりません。VAL Tracker のライブとフレンドは Riot Client が要ります。": {
        "ko": "찾을 수 없습니다. VAL Tracker의 라이브와 친구에는 Riot Client가 필요합니다.",
        "en-GB": "Not found. VAL Tracker's Live and Friends need the Riot Client.",
        "zh-TW": "找不到。VAL Tracker 的即時與好友需要 Riot Client。",
    },
    "オン": {"ko": "켬", "en-GB": "On", "zh-TW": "開"},
    "オフ": {"ko": "끔", "en-GB": "Off", "zh-TW": "關"},
    "オンですが、前の場所のアプリを開きます。もう一度オンにしてください。": {
        "ko": "켜져 있지만 이전 위치의 앱을 엽니다. 다시 켜 주세요.",
        "en-GB": "On, but it opens the app from its old folder. Turn it on again.",
        "zh-TW": "已開啟，但會開啟舊位置的應用程式。請再開啟一次。",
    },
    "用意できています": {"ko": "준비되어 있습니다", "en-GB": "Ready", "zh-TW": "已準備好"},
    "最初の変換のときに取ってきます（約 100 MB）。": {
        "ko": "첫 변환 때 받아 옵니다(약 100 MB).",
        "en-GB": "Downloaded at the first conversion (about 100 MB).",
        "zh-TW": "第一次轉換時下載（約 100 MB）。",
    },
    "入っていません。ウィンドウが開けないときは Microsoft の WebView2 Runtime を入れてください。": {
        "ko": "설치되어 있지 않습니다. 창이 열리지 않으면 Microsoft WebView2 Runtime을 설치해 주세요.",
        "en-GB": "Not installed. If the window doesn't open, install Microsoft's WebView2 Runtime.",
        "zh-TW": "未安裝。若視窗無法開啟，請安裝 Microsoft 的 WebView2 Runtime。",
    },
    "4.8 より古いものです。Windows Update で新しくしてください。": {
        "ko": "4.8보다 오래된 버전입니다. Windows Update로 업데이트해 주세요.",
        "en-GB": "Older than 4.8. Update it with Windows Update.",
        "zh-TW": "比 4.8 舊。請用 Windows Update 更新。",
    },
    "{n} 件の確認に問題があります。PC アプリの設定で見られます ›": {
        "ko": "확인 {n}건에 문제가 있습니다. PC 앱 설정에서 볼 수 있습니다 ›",
        "en-GB": "{n} checks found a problem. See them in the PC app settings ›",
        "zh-TW": "有 {n} 項檢查發現問題。可在 PC 應用程式設定中查看 ›",
    },
}


def say(lang: str, ja: str, **values) -> str:
    found = WORDS.get(ja, {}).get(lang, ja) if lang != "ja" else ja
    return found.format(**values) if values else found


class Store:
    """データフォルダーの hangar/ の小さな JSON（書くときは一時ファイルから置き換える）。"""

    def __init__(self, folder: Path):
        self.root = Path(folder)
        self.folder = self.root / "hangar"
        self._lock = threading.Lock()

    def read(self, name: str, default):
        try:
            found = json.loads((self.folder / name).read_text("utf-8"))
        except OSError, ValueError:
            return default
        return found if isinstance(found, type(default)) else default

    def write(self, name: str, value) -> None:
        with contextlib.suppress(OSError):
            self.folder.mkdir(parents=True, exist_ok=True)
            temporary = self.folder / (name + ".tmp")
            temporary.write_text(json.dumps(value, ensure_ascii=False), "utf-8")
            temporary.replace(self.folder / name)

    # --- 選択 --------------------------------------------------------------

    def prefs(self) -> dict:
        saved = self.read("prefs.json", {})
        return {key: saved[key] if isinstance(saved.get(key), bool) else value for key, value in PREFS.items()}

    def save_prefs(self, values: dict) -> dict:
        with self._lock:
            saved = self.read("prefs.json", {})
            saved.update({key: value for key, value in values.items() if key in PREFS and isinstance(value, bool)})
            self.write("prefs.json", saved)
        return self.prefs()

    def allowed(self, kind: str) -> bool:
        """valtracker.desktop.notify の種類を出してよいか（知らない種類は出す）。"""
        return self.prefs().get(f"notify_{kind}", True)

    # --- ブックマーク -------------------------------------------------------

    def bookmarks(self) -> list[dict]:
        return [
            {"title": str(item.get("title") or "")[:120], "page": item["page"]}
            for item in self.read("bookmarks.json", [])
            if isinstance(item, dict) and isinstance(item.get("page"), str) and local_page(item["page"])
        ][:BOOKMARKS_MAX]

    def add_bookmark(self, title: str, page: str) -> list[dict]:
        with self._lock:
            items = [item for item in self.bookmarks() if item["page"] != page]
            items.insert(0, {"title": title.strip()[:120] or page, "page": page})
            self.write("bookmarks.json", items[:BOOKMARKS_MAX])
        return self.bookmarks()

    def remove_bookmark(self, page: str) -> list[dict]:
        with self._lock:
            self.write("bookmarks.json", [item for item in self.bookmarks() if item["page"] != page])
        return self.bookmarks()


def local_page(page: str) -> bool:
    """アプリの中のページか（"/" で始まり、ほかのホストへ行かない）。"""
    return (
        isinstance(page, str)
        and page.startswith("/")
        and not page.startswith("//")
        and "\\" not in page
        and len(page) < 512
        and not any(ord(c) < 32 for c in page)
    )


# --- この PC の確認（106） ----------------------------------------------------------------------


def os_name() -> str:
    """OS の名前と版。Windows では sys.getwindowsversion（platform.version などは Windows でコマンドを起動し、
    その後片付けの警告がほかの出力に混ざる）。"""
    if sys.platform == "win32":
        v = sys.getwindowsversion()
        return f"Windows {v.major}.{v.minor} build {v.build}"
    return f"{platform.system()} {platform.release()}"


def _registry(path: str, name: str, hive: str = "HKLM"):
    """レジストリの値（Windows だけ。無ければ None）。"""
    if sys.platform != "win32":
        return None
    import winreg

    root = winreg.HKEY_LOCAL_MACHINE if hive == "HKLM" else winreg.HKEY_CURRENT_USER
    try:
        with winreg.OpenKey(root, path) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def _writable(folder: Path) -> bool:
    probe = folder / ".hangar-write-test"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe.write_bytes(b"")
        probe.unlink()
    except OSError:
        return False
    return True


def _webview2() -> str | None:
    for hive, path in (
        ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
        ("HKLM", r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
        ("HKCU", r"Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
    ):
        found = _registry(path, "pv", hive)
        if found and found != "0.0.0.0":
            return str(found)
    return None


def _reach(site: str, timeout: float = 8) -> bool:
    import urllib.request

    try:
        request = urllib.request.Request(site + "/app/latest", headers={"User-Agent": "Hangar-desktop"})
        with urllib.request.urlopen(request, timeout=timeout) as answer:  # https（desktop.PUBLIC）
            return answer.status == 200
    except Exception:  # 何であれ、つながらない
        return False


def _riot_client() -> bool:
    data = Path(os.environ.get("PROGRAMDATA") or r"C:\ProgramData")
    return (data / "Riot Games" / "RiotClientInstalls.json").is_file()


def checkup(folder: Path, app_home: Path | None, site: str, autostart=None, tools: Path | None = None, reach=_reach):
    """この PC でアプリに要るものを確かめる: [{"key", "name", "state": ok|warn|bad|info, "said", "value"}]。
    ``said`` は日本語の文（ページが訳す）、``value`` は数字・版など訳さないもの。"""
    found: list[dict] = []

    def item(key: str, name: str, state: str, said: str = "", value: str = "", **values) -> None:
        found.append({"key": key, "name": name, "state": state, "said": said, "values": values, "value": value})

    item("windows", "Windows", "info", value=os_name())
    if sys.platform == "win32":
        version = _webview2()
        if version:
            item("webview2", "ウィンドウの部品（WebView2）", "ok", value=version)
        else:
            item(
                "webview2",
                "ウィンドウの部品（WebView2）",
                "bad",
                "入っていません。ウィンドウが開けないときは Microsoft の WebView2 Runtime を入れてください。",
            )
        release = _registry(r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full", "Release")
        if isinstance(release, int) and release >= 528040:
            item("dotnet", ".NET Framework", "ok", value=f"4.8+ ({release})")
        else:
            item("dotnet", ".NET Framework", "bad", "4.8 より古いものです。Windows Update で新しくしてください。")
    if _writable(folder):
        item("data", "データのフォルダー", "ok", "書き込めます")
    else:
        item("data", "データのフォルダー", "bad", "書き込めません。")
    try:
        free = shutil.disk_usage(folder).free / 1024**3
    except OSError:
        free = None
    if free is not None:
        size = f"{free:.1f}"
        if free >= 1:
            item("disk", "ディスクの空き", "ok", "{size} GB 空いています", size=size)
        else:
            item(
                "disk",
                "ディスクの空き",
                "bad",
                "{size} GB しか空いていません。動画の変換と更新には 1 GB 以上が必要です。",
                size=size,
            )
    if app_home is not None:
        if _writable(app_home):
            item("app", "アプリのフォルダー（更新）", "ok", "書き込めます")
        else:
            item(
                "app",
                "アプリのフォルダー（更新）",
                "bad",
                "書き込めません。アプリをほかのフォルダーに移してください（ドキュメントなど）。",
            )
    if reach(site):
        item("internet", "インターネット", "ok", "つながります")
    else:
        item("internet", "インターネット", "warn", "公開サイトにつながりません。NewsBridge と更新の確認が使えません。")
    if sys.platform == "win32":
        if _riot_client():
            item("riot", "Riot Client", "ok", "入っています")
        else:
            item(
                "riot",
                "Riot Client",
                "warn",
                "見つかりません。VAL Tracker のライブとフレンドは Riot Client が要ります。",
            )
    if autostart is not None and autostart.possible:
        if autostart.on():
            item("autostart", "Windows の起動時に開く", "ok", "オン")
        elif _registered_elsewhere(autostart):
            item(
                "autostart",
                "Windows の起動時に開く",
                "warn",
                "オンですが、前の場所のアプリを開きます。もう一度オンにしてください。",
            )
        else:
            item("autostart", "Windows の起動時に開く", "info", "オフ")
    if tools is not None:
        ready = any(tools.glob("ffmpeg*")) if tools.is_dir() else False
        item(
            "tools",
            "Y2 Converter の変換の道具",
            "ok" if ready else "info",
            "用意できています" if ready else "最初の変換のときに取ってきます（約 100 MB）。",
        )
    return found


def _registered_elsewhere(autostart) -> bool:
    """Run キーにこのアプリの名前があるが、別の場所の exe を指している（アプリのフォルダーを移した）。"""
    registry = getattr(autostart, "registry", None)
    if registry is None:
        return False
    from valtracker import pc

    try:
        with registry.OpenKey(registry.HKEY_CURRENT_USER, pc.RUN_KEY) as key:
            return bool(registry.QueryValueEx(key, pc.RUN_NAME)[0])
    except OSError:
        return False


# --- レポート（107） ---------------------------------------------------------------------------

UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
SECRET = re.compile(r"(?i)(token|key|password|authorization|cookie)([\"'=: ]+)[^\s\"',}]+")


def scrub(text: str, home: str = "", user: str = "") -> str:
    """名前・フォルダーの場所・ID・トークンを消す。"""
    for path, mark in ((home, "%USERPROFILE%"),):
        if path:
            text = text.replace(path, mark).replace(path.replace("\\", "/"), mark)
    if user and len(user) > 2:
        text = re.sub(re.escape(user), "%USERNAME%", text, flags=re.I)
    text = UUID.sub("<id>", text)
    return SECRET.sub(r"\1\2<removed>", text)


def tail(path: Path, lines: int = LOG_LINES) -> list[str]:
    try:
        with path.open(encoding="utf-8", errors="replace") as file:
            return file.read()[-256 * 1024 :].splitlines()[-lines:]
    except OSError:
        return []


def startup(folder: Path) -> dict:
    """前回（今回）の起動にかかった時間（desktop.log）: {"serving": ms, "window": ms}。"""
    found = {}
    for line in tail(folder / "desktop.log", 400):
        match = STARTED.search(line)
        if match:
            found["serving" if match[1] == "serving" else "window"] = int(match[2])
    return found


def report(folder: Path, items: list[dict], build: str = "") -> str:
    """困ったときに貼る文: 版、確認、ログの最後（名前・場所・ID は消す）。"""
    out = [f"Hangar {build or '(source)'}", f"{os_name()} · Python {platform.python_version()}", ""]
    out += ["== checks =="]
    for item in items:
        if not isinstance(item, dict):
            continue
        said = str(item.get("said") or "")
        words = said.format(**(item.get("values") or {})) if said else ""
        out.append(f"[{item.get('state')}] {item.get('key')}: {item.get('value') or ''} {words}".rstrip())
    for name in ("desktop.log", "update.log", "crash.log"):
        lines = tail(folder / name)
        if lines:
            out += ["", f"== {name} (last {len(lines)}) ==", *lines]
    return scrub("\n".join(out), str(Path.home()), os.environ.get("USERNAME") or os.environ.get("USER") or "")


# --- バックアップ（120） -----------------------------------------------------------------------


def backup(folder: Path) -> dict:
    """設定と一覧（BACKUP）: {"hangar_backup": 1, "made": 時刻, "files": {パス: 中身}}。"""
    files = {}
    for name in BACKUP:
        try:
            files[name] = json.loads((folder / name).read_text("utf-8"))
        except OSError, ValueError:
            continue
    return {"hangar_backup": 1, "made": int(time.time()), "files": files}


def restore(folder: Path, data) -> list[str]:
    """バックアップを戻す: 戻したファイル。形が違えば ValueError（何も書かない）。"""
    if not isinstance(data, dict) or data.get("hangar_backup") != 1 or not isinstance(data.get("files"), dict):
        raise ValueError("not a backup")
    files = {name: value for name, value in data["files"].items() if name in BACKUP}
    if not files or any(not isinstance(value, (dict, list)) for value in files.values()):
        raise ValueError("not a backup")
    written = []
    for name, value in files.items():
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + ".restore")
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), "utf-8")
        temporary.replace(target)
        written.append(name)
    return written


# --- WSGI ---------------------------------------------------------------------------------------


class Hangar:
    """/hangar/ の下（Served が SCRIPT_NAME を /hangar にして渡す）。``shell``: valtracker.desktop（テストは偽物）。
    ``val``: VAL Tracker の Flask アプリ（Windows 起動時の設定、更新の版）。``y2``: Y2 Converter の Flask アプリ。"""

    def __init__(self, folder: Path, shell=None, val=None, y2=None, site: str = ""):
        self.folder = Path(folder)
        self.store = Store(self.folder)
        self.shell, self.val, self.y2, self.site = shell, val, y2, site
        self._checked: list[dict] | None = None
        self._checking = threading.Lock()

    # --- 確認 ---------------------------------------------------------------

    def run_checkup(self) -> list[dict]:
        with self._checking:
            home = None
            with contextlib.suppress(Exception):
                from valtracker import update

                home = update.running_home()
            config = getattr(self.val, "config", None) or {}
            tools = os.environ.get("Y2CONV_TOOLS")
            items = checkup(self.folder, home, self.site, config.get("VAL_AUTOSTART"), Path(tools) if tools else None)
            self._checked = items
            self.store.write("checkup.json", {"at": int(time.time()), "items": items})
            return items

    def first_checkup(self) -> None:
        """初めての起動（hangar/checkup.json が無い）なら、裏で確かめる（106）。"""
        if (self.store.folder / "checkup.json").exists():
            return
        threading.Thread(target=self.run_checkup, name="checkup", daemon=True).start()

    def checked(self) -> dict:
        saved = self.store.read("checkup.json", {})
        items = saved.get("items") if isinstance(saved.get("items"), list) else []
        return {"at": saved.get("at") or 0, "items": items}

    def problems(self) -> int:
        return sum(1 for item in self.checked()["items"] if isinstance(item, dict) and item.get("state") == "bad")

    def _build(self) -> str:
        config = getattr(self.val, "config", None) or {}
        built = config.get("VAL_BUILD") or {}
        return str(built.get("commit", ""))[:12]

    # --- 答える -------------------------------------------------------------

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "") or "/"
        method = environ.get("REQUEST_METHOD", "GET")
        lang = i18n.chosen(environ)
        if environ.get("HTTP_SEC_FETCH_SITE", "") == "cross-site":
            return self._send(start_response, "403 Forbidden", b"Forbidden", "text/plain")
        try:
            if method == "GET" and path == "/":
                return self._html(start_response, self.page(lang))
            if method == "GET" and path == "/mini":
                return self._html(start_response, self.mini(lang))
            if method == "GET" and path == "/api/state":
                return self._json(start_response, self.state(lang))
            if method == "GET" and path == "/api/report":
                text = report(self.folder, self.checked()["items"], self._build())
                return self._send(
                    start_response,
                    "200 OK",
                    text.encode(),
                    "text/plain",
                    attachment="hangar-report.txt" if "save" in parse_qs(environ.get("QUERY_STRING", "")) else "",
                )
            if method == "GET" and path == "/api/backup":
                body = json.dumps(backup(self.folder), ensure_ascii=False, indent=2).encode()
                name = time.strftime("hangar-backup-%Y%m%d.json")
                return self._send(start_response, "200 OK", body, "application/json", attachment=name)
            if method == "POST" and path.startswith("/api/"):
                return self._post(environ, start_response, path[5:], lang)
        except ValueError:
            return self._json(start_response, {"error": "bad"}, "400 Bad Request")
        return self._send(start_response, "404 Not Found", b"Not Found", "text/plain")

    def _post(self, environ, start_response, what: str, lang: str):
        if "application/json" not in environ.get("CONTENT_TYPE", ""):
            return self._send(start_response, "415 Unsupported Media Type", b"JSON only", "text/plain")
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        if length > BACKUP_BYTES:
            return self._json(start_response, {"error": "large"}, "413 Payload Too Large")
        try:
            body = json.loads(environ["wsgi.input"].read(length) or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise ValueError("body")
        if what == "prefs":
            self.store.save_prefs(body)
        elif what == "autostart":
            autostart = (getattr(self.val, "config", None) or {}).get("VAL_AUTOSTART")
            if autostart is None or not autostart.possible or not isinstance(body.get("on"), bool):
                raise ValueError("autostart")
            autostart.set(body["on"])
        elif what == "bookmark":
            page = body.get("page")
            if not local_page(page) or page.startswith("/hangar/api"):
                raise ValueError("page")
            if body.get("remove") is True:
                self.store.remove_bookmark(page)
            else:
                self.store.add_bookmark(str(body.get("title") or ""), page)
        elif what == "window":
            page = body.get("page")
            if not local_page(page) or self.shell is None:
                raise ValueError("page")
            if not self.shell.open_window(page, mini=body.get("mini") is True):
                return self._json(start_response, {"error": "nowindow"}, "409 Conflict")
        elif what == "bring":
            page = body.get("page")
            bring = getattr(self.shell, "BRING", None) if self.shell is not None else None
            if not local_page(page) or not bring:
                raise ValueError("page")
            bring[0](page)
        elif what == "checkup":
            self.run_checkup()
        elif what == "restore":
            try:
                restored = restore(self.folder, body)
            except ValueError:
                return self._json(
                    start_response,
                    {"error": say(lang, "このファイルは Hangar のバックアップではありません。")},
                    "400 Bad Request",
                )
            return self._json(
                start_response,
                {"restored": restored, "said": say(lang, "戻しました。アプリを開き直すと、すべてに効きます。")},
            )
        else:
            return self._send(start_response, "404 Not Found", b"Not Found", "text/plain")
        return self._json(start_response, self.state(lang))

    def state(self, lang: str) -> dict:
        config = getattr(self.val, "config", None) or {}
        autostart = config.get("VAL_AUTOSTART")
        checked = self.checked()
        return {
            "prefs": self.store.prefs(),
            "bookmarks": self.store.bookmarks(),
            "autostart": {"possible": bool(autostart and autostart.possible), "on": bool(autostart and autostart.on())},
            "checkup": {
                "at": checked["at"],
                "items": [
                    {
                        "key": item.get("key"),
                        "name": say(lang, str(item.get("name") or "")),
                        "state": item.get("state"),
                        "said": say(lang, item["said"], **(item.get("values") or {})) if item.get("said") else "",
                        "value": item.get("value") or "",
                    }
                    for item in checked["items"]
                    if isinstance(item, dict)
                ],
            },
            "startup": startup(self.folder),
            "windows": self.shell is not None and bool(getattr(self.shell, "WINDOW", None)),
        }

    # --- ページ ---------------------------------------------------------------

    def _frame(self, lang: str, title: str, body: str, kind: str = "page") -> bytes:
        words = {
            key: say(lang, ja)
            for key, ja in {
                "copied": "コピーしました",
                "saved": "保存しました",
                "none": "まだありません。",
                "remove": "外す",
                "notbackup": "このファイルは Hangar のバックアップではありません。",
                "playing": "試合中",
                "idle": "ゲームの外",
                "converting": "変換中 {running} · 待ち {waiting}",
                "startup": "前回の起動: ページまで {serving} 秒、ウィンドウまで {window} 秒",
            }.items()
        }
        return (
            f'<!doctype html><html lang="{lang}" data-page="{kind}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{escape(title)}</title>"
            '<link rel="stylesheet" href="/hangar/settings.css">'
            f'<script type="application/json" id="hangar-words">{escape(json.dumps(words, ensure_ascii=False), quote=False)}</script>'
            '<script src="/hangar/settings.js" defer></script></head>'
            f"<body>{body}</body></html>"
        ).encode()

    def page(self, lang: str) -> bytes:
        t = lambda ja: escape(say(lang, ja))  # noqa: E731
        check = lambda key, ja: f'<li><label><input type="checkbox" data-pref="{key}"> {t(ja)}</label></li>'  # noqa: E731
        body = f"""<header class="top"><a href="/">‹ {t("サイト一覧")}</a></header>
<main class="wrap">
<h1>{t("PC アプリの設定")}</h1>
<section id="checkup"><h2>{t("この PC の確認")}</h2>
<p class="hint" id="checkup-when">{t("初めて起動したときに自動で確かめました。")}</p>
<ul class="checks" id="checkup-list"></ul>
<p><button type="button" class="more" data-do="checkup">{t("もう一度確かめる")} ›</button></p></section>
<section id="account"><h2>{t("アカウント")}</h2>
<p>{t("ログインすると、保存した記事、CoreLab の進捗、VAL Tracker のお気に入りなどが、ブラウザやスマホと同じになります。")}</p>
<p class="buttons"><a class="button" href="/account">{t("アカウントを開く")}</a></p></section>
<section id="report"><h2>{t("困ったとき")}</h2>
<p>{t("確認の結果とアプリのログを 1 つの文にします。名前・フォルダーの場所・ID は消してあります。")}</p>
<p class="buttons"><button type="button" class="button" data-do="copy">{t("レポートをコピー")}</button>
<a class="more" href="/hangar/api/report?save=1" download>{t("レポートを保存")} ›</a> <span class="hint" role="status" id="report-note"></span></p></section>
<section id="start"><h2>{t("起動")}</h2>
<ul class="list"><li id="autostart-row" hidden><label><input type="checkbox" id="autostart"> {t("Windows の起動時に開く（タスクバーに最小化）")}</label></li></ul>
<p class="hint" id="startup"></p></section>
<section id="notify"><h2>{t("通知")}</h2>
<p class="hint">{t("ほかのアプリにいる間だけ出ます。ゲームが前面の間は出ません。")}</p>
<ul class="list">{check("notify_match", "試合が見つかったとき（VAL Tracker）")}{check("notify_shop", "ほしいスキンがストアに出たとき（VAL Tracker）")}{check("notify_y2", "変換が終わったとき（Y2 Converter）")}{check("notify_update", "新しいバージョンが出たとき")}</ul></section>
<section id="windows"><h2>{t("ウィンドウ")}</h2>
<p class="buttons"><button type="button" class="button" data-do="window">{t("新しいウィンドウ")} <kbd>Ctrl+N</kbd></button>
<button type="button" class="button" data-do="mini">{t("ミニウィンドウ")} <kbd>Ctrl+Shift+M</kbd></button></p>
<p class="hint">{t("ミニウィンドウはいつも手前に出ますが、ゲームが前面の間はそのモニターから消えます（ほかのモニターなら残ります）。リンクは Ctrl か中ボタンのクリックで新しいウィンドウに開きます。")}</p></section>
<section id="bookmarks"><h2>{t("ブックマーク")}</h2>
<p class="hint">{t("どのページでも Ctrl+D で加えます。Ctrl+K で開けます。")}</p>
<ul class="list" id="bookmark-list"></ul></section>
<section id="backup"><h2>{t("設定のバックアップ")}</h2>
<p>{t("設定・アカウント・一覧（ブックマーク、Y2 の保存先と見回り、作ったもの）を 1 つのファイルにします。API キーも入るので、人に渡さないでください。")}</p>
<p class="buttons"><a class="button" href="/hangar/api/backup" download>{t("バックアップを保存")}</a>
<label class="more file">{t("バックアップから戻す")} › <input type="file" id="restore" accept=".json,application/json"></label>
<span class="hint" role="status" id="backup-note"></span></p></section>
</main>"""
        return self._frame(lang, say(lang, "PC アプリの設定"), body)

    def mini(self, lang: str) -> bytes:
        t = lambda ja: escape(say(lang, ja))  # noqa: E731
        body = f"""<main class="mini">
<p class="row"><b>{t("VAL Tracker")}</b> <span id="mini-val">…</span> <button type="button" class="more" data-bring="/val/live">{t("アプリで開く")} ›</button></p>
<p class="row"><b>{t("変換")}</b> <span id="mini-y2">…</span> <button type="button" class="more" data-bring="/y2/">{t("アプリで開く")} ›</button></p>
<ul class="list" id="mini-bookmarks"></ul>
</main>"""
        return self._frame(lang, "Hangar mini", body, "mini")

    # --- 送る -----------------------------------------------------------------

    @staticmethod
    def _send(start_response, status: str, body: bytes, kind: str, attachment: str = ""):
        headers = [
            ("Content-Type", f"{kind}; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
        ]
        if attachment:
            headers.append(("Content-Disposition", f'attachment; filename="{attachment}"'))
        start_response(status, headers)
        return [body]

    def _html(self, start_response, body: bytes):
        return self._send(start_response, "200 OK", body, "text/html")

    def _json(self, start_response, value, status: str = "200 OK"):
        return self._send(start_response, status, json.dumps(value, ensure_ascii=False).encode(), "application/json")
