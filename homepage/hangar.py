"""Hangar（全サイトの PC アプリ）だけのページと API: /hangar/ の下（homepage/desktop.Served が答える）。

- ウィンドウの上のバー（frame）: 戻る・進む・再読み込み、サイト、ブックマーク、更新、設定。サイトのページは
                      その下の枠に出る（shell/bar.js）。どのページでも同じ場所にあり、使えないボタンも消えない
- /hangar/            アプリの設定はここ 1 ページ: アップデート（今の版、確認、更新、変わったこと）、見た目と言語、
                      起動と終了、通知、アカウント、サイトごとの設定への入口、ウィンドウとキー、ブックマーク、
                      バックアップと復元、困ったとき（この PC の確認、レポート）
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

from homepage import i18n, pages, web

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
    "設定": {"ko": "설정", "en-GB": "Settings", "zh-TW": "設定"},
    # ウィンドウの上のバー
    "Hangar のバー": {"ko": "Hangar 막대", "en-GB": "Hangar bar", "zh-TW": "Hangar 工具列"},
    "戻る": {"ko": "뒤로", "en-GB": "Back", "zh-TW": "上一頁"},
    "進む": {"ko": "앞으로", "en-GB": "Forward", "zh-TW": "下一頁"},
    "再読み込み": {"ko": "새로고침", "en-GB": "Reload", "zh-TW": "重新整理"},
    "サイトを切り替える": {"ko": "사이트 전환", "en-GB": "Switch site", "zh-TW": "切換網站"},
    "全サイトを検索": {"ko": "모든 사이트 검색", "en-GB": "Search every site", "zh-TW": "搜尋所有網站"},
    "サイト・記事・プレイヤー・設定を探す": {
        "ko": "사이트·기사·플레이어·설정 찾기",
        "en-GB": "Find sites, articles, players, settings",
        "zh-TW": "尋找網站、文章、玩家、設定",
    },
    "「{q}」を全サイトで検索": {
        "ko": "‘{q}’ 모든 사이트에서 검색",
        "en-GB": "Search every site for “{q}”",
        "zh-TW": "在所有網站搜尋「{q}」",
    },
    "「{q}」を {site} で開く": {
        "ko": "‘{q}’ {site}에서 열기",
        "en-GB": "Open “{q}” in {site}",
        "zh-TW": "在 {site} 開啟「{q}」",
    },
    "最近見たもの": {"ko": "최근 본 항목", "en-GB": "Recently viewed", "zh-TW": "最近看過"},
    "このページ": {"ko": "이 페이지", "en-GB": "This page", "zh-TW": "這個頁面"},
    "リンクをコピー": {"ko": "링크 복사", "en-GB": "Copy link", "zh-TW": "複製連結"},
    "ブラウザーで開く": {"ko": "브라우저에서 열기", "en-GB": "Open in browser", "zh-TW": "在瀏覽器中開啟"},
    "ページ内を探す": {"ko": "페이지에서 찾기", "en-GB": "Find on page", "zh-TW": "在頁面中尋找"},
    "印刷": {"ko": "인쇄", "en-GB": "Print", "zh-TW": "列印"},
    "新しいウィンドウで開く": {"ko": "새 창에서 열기", "en-GB": "Open in new window", "zh-TW": "在新視窗開啟"},
    "このページは Hangar の中だけにあります。": {
        "ko": "이 페이지는 Hangar 안에만 있습니다.",
        "en-GB": "This page exists only inside Hangar.",
        "zh-TW": "這個頁面只在 Hangar 裡。",
    },
    "リンクをコピーしました": {"ko": "링크를 복사했습니다", "en-GB": "Link copied", "zh-TW": "已複製連結"},
    "コピーしました": {"ko": "복사했습니다", "en-GB": "Copied", "zh-TW": "已複製"},
    "コピーできませんでした": {"ko": "복사하지 못했습니다", "en-GB": "Couldn't copy", "zh-TW": "無法複製"},
    "貼り付けられませんでした。Ctrl+V を使ってください。": {
        "ko": "붙여넣지 못했습니다. Ctrl+V를 써 주세요.",
        "en-GB": "Couldn't paste. Use Ctrl+V.",
        "zh-TW": "無法貼上。請使用 Ctrl+V。",
    },
    "切り取り": {"ko": "잘라내기", "en-GB": "Cut", "zh-TW": "剪下"},
    "コピー": {"ko": "복사", "en-GB": "Copy", "zh-TW": "複製"},
    "貼り付け": {"ko": "붙여넣기", "en-GB": "Paste", "zh-TW": "貼上"},
    "すべて選択": {"ko": "모두 선택", "en-GB": "Select all", "zh-TW": "全選"},
    "全サイトで検索": {"ko": "모든 사이트에서 검색", "en-GB": "Search every site", "zh-TW": "在所有網站搜尋"},
    "前へ": {"ko": "이전", "en-GB": "Previous", "zh-TW": "上一個"},
    "次へ": {"ko": "다음", "en-GB": "Next", "zh-TW": "下一個"},
    "閉じる": {"ko": "닫기", "en-GB": "Close", "zh-TW": "關閉"},
    "アップデートあり": {"ko": "업데이트 있음", "en-GB": "Update ready", "zh-TW": "有新版本"},
    "アップデート中": {"ko": "업데이트 중", "en-GB": "Updating", "zh-TW": "更新中"},
    "アップデート済み": {"ko": "업데이트됨", "en-GB": "Updated", "zh-TW": "已更新"},
    "このページをブックマーク": {
        "ko": "이 페이지를 북마크",
        "en-GB": "Bookmark this page",
        "zh-TW": "將此頁加入書籤",
    },
    "このページをブックマークから外す": {
        "ko": "이 페이지를 북마크에서 제거",
        "en-GB": "Remove this page's bookmark",
        "zh-TW": "將此頁從書籤移除",
    },
    "ブックマークしました": {"ko": "북마크했습니다", "en-GB": "Bookmarked", "zh-TW": "已加入書籤"},
    "ブックマークから外しました": {
        "ko": "북마크에서 제거했습니다",
        "en-GB": "Bookmark removed",
        "zh-TW": "已從書籤移除",
    },
    "ブラウザーで開きました": {
        "ko": "브라우저에서 열었습니다",
        "en-GB": "Opened in your browser",
        "zh-TW": "已在瀏覽器中開啟",
    },
    "文字の大きさ {n}%": {"ko": "글자 크기 {n}%", "en-GB": "Text size {n}%", "zh-TW": "文字大小 {n}%"},
    "見つかりません。": {"ko": "찾을 수 없습니다.", "en-GB": "Nothing found.", "zh-TW": "找不到。"},
    # アップデート
    "アップデート": {"ko": "업데이트", "en-GB": "Updates", "zh-TW": "更新"},
    "今のバージョン": {"ko": "현재 버전", "en-GB": "This version", "zh-TW": "目前版本"},
    "ソースから実行中": {"ko": "소스에서 실행 중", "en-GB": "Running from source", "zh-TW": "從原始碼執行中"},
    "最新です。": {"ko": "최신 버전입니다.", "en-GB": "You have the newest version.", "zh-TW": "已是最新版本。"},
    "最新かどうかは、まだ確かめていません。": {
        "ko": "최신인지 아직 확인하지 않았습니다.",
        "en-GB": "Not checked for a newer version yet.",
        "zh-TW": "尚未檢查是否為最新版本。",
    },
    "新しいバージョンがあります（{date}）。": {
        "ko": "새 버전이 있습니다({date}).",
        "en-GB": "A new version is ready ({date}).",
        "zh-TW": "有新版本（{date}）。",
    },
    "新しいバージョンを準備中です。数分後にもう一度確認してください。": {
        "ko": "새 버전을 준비하고 있습니다. 몇 분 뒤에 다시 확인해 주세요.",
        "en-GB": "A new version is being prepared. Check again in a few minutes.",
        "zh-TW": "正在準備新版本。請幾分鐘後再檢查一次。",
    },
    "確かめられませんでした。インターネットの接続を確かめて、もう一度押してください。": {
        "ko": "확인하지 못했습니다. 인터넷 연결을 확인하고 다시 눌러 주세요.",
        "en-GB": "Couldn't check. Check your internet connection and press the button again.",
        "zh-TW": "無法檢查。請確認網路連線後再按一次。",
    },
    "確認した時刻: {time}": {"ko": "확인한 시각: {time}", "en-GB": "Last checked: {time}", "zh-TW": "檢查時間：{time}"},
    "確かめています…": {"ko": "확인하는 중…", "en-GB": "Checking…", "zh-TW": "檢查中…"},
    "アップデートを確認": {"ko": "업데이트 확인", "en-GB": "Check for updates", "zh-TW": "檢查更新"},
    "いますぐ更新": {"ko": "지금 업데이트", "en-GB": "Update now", "zh-TW": "立即更新"},
    "それでも更新する": {"ko": "그래도 업데이트", "en-GB": "Update anyway", "zh-TW": "仍要更新"},
    "試合中です。更新のあいだアプリが一時的に閉じます（ゲームには影響しません）。続けますか？": {
        "ko": "경기 중입니다. 업데이트하는 동안 앱이 잠시 닫힙니다(게임에는 영향이 없습니다). 계속할까요?",
        "en-GB": "You're in a match. The app closes for a moment while it updates (the game isn't affected). Go on?",
        "zh-TW": "正在比賽中。更新時應用程式會暫時關閉（不影響遊戲）。要繼續嗎？",
    },
    "1 分ほどで終わり、アプリが開き直します。設定は引き継がれます。": {
        "ko": "1분 정도면 끝나고 앱이 다시 열립니다. 설정은 그대로 유지됩니다.",
        "en-GB": "It takes about a minute, then the app reopens. Your settings are kept.",
        "zh-TW": "約 1 分鐘完成，應用程式會重新開啟。設定會保留。",
    },
    "ダウンロードページを開く": {
        "ko": "다운로드 페이지 열기",
        "en-GB": "Open the download page",
        "zh-TW": "開啟下載頁面",
    },
    "変わったこと": {"ko": "바뀐 점", "en-GB": "What's new", "zh-TW": "變更內容"},
    "すべてのリリースノート": {"ko": "모든 릴리스 노트", "en-GB": "All release notes", "zh-TW": "所有更新紀錄"},
    "起動の 1 分後と、そのあと 6 時間ごとに自動でも確かめます。新しいバージョンがあると、右上の「アップデート」が「アップデートあり」に変わります。": {
        "ko": "시작 1분 뒤와 그 뒤 6시간마다 자동으로도 확인합니다. 새 버전이 있으면 오른쪽 위의 ‘업데이트’가 ‘업데이트 있음’으로 바뀝니다.",
        "en-GB": "The app also checks by itself, a minute after it starts and every 6 hours. When a new version is out, “Updates” at the top right becomes “Update ready”.",
        "zh-TW": "啟動 1 分鐘後及之後每 6 小時也會自動檢查。有新版本時，右上角的「更新」會變成「有新版本」。",
    },
    # 見た目
    "見た目と言語": {"ko": "화면과 언어", "en-GB": "Look and language", "zh-TW": "外觀與語言"},
    "ダークモード": {"ko": "다크 모드", "en-GB": "Dark mode", "zh-TW": "深色模式"},
    "自動": {"ko": "자동", "en-GB": "Auto", "zh-TW": "自動"},
    "文字の大きさ": {"ko": "글자 크기", "en-GB": "Text size", "zh-TW": "文字大小"},
    "言語": {"ko": "언어", "en-GB": "Language", "zh-TW": "語言"},
    "どのサイトにも効きます。文字の大きさは Ctrl と ＋・－ でも変えられます。": {
        "ko": "모든 사이트에 적용됩니다. 글자 크기는 Ctrl과 +·-로도 바꿀 수 있습니다.",
        "en-GB": "These apply to every site. Ctrl with + or − changes the text size too.",
        "zh-TW": "套用到所有網站。也可以用 Ctrl 加 ＋、－ 變更文字大小。",
    },
    "データのフォルダーを開く": {
        "ko": "데이터 폴더 열기",
        "en-GB": "Open the data folder",
        "zh-TW": "開啟資料夾",
    },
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
    "アカウント": {"ko": "계정", "en-GB": "Account", "zh-TW": "帳號"},
    "ログインすると、保存した記事、CoreLab の進捗、VAL Tracker のお気に入りなどが、ブラウザやスマホと同じになります。": {
        "ko": "로그인하면 저장한 기사, CoreLab 진행 상황, VAL Tracker 즐겨찾기 등이 브라우저나 휴대폰과 같아집니다.",
        "en-GB": "Sign in and your saved articles, CoreLab progress, VAL Tracker favourites and more are the same as in your browser and on your phone.",
        "zh-TW": "登入後，儲存的文章、CoreLab 進度、VAL Tracker 的最愛等，會與瀏覽器和手機上的一致。",
    },
    "アカウントを開く": {"ko": "계정 열기", "en-GB": "Open the account page", "zh-TW": "開啟帳號頁面"},
    "起動と終了": {"ko": "시작과 종료", "en-GB": "Starting and closing", "zh-TW": "啟動與關閉"},
    "× で閉じても通知領域で動き続ける（試合・変換・アップデートの通知が届く）": {
        "ko": "×로 닫아도 알림 영역에서 계속 실행(경기·변환·업데이트 알림을 받음)",
        "en-GB": "Keep running in the notification area after × (so match, conversion and update notices arrive)",
        "zh-TW": "按 × 關閉後仍在通知區域執行（可收到比賽、轉換與更新通知）",
    },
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
    "試合が見つかったらタスクバーを点滅": {
        "ko": "경기를 찾으면 작업 표시줄을 깜빡임",
        "en-GB": "Flash the taskbar when a match is found",
        "zh-TW": "找到比賽時閃爍工作列",
    },
    "試合が見つかったら音を鳴らす": {
        "ko": "경기를 찾으면 소리로 알림",
        "en-GB": "Play a sound when a match is found",
        "zh-TW": "找到比賽時播放音效",
    },
    "試合が見つかったら VAL Tracker のライブを開く": {
        "ko": "경기를 찾으면 VAL Tracker의 라이브를 열기",
        "en-GB": "Open VAL Tracker's Live page when a match is found",
        "zh-TW": "找到比賽時開啟 VAL Tracker 的即時頁面",
    },
    "通知をテスト": {"ko": "알림 테스트", "en-GB": "Test the notification", "zh-TW": "測試通知"},
    "新しいバージョンが出たとき": {
        "ko": "새 버전이 나왔을 때",
        "en-GB": "When a new version is out",
        "zh-TW": "有新版本時",
    },
    "サイトごとの設定": {"ko": "사이트별 설정", "en-GB": "Settings of each site", "zh-TW": "各網站的設定"},
    "API キーと Riot アカウント": {
        "ko": "API 키와 Riot 계정",
        "en-GB": "API key and Riot accounts",
        "zh-TW": "API 金鑰與 Riot 帳號",
    },
    "保存先と変換のしかた": {
        "ko": "저장 위치와 변환 방법",
        "en-GB": "Where files go and how they are converted",
        "zh-TW": "儲存位置與轉換方式",
    },
    "ウィンドウとキー": {"ko": "창과 단축키", "en-GB": "Windows and keys", "zh-TW": "視窗與快速鍵"},
    "サイトへ移る": {"ko": "사이트로 이동", "en-GB": "Go to a site", "zh-TW": "前往網站"},
    "新しいウィンドウ": {"ko": "새 창", "en-GB": "New window", "zh-TW": "新視窗"},
    "ミニウィンドウ": {"ko": "미니 창", "en-GB": "Mini window", "zh-TW": "迷你視窗"},
    "ミニウィンドウはいつも手前に出ますが、ゲームが前面の間はそのモニターから消えます（ほかのモニターなら残ります）。Ctrl を押しながらリンクを押すと、新しいウィンドウで開きます。": {
        "ko": "미니 창은 항상 위에 표시되지만, 게임이 앞에 있는 동안에는 그 모니터에서 사라집니다(다른 모니터라면 남습니다). Ctrl을 누른 채 링크를 누르면 새 창에서 열립니다.",
        "en-GB": "The mini window stays on top, but leaves the game's monitor while the game is in front (it stays on another monitor). Hold Ctrl and press a link to open it in a new window.",
        "zh-TW": "迷你視窗會一直在最上層，但遊戲在前景時會從該螢幕消失（在其他螢幕則保留）。按住 Ctrl 再按連結，即可在新視窗開啟。",
    },
    "ブックマーク": {"ko": "북마크", "en-GB": "Bookmarks", "zh-TW": "書籤"},
    "上のバーの ☆（Ctrl+D）で、開いているページを加えます。": {
        "ko": "위쪽 막대의 ☆(Ctrl+D)로 열려 있는 페이지를 추가합니다.",
        "en-GB": "The ☆ in the bar above (Ctrl+D) adds the page you are on.",
        "zh-TW": "按上方工具列的 ☆（Ctrl+D），加入目前開啟的頁面。",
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
    "アプリのフォルダー（アップデート）": {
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
    "{size} GB しか空いていません。動画の変換とアップデートには 1 GB 以上が必要です。": {
        "ko": "{size} GB밖에 남지 않았습니다. 동영상 변환과 업데이트에는 1 GB 이상이 필요합니다.",
        "en-GB": "Only {size} GB free. Video conversions and updates need at least 1 GB.",
        "zh-TW": "只剩 {size} GB。影片轉換與更新需要 1 GB 以上。",
    },
    "つながります": {"ko": "연결됩니다", "en-GB": "Connected", "zh-TW": "已連線"},
    "公開サイトにつながりません。NewsBridge とアップデートの確認が使えません。": {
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
    "問題なし": {"ko": "문제 없음", "en-GB": "No problem", "zh-TW": "沒有問題"},
    "注意": {"ko": "주의", "en-GB": "Note", "zh-TW": "注意"},
    "問題あり": {"ko": "문제 있음", "en-GB": "Problem", "zh-TW": "有問題"},
    "情報": {"ko": "정보", "en-GB": "Information", "zh-TW": "資訊"},
    "{n} 件の確認に問題があります（設定の「困ったとき」）": {
        "ko": "확인 {n}건에 문제가 있습니다(설정의 ‘문제가 있을 때’)",
        "en-GB": "{n} checks found a problem (Settings, “If something goes wrong”)",
        "zh-TW": "有 {n} 項檢查發現問題（設定的「遇到問題時」）",
    },
}


def say(lang: str, ja: str, **values) -> str:
    found = WORDS.get(ja, {}).get(lang, ja) if lang != "ja" else ja
    return found.format(**values) if values else found


#: 設定の歯車。
GEAR = (
    '<circle cx="12" cy="12" r="2.900"/>'
    '<path d="M10.4 5.2 L10.6 2.7 L13.4 2.7 L13.6 5.2 L15.7 6.0 L17.6 4.4 L19.6 6.4 L18.0 8.3 L18.8 10.4 L21.3 10.6 L21.3 13.4 L18.8 13.6 L18.0 15.7 L19.6 17.6 L17.6 19.6 L15.7 18.0 L13.6 18.8 L13.4 21.3 L10.6 21.3 L10.4 18.8 L8.3 18.0 L6.4 19.6 L4.4 17.6 L6.0 15.7 L5.2 13.6 L2.7 13.4 L2.7 10.6 L5.2 10.4 L6.0 8.3 L4.4 6.4 L6.4 4.4 L8.3 6.0Z"/>'
)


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


def outside_page(url) -> bool:
    """いつものブラウザーに渡してよいアドレスか（http と https だけ）。"""
    return (
        isinstance(url, str)
        and re.match(r"https?://[^/?#]", url) is not None
        and len(url) < 4096
        and not any(ord(c) <= 32 or c in '"<>\\^`' for c in url)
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
                "{size} GB しか空いていません。動画の変換とアップデートには 1 GB 以上が必要です。",
                size=size,
            )
    if app_home is not None:
        if _writable(app_home):
            item("app", "アプリのフォルダー（アップデート）", "ok", "書き込めます")
        else:
            item(
                "app",
                "アプリのフォルダー（アップデート）",
                "bad",
                "書き込めません。アプリをほかのフォルダーに移してください（ドキュメントなど）。",
            )
    if reach(site):
        item("internet", "インターネット", "ok", "つながります")
    else:
        item(
            "internet",
            "インターネット",
            "warn",
            "公開サイトにつながりません。NewsBridge とアップデートの確認が使えません。",
        )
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
        #: 更新して開き直した直後の起動か（valtracker/update.py が新しいアプリに渡す印）: 閉じるまで「更新しました」。
        self.updated = "--updated" in sys.argv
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

    def _config(self, name: str):
        """VAL Tracker の app.config（ウィンドウのシェルが入れる: 更新、起動、通知）。無ければ None。"""
        return (getattr(self.val, "config", None) or {}).get(name)

    def _build(self) -> str:
        return str((self._config("VAL_BUILD") or {}).get("commit", ""))[:12]

    # --- 更新 ---------------------------------------------------------------

    def update(self, lang: str, do: str = "") -> dict:
        """アプリの更新の今（設定ページとバー）。``do``: "look" は今サイトに聞く、"start" は更新を始める、"force" は
        試合中でも。``state``: new（新しい版がある）、busy（取得・入れ替え中）、done（更新して開き直した）、
        ""（ほか）。``said`` は今の状態の文、``button`` は押せる更新ボタンの文（無ければ ""）。"""
        updater = self._config("VAL_UPDATER")
        built = self._config("VAL_BUILD") or {}
        problem = ""
        if do and updater is None:
            raise ValueError("update")
        if do == "look":
            try:
                found = updater.look()
            except Exception:  # valtracker.update.UpdateError（network）
                problem = say(lang, "確かめられませんでした。インターネットの接続を確かめて、もう一度押してください。")
            else:
                if found and not found.get("ready"):
                    problem = say(lang, "新しいバージョンを準備中です。数分後にもう一度確認してください。")
        elif do in ("start", "force"):
            updater.press(force=do == "force")
        elif do:
            raise ValueError("update")
        now = self._updating(lang)
        found = self._config("VAL_UPDATE")
        looked = self._config("VAL_UPDATE_LOOKED") or 0
        state, said = "", ""
        if now["busy"]:
            state = "busy"
        elif found or now["state"] == "ready":
            state = "new"
        elif self.updated:
            state = "done"
        if now["words"]:
            said = now["words"]
        elif problem:
            said = problem
        elif found:
            said = say(lang, "新しいバージョンがあります（{date}）。", date=found.get("date") or "")
        elif looked:
            said = say(lang, "最新です。")
        elif updater is not None:
            said = say(lang, "最新かどうかは、まだ確かめていません。")
        return {
            "state": state,
            "said": said,
            "failed": now["failed"] or bool(problem),
            "version": f"{built.get('date', '')} · {str(built.get('commit', ''))[:7]}"
            if built
            else say(lang, "ソースから実行中"),
            "looked": looked,
            "canlook": updater is not None and bool(built),
            "button": now["button"] if now["possible"] and state == "new" else "",
            "force": now["force"],
            "percent": now["percent"],
            # 自分を入れ替えられないとき（ソースから、書けないフォルダー）: 配っている所
            "page": found.get("url") or "" if found and (not now["possible"] or now["failed"]) else "",
            "notes": [
                {"kind": line.get("kind"), "text": line["texts"].get(lang) or line["texts"].get("ja")}
                for line in (found or {}).get("notes") or []
                if isinstance(line, dict) and isinstance(line.get("texts"), dict)
            ],
        }

    def _updating(self, lang: str) -> dict:
        """入れ替えの進み具合（valtracker/owner.py の update_state を、ページの言語で）。"""
        idle = {"possible": False, "state": "idle", "busy": False, "words": "", "failed": False, "button": ""}
        idle |= {"force": "", "percent": 0}
        updater = self._config("VAL_UPDATER")
        if updater is None or not hasattr(self.val, "app_context"):
            return idle
        from flask import g
        from valtracker.owner import update_state

        with self.val.app_context():
            g.lang = lang
            now = idle | update_state()
        moved = updater.state()
        if moved.get("total"):
            now["percent"] = round(100 * moved["done"] / moved["total"])
        return now

    def bar(self, lang: str) -> dict:
        """バーのボタンの今: 更新（いつも同じ場所にあり、文と色だけ変わる）、設定の印、ブックマーク。"""
        update = self.update(lang)
        label = {
            "new": say(lang, "アップデートあり"),
            "busy": say(lang, "アップデート中") + (f" {update['percent']}%" if update["percent"] else ""),
            "done": say(lang, "アップデート済み"),
        }.get(update["state"], say(lang, "アップデート"))
        problems = self.problems()
        return {
            "update": {
                "state": {"new": "ready", "done": ""}.get(update["state"], update["state"]),
                "label": label,
                "said": update["said"],
            },
            "problems": problems,
            "problems_said": say(lang, "{n} 件の確認に問題があります（設定の「困ったとき」）", n=problems)
            if problems
            else "",
            "bookmarks": self.store.bookmarks(),
            "lang": lang,  # 枠の中で言語を変えたら、バーも読み直す
        }

    # --- ウィンドウ -----------------------------------------------------------

    #: VAL Tracker の設定に入っている、アプリの選択（valtracker/pc.py の DEFAULTS）。
    PC = ("alert_flash", "alert_sound", "close_to_tray")

    def pc(self) -> dict | None:
        store = self._config("VAL_SETTINGS")
        if store is None:
            return None
        from valtracker import pc

        return pc.chosen(store)

    def look(self, dark: bool) -> None:
        """ウィンドウのタイトルバーをページの明暗に（ヘッダーのボタンや設定で変えたとき、すぐに）。バーが動き出した
        ときにも来る（desktop.yml がこの行を見る）。"""
        print(f"Hangar: the bar says {'dark' if dark else 'light'}", flush=True)
        paint, handle = getattr(self.shell, "title_bar", None), getattr(self.shell, "window_handle", None)
        if paint is None or handle is None:
            return
        for window in [*getattr(self.shell, "WINDOW", []), *getattr(self.shell, "OTHERS", [])]:
            paint(handle(window), dark)

    @staticmethod
    def browse(url: str) -> bool:
        """いつものブラウザーで開く。"""
        import webbrowser

        try:
            return bool(webbrowser.open(url))
        except Exception:  # ブラウザーが決まっていない PC など
            return False

    # --- 答える -------------------------------------------------------------

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "") or "/"
        method = environ.get("REQUEST_METHOD", "GET")
        lang = i18n.chosen(environ)
        if environ.get("HTTP_SEC_FETCH_SITE", "") == "cross-site":
            return self._send(start_response, "403 Forbidden", b"Forbidden", "text/plain")
        asked = i18n.asked(environ)
        if asked:  # 設定の「言語」: どのサイトとも同じ cookie
            here = environ.get("SCRIPT_NAME", "") + path
            cookie = i18n.set_cookie(asked[0], False)
            return web.redirect(start_response, here, dict(environ, QUERY_STRING=""), [cookie])
        try:
            if method == "GET" and path == "/":
                return self._html(start_response, self.page(lang))
            if method == "GET" and path == "/mini":
                return self._html(start_response, self.mini(lang))
            if method == "GET" and path == "/api/state":
                return self._json(start_response, self.state(lang))
            if method == "GET" and path == "/api/bar":
                return self._json(start_response, self.bar(lang))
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
        elif what == "update":
            return self._json(start_response, {"update": self.update(lang, str(body.get("do") or ""))})
        elif what == "pc":
            store = self._config("VAL_SETTINGS")
            values = {key: value for key, value in body.items() if key in self.PC and isinstance(value, bool)}
            if store is None or not values:
                raise ValueError("pc")
            store.save(**values)
        elif what == "alert":
            alert = self._config("VAL_ALERT")
            if alert is None:
                raise ValueError("alert")
            alert("found", always=True)
        elif what == "folder":
            opened = self._config("VAL_OPEN")
            if opened is None:
                raise ValueError("folder")
            opened(str(self.folder))
        elif what == "look":
            if not isinstance(body.get("dark"), bool):
                raise ValueError("look")
            self.look(body["dark"])
            return self._json(start_response, {})
        elif what == "outside":
            url = body.get("url")
            if not outside_page(url):
                raise ValueError("url")
            if not self.browse(url):
                return self._json(start_response, {"error": "nobrowser"}, "409 Conflict")
            return self._json(start_response, {})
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
            "update": self.update(lang),
            "pc": self.pc(),
            "folder": self._config("VAL_OPEN") is not None,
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
                "looking": "確かめています…",
                "looked": "確認した時刻: {time}",
                "copied": "コピーしました",
                "saved": "保存しました",
                "none": "まだありません。",
                "remove": "外す",
                "notbackup": "このファイルは Hangar のバックアップではありません。",
                "playing": "試合中",
                "idle": "ゲームの外",
                "converting": "変換中 {running} · 待ち {waiting}",
                "startup": "前回の起動: ページまで {serving} 秒、ウィンドウまで {window} 秒",
                "ok": "問題なし",
                "warn": "注意",
                "bad": "問題あり",
                "info": "情報",
            }.items()
        }
        return (
            f'<!doctype html><html lang="{lang}" data-page="{kind}"{" data-bare" if kind == "mini" else ""}><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{escape(title)}</title>"
            '<link rel="stylesheet" href="/hangar/settings.css">'
            f"<script>{pages.THEME_SCRIPT}</script>"
            f'<script type="application/json" id="hangar-words">{escape(json.dumps(words, ensure_ascii=False), quote=False)}</script>'
            '<script src="/hangar/settings.js" defer></script></head>'
            f"<body>{body}</body></html>"
        ).encode()

    #: 設定ページの項目（見出し、id）: 目次と、バーの Ctrl+K の一覧。
    PARTS = (
        ("アップデート", "update"),
        ("見た目と言語", "look"),
        ("起動と終了", "start"),
        ("通知", "notify"),
        ("アカウント", "account"),
        ("サイトごとの設定", "sites"),
        ("ブックマーク", "bookmarks"),
        ("ウィンドウとキー", "windows"),
        ("設定のバックアップ", "backup"),
        ("困ったとき", "report"),
    )

    def page(self, lang: str) -> bytes:
        t = lambda ja: escape(say(lang, ja))  # noqa: E731
        box = lambda kind, key, ja: f'<li><label><input type="checkbox" data-{kind}="{key}"> {t(ja)}</label></li>'  # noqa: E731
        check = lambda key, ja: box("pref", key, ja)  # noqa: E731
        head = {part: f'<section id="{part}"><h2>{t(ja)}</h2>' for ja, part in self.PARTS}
        contents = "".join(f'<li><a href="#{part}">{t(ja)}</a></li>' for ja, part in self.PARTS)
        kbd = lambda keys: " ".join(f"<kbd>{key}</kbd>" for key in keys.split())  # noqa: E731
        keys = "".join(
            f"<dt>{kbd(names)}</dt><dd>{t(ja)}</dd>"
            for names, ja in (
                ("Alt ←", "戻る"),
                ("Alt →", "進む"),
                ("F5", "再読み込み"),
                ("Alt 1–5", "サイトへ移る"),
                ("Ctrl K", "全サイトを検索"),
                ("Ctrl F", "ページ内を探す"),
                ("Ctrl P", "印刷"),
                ("Ctrl D", "このページをブックマーク"),
                ("Ctrl ,", "設定"),
                ("Ctrl ＋ －", "文字の大きさ"),
                ("Ctrl N", "新しいウィンドウ"),
                ("Ctrl Shift M", "ミニウィンドウ"),
            )
        )
        languages = "".join(
            f'<a href="/hangar/?lang={code}#look" lang="{code}" hreflang="{code}"{" aria-current=true" if code == lang else ""}>{escape(name)}</a>'
            for code, name in i18n.NAMES.items()
        )
        themes = "".join(
            f'<button type="button" data-theme-to="{to}" aria-pressed="false">{t(ja)}</button>'
            for to, ja in (("auto", "自動"), ("light", "オフ"), ("dark", "オン"))
        )
        body = f"""<div class="sheet">
<nav class="contents" aria-label="{t("設定")}"><ul>{contents}</ul></nav>
<main class="wrap">
<h1>{t("設定")}</h1>
{head["update"]}
<div class="now"><p>{t("今のバージョン")} <b id="version">…</b></p>
<p id="update-said" role="status"></p>
<progress id="update-bar" max="100" hidden></progress>
<p class="buttons"><button type="button" class="button" id="update-start" data-do="update" hidden>{t("いますぐ更新")}</button>
<button type="button" class="button quiet" id="update-force" data-do="force" data-ask="{t("試合中です。更新のあいだアプリが一時的に閉じます（ゲームには影響しません）。続けますか？")}" hidden>{t("それでも更新する")}</button>
<button type="button" class="button quiet" id="update-look" data-do="look">{t("アップデートを確認")}</button>
<a class="more" id="update-page" href="/app" hidden>{t("ダウンロードページを開く")} ›</a></p>
<p class="hint" id="update-how" hidden>{t("1 分ほどで終わり、アプリが開き直します。設定は引き継がれます。")}</p>
<p class="hint" id="update-when"></p></div>
<div id="update-notes" hidden><h3>{t("変わったこと")}</h3><ul class="notes"></ul></div>
<p class="hint">{t("起動の 1 分後と、そのあと 6 時間ごとに自動でも確かめます。新しいバージョンがあると、右上の「アップデート」が「アップデートあり」に変わります。")}</p>
<p><a class="more" href="/changes">{t("すべてのリリースノート")} ›</a></p></section>
{head["look"]}
<div class="rows"><div><span>{t("ダークモード")}</span><span class="seg" role="group" aria-label="{t("ダークモード")}">{themes}</span></div>
<div><span>{t("文字の大きさ")}</span><span class="seg" role="group" aria-label="{t("文字の大きさ")}"><button type="button" data-zoom="-1" aria-label="－">－</button><button type="button" data-zoom="0" id="zoom-now">100%</button><button type="button" data-zoom="1" aria-label="＋">＋</button></span></div>
<div><span>{t("言語")}</span><span class="seg" role="group" aria-label="{t("言語")}">{languages}</span></div></div>
<p class="hint">{t("どのサイトにも効きます。文字の大きさは Ctrl と ＋・－ でも変えられます。")}</p></section>
{head["start"]}
<ul class="list"><li id="autostart-row"><label><input type="checkbox" id="autostart"> {t("Windows の起動時に開く（タスクバーに最小化）")}</label></li>
{box("pc", "close_to_tray", "× で閉じても通知領域で動き続ける（試合・変換・アップデートの通知が届く）")}</ul>
<p class="hint" id="startup"></p></section>
{head["notify"]}
<p class="hint">{t("ほかのアプリにいる間だけ出ます。ゲームが前面の間は出ません。")}</p>
<ul class="list">{check("notify_match", "試合が見つかったとき（VAL Tracker）")}
{box("pc", "alert_flash", "試合が見つかったらタスクバーを点滅")}{box("pc", "alert_sound", "試合が見つかったら音を鳴らす")}
{box("local", "val.live.switch", "試合が見つかったら VAL Tracker のライブを開く")}
{check("notify_shop", "ほしいスキンがストアに出たとき（VAL Tracker）")}{check("notify_y2", "変換が終わったとき（Y2 Converter）")}{check("notify_update", "新しいバージョンが出たとき")}</ul>
<p><button type="button" class="button quiet" data-do="alert">{t("通知をテスト")}</button></p></section>
{head["account"]}
<p>{t("ログインすると、保存した記事、CoreLab の進捗、VAL Tracker のお気に入りなどが、ブラウザやスマホと同じになります。")}</p>
<p class="buttons"><a class="button quiet" href="/account">{t("アカウントを開く")}</a></p></section>
{head["sites"]}
<ul class="list links"><li><a href="/val/settings"><b>VAL Tracker</b> {t("API キーと Riot アカウント")}</a></li>
<li><a href="/y2/#prefs"><b>Y2 Converter</b> {t("保存先と変換のしかた")}</a></li></ul></section>
{head["bookmarks"]}
<p class="hint">{t("上のバーの ☆（Ctrl+D）で、開いているページを加えます。")}</p>
<ul class="list" id="bookmark-list"></ul></section>
{head["windows"]}
<p class="buttons"><button type="button" class="button quiet" data-do="window">{t("新しいウィンドウ")}</button>
<button type="button" class="button quiet" data-do="mini">{t("ミニウィンドウ")}</button></p>
<p class="hint">{t("ミニウィンドウはいつも手前に出ますが、ゲームが前面の間はそのモニターから消えます（ほかのモニターなら残ります）。Ctrl を押しながらリンクを押すと、新しいウィンドウで開きます。")}</p>
<dl class="keys">{keys}</dl></section>
{head["backup"]}
<p>{t("設定・アカウント・一覧（ブックマーク、Y2 の保存先と見回り、作ったもの）を 1 つのファイルにします。API キーも入るので、人に渡さないでください。")}</p>
<p class="buttons"><a class="button quiet" href="/hangar/api/backup" download>{t("バックアップを保存")}</a>
<label class="button quiet file">{t("バックアップから戻す")} <input type="file" id="restore" accept=".json,application/json"></label>
<span class="hint" role="status" id="backup-note"></span></p></section>
{head["report"]}
<h3>{t("この PC の確認")}</h3>
<p class="hint" id="checkup-when">{t("初めて起動したときに自動で確かめました。")}</p>
<ul class="checks" id="checkup-list"></ul>
<p class="buttons"><button type="button" class="button quiet" data-do="checkup">{t("もう一度確かめる")}</button>
<button type="button" class="button quiet" data-do="folder" id="folder">{t("データのフォルダーを開く")}</button></p>
<p>{t("確認の結果とアプリのログを 1 つの文にします。名前・フォルダーの場所・ID は消してあります。")}</p>
<p class="buttons"><button type="button" class="button quiet" data-do="copy">{t("レポートをコピー")}</button>
<a class="button quiet" href="/hangar/api/report?save=1" download>{t("レポートを保存")}</a> <span class="hint" role="status" id="report-note"></span></p></section>
</main></div>"""
        return self._frame(lang, say(lang, "設定"), body)

    #: 右クリックのメニューとページ内検索（shell/page.js）の文。
    PAGE_WORDS = {
        "back": "戻る",
        "reload": "再読み込み",
        "link": "リンクをコピー",
        "browser": "ブラウザーで開く",
        "lookup": "ページ内を探す",
        "print": "印刷",
        "newwindow": "新しいウィンドウで開く",
        "copylink": "リンクをコピー",
        "cut": "切り取り",
        "copy": "コピー",
        "paste": "貼り付け",
        "all": "すべて選択",
        "search": "全サイトで検索",
        "onlyhere": "このページは Hangar の中だけにあります。",
        "linked": "リンクをコピーしました",
        "copied": "コピーしました",
        "nocopy": "コピーできませんでした",
        "nopaste": "貼り付けられませんでした。Ctrl+V を使ってください。",
        "nothing": "見つかりません。",
    }
    #: バーの「…」: 名前（shell/page.js の run）、文、キー。
    PAGE_MENU = (
        ("link", "リンクをコピー", ""),
        ("browser", "ブラウザーで開く", ""),
        ("window", "新しいウィンドウで開く", "Ctrl+N"),
        ("lookup", "ページ内を探す", "Ctrl+F"),
        ("print", "印刷", "Ctrl+P"),
    )
    #: バーの下の枠に出せるのはこのアプリのページだけ。
    POLICY = (
        f"default-src 'none'; script-src 'self' {pages.THEME_HASH}; style-src 'self'; img-src 'self'; "
        "connect-src 'self'; frame-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )

    def frame(self, environ, start_response):
        """ウィンドウが開くページ: バーと、その下のサイトのページの枠（shell/bar.js が開いたアドレスを枠に出す）。"""
        from homepage.desktop import SHELL_SITES, UPDATE_PAGE

        lang = i18n.chosen(environ)
        t = lambda ja: escape(say(lang, ja))  # noqa: E731
        icon = lambda path: f'<svg viewBox="0 0 24 24" aria-hidden="true">{path}</svg>'  # noqa: E731
        named = [(path, name or say(lang, "サイト一覧")) for path, name in SHELL_SITES]
        sites = "".join(
            f'<a href="{path}" title="{escape(name)} (Alt+{n})">{escape(name)}</a>'
            for n, (path, name) in enumerate(named, 1)
        )
        places = "".join(
            f'<a href="{path}"><span>{escape(name)}</span><kbd>Alt+{n}</kbd></a>'
            for n, (path, name) in enumerate(named, 1)
        )
        menu = "".join(
            f'<button type="button" data-do="{do}"><span>{t(ja)}</span>{f"<kbd>{key}</kbd>" if key else ""}</button>'
            for do, ja, key in self.PAGE_MENU
        )
        now = self.bar(lang)
        words = {
            "settings": say(lang, "設定"),
            "mark": say(lang, "このページをブックマーク"),
            "unmark": say(lang, "このページをブックマークから外す"),
            "marked": say(lang, "ブックマークしました"),
            "unmarked": say(lang, "ブックマークから外しました"),
            "outside": say(lang, "ブラウザーで開きました"),
            "zoom": say(lang, "文字の大きさ {n}%"),
            "everywhere": say(lang, "「{q}」を全サイトで検索"),
            "openin": say(lang, "「{q}」を {site} で開く"),
            "recent": say(lang, "最近見たもの"),
            "site": self.site,  # ほかの人に渡すリンクの行き先
            **{key: say(lang, ja) for key, ja in self.PAGE_WORDS.items()},
            "parts": [[say(lang, ja), part] for ja, part in self.PARTS],
        }
        body = f"""<!doctype html><html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Hangar</title>
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/hangar/bar.css"><script>{pages.THEME_SCRIPT}</script>
<script type="application/json" id="bar-words">{escape(json.dumps(words, ensure_ascii=False), quote=False)}</script>
<script src="/hangar/bar.js" defer></script><script src="/hangar/page.js" defer></script></head><body>
<header class="bar" aria-label="{t("Hangar のバー")}">
<button type="button" class="icon" id="back" title="{t("戻る")} (Alt+←)" aria-label="{t("戻る")}" disabled>{icon('<path d="M19 12H5M11 5.5 4.500 12l6.500 6.500"/>')}</button>
<button type="button" class="icon" id="forward" title="{t("進む")} (Alt+→)" aria-label="{t("進む")}" disabled>{icon('<path d="M5 12h14M13 5.500l6.500 6.500-6.500 6.500"/>')}</button>
<button type="button" class="icon" id="reload" title="{t("再読み込み")} (F5)" aria-label="{t("再読み込み")}">{icon('<path d="M19.500 12a7.500 7.500 0 1 1-2.200-5.300M19.500 4.500v4.200h-4.200"/>')}</button>
<nav class="sites" aria-label="{t("サイトを切り替える")}">{sites}</nav>
<button type="button" class="switch" title="{t("サイトを切り替える")}" aria-controls="places" aria-expanded="false"><span id="switch-name">Hangar</span>{icon('<path d="m6 9.500 6 6 6-6"/>')}</button>
<div class="own">
<button type="button" class="icon" id="search" title="{t("全サイトを検索")} (Ctrl+K)" aria-label="{t("全サイトを検索")}">{icon('<circle cx="10.500" cy="10.500" r="6.500"/><path d="m15.500 15.500 5 5"/>')}</button>
<button type="button" class="icon" id="marks" title="{t("ブックマーク")}" aria-label="{t("ブックマーク")}" aria-controls="marks-menu" aria-expanded="false">{icon('<path d="m12 3.500 2.600 5.400 5.900.8-4.300 4.100 1 5.900-5.200-2.800-5.200 2.800 1-5.900-4.300-4.100 5.900-.8z"/>')}</button>
<button type="button" class="icon" id="page" title="{t("このページ")}" aria-label="{t("このページ")}" aria-controls="page-menu" aria-expanded="false">{icon('<path d="M5 12h.01M12 12h.01M19 12h.01" stroke-width="3"/>')}</button>
<a href="{UPDATE_PAGE}" id="update" data-state="{now["update"]["state"]}" title="{escape(now["update"]["said"])}">{icon('<path d="M12 4v11M7 10.500l5 5 5-5M5 20h14"/>')}<span id="update-name">{escape(now["update"]["label"])}</span></a>
<a href="/hangar/" id="settings" title="{t("設定")} (Ctrl+,)">{icon(GEAR)}<span>{t("設定")}</span></a>
</div></header>
<div class="menus">
<nav class="menu" id="places" aria-label="{t("サイトを切り替える")}" hidden>{places}</nav>
<div class="menu" id="marks-menu" hidden><button type="button" id="mark-this">{t("このページをブックマーク")}</button><hr>
<div id="mark-list"></div><p id="mark-none">{t("まだありません。")}</p></div>
<div class="menu" id="page-menu" hidden>{menu}</div>
<div class="menu" id="context" role="menu" aria-label="{t("このページ")}" hidden></div>
</div>
<form class="lookup" id="lookup" hidden><input type="text" id="lookup-text" autocomplete="off" spellcheck="false" placeholder="{t("ページ内を探す")}" aria-label="{t("ページ内を探す")}"><output id="lookup-count" for="lookup-text"></output>
<button type="button" id="lookup-back" title="{t("前へ")} (Shift+Enter)" aria-label="{t("前へ")}">{icon('<path d="m6 14.500 6-6 6 6"/>')}</button><button type="button" id="lookup-next" title="{t("次へ")} (Enter)" aria-label="{t("次へ")}">{icon('<path d="m6 9.500 6 6 6-6"/>')}</button><button type="button" id="lookup-close" title="{t("閉じる")} (Esc)" aria-label="{t("閉じる")}">{icon('<path d="m6.500 6.500 11 11M17.500 6.500l-11 11"/>')}</button></form>
<iframe id="site" name="site" title="Hangar"></iframe>
<div id="note" role="status" hidden></div>
<dialog class="find" id="find" aria-label="{t("サイト・記事・プレイヤー・設定を探す")}"><input type="search" placeholder="{t("サイト・記事・プレイヤー・設定を探す")}" aria-label="{t("サイト・記事・プレイヤー・設定を探す")}">
<div class="menu" id="find-list"></div><p class="menu" id="find-none" hidden>{t("見つかりません。")}</p></dialog>
</body></html>""".encode()
        headers = [
            ("Content-Type", "text/html; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
            ("Vary", "Sec-Fetch-Dest"),
            ("X-Content-Type-Options", "nosniff"),
            ("Content-Security-Policy", self.POLICY),
        ]
        start_response("200 OK", headers)
        return [body]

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
