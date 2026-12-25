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
    "持ち主としてログイン中です（ログアウト）": {
        "ko": "소유자로 로그인되어 있습니다 (로그아웃)",
        "en-GB": "Signed in as the owner (sign out)",
        "zh-TW": "已用擁有者身分登入（登出）",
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
    # 持ち主のログイン (/owner)
    "持ち主のログイン": {"ko": "소유자 로그인", "en-GB": "Owner sign-in", "zh-TW": "擁有者登入"},
    "このサイトの持ち主だけが使うページです。ログインすると、この端末ではすべての機能が使えます。": {
        "ko": "이 사이트의 소유자만 쓰는 페이지입니다. 로그인하면 이 기기에서 모든 기능을 쓸 수 있습니다.",
        "en-GB": "This page is for the owner of these sites. Once signed in, this device can use every feature.",
        "zh-TW": "這是網站擁有者專用的頁面。登入後，這台裝置就能使用所有功能。",
    },
    "この端末は持ち主としてログインしています。公開中のページでも、すべての機能が使えます。": {
        "ko": "이 기기는 소유자로 로그인되어 있습니다. 공개 중인 페이지에서도 모든 기능을 쓸 수 있습니다.",
        "en-GB": "This device is signed in as the owner, so every feature works on the public pages too.",
        "zh-TW": "這台裝置已用擁有者身分登入，在公開的頁面上也能使用所有功能。",
    },
    "パスワード": {"ko": "비밀번호", "en-GB": "Password", "zh-TW": "密碼"},
    "ログイン": {"ko": "로그인", "en-GB": "Sign in", "zh-TW": "登入"},
    "ログアウト": {"ko": "로그아웃", "en-GB": "Sign out", "zh-TW": "登出"},
    "保守用の合言葉": {"ko": "유지보수용 토큰", "en-GB": "Maintenance token", "zh-TW": "維護用權杖"},
    "保守用の合言葉を作る": {
        "ko": "유지보수용 토큰 만들기",
        "en-GB": "Make a maintenance token",
        "zh-TW": "產生維護用權杖",
    },
    "クラウド環境の Network secrets に保存してください。この画面を閉じると二度と表示されません。": {
        "ko": "클라우드 환경의 Network secrets에 저장하세요. 이 화면을 닫으면 다시 표시되지 않습니다.",
        "en-GB": "Save it in the cloud environment's Network secrets. It is not shown again once you leave this page.",
        "zh-TW": "請儲存到雲端環境的 Network secrets。離開此畫面後不會再顯示。",
    },
    "パスワードが違います。": {
        "ko": "비밀번호가 맞지 않습니다.",
        "en-GB": "That password is not right.",
        "zh-TW": "密碼不正確。",
    },
    "試した回数が多すぎます。少し待ってからもう一度どうぞ。": {
        "ko": "시도 횟수가 너무 많습니다. 잠시 후 다시 시도해 주세요.",
        "en-GB": "Too many tries. Please wait a little and try again.",
        "zh-TW": "嘗試次數過多，請稍候再試。",
    },
    "ログインはまだ設定されていません。": {
        "ko": "로그인이 아직 설정되지 않았습니다.",
        "en-GB": "Sign-in has not been set up yet.",
        "zh-TW": "尚未設定登入。",
    },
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
    "数分の設問で弱いところを見つけ、直すための課題を 7 日分組みます。答えはブラウザの外へ出ません。": {
        "ko": "몇 분이면 끝나는 문항으로 약한 부분을 찾고, 고치기 위한 7일 과제를 짜 줍니다. 답은 브라우저 밖으로 나가지 않습니다.",
        "en-GB": "A few minutes of questions find your weak spots and set seven days of practice to fix them. Your answers never leave the browser.",
        "zh-TW": "花幾分鐘作答，找出較弱的地方，並排好 7 天的課題來補強。答案不會離開瀏覽器。",
    },
    "稼働状況": {"ko": "가동 상태", "en-GB": "Status", "zh-TW": "運作狀態"},
    "リリースノート": {"ko": "릴리스 노트", "en-GB": "Release notes", "zh-TW": "版本資訊"},
    "各サイトの診断の結果をここに集め、サイトをまたいだ傾向、補うとよいところ、次にすることを出します。答えも結果もこのブラウザにだけ残り、サーバーには送りません。": {
        "ko": "각 사이트의 진단 결과를 여기에 모아 사이트를 아우르는 경향, 보완하면 좋은 점, 다음에 할 일을 보여 줍니다. 답도 결과도 이 브라우저에만 남고 서버로 보내지 않습니다.",
        "en-GB": "Results from every site come together here: how you tend to do things, what to work on and what to do next. Answers and results stay in this browser and are never sent to the server.",
        "zh-TW": "把各網站的診斷結果集中在這裡，列出跨網站的傾向、可以加強的地方與接下來可以做的事。回答與結果只留在這個瀏覽器，不會傳送到伺服器。",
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
    "この PC の確認、Windows の起動時に開く、通知の種類、ブックマーク、バックアップはアプリの中の設定にあります。ブラウザのこのページからは開けません。": {
        "ko": "이 PC 확인, Windows 시작 시 열기, 알림 종류, 북마크, 백업은 앱 안의 설정에 있습니다. 브라우저의 이 페이지에서는 열 수 없습니다.",
        "en-GB": "Checking this PC, opening with Windows, kinds of notification, bookmarks and backups are in the settings inside the app. They can't be opened from this page in a browser.",
        "zh-TW": "檢查這台 PC、Windows 啟動時開啟、通知種類、書籤與備份，都在應用程式內的設定裡。無法從瀏覽器的這個頁面開啟。",
    },
    "ウィンドウの右上のつまみの印（または Ctrl+,）を押す": {
        "ko": "창 오른쪽 위의 슬라이더 모양 버튼(또는 Ctrl+,)을 누릅니다",
        "en-GB": "Select the sliders icon at the top right of the window (or press Ctrl+,)",
        "zh-TW": "按視窗右上角的滑桿圖示（或 Ctrl+,）",
    },
    "タスクバーの右端にある Hangar のアイコンを右クリックして「PC アプリの設定」を選ぶ": {
        "ko": "작업 표시줄 오른쪽 끝의 Hangar 아이콘을 오른쪽 클릭하고 ‘PC 앱 설정’을 고릅니다",
        "en-GB": "Right-click the Hangar icon at the right end of the taskbar and choose “PC app settings”",
        "zh-TW": "在工作列右端的 Hangar 圖示上按右鍵，選擇「PC 應用程式設定」",
    },
    "Hangar のサイト一覧": {
        "ko": "Hangar의 사이트 목록",
        "en-GB": "Hangar's list of sites",
        "zh-TW": "Hangar 的網站列表",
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
    "新しい版が出るとアプリの中に知らせが出て、ボタン 1 つで入れ替わります": {
        "ko": "새 버전이 나오면 앱 안에 알림이 뜨고 버튼 하나로 교체됩니다",
        "en-GB": "When a new version is out, the app tells you and replaces itself with one button",
        "zh-TW": "有新版本時，應用程式內會出現通知，按一個按鈕即可更新",
    },
    "操作履歴": {
        "ko": "작업 기록",
        "en-GB": "Activity log",
        "zh-TW": "操作紀錄",
    },
    "日時（日本時間）": {
        "ko": "일시(일본 시간)",
        "en-GB": "When (Japan time)",
        "zh-TW": "時間（日本時間）",
    },
    "操作": {
        "ko": "작업",
        "en-GB": "Action",
        "zh-TW": "操作",
    },
    "接続元": {
        "ko": "접속 위치",
        "en-GB": "From",
        "zh-TW": "來源",
    },
    "端末": {
        "ko": "기기",
        "en-GB": "Device",
        "zh-TW": "裝置",
    },
    "パスワード違い": {
        "ko": "비밀번호 틀림",
        "en-GB": "Wrong password",
        "zh-TW": "密碼錯誤",
    },
    "試行が多すぎて拒否": {
        "ko": "시도가 너무 많아 거부",
        "en-GB": "Refused: too many tries",
        "zh-TW": "嘗試過多而拒絕",
    },
    "保守用の合言葉を作成": {
        "ko": "유지보수 토큰 생성",
        "en-GB": "Maintenance token made",
        "zh-TW": "建立維護用通行碼",
    },
    "死活通知の URL を保存": {
        "ko": "생존 알림 URL 저장",
        "en-GB": "Heartbeat URL saved",
        "zh-TW": "已儲存存活通知 URL",
    },
    "死活通知をオフ": {
        "ko": "생존 알림 끔",
        "en-GB": "Heartbeat turned off",
        "zh-TW": "已關閉存活通知",
    },
    "送信先: {host}（最後の結果: {last}）": {
        "ko": "보낼 곳: {host} (마지막 결과: {last})",
        "en-GB": "Sending to: {host} (last result: {last})",
        "zh-TW": "傳送至：{host}（上次結果：{last}）",
    },
    "まだ設定されていません。": {
        "ko": "아직 설정되지 않았습니다.",
        "en-GB": "Not set yet.",
        "zh-TW": "尚未設定。",
    },
    "死活通知": {
        "ko": "생존 알림",
        "en-GB": "Heartbeat",
        "zh-TW": "存活通知",
    },
    "VM が 5 分ごとにこの URL へ合図を送ります。合図が途絶えるか問題があると、そのサービス（healthchecks.io など）からメールが届きます。空にして保存するとオフ。": {
        "ko": "VM이 5분마다 이 URL로 신호를 보냅니다. 신호가 끊기거나 문제가 있으면 그 서비스(healthchecks.io 등)에서 메일이 옵니다. 비워서 저장하면 꺼집니다.",
        "en-GB": "The VM pings this URL every 5 minutes. If the pings stop or something is wrong, that service (healthchecks.io, for example) e-mails you. Save it empty to turn it off.",
        "zh-TW": "VM 每 5 分鐘向此 URL 傳送訊號。訊號中斷或出現問題時，該服務（例如 healthchecks.io）會寄信通知。留空儲存即關閉。",
    },
    "ping URL（https://）": {
        "ko": "ping URL (https://)",
        "en-GB": "Ping URL (https://)",
        "zh-TW": "ping URL（https://）",
    },
    "保存": {
        "ko": "저장",
        "en-GB": "Save",
        "zh-TW": "儲存",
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
    "ここで選んだものは、このブラウザで開く全サイト（{names}）に同じに効きます。サーバーには送りません（通知だけは配信先を預かります）。": {
        "ko": "여기서 고른 설정은 이 브라우저로 여는 모든 사이트({names})에 똑같이 적용됩니다. 서버에는 보내지 않습니다(알림만 받을 주소를 맡아 둡니다).",
        "en-GB": "What you choose here applies to every site you open in this browser ({names}). Nothing is sent to the server, except where to deliver notifications if you turn them on.",
        "zh-TW": "這裡選的設定，會同樣套用到這個瀏覽器開啟的所有網站（{names}）。不會傳到伺服器（只有通知會保存傳送位址）。",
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
