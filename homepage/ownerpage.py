"""持ち主のページ (``/owner`` under a public name, answered by homepage.server.Public): the login and, on a device that
is signed in, what only the owner does there: 保守用の合言葉 (homepage/ops.py), 死活通知 (deploy/diag.py sends it),
操作履歴 (homepage/accounts.py; 利用者の管理 and all of the history are in homepage/accountpages.py) and ログアウト.

Every button says what came of it, in its own part of the page (``SAID``), and its form names that part (``#...``), so a
phone goes there too. A change is answered with a redirect, so reading the page again never does it twice; only an
address that cannot be used comes back at once, still in its field.
"""

from __future__ import annotations

import html
import time
from datetime import datetime
from urllib.parse import parse_qs

from homepage import i18n, ops
from homepage.accounts import REFUSED
from homepage.pages import send, shell, small_page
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
HISTORY_SHOWN = 20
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
    "account-login": "コードでログイン",
    "account-wrong": "コード違い",
    "account-stopped": "停止中のコードでログインを拒否",
    "account-logout": "アカウントからログアウト",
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
    "admin-view": "owner がデータを表示",
    "admin-forget": "owner がデータの一部を削除",
    "admin-delete": "owner がアカウントを削除",
    "admin-open": "新規登録を再開",
    "admin-close": "新規登録を停止",
}
TEXTS = {
    "持ち主のログイン": {"ko": "소유자 로그인", "en-GB": "Owner sign-in", "zh-TW": "擁有者登入"},
    "このサイトの持ち主だけが使うページです。ログインすると、この端末ではすべての機能が使えます。": {
        "ko": "이 사이트의 소유자만 쓰는 페이지입니다. 로그인하면 이 기기에서 모든 기능을 쓸 수 있습니다.",
        "en-GB": "This page is for the owner of these sites. Once signed in, this device can use every feature.",
        "zh-TW": "這是網站擁有者專用的頁面。登入後，這台裝置就能使用所有功能。",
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
    "この端末は持ち主としてログインしています。公開中のページでも、すべての機能が使えます。": {
        "ko": "이 기기는 소유자로 로그인되어 있습니다. 공개 중인 페이지에서도 모든 기능을 쓸 수 있습니다.",
        "en-GB": "This device is signed in as the owner, so every feature works on the public pages too.",
        "zh-TW": "這台裝置已用擁有者身分登入，在公開的頁面上也能使用所有功能。",
    },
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
    "{when} に作った新しい合言葉は、まだ使われていません。使われるまでは、前のものも使えます。": {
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
    "新しいものが初めて使われたときに、前のものは止まります。": {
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
    "サーバーが止まったときに、メールで知らせてもらうための設定です。サーバーが 5 分ごとに下の URL へ合図を送り、合図が途絶えるか問題が見つかると、healthchecks.io などのサービスからメールが届きます。": {
        "ko": "서버가 멈췄을 때 메일로 알림을 받기 위한 설정입니다. 서버가 5분마다 아래 URL로 신호를 보내고, 신호가 끊기거나 문제가 발견되면 healthchecks.io 같은 서비스에서 메일이 옵니다.",
        "en-GB": "This gets you an e-mail when the server goes down. It pings the URL below every 5 minutes; when the pings stop or report a problem, a service such as healthchecks.io e-mails you.",
        "zh-TW": "這項設定會在伺服器停止時以電子郵件通知你。伺服器每 5 分鐘向下方的 URL 傳送訊號；訊號中斷或發現問題時，healthchecks.io 之類的服務就會寄信給你。",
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
    # 操作履歴
    "操作履歴": {"ko": "작업 기록", "en-GB": "Activity log", "zh-TW": "操作紀錄"},
    "全員のログインと設定の変更を、新しい順に {n} 件まで載せています。時刻は日本時間です。見覚えのないログインがあれば、サーバーでパスワードを決め直してください。すべての端末がログアウトされます。": {
        "ko": "모든 사용자의 로그인과 설정 변경을 최신순으로 {n}건까지 싣습니다. 시각은 일본 시간입니다. 모르는 로그인이 있으면 서버에서 비밀번호를 다시 정하세요. 모든 기기가 로그아웃됩니다.",
        "en-GB": "Everyone’s sign-ins and changes, newest first, up to {n}. Times are Japan time. If there is a sign-in you do not know, set a new password on the server: that signs every device out.",
        "zh-TW": "依新到舊列出所有人的登入與設定變更，最多 {n} 筆。時間為日本時間。若有不認得的登入，請在伺服器上重設密碼，所有裝置都會登出。",
    },
    "すべての履歴（メモ・削除）": {
        "ko": "전체 기록(메모·삭제)",
        "en-GB": "All history (notes, delete)",
        "zh-TW": "所有紀錄（備註、刪除）",
    },
    "アカウントを作った人の一覧です。記録の確認、名前の変更、停止、削除ができます。": {
        "ko": "계정을 만든 사용자의 목록입니다. 기록 확인, 이름 변경, 정지, 삭제를 할 수 있습니다.",
        "en-GB": "Everyone with an account. View what they have stored, rename, suspend or delete them.",
        "zh-TW": "已建立帳號的使用者清單。可以檢視紀錄、變更名稱、停用或刪除。",
    },
    "まだ記録がありません。": {"ko": "아직 기록이 없습니다.", "en-GB": "Nothing recorded yet.", "zh-TW": "尚無紀錄。"},
    "{n} 回": {"ko": "{n}회", "en-GB": "{n} times", "zh-TW": "{n} 次"},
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


def _when(lang: str, seconds: float) -> str:
    return i18n.moment(lang, datetime.fromtimestamp(seconds, JST))


def _button(do: str, part: str, words: str, look: str = "button quiet") -> str:
    """A form that is one button: ``do`` is what homepage.server.Public does with it."""
    return (
        f'<form method="post" action="/owner#{part}"><input type="hidden" name="do" value="{do}">'
        f'<button class="{look}" type="submit">{words}</button></form>'
    )


def _token_part(lang: str, say, host: str) -> str:
    """保守用の合言葉: which one is in use, the new one while it is shown, a button for the next."""
    known, shown = ops.tokens(), ops.shown_token()
    used, waiting = [one for one in known if one.used], [one for one in known if not one.used]
    if waiting:
        words = "{when} に作った新しい合言葉は、まだ使われていません。使われるまでは、前のものも使えます。"
        words = words if used else "{when} に作りました。まだ使われていません。"
        state = i18n.text(lang, words, when=_when(lang, waiting[-1].made))
    elif used and used[0].made > 0:
        state = i18n.text(lang, "使われています（{when} に作成）。", when=_when(lang, used[0].made))
    else:
        state = i18n.text(lang, "作成済みです。" if used else "いま使える合言葉はありません。")
    part = (
        f'<p class="lead">{mark(i18n.text(lang, "クラウドの作業環境が、サーバーの状態を読むために使う合言葉です。"), lang)}</p>'
        f'<p class="state">{mark(state, lang)}</p>'
    )
    if shown:
        words = "クラウド環境の設定を開き、Network secrets に次の 3 つを保存してください。ここに出るのは {n} 分間です。"
        rows = "".join(
            f'<dt>{name}</dt><dd><code class="copy" id="token-{name}">{html.escape(value)}</code>'
            f'<button class="button quiet" type="button" data-copy="token-{name}" data-done="{say("コピーしました")}"'
            f' aria-live="polite" hidden>{say("コピー")}</button></dd>'
            for name, value in (("Host", host), ("Header", "Authorization"), ("Value", f"Bearer {shown}"))
        )
        part += (
            f'<p>{mark(i18n.text(lang, words, n=round(ops.SHOWN_SECONDS / 60)), lang)}</p><dl class="token">{rows}</dl>'
        )
    else:
        part += _button("ops-token", "token", say("新しく作る" if known else "合言葉を作る"), "button")
    if known:
        part += (
            f'<p class="hint">{mark(i18n.text(lang, "新しいものが初めて使われたときに、前のものは止まります。"), lang)}</p>'
            f'<details class="more-in"><summary>{say("合言葉を止める")}</summary>'
            f"<p>{mark(i18n.text(lang, 'すぐに使えなくなります。新しく作って保存するまで、クラウドの作業環境はサーバーの状態を読めません。'), lang)}</p>"
            f"{_button('ops-token-end', 'token', say('止める'))}</details>"
        )
    return part


def _alive_part(lang: str, say, heartbeat: dict, typed: str, bad: bool) -> str:
    """死活通知: where the VM's signal goes and what came of the last one; ``typed``: an address to put right."""
    host, last = heartbeat["host"], heartbeat["last"]
    if not host:
        state = i18n.text(lang, "まだ設定されていません。")
    else:
        state = i18n.text(lang, "{host} へ送っています。", host=host) + (" " if lang in ("ko", "en-GB") else "")
        if last in ("", "off"):
            state += i18n.text(lang, "最初の合図は 5 分以内に送ります。")
        elif last.startswith("2"):  # the status it was answered with, and " fail" when there are alerts
            words = "前回は、問題があることを知らせました。" if last.endswith("fail") else "前回の合図は届きました。"
            state += i18n.text(lang, words)
        else:
            state += i18n.text(lang, "前回の合図は届きませんでした（{last}）。", last=last)
    intro = "サーバーが止まったときに、メールで知らせてもらうための設定です。サーバーが 5 分ごとに下の URL へ合図を送り、合図が途絶えるか問題が見つかると、healthchecks.io などのサービスからメールが届きます。"
    now = f'<p class="state">{mark(state, lang)}</p>'
    if host:
        now += f'<div class="settings-row">{_button("heartbeat-test", "alive", say("試しに送る"))}{_button("heartbeat-off", "alive", say("オフにする"))}</div>'
    label = say("別の URL に変える") if host else "ping URL"
    wrong = ' aria-invalid="true" aria-describedby="said"' if bad else ""
    return (
        f'<p class="lead">{mark(i18n.text(lang, intro), lang)}</p>{now}'
        '<form method="post" action="/owner#alive" class="signin"><input type="hidden" name="do" value="heartbeat">'
        f'<label for="hb">{label}</label>'
        f'<input id="hb" name="url" type="text" inputmode="url" value="{html.escape(typed)}" maxlength="300" required'
        f' placeholder="https://hc-ping.com/…" autocomplete="off" autocapitalize="off" spellcheck="false"{wrong}>'
        f'<button class="button" type="submit">{say("保存して試す")}</button></form>'
    )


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


def log(lang: str, rows, everyone: bool = False) -> str:
    """履歴（homepage.accounts.Store.log の行）を見るだけの一覧: 何を・いつ・どの端末で・どこから。``everyone``: だれの
    ものかと、owner のメモも。"""
    e = html.escape
    if not rows:
        return f"<p>{e(i18n.text(lang, 'まだ記録がありません。'))}</p>"
    lines = ""
    for row in rows:
        refused = ' class="refused"' if row["do"] in REFUSED else ""
        name = f"<span>{e(row['name'] or row['user'])}</span>" if everyone and (row["name"] or row["user"]) else ""
        memo = f"<p>{e(row['memo'])}</p>" if everyone and row["memo"] else ""
        lines += (
            f"<li{refused}><b>{action(lang, row)}{' · ' if name else ''}{name}</b>{stamp(row['at'])}"
            f"<p><span>{e(row['device'])}</span> <code>{e(' '.join(filter(None, (row['ip'] or '-', row['host']))))}</code></p>{memo}</li>"
        )
    return f'<ol class="log">{lines}</ol>'


def _users_part(lang: str) -> str:
    words = "アカウントを作った人の一覧です。記録の確認、名前の変更、停止、削除ができます。"
    link = html.escape(i18n.text(lang, "利用者の管理"))
    return (
        f'<p class="lead">{mark(i18n.text(lang, words), lang)}</p>'
        f'<p class="settings-row"><a class="button quiet" href="/owner/users">{link}</a></p>'
    )


def _history_part(lang: str, history) -> str:
    """操作履歴: 新しいものだけ。全部と、メモ・削除は /owner/log に。"""
    say = lambda ja: html.escape(i18n.text(lang, ja))  # noqa: E731
    words = "全員のログインと設定の変更を、新しい順に {n} 件まで載せています。時刻は日本時間です。見覚えのないログインがあれば、サーバーでパスワードを決め直してください。すべての端末がログアウトされます。"
    return (
        f'<p class="lead">{mark(i18n.text(lang, words, n=HISTORY_SHOWN), lang)}</p>{log(lang, history, everyone=True)}'
        f'<p class="settings-row"><a class="button quiet" href="/owner/log">{say("すべての履歴（メモ・削除）")}</a></p>'
    )


def owner_page(
    environ, start_response, state: str, problem: str = "", history=(), heartbeat=None, typed: str = "", wait: int = 0
):
    """``state``: "form" (the password), "in" (this device is the owner's) or "off" (no password set). ``problem``: a
    SIGN_IN_PROBLEMS key after a try (``wait``: seconds until the next one), or "bad-url" with what was ``typed``.
    ``history``: the newest operations (homepage.owner.history); ``heartbeat``: server.owner_heartbeat."""
    lang = i18n.chosen(environ)

    def say(ja: str) -> str:
        return html.escape(i18n.text(lang, ja))

    status, message = SIGN_IN_PROBLEMS.get(problem or ("off" if state == "off" else ""), ("200 OK", ""))
    if state == "off" and not problem:
        status = "200 OK"
    alert = ""
    if message:
        message = i18n.text(lang, message, n=max(1, -(-wait // 60)))
        alert = f'<p class="problem" id="said" role="alert">{mark(message, lang)}</p>'
    if state == "in":
        if problem == "bad-url":
            status = "400 Bad Request"
        body = _signed_in(environ, lang, say, alert, problem, history, heartbeat or {"host": "", "last": ""}, typed)
    else:
        body = _sign_in(lang, say, alert, state)
    return send(
        start_response,
        "text/html; charset=utf-8",
        body.encode() if isinstance(body, str) else body,
        "no-store",
        vary=True,
        status=status,
        environ=environ,
        extra=[("Retry-After", str(wait))] if wait else (),
        form=True,
    )


def _sign_in(lang: str, say, alert: str, state: str) -> bytes:
    heading, lead, form = say("持ち主のログイン"), "", ""
    if state == "form":
        words = "このサイトの持ち主だけが使うページです。ログインすると、この端末ではすべての機能が使えます。"
        lead = f'<p class="lead">{mark(i18n.text(lang, words), lang)}</p>'
        wrong = ' aria-invalid="true" aria-describedby="said"' if alert else ""
        form = (
            '<form method="post" action="/owner" class="signin">'
            '<input type="hidden" name="username" value="owner" autocomplete="username">'
            f'<label for="password">{say("パスワード")}</label>'
            f'<input id="password" name="password" type="password" autocomplete="current-password" required autofocus{wrong}>'
            f'<button class="open" type="submit">{say("ログイン")}</button></form>'
        )
    back = f'<p class="go"><a class="back" href="/"><span class="arrow-back" aria-hidden="true">←</span>{say("サイト一覧")}</a></p>'
    return small_page(lang, "/", heading, f"<h1>{heading}</h1>{lead}{alert}{form}{back}")


def _signed_in(environ, lang: str, say, alert: str, problem: str, history, heartbeat: dict, typed: str) -> str:
    code = "bad-url" if problem == "bad-url" else _done(environ)
    where, words, well = SAID.get(code, ("", "", True))
    if code == "token" and not ops.shown_token():  # its ten minutes are over, or it is in use already
        where = ""

    def part(name: str, title: str, inside: str) -> str:
        said = ""
        if name == where:
            look, role = ("done", "status") if well else ("problem", "alert")
            said = f'<p class="{look}" id="said" role="{role}">{mark(i18n.text(lang, words), lang)}</p>'
        return (
            f'<section class="notes-day settings-part" id="{name}" aria-labelledby="{name}-title">'
            f'<h2 id="{name}-title">{say(title)}</h2><div>{said}{inside}</div></section>'
        )

    lead = "この端末は持ち主としてログインしています。公開中のページでも、すべての機能が使えます。"
    main = (
        f'<div class="notes-head"><h1>{mark(i18n.text(lang, "持ち主のページ"), lang)}</h1>'
        f'<p class="lead">{mark(i18n.text(lang, lead), lang)}</p>{alert}'
        f'<div class="settings-row"><a class="button" href="/">{say("サイト一覧")}</a>'
        f'{_button("logout", "", say("ログアウト"))}</div></div><div class="notes-days">'
        + part("token", "保守用の合言葉", _token_part(lang, say, environ.get("HTTP_HOST", "")))
        + part("alive", "死活通知", _alive_part(lang, say, heartbeat, typed, code == "bad-url"))
        + part("users", "利用者", _users_part(lang))
        + part("log", "操作履歴", _history_part(lang, history))
        + "</div>"
    )
    head = '<meta name="robots" content="noindex">'
    return shell(lang, "/", say("持ち主のページ"), main, body="notes settings owner-page", head=head)
