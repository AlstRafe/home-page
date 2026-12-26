"""持ち主のページ (``/owner`` under a public name, answered by homepage.server.Public): the login and, on a device that
is signed in, the board (every site, the VM and what to look at, at a glance), the ways to the pages of each site that
only the owner has (sites.toml ``owner_links``) and what only the owner does here: 利用者 and 操作履歴 (homepage/accounts.py;
managing them is homepage/accountpages.py), 保守用の合言葉 (homepage/ops.py), 死活通知 (deploy/diag.py sends it) and
ログアウト. Its look: ownerpage.css over floor.css.

Every button says what came of it, in its own part of the page (``SAID``), and its form names that part (``#...``), so a
phone goes there too. A change is answered with a redirect, so reading the page again never does it twice; only an
address that cannot be used comes back at once, still in its field.
"""

from __future__ import annotations

import html
import math
import re
import time
from datetime import datetime
from itertools import groupby
from urllib.parse import parse_qs

from homepage import health, i18n, ops, status
from homepage.accounts import REFUSED
from homepage.owner import HINTS, device
from homepage.pages import send, shell, stencil
from homepage.phrases import mark
from homepage.status import JST

#: What the login page says after a try (homepage.owner.Owner.login), and its status.
SIGN_IN_PROBLEMS = {
    "wrong": ("401 Unauthorized", "パスワードが違います。"),
    "busy": ("429 Too Many Requests", "試した回数が多すぎます。約 {n} 分後にもう一度どうぞ。"),
    "off": ("403 Forbidden", "ログインはまだ設定されていません。"),
    "expired": ("401 Unauthorized", "ログインが切れています。もう一度ログインしてください。"),
    "refused": (
        "403 Forbidden",
        "この操作は受け付けられませんでした。ページを開き直してから、もう一度どうぞ。",
    ),
}
#: What a button came to (``/owner?done=...``): the part of the page that says it, the words, whether it went well.
SAID = {
    "token": ("token", "新しい合言葉を作りました。", True),
    "token-end": ("token", "合言葉を止めました。", True),
    "saved": ("alive", "保存しました。試しに送った合図も届きました。", True),
    "saved-lost": (
        "alive",
        "保存しましたが、試しに送った合図は届きませんでした。URL を確かめてください。",
        False,
    ),
    "tested": ("alive", "試しに送った合図が届きました。", True),
    "tested-lost": ("alive", "試しに送った合図は届きませんでした。URL を確かめてください。", False),
    "off": ("alive", "死活通知をオフにしました。", True),
    "bad-url": (
        "alive",
        "この URL は使えません。サービスに表示された、https:// から始まる URL を貼り付けてください。",
        False,
    ),
}
#: Said for so long only: a phone that opens its old tab again the next day has saved nothing.
SAID_SECONDS = 300
#: So many of the newest entries of 操作履歴 are on this page.
HISTORY_SHOWN = 8
#: 操作履歴 (homepage.accounts.Store.record) の言葉.
HISTORY_WORDS = {
    "login": "ログイン",
    "wrong": "パスワード違い",
    "busy": "試行が多すぎて拒否",
    "logout": "ログアウト",
    "ops-token": "保守用の合言葉を作成",
    "ops-token-end": "保守用の合言葉を停止",
    "heartbeat": "死活通知の URL を保存",
    "heartbeat-off": "死活通知をオフ",
    "account-new": "アカウントを作成",
    "account-login": "アカウントにログイン",
    "account-wrong": "ID かパスワード違い",
    "account-stopped": "停止中のアカウントのログインを拒否",
    "account-logout": "アカウントからログアウト",
    "account-password": "ID・パスワードを変更",
    "account-code": "コードを作り直し",
    "account-device": "端末をログアウト",
    "account-name": "名前を変更",
    "account-export": "データを書き出し",
    "account-delete": "退会",
    "account-owner": "owner に変更",
    "admin-name": "owner が名前を変更",
    "admin-stop": "owner が停止",
    "admin-start": "owner が停止を解除",
    "admin-signout": "owner が端末をログアウト",
    "admin-password": "owner が仮のパスワードを作成",
    "admin-view": "owner がデータを表示",
    "admin-forget": "owner がデータの一部を削除",
    "admin-delete": "owner がアカウントを削除",
    "admin-open": "新規登録を再開",
    "admin-close": "新規登録を停止",
}
#: The ways in: the one of this device is marked in the history.
ENTERED = ("login", "account-login", "account-new")
#: The board's lamps: the pieces of a level meter; from when the CPU, the free memory and the free disk space are worth
#: a look (the budgets of deploy/diag.py); for how long the VM's own check and its last backup are fresh.
PIECES, BUSY, LEAST_MEMORY, LEAST_DISK = 24, 0.4, 60 * 1024**2, 2 * 1000**3
CHECK_SECONDS, BACKUP_SECONDS = 15 * 60, 49 * 3600
#: The forms of diag.py's warnings, for the other languages.
ALERTS = (
    "{name} の CPU {share}（予算 {most}）",
    "{name} のメモリ {now} MB（MemoryHigh {most} MB の {share} 超）",
    "VM の空きメモリ {now} MB（{least} MB 未満）",
    "ディスクの空き {now} GB（{least} GB 未満）",
    "CPU 待ち {now}%（5 分平均、{most}% 超）",
    "サイトのプロセスが答えません: {name}",
)
TEXTS = {
    "持ち主のログイン": {"ko": "소유자 로그인", "en-GB": "Owner sign-in", "zh-TW": "擁有者登入"},
    "このサイトの持ち主だけが使うページです。": {
        "ko": "이 사이트의 소유자만 쓰는 페이지입니다.",
        "en-GB": "This page is for the owner of these sites.",
        "zh-TW": "這是網站擁有者專用的頁面。",
    },
    "パスワード": {"ko": "비밀번호", "en-GB": "Password", "zh-TW": "密碼"},
    "ログイン": {"ko": "로그인", "en-GB": "Sign in", "zh-TW": "登入"},
    "ログアウト": {"ko": "로그아웃", "en-GB": "Sign out", "zh-TW": "登出"},
    "パスワードが違います。": {
        "ko": "비밀번호가 맞지 않습니다.",
        "en-GB": "That password is not right.",
        "zh-TW": "密碼不正確。",
    },
    "試した回数が多すぎます。約 {n} 分後にもう一度どうぞ。": {
        "ko": "시도 횟수가 너무 많습니다. 약 {n}분 후에 다시 시도해 주세요.",
        "en-GB": "Too many tries. Please try again in about {n} min.",
        "zh-TW": "嘗試次數過多，請約 {n} 分鐘後再試。",
    },
    "ログインはまだ設定されていません。": {
        "ko": "로그인이 아직 설정되지 않았습니다.",
        "en-GB": "Sign-in has not been set up yet.",
        "zh-TW": "尚未設定登入。",
    },
    "ログインが切れています。もう一度ログインしてください。": {
        "ko": "로그인이 풀렸습니다. 다시 로그인해 주세요.",
        "en-GB": "This device is no longer signed in. Please sign in again.",
        "zh-TW": "登入已失效，請重新登入。",
    },
    "この操作は受け付けられませんでした。ページを開き直してから、もう一度どうぞ。": {
        "ko": "이 작업은 처리되지 않았습니다. 페이지를 다시 연 뒤 시도해 주세요.",
        "en-GB": "That did not go through. Please open this page again and retry.",
        "zh-TW": "無法處理這項操作，請重新開啟頁面後再試一次。",
    },
    "持ち主のページ": {"ko": "소유자 페이지", "en-GB": "Owner’s page", "zh-TW": "擁有者頁面"},
    "この端末は {when} からログインしています。": {
        "ko": "이 기기는 {when}부터 로그인되어 있습니다.",
        "en-GB": "This device has been signed in since {when}.",
        "zh-TW": "這台裝置自 {when} 起登入。",
    },
    # いまの状態
    "確かめるところが {n} 件あります": {
        "ko": "확인할 것이 {n}건 있습니다",
        "en-GB": "{n} to look at",
        "zh-TW": "有 {n} 項需要確認",
    },
    "30 日 {rate}": {"ko": "30일 {rate}", "en-GB": "30 d {rate}", "zh-TW": "30 天 {rate}"},
    "いまの記録がありません: {names}": {
        "ko": "현재 기록이 없습니다: {names}",
        "en-GB": "No current record: {names}",
        "zh-TW": "目前沒有紀錄：{names}",
    },
    "点検 {when}": {"ko": "점검 {when}", "en-GB": "Checked {when}", "zh-TW": "檢查 {when}"},
    "90 日の記録": {"ko": "90일 기록", "en-GB": "90-day record", "zh-TW": "90 天紀錄"},
    "CPU 待ち": {"ko": "CPU 대기", "en-GB": "CPU wait", "zh-TW": "CPU 等待"},
    "メモリ": {"ko": "메모리", "en-GB": "Memory", "zh-TW": "記憶體"},
    "ディスク": {"ko": "디스크", "en-GB": "Disk", "zh-TW": "磁碟"},
    "バックアップ": {"ko": "백업", "en-GB": "Backup", "zh-TW": "備份"},
    "空き {size}": {"ko": "여유 {size}", "en-GB": "{size} free", "zh-TW": "剩餘 {size}"},
    "{n} 時間前": {"ko": "{n}시간 전", "en-GB": "{n} h ago", "zh-TW": "{n} 小時前"},
    "{n} 日前": {"ko": "{n}일 전", "en-GB": "{n} days ago", "zh-TW": "{n} 天前"},
    "なし": {"ko": "없음", "en-GB": "None", "zh-TW": "無"},
    "バックアップがありません。": {
        "ko": "백업이 없습니다.",
        "en-GB": "There is no backup.",
        "zh-TW": "沒有備份。",
    },
    "{when} からバックアップがありません。": {
        "ko": "{when} 이후의 백업이 없습니다.",
        "en-GB": "No backup since {when}.",
        "zh-TW": "自 {when} 起沒有新的備份。",
    },
    "VM の点検が {when} から止まっています。": {
        "ko": "VM 점검이 {when}부터 멈춰 있습니다.",
        "en-GB": "The VM’s own check has not run since {when}.",
        "zh-TW": "VM 的檢查自 {when} 起停止了。",
    },
    "{name} の CPU {share}（予算 {most}）": {
        "ko": "{name}의 CPU {share} (예산 {most})",
        "en-GB": "CPU of {name}: {share} (budget {most})",
        "zh-TW": "{name} 的 CPU {share}（預算 {most}）",
    },
    "{name} のメモリ {now} MB（MemoryHigh {most} MB の {share} 超）": {
        "ko": "{name}의 메모리 {now} MB (MemoryHigh {most} MB의 {share} 초과)",
        "en-GB": "Memory of {name}: {now} MB (over {share} of MemoryHigh, {most} MB)",
        "zh-TW": "{name} 的記憶體 {now} MB（超過 MemoryHigh {most} MB 的 {share}）",
    },
    "VM の空きメモリ {now} MB（{least} MB 未満）": {
        "ko": "VM의 여유 메모리 {now} MB ({least} MB 미만)",
        "en-GB": "Free memory of the VM: {now} MB (under {least} MB)",
        "zh-TW": "VM 的可用記憶體 {now} MB（低於 {least} MB）",
    },
    "ディスクの空き {now} GB（{least} GB 未満）": {
        "ko": "디스크 여유 {now} GB ({least} GB 미만)",
        "en-GB": "Free disk space: {now} GB (under {least} GB)",
        "zh-TW": "磁碟剩餘 {now} GB（低於 {least} GB）",
    },
    "CPU 待ち {now}%（5 分平均、{most}% 超）": {
        "ko": "CPU 대기 {now}% (5분 평균, {most}% 초과)",
        "en-GB": "CPU wait: {now}% (5-minute average, over {most}%)",
        "zh-TW": "CPU 等待 {now}%（5 分鐘平均，超過 {most}%）",
    },
    "サイトのプロセスが答えません: {name}": {
        "ko": "사이트 프로세스가 응답하지 않습니다: {name}",
        "en-GB": "A site’s process does not answer: {name}",
        "zh-TW": "網站的程序沒有回應：{name}",
    },
    "持ち主だけのページ": {"ko": "소유자 전용 페이지", "en-GB": "For the owner only", "zh-TW": "擁有者專用頁面"},
    # 保守用の合言葉
    "保守用の合言葉": {"ko": "유지보수용 토큰", "en-GB": "Maintenance token", "zh-TW": "維護用權杖"},
    "クラウドの作業環境が、サーバーの状態を読むために使う合言葉です。": {
        "ko": "클라우드 작업 환경이 서버 상태를 읽을 때 쓰는 토큰입니다.",
        "en-GB": "The cloud workspace uses this token to read the server’s state.",
        "zh-TW": "雲端工作環境用這組權杖讀取伺服器狀態。",
    },
    "いま使える合言葉はありません。": {
        "ko": "지금 쓸 수 있는 토큰이 없습니다.",
        "en-GB": "There is no working token right now.",
        "zh-TW": "目前沒有可用的權杖。",
    },
    "作成済みです。": {"ko": "만들어져 있습니다.", "en-GB": "One has been made.", "zh-TW": "已建立。"},
    "使われています（{when} に作成）。": {
        "ko": "사용 중입니다({when} 생성).",
        "en-GB": "In use (made {when}).",
        "zh-TW": "使用中（{when} 建立）。",
    },
    "{when} に作りました。まだ使われていません。": {
        "ko": "{when}에 만들었습니다. 아직 사용되지 않았습니다.",
        "en-GB": "Made {when}. Not used yet.",
        "zh-TW": "{when} 建立，尚未使用。",
    },
    "{when} に作った新しい合言葉は、まだ使われていません。使われるまでは、古い合言葉も使えます。": {
        "ko": "{when}에 만든 새 토큰은 아직 사용되지 않았습니다. 사용되기 전까지는 이전 토큰도 쓸 수 있습니다.",
        "en-GB": "The new token made {when} has not been used yet. Until it is, the one before it still works.",
        "zh-TW": "{when} 建立的新權杖尚未使用。在它被使用之前，先前的權杖仍然有效。",
    },
    "新しい合言葉を作りました。": {
        "ko": "새 토큰을 만들었습니다.",
        "en-GB": "A new token is ready.",
        "zh-TW": "已建立新的權杖。",
    },
    "クラウド環境の設定を開き、Network secrets に次の 3 つを保存してください。ここに出るのは {n} 分間です。": {
        "ko": "클라우드 환경 설정을 열고 Network secrets에 다음 세 가지를 저장하세요. 여기에는 {n}분 동안만 표시됩니다.",
        "en-GB": "Open the cloud environment’s settings and save these three under Network secrets. They stay here for {n} minutes.",
        "zh-TW": "請開啟雲端環境的設定，將以下三項存到 Network secrets。這裡只顯示 {n} 分鐘。",
    },
    "コピー": {"ko": "복사", "en-GB": "Copy", "zh-TW": "複製"},
    "コピーしました": {"ko": "복사했습니다", "en-GB": "Copied", "zh-TW": "已複製"},
    "合言葉を作る": {"ko": "토큰 만들기", "en-GB": "Make a token", "zh-TW": "建立權杖"},
    "新しく作る": {"ko": "새로 만들기", "en-GB": "Make a new one", "zh-TW": "重新建立"},
    "新しい合言葉が使われると、古い合言葉は止まります。": {
        "ko": "새 토큰이 처음 사용되면 이전 토큰은 중지됩니다.",
        "en-GB": "The one before it stops when the new one is first used.",
        "zh-TW": "新的權杖第一次使用時，先前的權杖就會失效。",
    },
    "合言葉を止める": {"ko": "토큰 중지", "en-GB": "Stop the token", "zh-TW": "停用權杖"},
    "すぐに使えなくなります。新しく作って保存するまで、クラウドの作業環境はサーバーの状態を読めません。": {
        "ko": "바로 쓸 수 없게 됩니다. 새로 만들어 저장할 때까지 클라우드 작업 환경은 서버 상태를 읽을 수 없습니다.",
        "en-GB": "It stops working at once. The cloud workspace cannot read the server’s state until a new one is made and saved.",
        "zh-TW": "會立即失效。在重新建立並儲存之前，雲端工作環境無法讀取伺服器狀態。",
    },
    "止める": {"ko": "중지", "en-GB": "Stop", "zh-TW": "停用"},
    "合言葉を止めました。": {
        "ko": "토큰을 중지했습니다.",
        "en-GB": "The token has been stopped.",
        "zh-TW": "已停用權杖。",
    },
    # 死活通知
    "死活通知": {"ko": "생존 알림", "en-GB": "Heartbeat", "zh-TW": "存活通知"},
    "サーバーが止まると、メールで知らせます。サーバーが 5 分ごとに下の URL へ合図を送り、途絶えると healthchecks.io などのサービスがメールを出します。": {
        "ko": "서버가 멈추면 메일로 알립니다. 서버가 5분마다 아래 URL로 신호를 보내고, 끊기면 healthchecks.io 같은 서비스가 메일을 보냅니다.",
        "en-GB": "You get an e-mail when the server goes down: it pings the URL below every 5 minutes, and when the pings stop, a service such as healthchecks.io writes to you.",
        "zh-TW": "伺服器停止時會以電子郵件通知。伺服器每 5 分鐘向下方的 URL 傳送訊號，一旦中斷，healthchecks.io 之類的服務就會寄信。",
    },
    "まだ設定されていません。": {
        "ko": "아직 설정되지 않았습니다.",
        "en-GB": "Not set yet.",
        "zh-TW": "尚未設定。",
    },
    "{host} へ送っています。": {
        "ko": "{host}에 보내고 있습니다.",
        "en-GB": "Pinging {host}.",
        "zh-TW": "正在傳送至 {host}。",
    },
    "最初の合図は 5 分以内に送ります。": {
        "ko": "첫 신호는 5분 안에 보냅니다.",
        "en-GB": "The first ping goes out within 5 minutes.",
        "zh-TW": "第一個訊號會在 5 分鐘內送出。",
    },
    "前回の合図は届きました。": {
        "ko": "지난번 신호는 도착했습니다.",
        "en-GB": "The last ping arrived.",
        "zh-TW": "上次的訊號已送達。",
    },
    "前回は、問題があることを知らせました。": {
        "ko": "지난번에는 문제가 있다고 알렸습니다.",
        "en-GB": "The last ping reported a problem.",
        "zh-TW": "上次的訊號回報了問題。",
    },
    "前回の合図は届きませんでした（{last}）。": {
        "ko": "지난번 신호는 도착하지 않았습니다({last}).",
        "en-GB": "The last ping did not arrive ({last}).",
        "zh-TW": "上次的訊號未送達（{last}）。",
    },
    "別の URL に変える": {"ko": "다른 URL로 바꾸기", "en-GB": "Change the URL", "zh-TW": "更換 URL"},
    "保存して試す": {"ko": "저장하고 시험하기", "en-GB": "Save and test", "zh-TW": "儲存並測試"},
    "試しに送る": {"ko": "시험 신호 보내기", "en-GB": "Send a test ping", "zh-TW": "傳送測試訊號"},
    "オフにする": {"ko": "끄기", "en-GB": "Turn off", "zh-TW": "關閉"},
    "保存しました。試しに送った合図も届きました。": {
        "ko": "저장했습니다. 시험 신호도 도착했습니다.",
        "en-GB": "Saved. The test ping arrived too.",
        "zh-TW": "已儲存，測試訊號也已送達。",
    },
    "保存しましたが、試しに送った合図は届きませんでした。URL を確かめてください。": {
        "ko": "저장했지만 시험 신호가 도착하지 않았습니다. URL을 확인해 주세요.",
        "en-GB": "Saved, but the test ping did not arrive. Please check the URL.",
        "zh-TW": "已儲存，但測試訊號未送達，請確認 URL。",
    },
    "試しに送った合図が届きました。": {
        "ko": "시험 신호가 도착했습니다.",
        "en-GB": "The test ping arrived.",
        "zh-TW": "測試訊號已送達。",
    },
    "試しに送った合図は届きませんでした。URL を確かめてください。": {
        "ko": "시험 신호가 도착하지 않았습니다. URL을 확인해 주세요.",
        "en-GB": "The test ping did not arrive. Please check the URL.",
        "zh-TW": "測試訊號未送達，請確認 URL。",
    },
    "死活通知をオフにしました。": {
        "ko": "생존 알림을 껐습니다.",
        "en-GB": "The heartbeat is off.",
        "zh-TW": "已關閉存活通知。",
    },
    "この URL は使えません。サービスに表示された、https:// から始まる URL を貼り付けてください。": {
        "ko": "이 URL은 쓸 수 없습니다. 서비스에 표시된 https://로 시작하는 URL을 붙여 넣어 주세요.",
        "en-GB": "That URL cannot be used. Paste the one the service shows, starting with https://.",
        "zh-TW": "無法使用這個 URL，請貼上服務所顯示、以 https:// 開頭的 URL。",
    },
    # 利用者（ほかの言葉は i18n.py に）
    "利用者は {n} 人です。": {
        "ko": "사용자는 {n}명입니다.",
        "en-GB": "Accounts: {n}.",
        "zh-TW": "目前有 {n} 位使用者。",
    },
    # 操作履歴
    "操作履歴": {"ko": "작업 기록", "en-GB": "Activity log", "zh-TW": "操作紀錄"},
    "全員の操作を、新しい順に {n} 件まで、日本時間で載せています。見覚えのないログインがあれば、サーバーでパスワードを決め直してください。すべての端末がログアウトされます。": {
        "ko": "모든 사용자의 작업을 최신순으로 {n}건까지, 일본 시간으로 보여 줍니다. 모르는 로그인이 있으면 서버에서 비밀번호를 다시 정하세요. 모든 기기가 로그아웃됩니다.",
        "en-GB": "What everyone did, newest first, up to {n}, in Japan time. If there is a sign-in you do not know, set a new password on the server: that signs every device out.",
        "zh-TW": "依新到舊列出所有人的操作，最多 {n} 筆，時間為日本時間。若有不認得的登入，請在伺服器上重設密碼，所有裝置都會登出。",
    },
    "すべての履歴（メモ・削除）": {
        "ko": "전체 기록(메모·삭제)",
        "en-GB": "All history (notes, delete)",
        "zh-TW": "所有紀錄（備註、刪除）",
    },
    "まだ記録がありません。": {"ko": "아직 기록이 없습니다.", "en-GB": "Nothing recorded yet.", "zh-TW": "尚無紀錄。"},
    "{n} 回": {"ko": "{n}회", "en-GB": "{n} times", "zh-TW": "{n} 次"},
    "この端末": {"ko": "이 기기", "en-GB": "This device", "zh-TW": "這台裝置"},
    "パスワード違い": {"ko": "비밀번호 틀림", "en-GB": "Wrong password", "zh-TW": "密碼錯誤"},
    "試行が多すぎて拒否": {
        "ko": "시도가 너무 많아 거부",
        "en-GB": "Refused: too many tries",
        "zh-TW": "嘗試過多而拒絕",
    },
    "保守用の合言葉を作成": {
        "ko": "유지보수용 토큰 생성",
        "en-GB": "Maintenance token made",
        "zh-TW": "建立維護用權杖",
    },
    "保守用の合言葉を停止": {
        "ko": "유지보수용 토큰 중지",
        "en-GB": "Maintenance token stopped",
        "zh-TW": "停用維護用權杖",
    },
    "死活通知の URL を保存": {
        "ko": "생존 알림 URL 저장",
        "en-GB": "Heartbeat URL saved",
        "zh-TW": "已儲存存活通知 URL",
    },
    "死活通知をオフ": {"ko": "생존 알림 끔", "en-GB": "Heartbeat turned off", "zh-TW": "已關閉存活通知"},
}
i18n.TEXTS.update(TEXTS)


def done(code: str) -> str:
    """Where a button's redirect goes: the page, with what to say (a SAID key) and in which part."""
    return f"/owner?done={code}&at={int(time.time())}#{SAID[code][0]}"


def _done(environ) -> str:
    """The SAID key of the address, while it is news."""
    asked = parse_qs(environ.get("QUERY_STRING", ""))
    code, at = (asked.get("done") or [""])[0], (asked.get("at") or [""])[0]
    fresh = at.isascii() and at.isdecimal() and 0 <= time.time() - int(at) + 5 <= SAID_SECONDS
    return code if code in SAID and fresh else ""


def _when(lang: str, seconds: float, short: bool = False) -> str:
    """12月26日 01:05, in one piece on its line; ``short``: only 01:05 when that was today."""
    when = datetime.fromtimestamp(seconds, JST)
    if short and when.date() == datetime.now(JST).date():
        return f"{when:%H:%M}"
    return i18n.moment(lang, when).replace(" ", "\u00a0")


def _button(do: str, part: str, words: str, look: str = "button quiet") -> str:
    """A form that is one button: ``do`` is what homepage.server.Public does with it."""
    where = f"/owner#{part}" if part else "/owner"
    return (
        f'<form method="post" action="{where}"><input type="hidden" name="do" value="{do}">'
        f'<button class="{look}" type="submit">{words}</button></form>'
    )


def _sentences(words: str, lang: str) -> str:
    """Short sentences as HTML: each goes to a line of its own where the line has no room for all of it."""
    found = re.split(r"(?<=。)(?=.)|(?<=\.) (?=.)", words)
    return ("<wbr>" if "。" in words else " ").join(f'<span class="one">{mark(one, lang)}</span>' for one in found)


def _state(look: str, words: str, lang: str) -> str:
    """How it stands now, with its lamp: up, minor, down or off."""
    said = _sentences(words, lang)
    return f'<p class="state"><span class="lamp {look}" aria-hidden="true"></span><span>{said}</span></p>'


# -- the board: every site and the machine at a glance -------------------------------------------------


def _strip(looks: list[str]) -> str:
    """A bar of pieces side by side, a colour each (a picture: the CSP takes no width in a style="")."""
    paths: dict[str, str] = {}
    for index, look in enumerate(looks):
        paths[look] = paths.get(look, "") + f"M{index * 4} 0h3v6h-3z"
    pieces = "".join(f'<path class="{look}" d="{path}"/>' for look, path in paths.items())
    return (
        f'<svg class="strip" viewBox="0 0 {len(looks) * 4 - 1} 6" preserveAspectRatio="none" aria-hidden="true">'
        f"{pieces}</svg>"
    )


def _level(share: float) -> str:
    """How full it is, 0 to 1: a level meter."""
    lit = math.ceil(max(0.0, min(share, 1.0)) * PIECES)
    return _strip(["lit"] * lit + ["none"] * (PIECES - lit))


def _tile(look: str, name: str, value: str, note: str = "", strip: str = "", link: str = "", state: str = "") -> str:
    """One lamp of the board. The figures of ``value`` are drawn large; ``state`` is read out where only the lamp's
    colour says it."""
    e = html.escape
    value = re.sub(r"\d+", r"<b>\g<0></b>", e(value)) if value[:1].isdigit() else f"<strong>{e(value)}</strong>"
    inside = (
        f'<span class="t-name">{e(name)}</span><span class="t-value">{value}</span>'
        + (f'<span class="t-note">{e(note)}</span>' if note else "")
        + (f'<span class="unseen">{e(state)}</span>' if state else "")
        + strip
    )
    inside = f'<a href="{e(link)}">{inside}</a>' if link else f"<div>{inside}</div>"
    return f'<li class="tile {look}">{inside}</li>'


def _site_tiles(lang: str, rows, now: float) -> tuple[str, dict[str, list[str]]]:
    """A lamp for each line of /status, with its last 30 days, and the sites' names by state (health.now_state)."""
    uptime, today = health.read(), datetime.fromtimestamp(now, JST).date()
    tiles, states = "", {}
    for row in rows:
        state = health.now_state(row, uptime, now)
        look = state["state"]
        words = i18n.text(lang, {"up": "動いています", "down": "応答なし"}.get(look, "記録なし"))
        quick = look == "up" and state["ms"] is not None
        month = health.days(uptime, row.unit, today, health.MONTH)
        if look == "down":
            note = i18n.text(lang, "{when} から", when=_when(lang, state["since"], short=True))
        else:
            rate = health.rate(month)
            note = i18n.text(lang, "30 日 {rate}", rate=health.percent(rate)) if rate is not None else ""
        tiles += _tile(
            "site " + {"unknown": "off"}.get(look, look),
            row.name,
            f"{state['ms']} ms" if quick else words,
            note,
            _strip([health.day_look(answered, checks) for _, answered, checks in month]),
            row.link,
            words if quick else "",
        )
        states.setdefault(look, []).append(row.name)
    return tiles, states


def _last_backup(backups: list[str]) -> tuple[float, str]:
    """When deploy/backup.py made its newest copy (0: none) and how large it is ("news-instance-….tar.gz 1234 KB")."""
    for line in reversed(backups):
        try:
            name, amount, _ = line.split()
            made = datetime.strptime(name, "news-instance-%Y%m%d-%H%M%S.tar.gz")  # noqa: DTZ007 - this machine's time
            return made.timestamp(), status.size(int(amount) * 1024)
        except ValueError:  # one being written
            continue
    return 0.0, ""


def _machine_tiles(lang: str, machine: dict, checked: dict, now: float) -> str:
    """A lamp each for the CPU, the memory, the disk and the last backup, by the budgets of deploy/diag.py."""
    tiles = ""
    if "waiting" in machine:
        share = machine["waiting"]
        load = i18n.text(lang, "負荷 {load}", load=f"{machine['load']:.2f}") if "load" in machine else ""
        look = "minor" if share > BUSY else "up"
        tiles += _tile(look, i18n.text(lang, "CPU 待ち"), f"{share * 100:.0f} %", load, _level(share))
    if "memory" in machine:
        used, total = machine["memory"]
        free = i18n.text(lang, "空き {size}", size=status.size(total - used))
        look = "minor" if total - used < LEAST_MEMORY else "up"
        tiles += _tile(look, i18n.text(lang, "メモリ"), f"{used / total * 100:.0f} %", free, _level(used / total))
    if "disk" in machine:
        left, total = machine["disk"]
        free = i18n.text(lang, "空き {size}", size=status.size(left))
        look, share = "minor" if left < LEAST_DISK else "up", 1 - left / total
        tiles += _tile(look, i18n.text(lang, "ディスク"), f"{share * 100:.0f} %", free, _level(share))
    if checked:
        made, amount = _last_backup(checked["backups"])
        hours = max(0, int((now - made) // 3600))
        words = "{n} 時間前" if hours < 48 else "{n} 日前"
        value = i18n.text(lang, words, n=hours if hours < 48 else hours // 24) if made else i18n.text(lang, "なし")
        look = "up" if now - made < BACKUP_SECONDS else "minor"
        tiles += _tile(look, i18n.text(lang, "バックアップ"), value, amount)
    return tiles


def _alert(lang: str, text: str, names: dict[str, str]) -> str:
    """One of diag.py's warnings in ``lang`` (it writes them in Japanese, each in the form of an ALERTS line), with the
    site's name for its systemd unit (``names``)."""
    for form in ALERTS:
        pattern = re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>.+?)", re.escape(form))
        found = re.fullmatch(pattern, text)
        if found:
            said = found.groupdict()
            if "name" in said:
                said["name"] = names.get(said["name"], said["name"])
            return i18n.text(lang, form, **said)
    return text


def _findings(lang: str, overview: dict, checked: dict, unknown: list[str], now: float) -> list[str]:
    """What the owner should look at, each as HTML: the warnings of the VM's own check, a check, a record (``unknown``:
    the sites without one now) or a backup that has stopped, mistakes in sites.toml, what the deploy scripts left."""
    names = {row.unit: row.name for row in reversed(overview["rows"])}
    found = [_alert(lang, text, names) for text in checked.get("alerts", [])]
    if unknown:
        found.append(i18n.text(lang, "いまの記録がありません: {names}", names=" · ".join(unknown)))
    if checked and now - checked["at"] > CHECK_SECONDS:
        found.append(i18n.text(lang, "VM の点検が {when} から止まっています。", when=_when(lang, checked["at"])))
    if checked:
        made, _ = _last_backup(checked["backups"])
        if not made:
            found.append(i18n.text(lang, "バックアップがありません。"))
        elif now - made >= BACKUP_SECONDS:
            found.append(i18n.text(lang, "{when} からバックアップがありません。", when=_when(lang, made)))
    found = [re.sub(r"(?<=\d) (?=[MG]B)", "\u00a0", text) for text in [*found, *overview.get("problems", [])]]
    found = [mark(text, lang) for text in found]
    return found + overview.get("notes", [])


def _board(lang: str, say, overview: dict) -> str:
    now, checked = time.time(), ops.last_check()
    sites, states = _site_tiles(lang, overview["rows"], now)
    found = _findings(lang, overview, checked, states.get("unknown", []), now)
    if "down" in states:
        look, words = "down", i18n.text(lang, "応答していないサイトがあります")
    elif found:
        look, words = "minor", i18n.text(lang, "確かめるところが {n} 件あります", n=len(found))
    else:
        look, words = "up", i18n.text(lang, "すべて動いています")
    facts = []
    if checked:
        facts.append(html.escape(i18n.text(lang, "点検 {when}", when=_when(lang, checked["at"], short=True))))
    if overview.get("pending"):
        facts.append(say("新しいコードで再起動待ち"))
    facts.append(f'<a href="/status">{say("90 日の記録")}</a>')
    listed = "".join(f"<li>{text}</li>" for text in found)
    return (
        '<section class="bay board" aria-labelledby="now-title"><div class="board-head">'
        f'<h2 id="now-title"><span class="lamp {look}" aria-hidden="true"></span><span>{mark(words, lang)}</span></h2>'
        f"<p>{''.join(f'<span>{fact}</span>' for fact in facts)}</p></div>"
        + (f'<ul class="findings">{listed}</ul>' if listed else "")
        + f'<ul class="tiles">{sites}{_machine_tiles(lang, overview["machine"], checked, now)}</ul></section>'
    )


def _pages(pages, say) -> str:
    """The pages of each site that only the owner has, in the site's own colours (floor.css)."""
    e = html.escape
    label = say("持ち主だけのページ")
    listed = "".join(
        f'<section class="bay {bay}"><h2><a href="{e(address)}">{e(name)}</a></h2>'
        f'<nav class="now links-now" aria-label="{label}: {e(name)}"><ul>'
        + "".join(f'<li><a href="{e(where)}"><span>{e(text)}</span></a></li>' for text, where in links)
        + "</ul></nav></section>"
        for name, address, bay, links in pages
    )
    return f'<div class="own-sites">{listed}</div>' if listed else ""


# -- the parts with something to set -------------------------------------------------------------------


def _token_part(lang: str, say, host: str) -> str:
    """保守用の合言葉: which one is in use, the new one while it is shown, a button for the next."""
    known, shown = ops.tokens(), ops.shown_token()
    used, waiting = [one for one in known if one.used], [one for one in known if not one.used]
    if waiting:
        words = "{when} に作った新しい合言葉は、まだ使われていません。使われるまでは、古い合言葉も使えます。"
        words = words if used else "{when} に作りました。まだ使われていません。"
        state = _state("minor", i18n.text(lang, words, when=_when(lang, waiting[-1].made)), lang)
    elif used and used[0].made > 0:
        words = i18n.text(lang, "使われています（{when} に作成）。", when=_when(lang, used[0].made))
        state = _state("up", words, lang)
    else:
        words = i18n.text(lang, "作成済みです。" if used else "いま使える合言葉はありません。")
        state = _state("up" if used else "off", words, lang)
    about = "クラウドの作業環境が、サーバーの状態を読むために使う合言葉です。"
    part = f'<p class="desc">{mark(i18n.text(lang, about), lang)}</p>{state}'
    if shown:
        words = "クラウド環境の設定を開き、Network secrets に次の 3 つを保存してください。ここに出るのは {n} 分間です。"
        rows = "".join(
            f'<dt>{name}</dt><dd><code class="copy" id="token-{name}">{html.escape(value)}</code>'
            f'<button class="button quiet" type="button" data-copy="token-{name}" data-done="{say("コピーしました")}"'
            f' aria-live="polite" hidden>{say("コピー")}</button></dd>'
            for name, value in (("Host", host), ("Header", "Authorization"), ("Value", f"Bearer {shown}"))
        )
        part += (
            f"<p>{_sentences(i18n.text(lang, words, n=round(ops.SHOWN_SECONDS / 60)), lang)}</p>"
            f'<dl class="token">{rows}</dl>'
        )
    else:
        part += _button("ops-token", "token", say("新しく作る" if known else "合言葉を作る"), "button")
    if known:
        part += (
            f'<p class="hint">{mark(i18n.text(lang, "新しい合言葉が使われると、古い合言葉は止まります。"), lang)}</p>'
            f'<details class="more-in"><summary>{say("合言葉を止める")}</summary>'
            f"<p>{mark(i18n.text(lang, 'すぐに使えなくなります。新しく作って保存するまで、クラウドの作業環境はサーバーの状態を読めません。'), lang)}</p>"
            f"{_button('ops-token-end', 'token', say('止める'))}</details>"
        )
    return part


def _alive_part(lang: str, say, heartbeat: dict, typed: str, bad: bool) -> str:
    """死活通知: where the VM's signal goes and what came of the last one; ``typed``: an address to put right."""
    host, last = heartbeat["host"], heartbeat["last"]
    look = "off"
    if not host:
        state = i18n.text(lang, "まだ設定されていません。")
    else:
        state = i18n.text(lang, "{host} へ送っています。", host=host) + (" " if lang in ("ko", "en-GB") else "")
        if last in ("", "off"):
            look, words = "minor", "最初の合図は 5 分以内に送ります。"
        elif last.startswith("2"):  # the status it was answered with, and " fail" when there are alerts
            told = last.endswith("fail")
            look = "minor" if told else "up"
            words = "前回は、問題があることを知らせました。" if told else "前回の合図は届きました。"
        else:
            look, words = "down", "前回の合図は届きませんでした（{last}）。"
        state += i18n.text(lang, words, last=last)
    about = "サーバーが止まると、メールで知らせます。サーバーが 5 分ごとに下の URL へ合図を送り、途絶えると healthchecks.io などのサービスがメールを出します。"
    now = _state(look, state, lang)
    if host:
        now += (
            f'<div class="settings-row">{_button("heartbeat-test", "alive", say("試しに送る"))}'
            f"{_button('heartbeat-off', 'alive', say('オフにする'))}</div>"
        )
    label = say("別の URL に変える") if host else "ping URL"
    wrong = ' aria-invalid="true" aria-describedby="said"' if bad else ""
    return (
        f'<p class="desc">{mark(i18n.text(lang, about), lang)}</p>{now}'
        '<form method="post" action="/owner#alive" class="signin"><input type="hidden" name="do" value="heartbeat">'
        f'<label for="hb">{label}</label>'
        f'<input id="hb" name="url" type="text" inputmode="url" value="{html.escape(typed)}" maxlength="300" required'
        f' placeholder="https://hc-ping.com/…" autocomplete="off" autocapitalize="off" spellcheck="false"{wrong}>'
        f'<button class="button" type="submit">{say("保存して試す")}</button></form>'
    )


def _users_part(lang: str, say, many: int, anyone: bool) -> str:
    """利用者: how many have an account, whether anyone can make one, and the way to 利用者の管理."""
    door = "いまは、だれでもアカウントを作れます。" if anyone else "いまは、owner の端末でだけアカウントを作れます。"
    words = i18n.text(lang, "利用者は {n} 人です。", n=many) + (" " if lang in ("ko", "en-GB") else "")
    return (
        _state("up" if anyone else "off", words + i18n.text(lang, door), lang)
        + f'<p class="settings-row"><a class="button quiet" href="/owner/users">{say("利用者の管理")}</a></p>'
    )


def _history_part(lang: str, say, history, since: int, environ) -> str:
    """操作履歴: the newest of everyone's. All of it, with notes and deleting, is on /owner/log."""
    words = "全員の操作を、新しい順に {n} 件まで、日本時間で載せています。見覚えのないログインがあれば、サーバーでパスワードを決め直してください。すべての端末がログアウトされます。"
    return (
        f'<p class="desc">{mark(i18n.text(lang, words, n=HISTORY_SHOWN), lang)}</p>'
        f"{log(lang, history, since, environ, everyone=True)}"
        f'<p class="settings-row"><a class="button quiet" href="/owner/log">{say("すべての履歴（メモ・削除）")}</a></p>'
    )


# -- the history, also on the pages of homepage/accountpages.py -------------------------------------------


def stamp(at: float, seconds: bool = True) -> str:
    """日本時間の日時（秒まで）。"""
    when = datetime.fromtimestamp(at, JST)
    shown = f"{when:%Y-%m-%d %H:%M:%S}" if seconds else f"{when:%Y-%m-%d %H:%M}"
    return f'<time datetime="{when.isoformat(timespec="seconds")}">{shown}</time>'


def action(lang: str, row) -> str:
    """履歴の 1 行の「何をしたか」（続けて同じなら、その回数も）。"""
    name = mark(i18n.text(lang, HISTORY_WORDS.get(row["do"], row["do"])), lang)
    return name + (
        f" <span>{html.escape(i18n.text(lang, '{n} 回', n=row['times']))}</span>" if row["times"] > 1 else ""
    )


def _kind(name: str) -> list[str]:
    """「Chrome 150.0.7339.80 / Windows 11」 -> Chrome と Windows（ログインしたままの端末でも、版は変わる）。"""
    return [re.split(r"[\d(]", part)[0].strip() for part in name.split(" / ")[:2]]


def log(lang: str, rows, since: float, environ, everyone: bool = False) -> str:
    """履歴（homepage.accounts.Store.log の行）を見るだけの一覧: 日ごとに、時刻（秒まで）・したこと・端末と接続元。``since``:
    この端末（``environ``）がログインした時刻（その行に「この端末」）。``everyone``: だれのものかと、owner のメモも。"""
    e = html.escape
    if not rows:
        return f"<p>{e(i18n.text(lang, 'まだ記録がありません。'))}</p>"
    part, year, mine = "", datetime.now(JST).year, _kind(device(environ))
    for day, of_day in groupby(rows, lambda row: datetime.fromtimestamp(row["at"], JST).date()):
        lines = ""
        for row in of_day:
            when = datetime.fromtimestamp(row["at"], JST)
            done = f"<b>{action(lang, row)}</b>"
            if row["do"] in ENTERED and abs(row["at"] - since) <= 2 and _kind(row["device"]) == mine:
                done += f' <span class="this">{e(i18n.text(lang, "この端末"))}</span>'
            who = (row["name"] or row["user"]) if everyone else ""
            about = [e(" · ".join(filter(None, (who, row["device"]))))]
            if row["ip"]:
                about.append(f"<code>{e(row['ip'])}</code> {e(row['host'])}".strip())
            if everyone and row["memo"]:
                about.append(f"<strong>{e(row['memo'])}</strong>")
            refused = ' class="refused"' if row["do"] in REFUSED else ""
            lines += (
                f'<li{refused}><time datetime="{when.isoformat(timespec="seconds")}">{when:%H:%M:%S}</time>'
                f"<p>{done}</p>{''.join(f'<p>{line}</p>' for line in about)}</li>"
            )
        name = i18n.month_day(lang, day) if day.year == year else i18n.full_day(lang, day)
        part += f"<h3>{e(name)}</h3><ol>{lines}</ol>"
    return f'<div class="entries">{part}</div>'


# -- the page ------------------------------------------------------------------------------------------


def owner_page(
    environ,
    start_response,
    state: str,
    problem: str = "",
    history=(),
    heartbeat=None,
    typed: str = "",
    wait: int = 0,
    since: int = 0,
    overview=None,
    users=None,
):
    """``state``: "form" (the password), "in" (this device is the owner's) or "off" (no password set). ``problem``: a
    SIGN_IN_PROBLEMS key after a try (``wait``: seconds until the next one), or "bad-url" with what was ``typed``.
    ``history``: the newest operations (homepage.accounts.Store.log); ``heartbeat``: server.owner_heartbeat; ``since``:
    when this device signed in; ``overview``: homepage.Portal.overview (without it there is no board); ``users``: how
    many have an account, and whether anyone can make one."""
    lang = i18n.chosen(environ)

    def say(ja: str) -> str:
        return html.escape(i18n.text(lang, ja))

    status, message = SIGN_IN_PROBLEMS.get(problem or ("off" if state == "off" else ""), ("200 OK", ""))
    if state == "off" and not problem:
        status = "200 OK"
    alert = ""
    if message:
        message = i18n.text(lang, message, n=max(1, -(-wait // 60)))
        alert = f'<p class="problem" id="said" role="alert">{_sentences(message, lang)}</p>'
    if state == "in":
        if problem == "bad-url":
            status = "400 Bad Request"
        heartbeat = heartbeat or {"host": "", "last": ""}
        body = _signed_in(environ, lang, say, alert, problem, history, heartbeat, typed, since, overview or {}, users)
    else:
        body = _sign_in(lang, say, alert, state)
    return send(
        start_response,
        "text/html; charset=utf-8",
        body.encode(),
        "no-store",
        vary=True,
        status=status,
        environ=environ,
        extra=[("Accept-CH", HINTS), *([("Retry-After", str(wait))] if wait else [])],  # which device, for the history
        form=True,
    )


#: Not for search engines, and the bays' own look (floor.css) with this page's.
HEAD, STYLES = '<meta name="robots" content="noindex">', ("floor.css", "ownerpage.css")


def _sign_in(lang: str, say, alert: str, state: str) -> str:
    """The hangar with its shutter down, its name painted on it: the login on a sign that hangs there."""
    heading, lead, form = "持ち主のログイン", "", ""
    if state == "form":
        lead = f'<p class="lead">{mark(i18n.text(lang, "このサイトの持ち主だけが使うページです。"), lang)}</p>'
        wrong = ' aria-invalid="true" aria-describedby="said"' if alert else ""
        form = (
            '<form method="post" action="/owner" class="signin">'
            '<input type="hidden" name="username" value="owner" autocomplete="username">'
            f'<label for="password">{say("パスワード")}</label>'
            f'<input id="password" name="password" type="password" autocomplete="current-password" required autofocus{wrong}>'
            f'<button class="open" type="submit">{say("ログイン")}</button></form>'
        )
    back = f'<p class="go"><a class="back" href="/"><span class="arrow-back" aria-hidden="true">←</span>{say("サイト一覧")}</a></p>'
    main = f'<div class="sign"><h1>{mark(i18n.text(lang, heading), lang)}</h1>{lead}{alert}{form}{back}</div><div class="painted">{stencil("Hangar")}</div>'
    return shell(lang, "/", say(heading), main, body="shut", head=HEAD, foot=False, styles=STYLES)


def _signed_in(
    environ,
    lang: str,
    say,
    alert: str,
    problem: str,
    history,
    heartbeat: dict,
    typed: str,
    since: int,
    overview: dict,
    users,
) -> str:
    code = "bad-url" if problem == "bad-url" else _done(environ)
    where, words, well = SAID.get(code, ("", "", True))
    if code == "token" and not ops.shown_token():  # its ten minutes are over, or it is in use already
        where = ""

    def part(name: str, title: str, inside: str, look: str = "bay plain") -> str:
        said = ""
        if name == where:
            kind, role = ("done", "status") if well else ("problem", "alert")
            said = f'<p class="{kind}" id="said" role="{role}">{_sentences(i18n.text(lang, words), lang)}</p>'
        return (
            f'<section class="{look}" id="{name}" aria-labelledby="{name}-title">'
            f'<h2 id="{name}-title">{say(title)}</h2>{said}{inside}</section>'
        )

    lead = i18n.text(lang, "この端末は {when} からログインしています。", when=_when(lang, since or time.time()))
    main = (
        f'<div class="own-head"><h1>{mark(i18n.text(lang, "持ち主のページ"), lang)}</h1>'
        f'<p class="lead">{mark(lead, lang)}</p>{_button("logout", "", say("ログアウト"))}</div>{alert}'
        + (_board(lang, say, overview) if overview else "")
        + f'<div class="own-parts"><div class="own-bays">{_pages(overview.get("pages", ()), say)}'
        + (part("users", "利用者", _users_part(lang, say, *users)) if users else "")
        + part("token", "保守用の合言葉", _token_part(lang, say, environ.get("HTTP_HOST", "")))
        + part("alive", "死活通知", _alive_part(lang, say, heartbeat, typed, code == "bad-url"), "bay plain tall")
        + "</div>"
        + part("log", "操作履歴", _history_part(lang, say, history, since, environ), "own-log")
        + "</div>"
    )
    body = "notes settings owner-page" + (" still" if code or alert else "")
    return shell(lang, "/", say("持ち主のページ"), main, body=body, head=HEAD, styles=STYLES)
