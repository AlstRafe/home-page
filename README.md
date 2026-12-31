# Home Page — サイト一覧（Hangar）とサーバー

[Hangar](https://haruxera.duckdns.org/) は、個人で作っている 5 つのサイトの入口のページと、それらをまとめて配信するサーバー。`/` がサイト一覧で、各サイトは自分のパスの下で動く。

| パス     | サイト       | リポジトリ                                                       | 中身                                |
| -------- | ------------ | ---------------------------------------------------------------- | ----------------------------------- |
| `/news`  | NewsBridge   | [news-site](https://github.com/AlstRafe/news-site)               | ニュースの読み比べ。Python（Flask） |
| `/infra` | CoreLab      | [infra-game](https://github.com/AlstRafe/infra-game)             | インフラ運用のゲーム。静的ファイル  |
| `/val`   | VAL Tracker  | [valorant-project](https://github.com/AlstRafe/valorant-project) | VALORANT の戦績。Python（Flask）    |
| `/y2`    | Y2 Converter | [y2-converter](https://github.com/AlstRafe/y2-converter)         | 動画と音声の変換。Python（Flask）   |

公開しているのはクラウドの VM（Oracle Cloud Always Free）で、どのリポジトリも master に入ると 1〜2 分で本番に出る。VM の準備と手入れは [deploy/README.md](deploy/README.md)、書式・CI・サイトの約束ごとは [docs/CONVENTIONS.md](docs/CONVENTIONS.md)。

## 手元で動かす

Python 3.15 以上。一覧だけなら、何も入れずに動く:

```bash
python -m homepage --demo    # http://127.0.0.1:5055/ （NewsBridge の代わりに仮のページ。ほかの Python のサイトは出ない）
```

全サイトを動かすには、5 つのリポジトリを同じフォルダーに並べて取ってくる。設定は要らない（隣にあるリポジトリを、GitHub の名前で見つける）:

```bash
for name in home-page news-site infra-game valorant-project y2-converter; do git clone https://github.com/AlstRafe/$name; done
cd home-page
python -m venv .venv && . .venv/bin/activate     # Windows は .venv\Scripts\activate
pip install -r ../news-site/requirements.txt -r ../valorant-project/requirements.txt -r ../y2-converter/requirements.txt

python -m homepage.server --local                # http://127.0.0.1:5000/ （持ち主の画面。設定や状態も見える）
python -m homepage.server --local --visitor      # 訪問者に見える画面
```

- 取ってきていないサイトは、一覧に出ないだけでほかは動く。理由は起動したときの画面と、一覧の下の「持ち主向け」の欄に出る
- `.py` を変えたら Ctrl+C で止めて起動し直す。ページのひな形・CSS・sites.toml・静的サイトは再読み込みだけで変わる
- NewsBridge は記事が 0 本から始まる。見本の記事で見るには news-site の `python tests/ui/serve.py`、VAL Tracker の見本の戦績は valorant-project の `python tests/ui/serve.py`、変換の見本は y2-converter の `python tests/ui/serve.py`

## テストと画面の点検

```bash
python -m unittest discover -s tests         # 何も入れなくても動く（Pillow・cryptography・waitress の要るテストは飛ばす。CI では全部動く）
npm install                                  # 初回だけ（Prettier と Playwright。サーバー自体は使わない）
node tests/ui/browsers.js webkit --base=http://127.0.0.1:5000 / /settings    # iPhone の Safari と同じエンジンで開く（firefox・chromium も）
```

`tests/ui/browsers.js` は、`--base` を付けなければ公開中のサイトを開く。GitHub Actions の「Safari and Firefox」（`browsers.yml`）が毎週と、点検を変えた push で動かす。

GitHub に push すると `ci.yml` がテスト（Ubuntu と Windows）・Ruff・Prettier・Taplo・ShellCheck・負荷試験（16 人が同時に 20 秒）・Go の見張りのビルドを通す。master は 1〜2 分で本番に出るので、赤くなったらすぐ直す。

## 書式

全リポジトリ共通のルール（1 行 120 字・ダブルクォート・LF ほか）で、まとめは [docs/CONVENTIONS.md](docs/CONVENTIONS.md)。VS Code は推奨拡張（EditorConfig・Ruff・Prettier・Even Better TOML・ShellCheck ほか）を入れると保存時に整形する。page.html は整形しない（`.prettierignore`）。

```bash
uvx ruff@0.17.7 format .   # Python の整形
uvx ruff@0.17.7 check .    # Python のチェック
uvx taplo@0.9.3 fmt        # TOML の整形（確かめるだけなら --check）
npm run format             # CSS・JS・Markdown・JSON・YAML の整形
npm run lint               # 整形済みかの確認
```

## 構成

| ファイル                                                                  | 役割                                                                                                                         |
| ------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| `sites.toml`                                                              | サーバーの設定（`[server]`）と、一覧に並べるサイト（`[[site]]`）。各項目の意味はファイルの中に                               |
| `changes.json`                                                            | リリースノート。訪問者に見える変更を PR と一緒に 1 行足す（4 言語）                                                          |
| `homepage/server.py`                                                      | サーバー本体（waitress）: 待ち受け、Python のサイトの読み込み、公開の名前の扱い、持ち主のログイン、新しいコードでの再起動    |
| `homepage/__init__.py`                                                    | ポータル（WSGI）: 振り分け、一覧のページ、区画の検索（`/search?site=…`）、`/version.json`、`/portal.webmanifest`             |
| `homepage/split.py`・`handover.py`・`warm.py`                             | VM で: サイトごとに別のプロセス、サイトを閉じずに次の版へ交代、よく開くページの下ごしらえ                                    |
| `homepage/web.py`・`packed.py`・`static.py`・`pictures.py`                | 答え方の部品（セキュリティヘッダ、圧縮、転送）、フォルダのサイトの配信（ETag・`?v=` の版・スクリプトのまとめ）、絵の手元置き |
| `homepage/common.py`・`common/`                                           | 全サイト共通の部品をどのページにも足す: 全サイトの検索（`Ctrl+K`）、文字の大きさ、電波がないときのページ、ダークモード       |
| `homepage/find.py`                                                        | 全サイトの検索（`/search?q=…`、`Ctrl+K` の中身、404 の欄）                                                                   |
| `homepage/page.html`・`floor.css`・`floor.js`・`portal.css`               | 一覧ページのひな形と見た目（格納庫の床）、ポータルの全ページの見た目。`fonts/` は名前の書体                                  |
| `homepage/pages.py`・`health.py`・`notes.py`・`changes.py`                | ポータル自身のページ: 404・500、稼働状況（`/status`）、リリースノート（`/changes`）                                          |
| `homepage/owner.py`・`ownerpage.py`・`ownerpage.css`                      | 持ち主のログイン、持ち主のページ（`/owner`: 全サイトとサーバーの状態、持ち主だけのページへの入口、設定、新しい履歴）         |
| `homepage/accounts.py`・`accountpages.py`・`accountsync.py`               | アカウント（ID とパスワード）と操作履歴の保管場所、ページ（`/account`・`/owner/users`・`/owner/log`）、端末の記録の同期      |
| `homepage/survey.py`・`survey/`                                           | 診断のまとめ（`/survey`）と、5 リポジトリで同じ `survey.js`・`survey.css` の元                                               |
| `homepage/corelab.py`                                                     | CoreLab が使う小さな保管場所（`/_corelab/*`）: 端末をまたぐ同期コード、解き方の比較                                          |
| `homepage/push.py`・`previews.py`・`ogcard.py`                            | 通知（Web Push）、区画に出す「いまの中身」の控え、ページごとの共有カード                                                     |
| `homepage/i18n.py`・`phrases/`                                            | 言語の決め方と 4 言語の文言、文節ごとの改行（BudouX の学習済みモデル）                                                       |
| `homepage/ops.py`・`status.py`・`crawlers.py`                             | 保守用の窓口（`/_ops`）、動いている版と VM の負荷、検索ロボットの扱い                                                        |
| `homepage/desktop.py`・`hangar.py`・`apppage.py`・`appbuild.py`・`shell/` | 全サイトの PC アプリ Hangar と、そのダウンロードページ（`/app`）。ビルドの入口と画面写真は `desktop/`                        |
| `android/`                                                                | Android アプリ（公開サイトをそのまま開く TWA）                                                                               |
| `deploy/`                                                                 | VM での配信: 準備（`setup.sh`）、GitHub からの反映（`update.sh`）、点検（`livecheck.py`・`uptime.py`）、毎分の見張り（Go）   |
| `launcher.py`・`start.bat`                                                | Windows の PC で配信するとき: 仮想環境の準備、ログオン時の自動起動、サーバーの見張り（[下](#windows-の-pc-で配信する)）      |
| `tests/`                                                                  | `unittest`。ファイルの名前は `homepage/` のモジュールに合わせてある                                                          |
| `instance/`                                                               | 実行時のデータ（Git には入らない）: ログ、持ち主のメモ、控え                                                                 |

## サイトの足し方

`sites.toml` に `[[site]]` を 1 つ書き足して、一覧ページを再読み込みする（静的サイトは再起動不要）。各項目の意味は sites.toml の先頭にある。最小限は次の 4 行:

```toml
[[site]]
mount = "/memo"        # アドレス
folder = "../Memo"     # index.html のあるフォルダ（sites.toml からの相対パスか絶対パス）
name = "Memo"
```

- 静的ファイルは `.html .css .js .json .svg .png .jpg .gif .webp .ico .woff2 .mp3 .mp4 .webm .wasm` だけ配信。ドットファイル・ドットフォルダ・フォルダの外は 404、GET/HEAD のみ
- 静的ファイルには ETag を付け、変わっていなければ 304（中身なし）で返す。1 KB 以上のテキスト（html・css・js・json・svg・wasm）は圧縮して送る
- `repo = "memo"` は GitHub のリポジトリ名。`folder`（`python`）のフォルダが無いとき、隣にこの名前で clone してあればそれを使う（フォルダの名前を変えて置いている VM と、取ってきたままの開発機の両方で動くように）
- `preview = "portal.json"` で、サイトのフォルダにある JSON の中身を区画の画面の見本に並べる（`{"title": "見出し", "items": [["文", "/サイト内のパス"], ...]}`、最大 5 件、サイト内のパスだけ）。JSON を書き換えると一覧に即反映。CoreLab は「すぐ遊べるミッション」を infra-game の portal.json で持つ
- 「← サイト一覧」へ戻るリンクは、サイトが自前で持っていなければポータルが各 HTML の左下に自動で付ける（自前で持つなら `home_link = "own"`）
- HTML の `og:image`・`og:url` は相対で書いてよい（`content="og.png"`）。リンクのプレビューには完全なアドレスが要るので、ポータルが訪問者の使ったアドレスで補う（CoreLab の og.png）
- `search = "/search?q={q}"` で区画の画面の見本に検索欄が付く（ページ最初の検索欄からも選べる）。入れた言葉を `{q}` に入れて、サイト内のそのアドレスへ送る（ポータルの `/search?site=/val&q=…` が転送するので、CoreLab の `/#/ref?q={q}` のような `#` の中も可）。薄い文字は `search_hint`
- `find = "find.json"` で、そのフォルダの一覧（題名・道・ひとこと・ほかの言葉、4 言語）を全サイトの検索に出す。`takes = '正規表現'` は、その形の言葉（Riot ID、YouTube のリンク）をそのサイトがそのまま受け取る印（検索の先頭に出る）。その形しか受け取らないサイトは `takes_only = true`。形は homepage/find.py
- `called = "ニュース, 新聞"` は、全サイトの検索で名前と同じに扱うほかの呼び名（間に「, 」。`[site.ko]` などにも）
- `links = [["ランキング", "/leaderboard"], ...]` で区画に「よく使うページ」が並ぶ（中身があれば検索欄の下に、なければ区画の行として）。ほかの言語は `[site.ko]` などに `links = ["리더보드", ...]`（文だけを同じ順に）
- `owner_links = [["設定", "/settings"], ...]` は持ち主だけが開けるページ。同じ形で書き、持ち主のページ（`/owner`）に並ぶ
- `public = false` で公開の名前からは隠す。このPC・LAN からは見えるので、公開前の確認に使える
- 書き間違いや読み込めなかったサイトは、持ち主が一覧を開いたときだけページ下の「持ち主向け」の欄に理由が出る
- Python の Web アプリは `python = "フォルダ"` と `entry = "モジュール:関数"` で足す。関数は `site(mount=..., host={...})` で `{"app": WSGIアプリ, "name", "subtitle", "preview", "find", "disallow", "legacy", "version"}` を返す（homepage/server.py の説明、news-site の newsreader/hosting.py が実例）
- 公開するサイトは、ほかに `deploy/setup.sh` と `deploy/update.sh` のリポジトリの表と、`deploy/livecheck.py` にも足す

## PC アプリ（Hangar）

全サイトを 1 つのウィンドウにした Windows アプリ（`homepage/desktop.py`、入口 `desktop/Hangar.py`）。VAL Tracker の PC アプリのシェル（`valtracker.desktop`: ウィンドウ、VALORANT を優先する優先度、1 つだけ起動、自己更新）に、サイト一覧と各サイトを載せる。

- /val は Riot クライアントでサインイン、/y2 はこの PC で変換（初回に ffmpeg と deno を取得、`y2conv/tools.py`）、/infra は同じファイル、/news・`/account`・`/status` は公開サイトのものを中継する（見た目のファイルも公開サイトの版: `/hangar/public/`）。
- ウィンドウの一番上はいつも同じバー（`/hangar/frame`、`homepage/hangar.py` の `frame` と `shell/bar.js`）: 戻る・進む・再読み込み、5 つのサイト、全サイトの検索（`Ctrl+K`）、ブックマーク、「…」（リンクのコピー、ブラウザーで開く、ページ内検索、印刷）、アップデート、設定。サイトのページはその下の枠（iframe）に出る。どのページでも同じ場所にあり、使えないときは薄くなるだけで消えない。設定は 1 ページ（`/hangar/`、`Ctrl+,`）で、アップデートは右上のボタンから進み具合と一緒に見える。
- ほかのサイト（GitHub など）は枠の中で開かず、いつものブラウザーで開く。スクリプトが移ろうとしても、枠の CSP（`frame-src 'self'`）が止めてブラウザーへ渡す。
- ポートは最初に選んだものを使い続ける（`port.txt`）。ブラウザーの保存（ダークモード、CoreLab の進み具合、既読など）はポートごとなので、変わると消えたように見える。
- データは `%LOCALAPPDATA%\Hangar`（`HANGAR_HOME`）。初回に VAL Tracker のアプリのデータを `val` に写す。
- ビルドは `.github/workflows/desktop.yml`: 4 リポジトリ（と NewsBridge の changes.json）を VM と同じフォルダー名で並べ、PyInstaller、`--check`、印つき zip でのウィンドウ、自己更新を Windows で確かめて、master ではリリース "app"（zip と Hangar-build.txt）に置く。ほかのリポジトリの変更は定期実行で拾う（スタンプがリリースと同じなら何もしない）。
- サイトは `/app`（ダウンロードページ）と `/app/latest`（リリースにあるビルド、`homepage/appbuild.py`）を答える。
- ダウンロードページの画面（`homepage/shots/`、4 言語 × ライト/ダーク × 幅 1200/480 の WebP と AVIF）は `python desktop/shots.py` で撮り直す。アプリの WSGI に VAL Tracker と Y2 Converter の作りもののデータを載せ、Playwright（`desktop/shots.js`）でアプリのウィンドウの大きさで撮る。画面が変わったら撮り直してコミットする（`python desktop/shots.py news` のように一部だけも可）。
- ソースから（隣に clone した valorant-project と y2-converter で）: `PYTHONPATH="../valorant-project;../y2-converter" python -m homepage.desktop`（`--check` でページだけ確かめる。Windows のほかでは区切りが `:`）。

## 公開と、動いている版

- VM は毎分 GitHub の master を見に行き、変わっていれば取ってきて、サイトを閉じずに交代する（`homepage/handover.py`）。動いている版が次の版を横に起動して待ち受けを渡し、よく開くページの準備が終わるまで自分が答え続ける。できたら交代して、処理中の要求を返してから終わる。起動できない版、最初のページが開けない版、4 分たっても準備の終わらない版には替わらない（今の版のまま動き、10 分後か次の push でもう一度試す。理由は journal）
- 再起動が要るのは、`homepage/*.py`、sites.toml の `[server]` と Python のサイトの指定（mount・python・repo・entry）、Python のサイトの版（news-site は配備で `VERSION` が書き換わる）、パッケージ（`deploy/setup.sh` が書く `state/requirements`）が変わったとき。ページのひな形・CSS・静的サイトはそのまま変わる
- `/version.json` は、いま公開中の各サイトのコミット（`"/"` が Home Page）とサーバーの起動時刻を返す
- Live site（`.github/workflows/live.yml`）は master への push のあと、`deploy/livecheck.py --expect <コミット>` でその版が出るのを待ってから（最大 8 分）ページを確かめる。ほかのリポジトリでも `--site /val` で同じように待てる。ほかのリポジトリのマージは、Live site を手動で実行し site（`/infra` など）と commit（マージのコミット全体）を入れると同じ確認になる
- 一覧の下の持ち主向けの欄に、各サイトの版と届いた時刻、再起動待ちかどうか、VM の負荷・メモリ・スワップ・ディスクが出る（訪問者には出ない）
- 一覧はスマホのホーム画面にアプリとして追加できる（`/portal.webmanifest`。iPhone は apple-touch-icon）

## 言語

どのサイトも日本語・韓国語・英語（英国）・繁体字中国語（台湾）で表示できる。

- 訪問者は各サイトの右上の言語メニュー（地球のマーク）で選ぶ。選んだ言語は `lang` クッキー（このホスト全体）に残り、どのサイトでも同じ言語になる
- まだ選んでいなければブラウザの言語（Accept-Language）で決める。対応していない言語だけなら英語、何も送ってこなければ日本語
- どのアドレスでも `?lang=ko`（`ja` `ko` `en-GB` `zh-TW`）を付けると、その言語を覚えて同じアドレスへ戻す（ポータルが受けるので、静的サイトも Python サイトも同じ）
- 一覧ページの文言は sites.toml の `[ko]` `[en-GB]` `[zh-TW]`、各サイトの紹介は `[[site]]` の下の `[site.ko]` など。書いていない項目は日本語のまま
- `preview` の JSON の文は `{"ja": "…", "ko": "…", "en-GB": "…", "zh-TW": "…"}` でもよい。Python サイトの `preview` は言語を1つ受け取れる（`preview(lang)`）
- 見つからないページは、ブラウザには訪問者の言語で「ページが見つかりません」とサイトのトップ・サイト一覧へのリンクを返す

## Windows の PC で配信する

2026-10 までは PC がサーバーだった。いまは VM だが、同じコードで PC からも配信できる（ポート 5000 で、Tailscale・LAN・自分自身から受け付ける）。

- 初めて（NewsBridge 自身のサーバーから切り替えるとき）: `py -3.15 launcher.py --take-over`
  ログオン時の自動起動（タスク `HomePage-Server-<ハッシュ>`）を登録し、NewsBridge 自身のサーバー（launcher.py・app.py。収集の collector は止めない）を止めて、このサーバーを裏で起動する
- 以降はログオンの 30 秒後に自動で起動する。手で起動するなら `start.bat`（すでに動いていれば一覧を開くだけ）
- 仮想環境は `%LOCALAPPDATA%\HomePage\venvs\<フォルダのハッシュ>`（waitress と、各 Python サイトの requirements.txt）、ログは `instance\server.log`
- コード・設定・パッケージ・サイトの版が変わると、launcher.py が処理中の要求を返し終えてから起動し直す（終了コード 75）。あとから Tailscale や LAN のアドレスが使えるようになったときも同じ
- 自動起動をやめる: `py -3.15 launcher.py --no-logon`
- 読み込まれた NewsBridge は、自分のログオン時の自動起動を外し、`instance\hosted.json` に配信先を書く。NewsBridge の launcher.py は、このサーバーが動いていれば 2 台目を起動せずにここを開く。元に戻すには、`--no-logon` のあとこのサーバーを止めて NewsBridge の `launcher.py` を起動する
- 昔のアドレス（`/a/123` など）は `/news/…` へ 302 で転送する（恒久的な 308 にしないのは、ブラウザがそれを覚え続け、あとで足したサイトのアドレスまで NewsBridge へ行ってしまうため）
