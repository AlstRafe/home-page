# クラウドのサーバーで配信する（Oracle Cloud Always Free）

PC を切っても `/`・`/news`・`/infra`・`/val`・`/y2` が動き続けるように、Oracle Cloud の無料 VM で配信する。費用は 0 円（Always Free の範囲だけを使う）。

## しくみ

- **VM**: Oracle Cloud の Always Free、Arm の VM.Standard.A1.Flex（2 OCPU・12 GB、Ubuntu 24.04）
- **公開**: Tailscale Funnel（`https://<名前>.<tailnet>.ts.net/`）。ポート開放もドメインもいらない。移行のときに PC の今のアドレスを VM に引き継ぐので、配ったリンクはそのまま使える。ただし Funnel は接続のたびに暗号化の握手で 0.7〜5 秒かかるので、速くするには下の「直接配信」で VM から直接配信する（DuckDNS の無料の名前と Caddy）
- **コード**: GitHub の `home-page`・`news-site`・`infra-game`・`valorant-project`・`y2-converter`。VM が 1 分ごとに見に行き、**master** に push されたものに切り替える（`update.sh`。リポジトリの既定ブランチではなく、いつも master）。サーバーは新しいコードに自分で替わる（サイトは閉じない）
- **データ**: News Site の DB・設定・記事は VM の中（`/srv/sites/News Site/work/app` の `instance/` と `articles/`）。git には入れない。毎時の収集も VM で動く。毎日 4:30 ごろ `instance/` とアカウント（`/srv/sites/state/accounts.sqlite3`）を `/srv/sites/backup` に保存（14 日分）
- **止められないために**: Always Free の VM は「7 日間、CPU・ネットワーク・メモリがどれも 20% 未満」だと Oracle に回収されることがある。`keepalive.py` がメモリの 25%（4 GB 以上のとき）と、毎晩 3〜5 時（日本時間）の 2 時間だけ CPU を使う。日中は何もしない（1/8 OCPU の VM では、どんなに譲っても使った分だけサイトが遅くなるため）

## 初めてのとき（30 分ほど）

### 1. Tailscale の鍵を作る

[Tailscale の管理画面 → Settings → Keys](https://login.tailscale.com/admin/settings/keys) で **Generate auth key…**（Reusable はオフ、有効期限は 1 日でよい）。`tskey-auth-…` をコピーしておく。

### 2. Oracle Cloud に登録して VM を作る

1. https://signup.cloud.oracle.com/ で登録する（カードの登録はあるが、Always Free の範囲なら請求されない）。**ホーム・リージョンは後から変えられない**ので、Japan East (Tokyo) か Japan Central (Osaka) を選ぶ
2. メニュー → コンピュート → インスタンス → **インスタンスの作成**
   - イメージ: **Canonical Ubuntu 24.04**
   - シェイプ: Ampere → **VM.Standard.A1.Flex**、OCPU **2**・メモリ **12 GB**（「Always Free 対象」と出ていること）
   - ネットワーク: 既定のまま
   - SSH キー: **キーなし**でよい（入るのは Tailscale SSH）
   - ブート・ボリューム: 既定のまま（約 50 GB）
   - 拡張オプション → 管理 → 初期化スクリプト → **cloud-init スクリプトの貼付け**: [`cloud-init.sh`](cloud-init.sh) の中身を貼り、`TS_AUTHKEY` の行を 1. のキーに書き換える
3. **作成**。「容量不足（Out of capacity）」と出たら、OCPU 1・メモリ 6 GB に下げるか、時間をおいて作り直す（東京・大阪は可用性ドメインが 1 つだけ）。どうしても空かなければ Specialty and previous generation の VM.Standard.E2.1.Micro（AMD・1 GB、これも無料）でも動く（setup.sh が 2 GB のスワップを足す）
4. 数分で Tailscale の管理画面（Machines）に `sites` が出る。その行の「…」→ **Disable key expiry**（しないと 180 日で tailnet から外れ、公開も止まる）

### 3. PC から移す

Home Page のフォルダで:

```
py -3 deploy\migrate.py
```

1. VM を準備する。GitHub の鍵の登録ページの URL と鍵が 3 組出るので、それぞれのページで **Add deploy key** に貼る（Title は `sites-server`、Allow write access は付けない）→ Enter
2. 「続けますか？」で `y`: PC の毎時の収集を止め、記事・DB・設定・API キーを VM へ送り、PC のサーバー・自動起動・Funnel を止めて、今の公開アドレスを VM に渡す（PC は Tailscale で `<名前>-pc` になる）
3. 「公開アドレスが答えています」と出たら完了。PC は切ってよい

アドレスを引き継がず VM 自身の名前（`https://sites.<tailnet>.ts.net/`）で公開するなら `--new-address`。

## そのあと

- **変更は GitHub に push するだけ**（1 分以内に反映）。VM の中のファイルは直接書き換えない（次の反映で GitHub の内容に戻る）
- VM に入る: `ssh ubuntu@<名前>.<tailnet>.ts.net`（公開アドレスのホスト名。移行後は PC の元の名前なので、短い名前だと PC 自身を指してしまう）
- 記録: `journalctl -u homepage -u sites-update -u news-collector -n 50`
- 持ち主向けのページ（一覧の「持ち主向け」欄、News Site の設定）: tailnet の端末から `http://<名前>:5000/`、または下の「持ち主のログイン」でログインした端末から公開アドレスで
- 再起動: `sudo systemctl restart homepage`
- 外からの見え方: GitHub Actions の **Live site** が 6 時間ごとと master への push の後に公開アドレスを開き、各サイトのトップ・リンクのプレビュー画像・セキュリティのヘッダを確かめる（`deploy/livecheck.py`。PC で `py -3 deploy\livecheck.py` でもよい）。赤くなると GitHub からメールが来る
- News Site のデータだけ PC から送り直す: `py -3 deploy\migrate.py --host <名前> --data-only`（VM にあったデータは `/srv/sites/backup` に移る）
- 設定の入れ直し（何度実行してもよい）: `sudo bash "/srv/sites/Home Page/deploy/setup.sh"`

## リポジトリ（サイト）を足す

例: VAL Tracker（`valorant-project` → `/srv/sites/VALORANT-Project`、`/val`）。

1. `deploy/setup.sh` と `deploy/update.sh` の `repos()` に `<リポジトリ名> "<フォルダ名>"` を足し、`sites.toml` に `[[site]]` を足して master へ（フォルダは PC と同じ並び。まだ取得していないサイトは一覧に出ないだけ）
2. 公開リポジトリ（いまは全部）なら鍵は要らない: 1 分ほどで VM が HTTPS で取得する（2026-12-15 から）。非公開のときだけ、VM が鍵を作り、サイト一覧の持ち主欄（持ち主としてログインした端末で `https://haruxera.duckdns.org/`。スマホでよい）に登録先と鍵が出る。そのページの **Add deploy key** に鍵を貼る（Title は `sites-server`、Allow write access は付けない）。どちらも master ブランチが要る
3. 1 分ほどで VM が取得し、requirements.txt のパッケージを入れ、サーバーを再起動して読み込む（持ち主欄の鍵は消える）。PC から今すぐなら `ssh -t vm "sudo bash '/srv/sites/Home Page/deploy/setup.sh' --repos"`（鍵の表示、登録後にもう一度で取得）
4. 別のプロセスで動かすなら（重い仕事のあるサイト）: `deploy/systemd/homepage-<名前>.service`（`HOME_ONLY`・`HOME_PORT`）、`homepage.service` の `HOME_SPLIT`、`deploy/Caddyfile` の振り分け、`setup.sh` の `SITE_UNITS`・`site_ports`、`watchdog/main.go` の `Sites`（と `sh watchdog/build.sh`）・`diag.py` に足す（例: Y2 Converter `/y2` → 5003、優先度は最低）
5. 公開されたのを確かめてから、`deploy/livecheck.py` と `deploy/uptime.py` の確認先にそのサイトを足す

VM からの外向きの通信（HTTPS）は制限していないので、サイトが使う外部の API（VAL Tracker なら api.henrikdev.xyz・valorant-api.com・media.valorant-api.com）はそのまま使える。API キーが要るサイトは、持ち主のログインをした端末からそのサイトの設定ページで入れる（VAL Tracker は `/val/settings`）。

## 直接配信（Funnel より速い）

Funnel は Tailscale の中継を通るので、新しい接続のたびに 0.7〜5 秒待つ（VM の中なら 0.05 秒）。VM の 443 番で Caddy が直接答えるようにすると、この待ちがなくなる。費用は 0 円のまま。

1. https://www.duckdns.org/ で GitHub などでログイン → sub domain に `haruxera` → **add domain**。画面上部の **token** をコピーしておく
2. Oracle Cloud: メニュー → ネットワーキング → 仮想クラウド・ネットワーク → VM の VCN → セキュリティ・リスト → **Default Security List** → **イングレス・ルールの追加**: ソース CIDR `0.0.0.0/0`、宛先ポート範囲 `80,443` → 追加
3. PC で `ssh -t ubuntu@<名前>.<tailnet>.ts.net "sudo bash '/srv/sites/Home Page/deploy/setup.sh' --direct haruxera"` → token を貼って Enter（表示されない）。`公開アドレス: https://haruxera.duckdns.org/` と出れば完了

setup.sh が DuckDNS の名前をこの VM の公開 IP に向け（毎日 `sites-duckdns.timer` が見直す）、Caddy を入れて Let's Encrypt の証明書を取り（更新も Caddy）、VM のファイアウォール（iptables）で 80 と 443 を開ける。サーバーがこの名前を訪問者として扱うのは `sites.toml` の `[server] public` に書いてあるから。`moved_to` も書くと、Funnel のアドレスで開かれたページはこの名前へ転送される（307。POST は転送しない）。Funnel はそのまま動かしておく（古いリンクと tailnet のため）。

## 持ち主のログイン（Tailscale なしで全機能）

公開アドレスでは、だれでも訪問者として表示される（News Site の設定・取得の状況・保存・単語帳はなく、既読も残らない）。持ち主の端末はパスワードでログインすると、公開アドレスのままで全部使える。

1. PC で `ssh -t ubuntu@haruxera.duckdns.org "sudo bash '/srv/sites/Home Page/deploy/setup.sh' --owner"` → パスワード（10 文字以上）を 2 回。表示されない
2. 各端末で `https://haruxera.duckdns.org/owner` を開いてログイン（400 日覚えている）。ログインした端末では、同じアドレスが「持ち主のページ」（全サイトと VM の状態、持ち主だけのページへの入口、利用者・保守用の合言葉・死活通知・操作履歴・ログアウト）になる

パスワードは scrypt のハッシュだけが `/srv/sites/state/owner.json` に残る。決め直すと、すべての端末がログアウトされる。やめるときは `--owner off`。パスワードの間違いは全体で 1 分に 5 回・1 時間に 20 回まで。

VM へは鍵の SSH でも入れる（Tailscale がなくてよい）: PC の公開鍵を VM の `~ubuntu/.ssh/authorized_keys` に足して `ssh ubuntu@haruxera.duckdns.org`。鍵がなくなったときは Oracle Cloud のコンソール（インスタンス → コンソール接続 / Cloud Shell）から足し直す。

## 止まったとき・見張り（2026-12-17）

- **予備のサイト**: https://alstrafe.github.io/home-page/（GitHub Pages、`.github/workflows/mirror.yml` が毎日作る）。CoreLab の写しと各サイトへのリンク。VM ごと止まったときのため
- **フェイルオーバー**: サイトのプロセスが答えないと、Caddy が CoreLab を自分でフォルダから配り、ほかのページには [`fallback/index.html`](fallback/index.html)（原因・戻る目安・予備のサイト、20 秒ごとに読み直す 503）を返す。Caddy が読めるのは `/run/sites/` に読み取り専用で見せたこの 2 つのフォルダだけ（`systemd/run-sites-*.mount`）。案内ページは `/_down` でいつでも見られ、`livecheck.py` が毎回確かめる
- **外形監視**: Uptime（15 分ごと、GitHub の都合でよく遅れる）が止まると issue「サイトが答えていません」。`OPS_TOKEN` の Actions secret があると VM の中の警告（CPU・メモリの予算、ディスク、答えないプロセス、この 1 時間の例外）も issue「VM の警告（予算・エラー）」に
- **死活通知**: `/owner`（ログイン中）に healthchecks.io などの ping URL を入れて「保存して試す」を押すと、すぐに 1 度送って届いたかを表示し、あとは VM が 5 分ごとに合図を送る（問題があれば `/fail`）。合図が途絶えるとそのサービスからメールが来る。GitHub の cron より確実
- **予算**: `deploy/diag.py` の `CPU_BUDGET`（プロセスごとの CPU、5 分平均）、`MemoryHigh` の 90 %、空きメモリ 60 MB、ディスク 2 GB、CPU 待ち 40 %。2 回続いたら警告（`/_ops` の `diag.alerts` と、`/owner` の計器盤）。警告の文を足す・変えるときは `homepage/ownerpage.py` の `ALERTS` にも（ほかの言語のため。テストが見る）。keepalive は数えない（Oracle の回収よけで、わざと使っている）
- **数字**: `/_ops` の `requests.detail`（アドレスごとの p50/p95/p99 と状態コード、CPU 秒、ディスクから読み戻したページ数）、`requests.cold`（2 分以上だれも来なかった後の最初の 1 回: 小さいサイトの訪問者がいちばん多く当たる待ち）、`diag.services`（サービスごとのメモリ・ディスク・待ち）、`requests.people`（人の要求だけの p50/p95/p99）、`requests.errors`（例外の種類別の数と最後の 20 件）。例外は journal にも 1 行の JSON（`"event": "error"`）
- **別リージョンへのバックアップ**: 毎日のバックアップの最新を VM が [`backup-recipients.txt`](backup-recipients.txt) の公開鍵で暗号化（age）し、`.github/workflows/offsite-backup.yml` が毎朝 6:10 に `/_ops/backup` から取って Actions の artifact に 90 日残す。開けるのは持ち主の秘密鍵（`Home Page\instance\backup-key.txt`）だけ。戻すとき: `age -d -i backup-key.txt offsite.tar.gz.age > news-instance.tar.gz`
- **保守用の合言葉**（`/_ops` を読む鍵）: `/owner`（ログイン中）の「合言葉を作る」。作った端末に 10 分だけ表示され、VM に残るのはハッシュだけ。新しく作っても、使用中のものは**新しいものが初めて使われるまで**止まらない（押しただけで見張りが切れないように）。すぐ止めるときは「合言葉を止める」
- **利用者と操作履歴**: `/owner`（ログイン中）の「利用者の管理」（`/owner/users`）で、名前の変更・端末のログアウト・預かった記録の確認と削除・停止・アカウントの削除・新規登録の開閉。「すべての履歴」（`/owner/log`）で、全員のログイン・パスワード違い・設定の変更（日本時間の秒まで、IP アドレスの全桁とその逆引き、ブラウザと OS の版）にメモを付けたり消したりできる。同じ所からの間違いが続いたら 1 行にまとめて回数を出す。1 年で消える
- **アカウント**: だれでも `/account` で作れる（ID とパスワード。メールアドレスは預からない）。入った端末どうしで、各サイトがブラウザに残す記録が同じになる。VM の `/srv/sites/state/accounts.sqlite3` にあり、パスワードは scrypt のハッシュだけ。忘れた人には `/owner/users` で仮のパスワードを作って渡す。持ち主の端末で作ったもの（か `/account` の「owner にする」を押したもの）は owner で、そのアカウントで入った端末は `/owner` のパスワードなしで持ち主になる。持ち主のパスワードを決め直すと、owner の権限だけが全部外れる
- **負荷試験**: `python deploy/loadtest.py http://127.0.0.1:5000`（CI の Load でも毎回）

## 速さのための設定（2026-12-25 に測った値）

VM.Standard.E2.1.Micro は 1/8 OCPU・メモリ 952 MB・ネットワーク越しのディスク。何が効くかは `vmbench.py` が測る（`/_ops` の `diag.bench`）。

- **CPU は VM 全体で 0.1 秒あたり約 0.05 秒**。使い切ると、次の 0.1 秒までどの処理も止まる。40 ms までの仕事はそのままの速さで終わり、160 ms の仕事は 300 ms かかる。だから 1 ページの計算は 40 ms までに収める。並べて動かしても速くならない（2 つの CPU で 1 つの枠）
- **裏の仕事は [`systemd/upkeep.slice`](systemd/upkeep.slice) に入れる**（取り込み・収集・バックアップ・点検・Ubuntu の更新）。合わせて 0.1 秒あたり 0.025 秒まで。優先度（Nice・CPUWeight）は、枠を使い切ったあとの待ちには効かない
- **`MemoryLow` は上の slice にも要る**。サービスだけに書いても効かない（`tune.sh` が system.slice に合計を置く）
- **ディスク**: `tune.sh` が、4 KB のために 2 MB 読む先読みを 128 KB に下げる
- **何度も配るものは圧縮し直さない**（`homepage/packed.py`）: CoreLab のスクリプト（2.8 MB）を小さく圧縮すると VM で 4 秒。最初の 1 回は速い圧縮で返し、小さいほうは裏で少しずつ作って `instance/packed/` に残す。再起動のあとは読むだけ
- **写真はメモリから配る**（`homepage/pictures.py`）: News は写真 1 枚ごとにデータベースと記事とディスクを見るので、VM で 5 ms。1 ページに 20 枚あると、写真だけで CPU の枠を使い切る。サイトが「だれにも同じで 1 日以上変わらない」と言う小さい写真を、プロセスごとに 6 MB まで 1 時間覚えておく
- **トップページはサーバーが毎分自分で開く**（`homepage/warm.py`）: 間が空くと、ページに要るコードとデータがメモリから追い出されていて、一覧が 0.3 秒かかった。トップにある写真も一緒に開いて、上の置き場に入れておく。起動直後は 4 言語とスクリプト・スタイルも開いておく
- **ページを描くたびに見るファイルは少なく**: 更新の確認（全ファイルの日時と sites.toml の読み直し）は一覧を描く時間の半分だった。`web.read` は変わったときだけ読む
- **更新のときにサイトを閉じない**（`homepage/handover.py`）: 再起動は 5〜15 秒の停止と、冷えた最初の 1 回だった。いまは次の版が横で起動し、ページを作っておいてから替わる。メモリが 2 版ぶん要るので、1 度に 1 サイト（`instance/handover.lock`）、`MemoryHigh` と `MemoryMax` もその分を見込む。サイトは、最初のページができるまで待たせられる（`hosting.site` の `ready(seconds)`）。`systemctl restart` は今も閉じる
- **毎日・毎週の仕事は日本の夜 3〜5 時に**（`tune.sh` の `at_night`、バックアップは `sites-backup.timer`）: VM の時計は UTC で、Ubuntu の「毎日」は 9 時、自動更新は 15〜16 時だった。ライブラリが新しくなると Ubuntu は全サービスを一斉に再起動するので、サイトのサーバーは外し、サーバーが自分で気づいて 1 つずつ替わる（`server.py` の `libraries_replaced`）。何が新しくなったかは `/_ops` の `diag.upgrades`
- **制限だけの変更は再起動しない**: `setup.sh` の `needs_start`。`MemoryLow` や `CPUWeight` は動いているサービスにそのまま入る

## うまくいかないとき

- **ssh で入れない**: 古い tailnet だと SSH の許可がない。管理画面の Access controls の `"ssh"` に `{"action": "check", "src": ["autogroup:member"], "dst": ["autogroup:self"], "users": ["autogroup:nonroot", "root"]}` を足す
- **直接配信で「証明書が取れませんでした」**: 2. のセキュリティ・リストを確かめて、3. をもう一度（token は覚えているので貼らなくてよい）。新しく作ったセキュリティ・リストは、VM のサブネット（サブネット → セキュリティ → セキュリティ・リストの追加）に付けるまで効かない。記録は `journalctl -u caddy -n 30`
- **Tailscale のない端末から開けない / Funnel が有効にならない**: PC で `ssh -t ubuntu@<名前>.<tailnet>.ts.net "sudo bash '/srv/sites/Home Page/deploy/setup.sh' --funnel"`。URL が出たら開いて Funnel を許可する。`公開アドレス:` と出れば外から開ける（反映に数分かかることがある）
- **アドレスの引き継ぎで PC の名前を変えられなかった**: 管理画面で PC の名前を `<名前>-pc` に変えてから `py -3 deploy\migrate.py --address-only`
- **PC で配信に戻す**: VM の名前を変える（`sudo tailscale set --hostname=sites`）→ PC の名前を元に戻す → PC で `py -3 launcher.py --take-over` と `tailscale funnel --bg 5000`、News Site の収集タスクを有効に戻す（`schtasks /Change /TN <タスク名> /ENABLE`）

## ファイル

```
cloud-init.sh            VM を作るときに貼る（Tailscale に参加）
migrate.py               PC で実行: VM の準備、データの移動、アドレスの引き継ぎ
setup.sh                 VM の準備（何度実行してもよい）、--repos / --import / --funnel / --direct / --owner / --units / --sync
update.sh                1 分ごとに GitHub から取り込む（sites-update.timer）
import_news_data.py      PC から来た News Site のデータを取り込む
backup.py                News Site の instance/ とアカウントを毎日保存（sites-backup.timer）
diag.py                  VM の状態を state/diag.json に（root、5 分ごと、sites-diag.timer）。/_ops が合言葉つきで返す
vmbench.py               VM の CPU の上限の効き方とディスクの速さを測る（ファイルが変わったときに 1 度、40 秒。/_ops の diag.bench）
tune.sh                  カーネルと systemd の設定: メモリ・ディスク・TCP、使わない常駐を止める（起動のたびと、変わったとき）
watchdog/                サーバーが 3 分続けて答えないと再起動（Go、root、1 分ごと、sites-watchdog.timer）。答えた・答えないを
                         state/uptime.json に日ごとに数える（公開の稼働状況 /status の元）。毎分動くので Python をやめた:
                         1 回の CPU 約 75 ms → 6 ms、systemctl 13 回 → 1 回（2026-12-17 測定）
bin/watchdog-<arch>      その成果物（x86-64 / arm64。CI が同じ手順で作り直してバイト一致を確かめる。VM ではビルドしない）
keepalive.py             Always Free の VM が回収されないように（sites-keepalive.service）
livecheck.py             公開アドレスを外から確かめる（GitHub Actions の Live site、15 分ごとの Uptime も）
systemd/                 homepage.service（サーバー: 一覧と /infra）、homepage-news/-val.service（News・VAL を別プロセスで、homepage/split.py）、news-collector.timer（毎時の収集）ほか
```

Y2 Converter はこの VM では変換しない（YouTube が VM の Oracle のアドレスも Cloudflare WARP も「bot」として断るため、2026-12-15 から変換は PC アプリ Hangar で）。前に入れた WARP と ffmpeg は `setup.sh` の `retire_converter_tools` が外す。

VM の中の配置は PC と同じ並び（`/srv/sites/Home Page`・`/srv/sites/News Site/work/app`・`/srv/sites/Infra Game`・`/srv/sites/VALORANT-Project`・`/srv/sites/y2-converter`）なので、sites.toml はそのまま使える。Python は uv で入れた最新の CPython（`/srv/sites/python`、版は setup.sh の `PYTHON`。変えて push すると VM が新しい venv を作って切り替え、サーバーが答えなければ自動で元の venv に戻す。結果は /_ops の `versions`）、パッケージは `/srv/sites/venv`（`venv-<版>` へのリンク）、API キーは sites アカウントだけが読めるファイル（keyrings.alt）。
