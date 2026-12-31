"""The languages of this PC's sites: one choice for all of them.

A visitor picks a language with ``?lang=<code>`` on any address (the portal answers with a cookie
and the same address without it) or with a site's own menu; the ``lang`` cookie is for the whole
host, so the portal, News Site and CoreLab all show the same language. Without a choice the
browser's languages decide (Accept-Language), and Japanese when it sends none.

Texts are written in Japanese and looked up here by that Japanese (``text(lang, "サイト一覧")``);
a text without a translation is shown in Japanese.
"""

from __future__ import annotations

import html
import re
from datetime import datetime
from http.cookies import SimpleCookie
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit

from homepage import web

LANGS = ("ja", "ko", "en-GB", "zh-TW")
DEFAULT = "ja"
#: Each language in its own words (the menu).
NAMES = {"ja": "日本語", "ko": "한국어", "en-GB": "English", "zh-TW": "中文"}
#: og:locale
LOCALES = {"ja": "ja_JP", "ko": "ko_KR", "en-GB": "en_GB", "zh-TW": "zh_TW"}
COOKIE = "lang"
COOKIE_SECONDS = 365 * 24 * 3600

TEXTS = {
    "サイト一覧": {"ko": "사이트 목록", "en-GB": "All sites", "zh-TW": "網站列表"},
    "サイト一覧へ戻る": {"ko": "사이트 목록으로 돌아가기", "en-GB": "Back to all sites", "zh-TW": "回到網站列表"},
    "言語": {"ko": "언어", "en-GB": "Language", "zh-TW": "語言"},
    "ダークモード {state}": {"ko": "다크 모드 {state}", "en-GB": "Dark mode: {state}", "zh-TW": "深色模式：{state}"},
    "ダークモード: 自動 → オフ → オン": {
        "ko": "다크 모드: 자동 → 끔 → 켬",
        "en-GB": "Dark mode: auto → off → on",
        "zh-TW": "深色模式：自動 → 關 → 開",
    },
    "自動": {"ko": "자동", "en-GB": "auto", "zh-TW": "自動"},
    "オフ": {"ko": "끔", "en-GB": "off", "zh-TW": "關"},
    "オン": {"ko": "켬", "en-GB": "on", "zh-TW": "開"},
    "特徴": {"ko": "특징", "en-GB": "Features", "zh-TW": "特色"},
    "最近の変更": {"ko": "최근 변경", "en-GB": "Recent changes", "zh-TW": "最近的更動"},
    "新着": {"ko": "새 소식", "en-GB": "Latest", "zh-TW": "最新"},
    "{name} を開く": {"ko": "{name} 열기", "en-GB": "Open {name}", "zh-TW": "開啟 {name}"},
    "非公開（持ち主だけ）": {
        "ko": "비공개 (소유자만)",
        "en-GB": "Private (owner only)",
        "zh-TW": "未公開（僅限擁有者）",
    },
    "検索": {"ko": "검색", "en-GB": "Search", "zh-TW": "搜尋"},
    "{name} の中を検索": {"ko": "{name}에서 검색", "en-GB": "Search {name}", "zh-TW": "在 {name} 中搜尋"},
    "よく使うページ": {"ko": "자주 쓰는 페이지", "en-GB": "Popular pages", "zh-TW": "常用頁面"},
    "サイトへ移動": {"ko": "사이트로 이동", "en-GB": "Go to a site", "zh-TW": "前往網站"},
    # 初めての案内（homepage/common/common.js の tour。文は /_common/sites.json で渡す）
    "言語とダークモード": {
        "ko": "언어와 다크 모드",
        "en-GB": "Language and dark mode",
        "zh-TW": "語言與深色模式",
    },
    "右上で日本語・한국어・English・中文と、ダークモードを切り替えられます。選んだものは全サイトで同じです。": {
        "ko": "오른쪽 위에서 日本語·한국어·English·中文과 다크 모드를 바꿀 수 있습니다. 고른 설정은 모든 사이트에 같이 적용됩니다.",
        "en-GB": "Switch between 日本語, 한국어, English and 中文, and turn dark mode on or off, at the top right. Your choice applies on every site.",
        "zh-TW": "在右上角可以切換日本語、한국어、English、中文，以及深色模式。選好的設定在所有網站都相同。",
    },
    "虫眼鏡か Ctrl+K で、全サイトの記事・コマンド・ページをまとめて探せます。最近見たものにも戻れます。文字の大きさや通知は設定ページで変えられます。": {
        "ko": "돋보기나 Ctrl+K로 모든 사이트의 기사, 명령어, 페이지를 한 번에 찾을 수 있습니다. 최근 본 항목으로도 돌아갈 수 있습니다. 글자 크기와 알림은 설정 페이지에서 바꿀 수 있습니다.",
        "en-GB": "The magnifier, or Ctrl+K, searches the articles, commands and pages of every site at once, and takes you back to what you viewed recently. Text size and notifications are on the settings page.",
        "zh-TW": "按放大鏡或 Ctrl+K，就能一次搜尋所有網站的文章、指令和頁面，也能回到最近看過的內容。文字大小和通知可以在設定頁面調整。",
    },
    # 全サイト横断の検索（homepage/find.py）
    "全サイトを検索": {"ko": "모든 사이트 검색", "en-GB": "Search all sites", "zh-TW": "搜尋所有網站"},
    "記事・コマンド・Riot ID など": {
        "ko": "기사, 명령어, Riot ID 등",
        "en-GB": "Articles, commands, Riot IDs",
        "zh-TW": "文章、指令、Riot ID 等",
    },
    "「{q}」の検索結果": {
        "ko": "\u201c{q}\u201d 검색 결과",
        "en-GB": "Results for \u2018{q}\u2019",
        "zh-TW": "「{q}」的搜尋結果",
    },
    "{site} で開く": {"ko": "{site}에서 열기", "en-GB": "Open in {site}", "zh-TW": "在 {site} 開啟"},
    "{site} でもっと探す": {"ko": "{site}에서 더 찾기", "en-GB": "More in {site}", "zh-TW": "在 {site} 找更多"},
    "{site} で検索": {"ko": "{site}에서 검색", "en-GB": "Search {site}", "zh-TW": "在 {site} 搜尋"},
    "ページ": {"ko": "페이지", "en-GB": "Pages", "zh-TW": "頁面"},
    "見つかりません": {"ko": "찾지 못했습니다", "en-GB": "Nothing found", "zh-TW": "找不到結果"},
    "別の言葉か、短い言葉でも試してください。": {
        "ko": "다른 말이나 더 짧은 말로도 찾아보세요.",
        "en-GB": "Try another word, or a shorter one.",
        "zh-TW": "請試試其他字詞或較短的字詞。",
    },
    "ほかのサイト": {"ko": "다른 사이트", "en-GB": "Other sites", "zh-TW": "其他網站"},
    "サイトごとに検索": {"ko": "사이트별로 검색", "en-GB": "Search one site", "zh-TW": "在各網站搜尋"},
    "入れられるもの": {"ko": "넣을 수 있는 것", "en-GB": "What you can enter", "zh-TW": "可以輸入的內容"},
    "エラー {status}": {"ko": "오류 {status}", "en-GB": "Error {status}", "zh-TW": "錯誤 {status}"},
    "問題が起きました": {"ko": "문제가 생겼습니다", "en-GB": "Something went wrong", "zh-TW": "發生問題"},
    "このページを表示する途中で、サーバー側に問題が起きました。少し待ってから、もう一度開いてください。": {
        "ko": "이 페이지를 표시하는 중에 서버 쪽에서 문제가 생겼습니다. 잠시 후 다시 열어 주세요.",
        "en-GB": "Something went wrong on our side while showing this page. Please wait a moment and try again.",
        "zh-TW": "顯示這個頁面時，伺服器端發生了問題。請稍候再重新開啟。",
    },
    "ただいま再起動中です": {"ko": "지금 다시 시작하는 중입니다", "en-GB": "Restarting", "zh-TW": "正在重新啟動"},
    "数十秒で戻ります。少し待ってから、もう一度開いてください。": {
        "ko": "수십 초 안에 돌아옵니다. 잠시 후 다시 열어 주세요.",
        "en-GB": "It will be back in under a minute. Please wait a moment and try again.",
        "zh-TW": "幾十秒內就會恢復。請稍候再重新開啟。",
    },
    "ページが見つかりません": {"ko": "페이지를 찾을 수 없습니다", "en-GB": "Page not found", "zh-TW": "找不到這個頁面"},
    "アドレスが変わったか、なくなった可能性があります。": {
        "ko": "주소가 바뀌었거나 페이지가 없어졌을 수 있습니다.",
        "en-GB": "The address may have changed, or the page may no longer exist.",
        "zh-TW": "網址可能已變更，或頁面已不存在。",
    },
    "{name} のトップへ": {"ko": "{name} 첫 화면으로", "en-GB": "{name} home", "zh-TW": "前往 {name} 首頁"},
    # 持ち主向けの欄（一覧の下、訪問者には出ない）
    "持ち主向け": {"ko": "소유자용", "en-GB": "For the owner", "zh-TW": "擁有者專用"},
    "持ち主のページ（全サイトの状態・利用者・操作履歴）": {
        "ko": "소유자 페이지(모든 사이트의 상태·사용자·작업 기록)",
        "en-GB": "Owner’s page (every site’s state, users, activity log)",
        "zh-TW": "擁有者頁面（所有網站的狀態、使用者、操作紀錄）",
    },
    "サイトを足すには sites.toml に [[site]] を1つ書き足します（VM へは master に push して約 1 分）。": {
        "ko": "사이트를 추가하려면 sites.toml에 [[site]]를 하나 덧붙입니다 (VM에는 master에 push하면 약 1분).",
        "en-GB": "To add a site, add one [[site]] to sites.toml (on the VM: push to master, about a minute).",
        "zh-TW": "要新增網站，請在 sites.toml 加上一個 [[site]]（VM 上：推送到 master 後約 1 分鐘）。",
    },
    "この欄は訪問者には表示されません。": {
        "ko": "이 칸은 방문자에게는 보이지 않습니다.",
        "en-GB": "Visitors never see this box.",
        "zh-TW": "訪客看不到這個欄位。",
    },
    "動いている版": {"ko": "실행 중인 버전", "en-GB": "Running versions", "zh-TW": "執行中的版本"},
    "起動 {when}": {"ko": "시작 {when}", "en-GB": "Started {when}", "zh-TW": "啟動於 {when}"},
    "新しいコードで再起動待ち": {
        "ko": "새 코드로 재시작 대기 중",
        "en-GB": "Restart into new code pending",
        "zh-TW": "等待以新程式碼重新啟動",
    },
    "負荷 {load}": {"ko": "부하 {load}", "en-GB": "Load {load}", "zh-TW": "負載 {load}"},
    "メモリ {used} / {total}": {
        "ko": "메모리 {used} / {total}",
        "en-GB": "Memory {used} / {total}",
        "zh-TW": "記憶體 {used} / {total}",
    },
    "スワップ {used} / {total}": {
        "ko": "스왑 {used} / {total}",
        "en-GB": "Swap {used} / {total}",
        "zh-TW": "交換空間 {used} / {total}",
    },
    "このサーバー {size}": {"ko": "이 서버 {size}", "en-GB": "This server {size}", "zh-TW": "本伺服器 {size}"},
    "ディスクの空き {size}": {"ko": "디스크 여유 {size}", "en-GB": "Disk free {size}", "zh-TW": "磁碟剩餘 {size}"},
    # リリースノート (/changes, homepage/notes.py)
    "すべての変更": {"ko": "모든 변경 사항", "en-GB": "All changes", "zh-TW": "所有更動"},
    "すべて": {"ko": "전체", "en-GB": "All", "zh-TW": "全部"},
    "サイトで絞り込む": {"ko": "사이트별로 보기", "en-GB": "Show one site", "zh-TW": "依網站篩選"},
    "{names} で変わったことを、新しい順に載せています。番号は GitHub の変更（プルリクエスト）です。": {
        "ko": "{names}에서 바뀐 내용을 최신순으로 싣습니다. 번호는 GitHub의 변경(풀 리퀘스트)입니다.",
        "en-GB": "What changed on {names}, newest first. The numbers are the changes (pull requests) on GitHub.",
        "zh-TW": "依新到舊列出 {names} 的更動。編號是 GitHub 上的變更（拉取請求）。",
    },
    "フィード（Atom）": {"ko": "피드 (Atom)", "en-GB": "Feed (Atom)", "zh-TW": "訂閱（Atom）"},
    "まだ何も載っていません。": {
        "ko": "아직 실린 내용이 없습니다.",
        "en-GB": "Nothing here yet.",
        "zh-TW": "目前還沒有內容。",
    },
    "種類で絞り込む": {"ko": "종류별로 보기", "en-GB": "Show one kind", "zh-TW": "依類型篩選"},
    "いちばん新しい変更へ": {
        "ko": "가장 최근 변경 사항으로",
        "en-GB": "Back to the newest changes",
        "zh-TW": "回到最新的更動",
    },
    "これより前の変更（{n} 件）": {
        "ko": "이전 변경 사항({n}건)",
        "en-GB": "Earlier changes ({n})",
        "zh-TW": "更早的更動（{n} 筆）",
    },
    "前後の変更": {"ko": "이전·이후 변경 사항", "en-GB": "Newer and older changes", "zh-TW": "前後的更動"},
    "この条件の変更はありません。": {
        "ko": "이 조건에 맞는 변경 사항이 없습니다.",
        "en-GB": "No changes match.",
        "zh-TW": "沒有符合條件的更動。",
    },
    "{name} のソースコード（GitHub）": {
        "ko": "{name} 소스 코드 (GitHub)",
        "en-GB": "{name} source code (GitHub)",
        "zh-TW": "{name} 原始碼（GitHub）",
    },
    # 一覧の下
    "ソースコード（GitHub）": {
        "ko": "소스 코드 (GitHub)",
        "en-GB": "Source code (GitHub)",
        "zh-TW": "原始碼（GitHub）",
    },
    "リリースノートとソースコード": {
        "ko": "릴리스 노트와 소스 코드",
        "en-GB": "Release notes and source code",
        "zh-TW": "版本資訊與原始碼",
    },
    "{name} のリリースノート": {
        "ko": "{name} 릴리스 노트",
        "en-GB": "{name} release notes",
        "zh-TW": "{name} 版本資訊",
    },
    # 診断のまとめ（/survey, homepage/survey.py。結果の文は homepage/survey/summary.js）
    "診断のまとめ": {"ko": "진단 요약", "en-GB": "Your results, all sites", "zh-TW": "診斷總結"},
    "診断のまとめ（好み・傾向・力だめし）": {
        "ko": "진단 요약(취향·경향·실력 점검)",
        "en-GB": "Your results on every site (tastes, habits, skills)",
        "zh-TW": "診斷總結（喜好、傾向、能力）",
    },
    "診断のまとめを見る": {"ko": "진단 요약 보기", "en-GB": "See all results", "zh-TW": "查看診斷總結"},
    "診断": {"ko": "진단", "en-GB": "Quizzes", "zh-TW": "診斷"},
    "今日の課題": {"ko": "오늘의 과제", "en-GB": "Today's tasks", "zh-TW": "今天的課題"},
    "{n} 分": {"ko": "{n}분", "en-GB": "{n} min", "zh-TW": "{n} 分鐘"},
    "開く": {"ko": "열기", "en-GB": "Open", "zh-TW": "開啟"},
    "数分の設問で弱いところを見つけ、直すための課題を 7 日分組みます。答えはこの端末に残ります。": {
        "ko": "몇 분이면 끝나는 문항으로 약한 부분을 찾고, 고치기 위한 7일 과제를 짜 줍니다. 답은 이 기기에 남습니다.",
        "en-GB": "A few minutes of questions find your weak spots and set seven days of practice to fix them. Your answers stay on this device.",
        "zh-TW": "花幾分鐘作答，找出較弱的地方，並排好 7 天的課題來補強。答案留在這台裝置。",
    },
    "稼働状況": {"ko": "가동 상태", "en-GB": "Status", "zh-TW": "運作狀態"},
    "リリースノート": {"ko": "릴리스 노트", "en-GB": "Release notes", "zh-TW": "版本資訊"},
    "各サイトの診断の結果をここに集め、サイトをまたいだ傾向、補うとよいところ、次にすることを出します。答えも結果もこの端末に残ります。サーバーに預けるのは、アカウントにログインしたときだけです。": {
        "ko": "각 사이트의 진단 결과를 여기에 모아 사이트를 아우르는 경향, 보완하면 좋은 점, 다음에 할 일을 보여 줍니다. 답도 결과도 이 기기에 남습니다. 서버에 맡기는 것은 계정에 로그인했을 때뿐입니다.",
        "en-GB": "Results from every site come together here: how you tend to do things, what to work on and what to do next. Answers and results stay on this device; they are stored on the server only if you sign in to an account.",
        "zh-TW": "把各網站的診斷結果集中在這裡，列出跨網站的傾向、可以加強的地方與接下來可以做的事。回答與結果留在這台裝置，只有登入帳號時才會存到伺服器。",
    },
    "まとめの表示には JavaScript を使います。各サイトの診断へは下のリンクから行けます。": {
        "ko": "요약을 표시하려면 JavaScript가 필요합니다. 각 사이트의 진단은 아래 링크에서 열 수 있습니다.",
        "en-GB": "The summary needs JavaScript. The links below still take you to each site's questions.",
        "zh-TW": "顯示總結需要 JavaScript。各網站的診斷可以從下方連結前往。",
    },
    "サイトごとの診断": {"ko": "사이트별 진단", "en-GB": "Site by site", "zh-TW": "各網站的診斷"},
    "ふだんの使い方": {"ko": "평소 사용 방식", "en-GB": "How you spend your time", "zh-TW": "平常的使用方式"},
    "どのサイトから使うと合うかの 5 問です。答えると、上のまとめにも入ります。": {
        "ko": "어느 사이트부터 쓰면 맞는지 알아보는 5문항입니다. 답하면 위의 요약에도 들어갑니다.",
        "en-GB": "Five questions on which site to start with. Your answers join the summary above.",
        "zh-TW": "用 5 題找出適合從哪個網站開始。作答後也會納入上方的總結。",
    },
    "全サイトの診断の結果を 1 ページにまとめます。": {
        "ko": "모든 사이트의 진단 결과를 한 페이지에 모읍니다.",
        "en-GB": "Your quiz results from every site on one page.",
        "zh-TW": "把所有網站的診斷結果整理成一頁。",
    },
    "読み方診断": {"ko": "뉴스 읽기 진단", "en-GB": "Reading style quiz", "zh-TW": "閱讀習慣診斷"},
    "好きなジャンル、記事の読み方、補うとよいところ（9 問）": {
        "ko": "좋아하는 분야, 기사 읽는 방식, 보완할 점(9문항)",
        "en-GB": "Favourite topics, how you read and what to work on (9 questions)",
        "zh-TW": "喜歡的領域、閱讀方式與可以加強的地方（9 題）",
    },
    "インフラ業務の力だめし": {
        "ko": "인프라 업무 실력 점검",
        "en-GB": "Infrastructure skills check",
        "zh-TW": "基礎架構實務能力檢測",
    },
    "分野ごとの正解数、向いている仕事、次に解くミッション（15 問）": {
        "ko": "분야별 정답 수, 잘 맞는 업무, 다음에 풀 미션(15문항)",
        "en-GB": "Score by area, work that suits you and the next mission (15 questions)",
        "zh-TW": "各領域答對題數、適合的工作與下一個任務（15 題）",
    },
    "プレイスタイル診断": {"ko": "플레이 스타일 진단", "en-GB": "Playstyle quiz", "zh-TW": "遊戲風格診斷"},
    "撃ち合いと立ち回りの傾向、向いている役割、伸ばすところ（11 問）": {
        "ko": "교전과 운영의 경향, 맞는 역할군, 키울 점(11문항)",
        "en-GB": "How you fight and move, your role and what to improve (11 questions)",
        "zh-TW": "交火與走位的傾向、適合的定位與可加強之處（11 題）",
    },
    "変換のしかた診断": {"ko": "변환 방식 진단", "en-GB": "Which format for me?", "zh-TW": "轉檔方式診斷"},
    "使いみちに合う形式と設定（7 問）": {
        "ko": "용도에 맞는 형식과 설정(7문항)",
        "en-GB": "The format and settings for your purpose (7 questions)",
        "zh-TW": "適合用途的格式與設定（7 題）",
    },
    "PC アプリ": {"ko": "PC 앱", "en-GB": "PC app", "zh-TW": "PC 應用程式"},
    "このサイトのすべてが 1 つのウィンドウに入った Windows の PC アプリです。YouTube の変換（Y2 Converter）は、このアプリの中でだけできます。": {
        "ko": "이 사이트의 모든 것이 한 창에 들어 있는 Windows PC 앱입니다. YouTube 변환(Y2 Converter)은 이 앱 안에서만 할 수 있습니다.",
        "en-GB": "A Windows PC app with everything on this site in one window. Converting from YouTube (Y2 Converter) works only inside this app.",
        "zh-TW": "把這個網站的一切放進一個視窗的 Windows PC 應用程式。YouTube 轉換（Y2 Converter）只能在這個應用程式中使用。",
    },
    "Windows 10 / 11": {"ko": "Windows 10 / 11", "en-GB": "Windows 10 / 11", "zh-TW": "Windows 10 / 11"},
    "無料": {"ko": "무료", "en-GB": "Free", "zh-TW": "免費"},
    "{day} の版": {"ko": "{day} 버전", "en-GB": "Version of {day}", "zh-TW": "{day} 的版本"},
    "ダウンロード": {"ko": "다운로드", "en-GB": "Download", "zh-TW": "下載"},
    "入っているもの": {"ko": "들어 있는 것", "en-GB": "What is inside", "zh-TW": "內容"},
    "入れ方": {"ko": "설치 방법", "en-GB": "How to install", "zh-TW": "安裝方式"},
    "アプリの設定を開く": {"ko": "앱 설정 열기", "en-GB": "Opening the app's settings", "zh-TW": "開啟應用程式設定"},
    "アップデート、ダークモード、文字の大きさ、Windows の起動時に開く、通知、ブックマーク、バックアップは、アプリの中の設定にあります。ブラウザのこのページからは開けません。": {
        "ko": "업데이트, 다크 모드, 글자 크기, Windows 시작 시 열기, 알림, 북마크, 백업은 앱 안의 설정에 있습니다. 브라우저의 이 페이지에서는 열 수 없습니다.",
        "en-GB": "Updates, dark mode, text size, opening with Windows, notifications, bookmarks and backups are in the settings inside the app. They can't be opened from this page in a browser.",
        "zh-TW": "更新、深色模式、文字大小、Windows 啟動時開啟、通知、書籤與備份，都在應用程式內的設定裡。無法從瀏覽器的這個頁面開啟。",
    },
    "ウィンドウの右上の「設定」（または Ctrl+,）を押す。どのサイトを開いていても同じ場所にあります": {
        "ko": "창 오른쪽 위의 ‘설정’(또는 Ctrl+,)을 누릅니다. 어느 사이트를 열어도 같은 자리에 있습니다",
        "en-GB": "Select “Settings” at the top right of the window (or press Ctrl+,). It is in the same place on every site",
        "zh-TW": "按視窗右上角的「設定」（或 Ctrl+,）。不論開啟哪個網站，都在同一個位置",
    },
    "タスクバーの右端にある Hangar のアイコンを右クリックして「設定」を選ぶ": {
        "ko": "작업 표시줄 오른쪽 끝의 Hangar 아이콘을 오른쪽 클릭하고 ‘설정’을 고릅니다",
        "en-GB": "Right-click the Hangar icon at the right end of the taskbar and choose “Settings”",
        "zh-TW": "在工作列右端的 Hangar 圖示上按右鍵，選擇「設定」",
    },
    "アプリをアップデートする": {"ko": "앱 업데이트하기", "en-GB": "Updating the app", "zh-TW": "更新應用程式"},
    "新しい版が出ると、右上の「アップデート」が「アップデートあり」に変わります。押して「いますぐ更新」を選ぶと、1 分ほどで開き直します": {
        "ko": "새 버전이 나오면 오른쪽 위의 ‘업데이트’가 ‘업데이트 있음’으로 바뀝니다. 눌러서 ‘지금 업데이트’를 고르면 1분쯤 뒤에 다시 열립니다",
        "en-GB": "When a new version is out, “Updates” at the top right becomes “Update ready”. Select it, then “Update now”; the app reopens in about a minute",
        "zh-TW": "有新版本時，右上角的「更新」會變成「有新版本」。按下後選「立即更新」，約 1 分鐘後會重新開啟",
    },
    "右上に「アップデート」が無い古い版では、VAL Tracker を開き、右上のスライダーの印（設定）から「いますぐ更新」を押す": {
        "ko": "오른쪽 위에 ‘업데이트’가 없는 옛 버전에서는 VAL Tracker를 열고 오른쪽 위의 슬라이더 모양 버튼(설정)에서 ‘지금 업데이트’를 누릅니다",
        "en-GB": "In an older version without “Updates” at the top right: open VAL Tracker, select the sliders icon (settings) at the top right, then “Update now”",
        "zh-TW": "右上角沒有「更新」的舊版本：開啟 VAL Tracker，按右上角的滑桿圖示（設定），再按「立即更新」",
    },
    "Hangar のサイト一覧": {
        "ko": "Hangar의 사이트 목록",
        "en-GB": "Hangar's list of sites",
        "zh-TW": "Hangar 的網站列表",
    },
    "Hangar の設定の画面。右上に「アップデートあり」": {
        "ko": "Hangar의 설정 화면. 오른쪽 위에 ‘업데이트 있음’",
        "en-GB": "Hangar's settings, with “Update ready” at the top right",
        "zh-TW": "Hangar 的設定畫面，右上角顯示「有新版本」",
    },
    "VAL Tracker のエージェント選択の画面": {
        "ko": "VAL Tracker의 요원 선택 화면",
        "en-GB": "VAL Tracker during agent select",
        "zh-TW": "VAL Tracker 的特務選擇畫面",
    },
    "Y2 Converter で動画を読み込んだところ": {
        "ko": "Y2 Converter에서 동영상을 불러온 화면",
        "en-GB": "Y2 Converter with a video loaded",
        "zh-TW": "在 Y2 Converter 載入影片的畫面",
    },
    "CoreLab のミッションとターミナル": {
        "ko": "CoreLab의 미션과 터미널",
        "en-GB": "A CoreLab mission and its terminal",
        "zh-TW": "CoreLab 的任務與終端機",
    },
    "NewsBridge の新着記事": {
        "ko": "NewsBridge의 새 기사",
        "en-GB": "The latest articles on NewsBridge",
        "zh-TW": "NewsBridge 的最新文章",
    },
    "VAL Tracker と Y2 Converter の画面に写っているアカウント・試合・動画は見本です。": {
        "ko": "VAL Tracker와 Y2 Converter 화면에 보이는 계정·경기·동영상은 견본입니다.",
        "en-GB": "The accounts, matches and video in the VAL Tracker and Y2 Converter pictures are samples.",
        "zh-TW": "VAL Tracker 與 Y2 Converter 畫面中的帳號、對戰與影片皆為範例。",
    },
    "リリース（GitHub）": {"ko": "릴리스(GitHub)", "en-GB": "Release (GitHub)", "zh-TW": "發行版（GitHub）"},
    "この PC の Riot クライアントでサインインして、ロビーと試合中の情報、フレンド、試合が見つかったときの知らせ。VALORANT の邪魔をしないよう、優先度を下げて GPU を使いません。": {
        "ko": "이 PC의 Riot 클라이언트로 로그인해 로비와 경기 중 정보, 친구, 매치를 찾았을 때 알림을 봅니다. VALORANT를 방해하지 않도록 우선순위를 낮추고 GPU를 쓰지 않습니다.",
        "en-GB": "Signs in through this PC's Riot Client: the lobby and the match in progress, friends, and an alert when a match is found. To stay out of VALORANT's way it runs at lower priority and uses no GPU.",
        "zh-TW": "透過這台電腦的 Riot 用戶端登入：大廳與對戰中的資訊、好友，以及找到對戰時的通知。為了不妨礙 VALORANT，會降低優先順序且不使用 GPU。",
    },
    "YouTube の動画を MP3・M4A・MP4 に。変換はこの PC と回線で行い、上限はありません。変換の道具（ffmpeg と deno）は最初の変換のときに取ってきます。": {
        "ko": "YouTube 동영상을 MP3·M4A·MP4로. 변환은 이 PC와 회선으로 하며 제한이 없습니다. 변환 도구(ffmpeg와 deno)는 처음 변환할 때 받아 옵니다.",
        "en-GB": "YouTube videos to MP3, M4A or MP4. Conversion runs on this PC and connection, with no limits. The conversion tools (ffmpeg and deno) are fetched at the first conversion.",
        "zh-TW": "把 YouTube 影片轉成 MP3、M4A、MP4。轉換以這台電腦與網路進行，沒有上限。轉換工具（ffmpeg 和 deno）會在第一次轉換時取得。",
    },
    "Linux・Docker・Kubernetes の演習。サイトと同じものがオフラインでも動きます。": {
        "ko": "Linux·Docker·Kubernetes 실습. 사이트와 같은 것이 오프라인에서도 동작합니다.",
        "en-GB": "Linux, Docker and Kubernetes practice. The same as on the site, and it works offline too.",
        "zh-TW": "Linux、Docker、Kubernetes 的練習。與網站相同，離線也能使用。",
    },
    "公開サイトをアプリの中で開きます（記事はサーバーが集めています）。": {
        "ko": "공개 사이트를 앱 안에서 엽니다(기사는 서버가 모읍니다).",
        "en-GB": "Opens the public site inside the app (the server collects the articles).",
        "zh-TW": "在應用程式中開啟公開網站（文章由伺服器收集）。",
    },
    "Hangar-windows.zip をダウンロードする": {
        "ko": "Hangar-windows.zip을 다운로드한다",
        "en-GB": "Download Hangar-windows.zip",
        "zh-TW": "下載 Hangar-windows.zip",
    },
    "zip を右クリックして「すべて展開」": {
        "ko": "zip을 마우스 오른쪽 버튼으로 클릭하고 ‘압축 풀기’",
        "en-GB": "Right-click the zip and choose “Extract All”",
        "zh-TW": "在 zip 上按右鍵並選擇「全部解壓縮」",
    },
    "展開したフォルダーの Hangar.exe を開く。「Windows によって PC が保護されました」と出たら「詳細情報」→「実行」": {
        "ko": "압축을 푼 폴더의 Hangar.exe를 연다. ‘Windows의 PC 보호’가 나오면 ‘추가 정보’ → ‘실행’",
        "en-GB": "Open Hangar.exe in the extracted folder. If “Windows protected your PC” appears, choose “More info” → “Run anyway”",
        "zh-TW": "開啟解壓縮資料夾中的 Hangar.exe。若出現「Windows 已保護您的電腦」，請選「其他資訊」→「仍要執行」",
    },
    "VAL Tracker の PC アプリを使っていた場合は、初めて開いたときに設定・アカウント・一覧を引き継ぎます。そのあと古いアプリは消してかまいません。": {
        "ko": "VAL Tracker PC 앱을 쓰고 있었다면 처음 열 때 설정·계정·목록을 이어받습니다. 그 뒤 예전 앱은 지워도 됩니다.",
        "en-GB": "If you used the VAL Tracker PC app, its settings, accounts and lists come along the first time you open Hangar. You can delete the old app after that.",
        "zh-TW": "如果你用過 VAL Tracker 的 PC 應用程式，第一次開啟時會沿用設定、帳號與列表。之後可以刪除舊的應用程式。",
    },
    "新しい版が出ると、右上の「アップデート」が知らせます。ボタン 1 つで入れ替わります": {
        "ko": "새 버전이 나오면 오른쪽 위의 ‘업데이트’가 알려 줍니다. 버튼 하나로 교체됩니다",
        "en-GB": "When a new version is out, “Updates” at the top right says so, and one button replaces the app",
        "zh-TW": "有新版本時，右上角的「更新」會提示，按一個按鈕就能更新",
    },
    "もしかして": {
        "ko": "혹시 이 페이지인가요",
        "en-GB": "Did you mean",
        "zh-TW": "您是不是要找",
    },
    # 全サイト共通の部品（homepage/common.py・push.py）
    "この設定は JavaScript を使います。ブラウザで JavaScript を有効にしてください。": {
        "ko": "이 설정은 JavaScript를 사용합니다. 브라우저에서 JavaScript를 켜 주세요.",
        "en-GB": "These settings need JavaScript. Please turn it on in your browser.",
        "zh-TW": "這些設定需要 JavaScript，請在瀏覽器中啟用。",
    },
    "文字の大きさ": {
        "ko": "글자 크기",
        "en-GB": "Text size",
        "zh-TW": "文字大小",
    },
    "ダークモード": {
        "ko": "다크 모드",
        "en-GB": "Dark mode",
        "zh-TW": "深色模式",
    },
    "最近見たもの": {
        "ko": "최근 본 항목",
        "en-GB": "Recently viewed",
        "zh-TW": "最近看過",
    },
    "記録しない": {
        "ko": "기록하지 않기",
        "en-GB": "Do not record",
        "zh-TW": "不要記錄",
    },
    "履歴を消す": {
        "ko": "기록 지우기",
        "en-GB": "Clear history",
        "zh-TW": "清除記錄",
    },
    "オフライン": {
        "ko": "오프라인",
        "en-GB": "Offline",
        "zh-TW": "離線",
    },
    "保存したページを消す": {
        "ko": "저장한 페이지 지우기",
        "en-GB": "Remove kept pages",
        "zh-TW": "清除儲存的頁面",
    },
    "初めての案内": {
        "ko": "처음 안내",
        "en-GB": "First-visit guide",
        "zh-TW": "初次導覽",
    },
    "一覧でもう一度見る": {
        "ko": "목록에서 다시 보기",
        "en-GB": "Show it again on the site list",
        "zh-TW": "在網站列表再看一次",
    },
    "全サイト共通の設定": {
        "ko": "모든 사이트 공통 설정",
        "en-GB": "Settings for every site",
        "zh-TW": "所有網站共用的設定",
    },
    "設定（文字の大きさ・ダークモード・通知・最近見たもの）": {
        "ko": "설정 (글자 크기, 다크 모드, 알림, 최근 본 항목)",
        "en-GB": "Settings (text size, dark mode, notifications, recently viewed)",
        "zh-TW": "設定（文字大小、深色模式、通知、最近看過）",
    },
    # 全サイトの検索で、上のページと同じものとして探す言葉（画面には出ない。その言語の人が打ちそうなもの。間に「, 」）
    "Hangar, ホーム, トップページ": {
        "ko": "Hangar, 홈, 메인, 첫 화면",
        "en-GB": "Hangar, home, start",
        "zh-TW": "Hangar, 首頁, 主頁",
    },
    "文字サイズ, フォント, テーマ, 夜間モード, 言語, 履歴, オフライン": {
        "ko": "글씨 크기, 글꼴, 폰트, 테마, 야간 모드, 언어, 기록, 오프라인",
        "en-GB": "font size, theme, night mode, language, history, offline",
        "zh-TW": "字體大小, 字級, 主題, 夜間模式, 語言, 瀏覽記錄, 離線",
    },
    "リリースノート, 新機能, アップデート": {
        "ko": "릴리스 노트, 새 기능, 업데이트",
        "en-GB": "changelog, what's new, updates",
        "zh-TW": "版本資訊, 新功能, 更新日誌",
    },
    "障害情報, 重い, 遅い, つながらない": {
        "ko": "장애 정보, 느림, 접속 안 됨",
        "en-GB": "outage, uptime, slow, is it down",
        "zh-TW": "故障資訊, 很慢, 連不上",
    },
    "Hangar, Windows, ダウンロード, インストール": {
        "ko": "Hangar, Windows, 윈도우, 다운로드, 설치",
        "en-GB": "Hangar, Windows, download, install",
        "zh-TW": "Hangar, Windows, 下載, 安裝",
    },
    "クイズ, アンケート": {
        "ko": "퀴즈, 설문, 테스트",
        "en-GB": "quiz, survey, test",
        "zh-TW": "測驗, 問卷",
    },
    "全サイトの更新履歴": {
        "ko": "모든 사이트의 변경 기록",
        "en-GB": "Release notes of every site",
        "zh-TW": "所有網站的更新記錄",
    },
    "知らせてほしいサイト": {
        "ko": "알림 받을 사이트",
        "en-GB": "Sites to hear about",
        "zh-TW": "要通知的網站",
    },
    "この端末で受け取る": {
        "ko": "이 기기에서 받기",
        "en-GB": "Receive them on this device",
        "zh-TW": "在這台裝置接收",
    },
    "受け取るのをやめる": {
        "ko": "그만 받기",
        "en-GB": "Stop receiving",
        "zh-TW": "停止接收",
    },
    "試しに 1 件送る": {
        "ko": "시험으로 1건 보내기",
        "en-GB": "Send one as a test",
        "zh-TW": "傳送一則測試",
    },
    "ここで選んだものは、このブラウザで開く全サイト（{names}）に同じに効きます。文字の大きさとテーマはサーバーに送りません。": {
        "ko": "여기서 고른 설정은 이 브라우저로 여는 모든 사이트({names})에 똑같이 적용됩니다. 글자 크기와 테마는 서버에 보내지 않습니다.",
        "en-GB": "What you choose here applies to every site you open in this browser ({names}). Text size and theme are not sent to the server.",
        "zh-TW": "這裡選的設定，會同樣套用到這個瀏覽器開啟的所有網站（{names}）。文字大小和主題不會傳到伺服器。",
    },
    "ページ全体を拡大・縮小します。全サイトに同じに効き、次に開いたときも覚えています。": {
        "ko": "페이지 전체를 확대·축소합니다. 모든 사이트에 똑같이 적용되고, 다음에 열 때도 기억합니다.",
        "en-GB": "Makes whole pages larger or smaller. It applies on every site and is remembered next time.",
        "zh-TW": "放大或縮小整個頁面。所有網站都會套用，下次開啟時也會記得。",
    },
    "開いたページをこのブラウザに 30 件まで覚えて、どのサイトからでも Ctrl+K（虫眼鏡）で戻れるようにしています。": {
        "ko": "연 페이지를 이 브라우저에 30개까지 기억해, 어느 사이트에서든 Ctrl+K(돋보기)로 돌아갈 수 있게 합니다.",
        "en-GB": "Up to 30 pages you open are remembered in this browser, so you can go back to them from any site with Ctrl+K (the magnifier).",
        "zh-TW": "在這個瀏覽器記住最多 30 個開過的頁面，從任何網站都能用 Ctrl+K（放大鏡）回去。",
    },
    "開いたページを新しい 40 件までこの端末に取っておき、電波がないときはそれを出します。ホーム画面に追加すると、アプリのように開けます。": {
        "ko": "연 페이지를 최근 40개까지 이 기기에 저장해 두고, 인터넷이 없을 때는 그것을 보여 줍니다. 홈 화면에 추가하면 앱처럼 열 수 있습니다.",
        "en-GB": "The 40 most recent pages you open are kept on this device and shown when you have no connection. Add the site to your home screen to open it like an app.",
        "zh-TW": "在這台裝置保存最近開啟的 40 個頁面，沒有網路時就顯示它們。加入主畫面後，可以像應用程式一樣開啟。",
    },
    "初めて開いたときに出る案内を、もう一度出します。": {
        "ko": "처음 열었을 때 나오는 안내를 다시 보여 줍니다.",
        "en-GB": "Shows the guide from your first visit again.",
        "zh-TW": "再次顯示第一次開啟時出現的導覽。",
    },
    "選んだサイトのリリースノートに新しい変更が載ると、この端末に知らせます。送るのは変更の 1 行とリンクだけで、名前やメールアドレスは使いません。": {
        "ko": "고른 사이트의 릴리스 노트에 새 변경이 올라오면 이 기기에 알려 줍니다. 보내는 것은 변경 한 줄과 링크뿐이며, 이름이나 이메일 주소는 쓰지 않습니다.",
        "en-GB": "When a new change appears in the release notes of a site you pick, this device gets a notification. It carries only that line and a link; no name or email address is used.",
        "zh-TW": "選擇的網站在更新記錄中有新的變更時，會通知這台裝置。只傳送那一行變更與連結，不使用姓名或電子郵件。",
    },
    "通知のテスト": {
        "ko": "알림 테스트",
        "en-GB": "Test notification",
        "zh-TW": "通知測試",
    },
    "この端末に届いています。リリースノートに新しい行が載ると、こうして知らせます。": {
        "ko": "이 기기에 도착했습니다. 릴리스 노트에 새 줄이 올라오면 이렇게 알려 줍니다.",
        "en-GB": "This device receives them. New lines in the release notes will arrive like this.",
        "zh-TW": "這台裝置收到了。更新記錄有新內容時，會像這樣通知。",
    },
    "{site} の更新": {
        "ko": "{site} 업데이트",
        "en-GB": "New in {site}",
        "zh-TW": "{site} 的更新",
    },
    "（ほか {n} 件）": {
        "ko": " (외 {n}건)",
        "en-GB": " (and {n} more)",
        "zh-TW": "（另有 {n} 則）",
    },
    "設定": {
        "ko": "설정",
        "en-GB": "Settings",
        "zh-TW": "設定",
    },
    "通知": {
        "ko": "알림",
        "en-GB": "Notifications",
        "zh-TW": "通知",
    },
    "標準": {
        "ko": "보통",
        "en-GB": "Standard",
        "zh-TW": "標準",
    },
    "小さめ": {
        "ko": "작게",
        "en-GB": "Smaller",
        "zh-TW": "較小",
    },
    "大きめ": {
        "ko": "크게",
        "en-GB": "Larger",
        "zh-TW": "較大",
    },
    "とても大きい": {
        "ko": "아주 크게",
        "en-GB": "Largest",
        "zh-TW": "特大",
    },
    "端末に合わせる": {
        "ko": "기기 설정에 맞추기",
        "en-GB": "Match the device",
        "zh-TW": "跟隨裝置",
    },
    "ライト": {
        "ko": "라이트",
        "en-GB": "Light",
        "zh-TW": "淺色",
    },
    "ダーク": {
        "ko": "다크",
        "en-GB": "Dark",
        "zh-TW": "深色",
    },
    # アカウント（homepage/accountpages.py）
    "試した回数が多すぎます。少し待ってからもう一度どうぞ。": {
        "ko": "시도 횟수가 너무 많습니다. 잠시 후 다시 시도해 주세요.",
        "en-GB": "Too many tries. Please wait a little and try again.",
        "zh-TW": "嘗試次數過多，請稍後再試。",
    },
    "日時（日本時間）": {"ko": "일시(일본 시간)", "en-GB": "Time (Japan)", "zh-TW": "時間（日本時間）"},
    "操作": {"ko": "작업", "en-GB": "Action", "zh-TW": "操作"},
    "端末": {"ko": "기기", "en-GB": "Device", "zh-TW": "裝置"},
    "保存": {"ko": "저장", "en-GB": "Save", "zh-TW": "儲存"},
    "アカウントからログアウト": {
        "ko": "계정에서 로그아웃",
        "en-GB": "Signed out of the account",
        "zh-TW": "從帳號登出",
    },
    "owner が端末をログアウト": {
        "ko": "owner가 기기를 로그아웃",
        "en-GB": "Device signed out by the owner",
        "zh-TW": "owner 登出裝置",
    },
    "アカウント": {"ko": "계정", "en-GB": "Account", "zh-TW": "帳號"},
    "アカウント（ログイン・端末の同期・履歴）": {
        "ko": "계정(로그인·기기 동기화·기록)",
        "en-GB": "Account (sign in, sync your devices, history)",
        "zh-TW": "帳號（登入、裝置同步、紀錄）",
    },
    "アップデート, 保存先, 通知, 起動, テーマ, 夜間モード": {
        "ko": "업데이트, 저장 위치, 알림, 시작, 테마, 야간 모드",
        "en-GB": "update, save folder, notifications, startup, theme, dark mode",
        "zh-TW": "更新, 儲存位置, 通知, 啟動, 主題, 夜間模式",
    },
    "サインイン, ID, パスワード, 登録, 引き継ぎ, 機種変更": {
        "ko": "로그인, 아이디, 비밀번호, 가입, 이어받기, 기기 변경",
        "en-GB": "sign in, log in, ID, password, register, transfer, new phone",
        "zh-TW": "登入, 帳號, 密碼, 註冊, 轉移, 換手機",
    },
    "ログイン・アカウントを作る": {
        "ko": "로그인 · 계정 만들기",
        "en-GB": "Sign in or create an account",
        "zh-TW": "登入或建立帳號",
    },
    "ログインすると、保存した記事や進捗、お気に入りが、どの端末でも同じになります。": {
        "ko": "로그인하면 저장한 기사와 진행 상황, 즐겨찾기가 어느 기기에서나 같아집니다.",
        "en-GB": "Sign in and your saved articles, progress and favourites are the same on every device.",
        "zh-TW": "登入後，儲存的文章、進度和我的最愛在每台裝置上都一樣。",
    },
    "利用者と履歴": {"ko": "사용자와 기록", "en-GB": "Users and history", "zh-TW": "使用者與紀錄"},
    "アカウントを作成": {"ko": "계정 만들기", "en-GB": "Account created", "zh-TW": "建立帳號"},
    "アカウントにログイン": {"ko": "계정에 로그인", "en-GB": "Signed in to the account", "zh-TW": "登入帳號"},
    "ID かパスワード違い": {"ko": "잘못된 ID 또는 비밀번호", "en-GB": "Wrong ID or password", "zh-TW": "ID 或密碼錯誤"},
    "停止中のアカウントのログインを拒否": {
        "ko": "정지된 계정이라 로그인 거부",
        "en-GB": "Refused: account suspended",
        "zh-TW": "帳號已停用，拒絕登入",
    },
    "コードを作り直し": {"ko": "코드 다시 만들기", "en-GB": "New code made", "zh-TW": "重新產生代碼"},
    "ID・パスワードを変更": {"ko": "ID·비밀번호 변경", "en-GB": "ID or password changed", "zh-TW": "變更 ID／密碼"},
    "owner が仮のパスワードを作成": {
        "ko": "owner가 임시 비밀번호 생성",
        "en-GB": "Owner made a temporary password",
        "zh-TW": "owner 建立臨時密碼",
    },
    "端末をログアウト": {"ko": "기기 로그아웃", "en-GB": "Device signed out", "zh-TW": "登出裝置"},
    "名前を変更": {"ko": "이름 변경", "en-GB": "Name changed", "zh-TW": "變更名稱"},
    "データを書き出し": {"ko": "데이터 내보내기", "en-GB": "Data exported", "zh-TW": "匯出資料"},
    "退会": {"ko": "계정 삭제", "en-GB": "Delete account", "zh-TW": "刪除帳號"},
    "owner に変更": {"ko": "owner로 변경", "en-GB": "Made an owner", "zh-TW": "變更為 owner"},
    "owner が名前を変更": {
        "ko": "owner가 이름을 변경",
        "en-GB": "Name changed by the owner",
        "zh-TW": "owner 變更名稱",
    },
    "owner が停止": {"ko": "owner가 정지", "en-GB": "Suspended by the owner", "zh-TW": "owner 停用"},
    "owner が停止を解除": {
        "ko": "owner가 정지를 해제",
        "en-GB": "Suspension lifted by the owner",
        "zh-TW": "owner 解除停用",
    },
    "owner がデータを表示": {
        "ko": "owner가 데이터를 열람",
        "en-GB": "Data viewed by the owner",
        "zh-TW": "owner 檢視資料",
    },
    "owner がデータの一部を削除": {
        "ko": "owner가 데이터 일부를 삭제",
        "en-GB": "Some data deleted by the owner",
        "zh-TW": "owner 刪除部分資料",
    },
    "owner がアカウントを削除": {
        "ko": "owner가 계정을 삭제",
        "en-GB": "Account deleted by the owner",
        "zh-TW": "owner 刪除帳號",
    },
    "新規登録を再開": {"ko": "신규 가입 재개", "en-GB": "Sign-up opened", "zh-TW": "重新開放註冊"},
    "新規登録を停止": {"ko": "신규 가입 중지", "en-GB": "Sign-up closed", "zh-TW": "停止註冊"},
    "ID は、半角の英数字と「.」「_」「-」の 3〜20 文字で、英数字から始めてください。": {
        "ko": "ID는 영문·숫자와 '.', '_', '-'로 3~20자이며, 영문이나 숫자로 시작해야 합니다.",
        "en-GB": "An ID is 3–20 letters, digits, “.”, “_” or “-”, and starts with a letter or digit.",
        "zh-TW": "ID 為 3～20 個半形英數字或「.」「_」「-」，並以英數字開頭。",
    },
    "この ID はもう使われているか、使えないものです。ほかの ID にしてください。": {
        "ko": "이미 쓰이고 있거나 쓸 수 없는 ID입니다. 다른 ID로 해 주세요.",
        "en-GB": "That ID is taken or not available. Please choose another.",
        "zh-TW": "這個 ID 已被使用或無法使用，請換一個。",
    },
    "パスワードが短すぎます。{n} 文字以上にしてください。": {
        "ko": "비밀번호가 너무 짧습니다. {n}자 이상으로 해 주세요.",
        "en-GB": "That password is too short. Use at least {n} characters.",
        "zh-TW": "密碼太短，請設為 {n} 個字元以上。",
    },
    "パスワードは 128 文字までです。": {
        "ko": "비밀번호는 128자까지입니다.",
        "en-GB": "A password can be up to 128 characters.",
        "zh-TW": "密碼最多 128 個字元。",
    },
    "推測されやすいパスワードです。ほかのものにしてください。": {
        "ko": "추측하기 쉬운 비밀번호입니다. 다른 것으로 해 주세요.",
        "en-GB": "That password is easy to guess. Please choose another.",
        "zh-TW": "這個密碼容易被猜到，請換一個。",
    },
    "ID かパスワードが違います。": {
        "ko": "ID 또는 비밀번호가 틀렸습니다.",
        "en-GB": "Wrong ID or password.",
        "zh-TW": "ID 或密碼錯誤。",
    },
    "このアカウントは管理者が止めています。": {
        "ko": "이 계정은 관리자가 정지했습니다.",
        "en-GB": "The site’s owner has suspended this account.",
        "zh-TW": "這個帳號已被管理員停用。",
    },
    "いまは新しいアカウントを作れません。": {
        "ko": "지금은 새 계정을 만들 수 없습니다.",
        "en-GB": "New accounts cannot be created right now.",
        "zh-TW": "目前無法建立新帳號。",
    },
    "IP アドレス": {"ko": "IP 주소", "en-GB": "IP address", "zh-TW": "IP 位址"},
    "大文字と小文字、間の「-」は、どちらでも入れます。": {
        "ko": "대문자와 소문자, 사이의 '-'는 어느 쪽이든 괜찮습니다.",
        "en-GB": "Capitals, small letters and the dashes make no difference.",
        "zh-TW": "大小寫和中間的「-」都不影響。",
    },
    "合わせています…": {"ko": "맞추는 중…", "en-GB": "Syncing…", "zh-TW": "同步中…"},
    "この端末の記録とアカウントの記録は同じです。": {
        "ko": "이 기기의 기록과 계정의 기록이 같습니다.",
        "en-GB": "This device and your account hold the same data.",
        "zh-TW": "這台裝置和帳號的紀錄一致。",
    },
    "つながりませんでした。この端末の記録はそのまま使えます。": {
        "ko": "연결하지 못했습니다. 이 기기의 기록은 그대로 쓸 수 있습니다.",
        "en-GB": "Could not connect. Everything on this device still works.",
        "zh-TW": "無法連線。這台裝置的紀錄仍可照常使用。",
    },
    "保存した記事・既読・単語帳、CoreLab の進捗、VAL Tracker のお気に入りと目標、診断の結果などを合わせます。ダークモード・文字の大きさ・言語は端末ごとのままです。": {
        "ko": "저장한 기사·읽음 표시·단어장, CoreLab 진행 상황, VAL Tracker의 즐겨찾기와 목표, 진단 결과 등을 맞춥니다. 다크 모드·글자 크기·언어는 기기마다 그대로입니다.",
        "en-GB": "Synced: saved and read articles, word list, CoreLab progress, VAL Tracker favourites and goals, quiz results and more. Dark mode, text size and language stay separate on each device.",
        "zh-TW": "會同步儲存的文章、已讀、單字本、CoreLab 進度、VAL Tracker 的我的最愛與目標、診斷結果等。深色模式、文字大小和語言仍由各裝置自行設定。",
    },
    "変えると、ほかの端末はログアウトします。パスワードを忘れたときも、ここで決め直せます。": {
        "ko": "바꾸면 다른 기기는 로그아웃됩니다. 비밀번호를 잊었을 때도 여기서 다시 정할 수 있습니다.",
        "en-GB": "Changing them signs your other devices out. If you forget your password, set a new one here.",
        "zh-TW": "變更後，其他裝置會登出。忘記密碼時，也可以在這裡重新設定。",
    },
    "消さなければ、ログアウトしたあともこの端末の記録はそのまま使えます。": {
        "ko": "지우지 않으면 로그아웃한 뒤에도 이 기기의 기록을 그대로 쓸 수 있습니다.",
        "en-GB": "Unless you clear it, the data on this device stays usable after you sign out.",
        "zh-TW": "若不刪除，登出後這台裝置的紀錄仍可照常使用。",
    },
    "ID とパスワードを決めました。ほかの端末はログアウトしました。": {
        "ko": "ID와 비밀번호를 정했습니다. 다른 기기는 로그아웃되었습니다.",
        "en-GB": "Your ID and password are set. Your other devices have been signed out.",
        "zh-TW": "ID 與密碼已設定，其他裝置已登出。",
    },
    "ログインが ID とパスワードに変わりました。ここで決めてください。決めるまでは、今までのコードで入れます。": {
        "ko": "로그인이 ID와 비밀번호로 바뀌었습니다. 여기서 정해 주세요. 정할 때까지는 지금까지의 코드로 로그인할 수 있습니다.",
        "en-GB": "Signing in now uses an ID and password. Choose yours here. Until you do, your code still works.",
        "zh-TW": "登入方式改為 ID 與密碼，請在這裡設定。設定之前，仍可使用原本的代碼登入。",
    },
    "ID は半角の英数字と「.」「_」「-」で 3〜20 文字、パスワードは {n} 文字以上です。メールアドレスは要りません。": {
        "ko": "ID는 영문·숫자와 '.', '_', '-'로 3~20자, 비밀번호는 {n}자 이상입니다. 이메일은 필요 없습니다.",
        "en-GB": "An ID is 3–20 letters, digits, “.”, “_” or “-”; a password is at least {n} characters. No email address needed.",
        "zh-TW": "ID 為 3～20 個半形英數字或「.」「_」「-」，密碼為 {n} 個字元以上。不需要電子郵件。",
    },
    "新しいパスワード": {"ko": "새 비밀번호", "en-GB": "New password", "zh-TW": "新密碼"},
    "パスワードを表示": {"ko": "비밀번호 표시", "en-GB": "Show password", "zh-TW": "顯示密碼"},
    "決める": {"ko": "정하기", "en-GB": "Set", "zh-TW": "設定"},
    "変える": {"ko": "바꾸기", "en-GB": "Change", "zh-TW": "變更"},
    "パスワードを忘れたら、ログイン中の端末のこのページで決め直せます。ログイン中の端末が無いときは、管理者に頼んでください。": {
        "ko": "비밀번호를 잊었으면 로그인된 기기의 이 페이지에서 다시 정할 수 있습니다. 로그인된 기기가 없으면 관리자에게 부탁하세요.",
        "en-GB": "Forgotten your password? Set a new one on this page on a device that is still signed in. If you have none, ask the site’s owner.",
        "zh-TW": "忘記密碼時，可在仍登入的裝置上從這個頁面重新設定。沒有已登入的裝置時，請聯絡管理員。",
    },
    "前の「合言葉コード」を持っている人は、ID を空けて、パスワードの欄にコードを入れてください。": {
        "ko": "예전 '로그인 코드'가 있는 분은 ID를 비워 두고 비밀번호 칸에 코드를 넣으세요.",
        "en-GB": "If you still have a sign-in code, leave the ID empty and enter the code as the password.",
        "zh-TW": "持有先前「登入代碼」的人，請將 ID 留空，在密碼欄輸入代碼。",
    },
    "仮のパスワード": {"ko": "임시 비밀번호", "en-GB": "Temporary password", "zh-TW": "臨時密碼"},
    "仮のパスワードを作る": {
        "ko": "임시 비밀번호 만들기",
        "en-GB": "Make a temporary password",
        "zh-TW": "建立臨時密碼",
    },
    "忘れた人に渡す、仮のパスワードを作ります。今のパスワードは使えなくなり、全端末がログアウトします。": {
        "ko": "비밀번호를 잊은 사람에게 줄 임시 비밀번호를 만듭니다. 지금 비밀번호는 쓸 수 없게 되고 모든 기기가 로그아웃됩니다.",
        "en-GB": "Makes a temporary password for someone who has forgotten theirs. Their current one stops working and every device is signed out.",
        "zh-TW": "為忘記密碼的人建立臨時密碼。目前的密碼會失效，所有裝置都會登出。",
    },
    "このパスワードを本人に渡してください。見られるのはこの 1 度だけです。": {
        "ko": "이 비밀번호를 본인에게 전해 주세요. 지금 한 번만 볼 수 있습니다.",
        "en-GB": "Give this password to the user. It is shown only this once.",
        "zh-TW": "請將這組密碼交給本人，只會顯示這一次。",
    },
    "本人がログインしたら、/account で自分のパスワードに変えてもらってください。": {
        "ko": "본인이 로그인하면 /account에서 자기 비밀번호로 바꾸게 해 주세요.",
        "en-GB": "Once signed in, they should change it to their own at /account.",
        "zh-TW": "本人登入後，請到 /account 改成自己的密碼。",
    },
    "戻る": {"ko": "돌아가기", "en-GB": "Back", "zh-TW": "返回"},
    "ID はまだ決めていません（コードで入る人）": {
        "ko": "아직 ID를 정하지 않음(코드로 로그인)",
        "en-GB": "No ID chosen yet (signs in with a code)",
        "zh-TW": "尚未設定 ID（以代碼登入）",
    },
    "ID とパスワード": {"ko": "ID와 비밀번호", "en-GB": "ID and password", "zh-TW": "ID 與密碼"},
    "新規登録を止める": {"ko": "신규 가입 중지하기", "en-GB": "Close sign-up", "zh-TW": "停止開放註冊"},
    "新規登録を受け付ける": {"ko": "신규 가입 받기", "en-GB": "Open sign-up", "zh-TW": "開放註冊"},
    "利用者の管理": {"ko": "사용자 관리", "en-GB": "Manage users", "zh-TW": "管理使用者"},
    "停止と削除": {"ko": "정지와 삭제", "en-GB": "Suspend or delete", "zh-TW": "停用與刪除"},
    "この人の履歴": {"ko": "이 사용자의 기록", "en-GB": "This user’s history", "zh-TW": "這位使用者的紀錄"},
    "全員の履歴": {"ko": "모든 사용자의 기록", "en-GB": "Everyone’s history", "zh-TW": "所有人的紀錄"},
    "このサイトの管理者は、預かった記録を見たり消したりできます。ログインの日時・IP アドレス・端末の種類は 1 年残します。400 日使わないアカウントは消えます。": {
        "ko": "이 사이트의 관리자는 맡긴 기록을 보거나 지울 수 있습니다. 로그인 일시·IP 주소·기기 종류는 1년간 보관합니다. 400일 동안 쓰지 않은 계정은 삭제됩니다.",
        "en-GB": "The site’s owner can view and delete what you store here. Sign-in times, IP addresses and device types are kept for a year. Accounts unused for 400 days are deleted.",
        "zh-TW": "本站管理員可以檢視或刪除您存放的紀錄。登入時間、IP 位址和裝置種類會保留 1 年。400 天未使用的帳號會被刪除。",
    },
    "はじめて使う": {"ko": "처음 사용하기", "en-GB": "New here", "zh-TW": "第一次使用"},
    "この端末には、前に別のアカウントで使っていた記録があります。どうしますか？": {
        "ko": "이 기기에는 전에 다른 계정으로 쓰던 기록이 있습니다. 어떻게 할까요?",
        "en-GB": "This device still holds data from another account. What should happen to it?",
        "zh-TW": "這台裝置留有之前用其他帳號時的紀錄。要怎麼處理？",
    },
    "このアカウントは owner です。このアカウントでログインした端末では、すべてのサイトのすべての機能が使えます。": {
        "ko": "이 계정은 owner입니다. 이 계정으로 로그인한 기기에서는 모든 사이트의 모든 기능을 쓸 수 있습니다.",
        "en-GB": "This is an owner account. A device signed in to it can use every feature of every site.",
        "zh-TW": "這是 owner 帳號。登入這個帳號的裝置，可以使用所有網站的所有功能。",
    },
    "新規登録": {"ko": "신규 가입", "en-GB": "Sign-up", "zh-TW": "註冊"},
    "名前（なくてもよい）": {"ko": "이름(없어도 됩니다)", "en-GB": "Name (optional)", "zh-TW": "名稱（可不填）"},
    "この人の履歴を全部消す": {
        "ko": "이 사용자의 기록 모두 지우기",
        "en-GB": "Delete all of this user’s history",
        "zh-TW": "刪除這位使用者的所有紀錄",
    },
    "全員の履歴を全部消す": {
        "ko": "모든 사용자의 기록 모두 지우기",
        "en-GB": "Delete everyone’s history",
        "zh-TW": "刪除所有人的全部紀錄",
    },
    "元に戻せないことを確かめました": {
        "ko": "되돌릴 수 없음을 확인했습니다",
        "en-GB": "I understand this cannot be undone",
        "zh-TW": "我了解這無法復原",
    },
    "日時は秒まで、IP アドレスは全桁です。IP アドレスが「-」の行は、正しく取れていなかったころの分です。1 年たったものは自動で消えます。": {
        "ko": "일시는 초 단위, IP 주소는 전체를 보여 줍니다. IP 주소가 '-'인 줄은 제대로 기록하지 못하던 때의 것입니다. 1년이 지난 기록은 자동으로 삭제됩니다.",
        "en-GB": "Times are to the second and IP addresses are complete. Entries showing “-” date from when addresses were not recorded correctly. Entries are deleted automatically after a year.",
        "zh-TW": "時間精確到秒，IP 位址完整顯示。IP 位址顯示「-」的是先前未能正確記錄的部分。滿 1 年的紀錄會自動刪除。",
    },
    "この行を選ぶ": {"ko": "이 줄 선택", "en-GB": "Select this entry", "zh-TW": "選取這一列"},
    "消して、このアカウントの記録に入れ替える": {
        "ko": "지우고 이 계정의 기록으로 바꾸기",
        "en-GB": "Clear it and use this account’s data",
        "zh-TW": "刪除並換成這個帳號的紀錄",
    },
    "このアカウントに足す": {"ko": "이 계정에 더하기", "en-GB": "Add it to this account", "zh-TW": "加到這個帳號"},
    "記録を合わせるには JavaScript が要ります。": {
        "ko": "기록을 맞추려면 JavaScript가 필요합니다.",
        "en-GB": "Syncing needs JavaScript.",
        "zh-TW": "同步紀錄需要 JavaScript。",
    },
    "いま合わせる": {"ko": "지금 맞추기", "en-GB": "Sync now", "zh-TW": "立即同步"},
    "記録を書き出す": {"ko": "기록 내보내기", "en-GB": "Export my data", "zh-TW": "匯出紀錄"},
    "この端末の記録も消す": {
        "ko": "이 기기의 기록도 지우기",
        "en-GB": "Also clear the data on this device",
        "zh-TW": "也刪除這台裝置的紀錄",
    },
    "利用者": {"ko": "사용자", "en-GB": "Users", "zh-TW": "使用者"},
    "アカウントを削除する": {"ko": "계정 삭제하기", "en-GB": "Delete the account", "zh-TW": "刪除帳號"},
    "停止中": {"ko": "정지됨", "en-GB": "Suspended", "zh-TW": "已停用"},
    "預かっている記録": {"ko": "보관 중인 기록", "en-GB": "Stored data", "zh-TW": "存放的紀錄"},
    "もっと前": {"ko": "이전 기록", "en-GB": "Older", "zh-TW": "更早的紀錄"},
    "メモを保存": {"ko": "메모 저장", "en-GB": "Save notes", "zh-TW": "儲存備註"},
    "選んだ行を消す": {"ko": "선택한 줄 지우기", "en-GB": "Delete selected", "zh-TW": "刪除選取的列"},
    "選ぶ": {"ko": "선택", "en-GB": "Select", "zh-TW": "選取"},
    "メモ": {"ko": "메모", "en-GB": "Note", "zh-TW": "備註"},
    "この端末は owner としてログインしています。このアカウントを owner にすると、ほかの端末でも ID とパスワードだけで全権限になります。": {
        "ko": "이 기기는 owner로 로그인되어 있습니다. 이 계정을 owner로 만들면 다른 기기에서도 ID와 비밀번호만으로 모든 권한을 가집니다.",
        "en-GB": "This device is signed in as the owner. Make this an owner account and its ID and password alone give full rights on your other devices too.",
        "zh-TW": "這台裝置目前以 owner 身分登入。將這個帳號設為 owner 後，其他裝置只要輸入 ID 與密碼就有完整權限。",
    },
    "このアカウントを owner にする": {
        "ko": "이 계정을 owner로 만들기",
        "en-GB": "Make this an owner account",
        "zh-TW": "將這個帳號設為 owner",
    },
    "名前": {"ko": "이름", "en-GB": "Name", "zh-TW": "名稱"},
    "アカウントと、サーバーに預けた記録を消します。この端末の記録は残ります。": {
        "ko": "계정과 서버에 맡긴 기록을 삭제합니다. 이 기기의 기록은 남습니다.",
        "en-GB": "Deletes the account and the data stored on the server. The data on this device stays.",
        "zh-TW": "會刪除帳號和存放在伺服器上的紀錄。這台裝置的紀錄會保留。",
    },
    "退会する": {"ko": "계정 삭제하기", "en-GB": "Delete my account", "zh-TW": "刪除我的帳號"},
    "この端末をログアウト": {"ko": "이 기기 로그아웃", "en-GB": "Sign this device out", "zh-TW": "登出這台裝置"},
    "この記録を消す": {"ko": "이 기록 지우기", "en-GB": "Delete this data", "zh-TW": "刪除這筆紀錄"},
    "停止を解除する": {"ko": "정지 해제하기", "en-GB": "Lift the suspension", "zh-TW": "解除停用"},
    "ログイン中の端末": {"ko": "로그인된 기기", "en-GB": "Signed-in devices", "zh-TW": "已登入的裝置"},
    "アカウントを作る": {"ko": "계정 만들기", "en-GB": "Create an account", "zh-TW": "建立帳號"},
    "ログインすると、保存した記事、CoreLab の進捗、VAL Tracker のお気に入りなどが、どの端末でも同じになります。ログインしなくても、すべてのサイトを今までどおり使えます。": {
        "ko": "로그인하면 저장한 기사, CoreLab 진행 상황, VAL Tracker 즐겨찾기 등이 어느 기기에서나 같아집니다. 로그인하지 않아도 모든 사이트를 지금까지처럼 쓸 수 있습니다.",
        "en-GB": "Sign in and your saved articles, CoreLab progress, VAL Tracker favourites and more are the same on every device. Without signing in, every site works just as before.",
        "zh-TW": "登入後，儲存的文章、CoreLab 進度、VAL Tracker 的我的最愛等在每台裝置上都一樣。不登入也能照常使用所有網站。",
    },
    "最後に使った日時": {"ko": "마지막 사용", "en-GB": "Last used", "zh-TW": "上次使用"},
    "端末 {n} 台": {"ko": "기기 {n}대", "en-GB": "Devices: {n}", "zh-TW": "{n} 台裝置"},
    "いまは、だれでもアカウントを作れます。": {
        "ko": "지금은 누구나 계정을 만들 수 있습니다.",
        "en-GB": "Anyone can create an account right now.",
        "zh-TW": "目前任何人都可以建立帳號。",
    },
    "いまは、owner の端末でだけアカウントを作れます。": {
        "ko": "지금은 owner의 기기에서만 계정을 만들 수 있습니다.",
        "en-GB": "Only the owner’s devices can create accounts right now.",
        "zh-TW": "目前只有 owner 的裝置可以建立帳號。",
    },
    "止めると全端末がログアウトし、解除するまで入れません。記録は残ります。": {
        "ko": "정지하면 모든 기기가 로그아웃되고 해제할 때까지 로그인할 수 없습니다. 기록은 남습니다.",
        "en-GB": "Suspending signs every device out and blocks sign-in until you lift it. The data is kept.",
        "zh-TW": "停用後所有裝置都會登出，解除前無法登入。紀錄會保留。",
    },
    "停止する": {"ko": "정지하기", "en-GB": "Suspend", "zh-TW": "停用"},
    "自分の履歴": {"ko": "내 기록", "en-GB": "My history", "zh-TW": "我的紀錄"},
    "{n} 人（上限 {most} 人）": {
        "ko": "{n}명(최대 {most}명)",
        "en-GB": "{n} of {most} at most",
        "zh-TW": "{n} 人（上限 {most} 人）",
    },
    "作成": {"ko": "생성", "en-GB": "Created", "zh-TW": "建立"},
    "全端末をログアウト": {"ko": "모든 기기 로그아웃", "en-GB": "Sign every device out", "zh-TW": "登出所有裝置"},
    "心当たりのないログインがあれば、パスワードを変えてください。": {
        "ko": "모르는 로그인이 있으면 비밀번호를 바꾸세요.",
        "en-GB": "If you see a sign-in that was not you, change your password.",
        "zh-TW": "如果有不是您本人的登入，請變更密碼。",
    },
    "この端末": {"ko": "이 기기", "en-GB": "This device", "zh-TW": "這台裝置"},
    "記録の同期": {"ko": "기록 동기화", "en-GB": "Sync", "zh-TW": "紀錄同步"},
}

_EN_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


def text(lang: str, ja: str, **values) -> str:
    """``ja`` in ``lang`` (Japanese when there is no translation), with ``{name}`` filled in."""
    return TEXTS.get(ja, {}).get(lang, ja).format(**values)


def month_day(lang: str, day: datetime) -> str:
    """A short date: 10月27日 / 27 Oct."""
    if lang == "en-GB":
        return f"{day.day} {_EN_MONTHS[day.month - 1][:3]}"
    if lang == "ko":
        return f"{day.month}월 {day.day}일"
    return f"{day.month}月{day.day}日"


def full_day(lang: str, day) -> str:
    """A date with its year: 2026年11月30日 / 30 November 2026 / 2026년 11월 30일."""
    if lang == "en-GB":
        return f"{day.day} {_EN_MONTHS[day.month - 1]} {day.year}"
    if lang == "ko":
        return f"{day.year}년 {day.month}월 {day.day}일"
    return f"{day.year}年{day.month}月{day.day}日"


def moment(lang: str, when: datetime) -> str:
    """A day and time: 11月19日 12:34 / 19 Nov 12:34 (the time where ``when`` is: JST on the portal)."""
    return f"{month_day(lang, when)} {when:%H:%M}"


def updated(lang: str, day: datetime) -> str:
    return {"ko": "업데이트 {d}", "en-GB": "Updated {d}", "zh-TW": "更新於 {d}"}.get(lang, "更新 {d}").format(
        d=month_day(lang, day)
    )


def chosen(environ) -> str:
    """The visitor's language: the ``lang`` cookie, else the browser's first language we have, else Japanese."""
    cookie = SimpleCookie()
    try:
        cookie.load(environ.get("HTTP_COOKIE", ""))
    except Exception:  # a malformed cookie header is no choice
        cookie = SimpleCookie()
    value = cookie[COOKIE].value if COOKIE in cookie else ""
    return value if value in LANGS else from_browser(environ.get("HTTP_ACCEPT_LANGUAGE", ""))


def from_browser(header: str) -> str:
    """Accept-Language to one of LANGS: zh-* reads Traditional Chinese, en-* British English; a browser
    that names none of ours gets English (more likely read than Japanese), one that sends nothing Japanese."""
    if not header.strip():
        return DEFAULT
    ranked = []
    for number, part in enumerate(header.split(",")):
        tag, _, rest = part.strip().partition(";")
        try:
            weight = float(rest.strip()[2:]) if rest.strip().startswith("q=") else 1.0
        except ValueError:
            weight = 0.0
        ranked.append((-weight, number, tag.strip().lower()))
    for weight, _, tag in sorted(ranked):
        if weight >= 0:
            continue
        for prefix, lang in (("ja", "ja"), ("ko", "ko"), ("zh", "zh-TW"), ("en", "en-GB")):
            if tag == prefix or tag.startswith(prefix + "-"):
                return lang
    return "en-GB"


def asked(environ) -> tuple[str, str] | None:
    """``?lang=<code>`` on a GET: (the code, the query to go on with), or None."""
    if environ.get("REQUEST_METHOD", "GET") not in ("GET", "HEAD"):
        return None
    pairs = parse_qsl(environ.get("QUERY_STRING", ""), keep_blank_values=True)
    values = [value for key, value in pairs if key == COOKIE]
    if not values or values[-1] not in LANGS:
        return None
    return values[-1], _without_lang(pairs) or _shown_before(environ)


def _without_lang(pairs) -> str:
    return urlencode([(key, value) for key, value in pairs if key != COOKIE])


def _shown_before(environ) -> str:
    """The query of the page the choice was made on. The menu's links say the language alone (the
    same on every page), so a search or a filter would be lost with it: the browser tells the
    address it comes from (``Referrer-Policy: same-origin`` on every site)."""
    try:
        page = urlsplit(environ.get("HTTP_REFERER", ""))
    except ValueError:
        return ""
    here = web.wsgi_text(environ.get("SCRIPT_NAME", "") + environ.get("PATH_INFO", ""))
    if page.netloc != environ.get("HTTP_HOST") or unquote(page.path) != here:
        return ""
    return _without_lang(parse_qsl(page.query, keep_blank_values=True))


#: Addresses a program reads again and again by itself: a feed in a reader, a calendar.
SUBSCRIBED = re.compile(r"\.(?:atom|xml|ics)$")


def speaking(environ, lang: str) -> dict:
    """``environ`` with ``lang`` as the choice, for this answer alone. ``/changes.atom?lang=ko`` is answered in Korean
    at once: a feed reader keeps no cookie and sends no language, so its address says it (a redirect to the address
    without it always came out in Japanese). The query stays as it is: a site's own feed names its language too."""
    others = [part.strip() for part in environ.get("HTTP_COOKIE", "").split(";")]
    kept = [part for part in others if part and part.partition("=")[0].strip() != COOKIE]
    return dict(environ, HTTP_COOKIE="; ".join([*kept, f"{COOKIE}={lang}"]))


def set_cookie(lang: str, secure: bool = False) -> tuple[str, str]:
    """The header that remembers ``lang`` for every site of this host."""
    return (
        "Set-Cookie",
        f"{COOKIE}={lang}; Path=/; Max-Age={COOKIE_SECONDS}; SameSite=Lax" + ("; Secure" if secure else ""),
    )


def menu(lang: str) -> str:
    """The language menu every site shows in its header: a <details> that needs no script
    (each choice is a link with ?lang=), the current language marked."""
    current = ' aria-current="true"'
    items = "".join(
        f'<li><a href="?{COOKIE}={code}" lang="{code}" hreflang="{code}"{current if code == lang else ""}>'
        f"{html.escape(NAMES[code])}</a></li>"
        for code in LANGS
    )
    label = html.escape(text(lang, "言語"))
    return (
        f'<details class="lang"><summary title="{label}" aria-label="{label}: {html.escape(NAMES[lang])}">'
        f'<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9c-2.5-2.6-3.8-5.6-3.8-9S9.5 5.6 12 3z"/></svg>'
        f"<span>{html.escape(NAMES[lang])}</span></summary><ul>{items}</ul></details>"
    )
