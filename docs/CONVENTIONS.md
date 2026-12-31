# 5 つのリポジトリの共通ルール

5 つのリポジトリ（[home-page](https://github.com/AlstRafe/home-page)・[news-site](https://github.com/AlstRafe/news-site)・[infra-game](https://github.com/AlstRafe/infra-game)・[valorant-project](https://github.com/AlstRafe/valorant-project)・[y2-converter](https://github.com/AlstRafe/y2-converter)）で揃えている書式・ツール・CI・Git の決まりと、サイト一覧に並ぶサイトの約束ごと。新しいプロジェクトも、ここをそのまま写して始められるように書いてある。

- 設定ファイルが正本。このページと食い違ったらファイルが正しいので、このページを直す
- 共通ファイルを変えるときは全リポジトリ同時に（同じ変更の PR を並べる）
- ツールは持ち主の VS Code に入っている拡張と対になるものだけを使う（保存時の整形と CI の判定が一致するように）

## 新しいプロジェクトを始めるとき

1. 共通ファイルを写す（[次の表](#共通ファイル)）: `.editorconfig`・`.prettierrc.json`・`.gitattributes` は必ず、Python なら `ruff.toml`、TOML があれば `.taplo.toml`、JS があれば `eslint.config.mjs`
2. `package.json` を作り、スクリプト名を揃える（`format`・`lint`、テストが Node なら `test`）→ `npm install` → `package-lock.json` もコミット
3. `.vscode/extensions.json`・`.vscode/settings.json` を、使う言語の分だけ写す
4. `.github/workflows/ci.yml` を写す（Python あり: home-page か news-site、JS だけ: infra-game）
5. 既存のコードがあるなら一度だけ全体を整形し、そのコミットを `.git-blame-ignore-revs` に書く
6. README に「書式とチェック」の節（コマンドとこのページへのリンク）
7. サイトなら [サイトの約束](#サイトの約束) を満たして `sites.toml` に登録する
8. push して CI が緑になるのを確かめる

## 共通ファイル

| ファイル                                   | 中身                                                                   | 置き場所                                    |
| ------------------------------------------ | ---------------------------------------------------------------------- | ------------------------------------------- |
| [`.editorconfig`](../.editorconfig)        | 文字コード・改行・インデント・行の長さ（全ファイル）                   | 全リポジトリで同じファイル                  |
| [`.prettierrc.json`](../.prettierrc.json)  | Prettier の設定                                                        | 全リポジトリで同じファイル                  |
| [`.gitattributes`](../.gitattributes)      | チェックアウト時の改行（Windows でも LF、`.bat` は CRLF）              | 全リポジトリで同じ（home-page は 1 行多い） |
| [`ruff.toml`](../ruff.toml)                | Python の整形とチェック                                                | Python のリポジトリで同じファイル           |
| [`.taplo.toml`](../.taplo.toml)            | TOML の整形                                                            | TOML のあるリポジトリで同じファイル         |
| `eslint.config.mjs`                        | JS のチェック。最初の `rules` ブロックは共通、ファイルごとの部分は各自 | JS のあるリポジトリ（home-page 以外）       |
| `.prettierignore`                          | 整形しないもの（[下](#整形しないもの)）                                | 各リポジトリ                                |
| `package.json`                             | 整形・チェック用ツールの版（固定）とスクリプト                         | 各リポジトリ（アプリ自体は npm に頼らない） |
| `.vscode/extensions.json`・`settings.json` | 推奨拡張と、保存時にどの拡張で整形するか                               | 各リポジトリ（言語の分だけ）                |
| `.github/workflows/ci.yml`                 | テストと書式チェック                                                   | 各リポジトリ                                |
| `.git-blame-ignore-revs`                   | 整形だけのコミット（git blame が飛ばす）                               | 各リポジトリ                                |

## 書式

### すべてのファイル（`.editorconfig`）

- UTF-8、改行は LF（`.bat` だけ CRLF。cmd.exe のため）
- インデントは空白 2 つ（Python は 4 つ）
- 1 行 120 字まで、ファイルの最後は改行、行末の空白は消す（Markdown は消さない: 行末の空白 2 つが改行）
- パッチ（`.patch`）は作ったときのまま触らない

### 言語ごとの担当

| 対象                                   | 整形                   | チェック                              | VS Code 拡張                                   |
| -------------------------------------- | ---------------------- | ------------------------------------- | ---------------------------------------------- |
| Python                                 | Ruff（`ruff format`）  | Ruff（`ruff check`）                  | Ruff（`charliermarsh.ruff`）                   |
| JavaScript                             | Prettier               | ESLint（警告 0 件まで）               | Prettier・ESLint                               |
| CSS・JSON・Markdown・YAML              | Prettier               | `prettier --check`                    | Prettier（`esbenp.prettier-vscode`）           |
| TOML                                   | Taplo                  | `taplo fmt --check`                   | Even Better TOML（`tamasfe.even-better-toml`） |
| Go（home-page `deploy/watchdog/`）     | `gofmt`                | `go vet`・`go test`                   | Go（`golang.go`）                              |
| Rust（infra-game `wasm/jq/`）          | `cargo fmt`            | `cargo clippy -D warnings`            | rust-analyzer（`rust-lang.rust-analyzer`）     |
| Kotlin（home-page `android/`）         | 手で（Android Studio） | `gradle testDebugUnitTest`（CI）      | —（Android Studio）                            |
| シェルスクリプト                       | 手で                   | ShellCheck（warning 以上）・`bash -n` | ShellCheck（`timonwong.shellcheck`）           |
| HTML・Jinja テンプレート               | 整形しない             | 各リポジトリのテスト                  | Jinja（`samuelcolvin.jinjahtml`、色分けだけ）  |
| そのほか（`.bat`・systemd・Caddyfile） | EditorConfig だけ      | —                                     | EditorConfig（`editorconfig.editorconfig`）    |

- Prettier（`.prettierrc.json`）: 120 字、LF、オブジェクトのキーの引用符は揃える（`quoteProps: consistent`）。ほかは既定のまま（ダブルクォート・セミコロンあり・末尾カンマあり）
- Ruff（`ruff.toml`）: 120 字、Python 3.15 以上として書く（`target-version = "py315"`。3.13 以前では `except A, B:` で止まる）。チェックは `E4 E7 E9 F I UP B`（構文と明らかな誤り・import の順・新しい書き方・バグになりやすい書き方）。外しているのは `B905`・`E402`・`E731`・`E741`・`UP031` で、理由はファイルのコメント
- Taplo（`.taplo.toml`）: 120 字、コメントの位置は揃えない（揃えると長い行に引きずられて右へ飛ぶ）、配列は書いたままの形（短いものは 1 行、コメント付きは 1 行 1 項目）
- ESLint: `@eslint/js` の recommended に、共通の `rules` ブロック（使わない引数・catch の変数は可、`no-useless-assignment`・`no-useless-escape`・`preserve-caught-error` は警告、全角空白は文字列の中なら可、`el.textContent = el.textContent` は可）。ブラウザのスクリプトは `sourceType: "script"` で、サイトの名前空間（CoreLab は `IG`、NewsBridge は `NR`）を globals に足す

### 整形しないもの

ツールに任せると読みにくくなる、または中身が変わってしまうものは `.prettierignore` に理由と一緒に書いて外す。

- HTML（Jinja の `{{ }}`・`{% %}` を Prettier が読めない。CoreLab の index.html は本文が訳を引くキーなので行を崩さない）
- 1 行 1 項目の表: 訳（`js/i18n/`・`newsreader/locale/`）、コマンド辞典（`js/ref/`）
- テストの入力データ（`tests/fixtures/`）、`package-lock.json`、実行時のデータ（`instance/`・`articles/`）

## ツールの版と入れ方

| ツール                        | 版                                                                  | 決めている場所                                               |
| ----------------------------- | ------------------------------------------------------------------- | ------------------------------------------------------------ |
| Ruff                          | 0.17.7                                                              | `ci.yml`（`uvx ruff@0.17.7`）、README のコマンド             |
| Prettier                      | そのときの最新                                                      | `package.json`（全リポジトリ）                               |
| Taplo                         | 0.9.3                                                               | `ci.yml`（`uvx taplo@0.9.3`）、README のコマンド             |
| ESLint・`@eslint/js`・globals | そのときの最新                                                      | `package.json`（home-page 以外）                             |
| Playwright                    | そのときの最新                                                      | `package.json`（全リポジトリ）                               |
| Python                        | 3.15（3.15.3）                                                      | `ci.yml`、VM は `deploy/setup.sh` の `PYTHON`（uv で入れる） |
| Node                          | 26（LTS）                                                           | `ci.yml`                                                     |
| Actions                       | そのときの最新（checkout や setup-node などは大きい番号だけで固定） | `*.yml`                                                      |
| ランナー                      | ubuntu-26.04・windows-2025                                          | `*.yml`                                                      |
| Caddy                         | 2.11.9 以上（公式 apt）                                             | `deploy/setup.sh` の `CADDY`                                 |
| Go                            | 1.27.5                                                              | `deploy/watchdog/go.mod`（CI は `go-version-file`）          |
| Rust                          | 1.100.1                                                             | infra-game `wasm/jq/rust-toolchain.toml`                     |
| TypeScript                    | そのときの最新                                                      | infra-game `package.json`（JS の型チェックだけ、`tsc -p .`） |

- `package.json` と `*.yml` の版は Dependabot が毎週月曜に上げ、検査がすべて通れば自動でマージされる（`automerge.yml`）。番号はこの表に書かない（上げるたびに、ここを直すまで止まってしまう）
- `package.json` の版は `^` なしで固定する。`npm install` しておくと VS Code の Prettier・ESLint 拡張もリポジトリの版を使うので、保存時の整形と CI が一致する
- Ruff・Taplo の VS Code 拡張は拡張に入っている版を使う。版の違いで差が出たら CI が正しい
- Ruff と Taplo はネイティブ版を `uvx`（PyPI）で動かす。npm の `@taplo/cli` は Windows でファイルを 1 つも見つけられず、チェックが素通りになるので使わない
- 版はいつも市場に出ている最新版（2026-12-14 の持ち主の決定）。上げるときは 5 リポジトリ同時に。`npm run format`・`uvx ruff@<新しい版> format .`・`uvx taplo@<新しい版> fmt` で差分を見て、整形だけのコミットは `.git-blame-ignore-revs` へ
- Go・Rust の成果物（VM が毎分動かす `deploy/bin/watchdog-<arch>`、ブラウザが読む infra-game `wasm/corelab-jq.wasm`）はコミットする。VM（1/8 OCPU）ではビルドしない。CI が同じ版で作り直して 1 バイトも違わないことを確かめるので、ソースを変えたら各フォルダの `build.sh` で作り直して一緒にコミットする
- 新しいツールを足すときは、対になる VS Code 拡張も持ち主の VS Code に入れる（入れられないツールは使わない）

## コマンド

どのリポジトリでも同じ名前で動く。

```bash
npm install                 # 初回だけ（整形・チェック用のツール。サイト自体は使わない）
npm run format              # Prettier で整形
npm run lint                # 整形済みかの確認（Prettier）と ESLint（警告 0 件まで）
uvx ruff@0.17.7 format .    # Python の整形（uv がなければ pip install ruff==0.17.7）
uvx ruff@0.17.7 check .     # Python のチェック（--fix で直せるものは直す）
uvx taplo@0.9.3 fmt         # TOML の整形（--check で確認だけ）
```

uv のない PC（持ち主の PC もそう）では、Ruff と Taplo は VS Code の拡張が保存時に整形し、確認は CI に任せる。

テストと画面の点検はリポジトリごと。画面の点検は、先に作り物のデータのサーバーを別の窓で動かす（初回だけ `npx playwright install chromium`）:

| リポジトリ       | テスト                                      | 作り物のデータのサーバー                      | 画面の点検                                                        |
| ---------------- | ------------------------------------------- | --------------------------------------------- | ----------------------------------------------------------------- |
| home-page        | `python -m unittest discover -s tests`      | `python -m homepage.server --local --visitor` | `node tests/ui/browsers.js chromium --base=http://127.0.0.1:5000` |
| news-site        | `python -m pytest tests -q`                 | `python tests/ui/serve.py`                    | `node tests/ui/check.js http://127.0.0.1:5077`                    |
| infra-game       | `npm test`                                  | 要らない                                      | `npm run test:ui`                                                 |
| valorant-project | `python -m unittest discover -s tests`      | `python tests/ui/serve.py`                    | `node tests/ui/audit.js http://127.0.0.1:5077`                    |
| y2-converter     | `python -m unittest discover -s tests -t .` | `python tests/ui/serve.py`                    | `node tests/ui/check.js http://127.0.0.1:5077`                    |

## CI（GitHub Actions）

master は 1 分以内に VM から公開される。CI の赤が、公開前（または直後）に気づく唯一の合図。

- `.github/workflows/ci.yml`: すべてのブランチへの push と手動で動く（`pull_request` では動かさない。PR には枝の最後のコミットの結果が出るので二重になる）
- `permissions: contents: read`、同じ枝の古い実行は止める（`concurrency: ci-${{ github.ref }}`）、各ジョブに `timeout-minutes`
- Python のテストは `ubuntu-26.04` と `windows-2025`（持ち主の PC）の両方、`fail-fast: false`、`PYTHONUTF8: "1"`（Windows の runner は cp1252 で日本語を出せない）
- 書式のジョブは Ruff・Taplo（`uvx`、キャッシュなし）→ `npm ci` → `npm run lint`。JS だけの infra-game は 1 ジョブで `npm ci`・`npm test`・`npm run lint`
- 画面のジョブは、作り物のデータで動かした全ページを 4 言語 × スマホから PC の幅で開き、はみ出し・切れ・重なり・スクリプトの失敗を探す（上の表の「画面の点検」）。本番を Safari と Firefox で開く点検は home-page の `browsers.yml`
- 警告も 0 件にしてから merge する。緑にするためにテストを飛ばしたり消したりしない
- home-page の [`live.yml`](../.github/workflows/live.yml) は公開中のサイトを外から確かめる（6 時間ごと、master への push のあと、手動）。push のあとは `/version.json` にその push のコミットが出るまで待ってから（`--expect`）、ページ・プレビュー画像・manifest・`/news/api/version`・カードの検索・robots.txt・セキュリティヘッダを見る（[`deploy/livecheck.py`](../deploy/livecheck.py)）。新しいサイトを足したらここにも足す。ほかのリポジトリで公開後を確かめるときも、決まった秒数待つ代わりに `/version.json` の `"/val"` などが自分のコミットになるのを待つ

## Git と PR

- 作業は枝で → PR → CI が緑 → master へ squash merge。master に入ったものはそのまま公開される
- PR は持ち主（AlstRafe）の名前で作られるので、レビュー依頼はできない。担当者（assignee）に AlstRafe を入れる
- PR のタイトルは、利用者から見て何が変わるかを一文で（読むのは持ち主なので日本語が基本）。本文に理由と確かめたこと
- コミットのメッセージも「何が変わるか」を文で書く。整形だけのコミットは分けて `.git-blame-ignore-revs` に足す
- 改行は `.gitattributes` が決める（Windows でチェックアウトしても LF）
- 秘密情報（API キーなど）はリポジトリに入れない。実行時のデータは `instance/` などに置いて `.gitignore`
- 時刻は日本時間（JST）で書く（VM・GitHub のログは UTC）

## サイトの約束

サイト一覧（home-page）に並ぶサイトは、どれも同じ動きをする。新しいサイトもこれに合わせる。

### 言語

- 日本語・韓国語・英語（英国）・繁体字中国語（台湾）。コードは `ja` `ko` `en-GB` `zh-TW`
- 選んだ言語は `lang` クッキー（`Path=/`、ホスト全体で共通）。どのアドレスでも `?lang=<コード>` で切り替わる（ポータルが受けて、クッキーを付けて同じアドレスへ戻す）
- フィードとカレンダー（`.atom`・`.xml`・`.ics` で終わるアドレス）の `?lang=<コード>` は、転送せずにその言語で答える（[`homepage/i18n.py`](../homepage/i18n.py) の `speaking`）。読むアプリはクッキーを持たず言語も言わないので、転送すると必ず日本語になる。ページからのリンクには、いつも今の言語を付ける（`/changes.atom?lang=ko`）。サイトが自分で `?lang=` を受けるときも同じにする
- まだ選んでいなければ Accept-Language（`zh-*` → `zh-TW`、`en-*` → `en-GB`、対応外だけなら `en-GB`、なければ `ja`）
- ヘッダー右上に言語メニュー: `<details class="lang">`、地球のアイコンと今の言語名、4 つの `?lang=` リンク（日本語 / 한국어 / English / 中文）。外をクリックか Esc で閉じ、フォーカスはボタンへ戻す
- 文言は日本語をキーに引き、訳がなければ日本語を出す。画面の文言・中身（問題やコマンドの説明）も訳す。持ち主専用の画面（設定・状態）も訳す（持ち主も別の言語で見るため。開発者向けのエラー文は日本語のままでよい）
- 訳の抜けはテストで見つける（CoreLab `node tests/run-i18n.js`、NewsBridge `python tests/test_i18n.py --missing`）
- 基準の実装は [`homepage/i18n.py`](../homepage/i18n.py)

### ダーク / ライト

- ボタンは 自動 → オフ → オン（ダークモードの 自動 / オフ / オン）を繰り返す
- 選択は localStorage `"theme"`（`"light"` / `"dark"`、自動なら消す）。全サイトが同じオリジンなので、1 か所で選べば全部に効く。ほかのタブで変えたら `storage` イベントで追う
- 最初の描画の前に `<html data-theme>` を付ける（`<head>` の中の小さな同期スクリプト。CSP は sha256 で許す）
- 色は CSS 変数にして、ライトとダークを同じ変数名で持つ。`color-scheme` と `<meta name="theme-color">` も合わせる

### デザイン: サイトごとに別の顔（2026-12-24）

2026-12-24 ユーザー「デザイン一新（AI らしくないもの、他の類似サイトそれぞれ参考を持ってくる）」。5 サイトが同じ型（大きな名前と説明が最初の画面を占め、中身は下）だったのをやめ、分野の最高峰に寄せて 1 つずつ別の顔にした（ユーザーが 3 案から選んだ）。それまでの共通の「製品ページ」（2026-11-20）は取りやめ。手本にするのは情報の置き方と密度で、ロゴ・図形・文章・画像は写さない。

| サイト       | 顔                                             | 手本                           | 最初の画面で使えるもの               | 一覧の区画（`bay`） |
| ------------ | ---------------------------------------------- | ------------------------------ | ------------------------------------ | ------------------- |
| Hangar       | 格納庫の床。コンクリートの灰にステンシルの名前 | Panic、teenage engineering     | 各サイトのいまの中身と検索           | -                   |
| NewsBridge   | 新聞の一面。白地に黒、赤 1 色、見出しは明朝    | Semafor、日経、Ground News     | 一面の記事と、だれがいつ報じたか     | `paper`             |
| CoreLab      | 当番の端末。黒に橙の警報                       | SadServers、iximiuz、KodeKloud | 鳴っている障害と、そのまま打てる端末 | `console`           |
| VAL Tracker  | 試合の中継。紺に赤、エージェントの絵           | Blitz、VLR.gg、OP.GG           | Riot ID の検索と、いま強い構成       | `arena`             |
| Y2 Converter | テープのラベル。黄に黒                         | cobalt、teenage engineering    | ファイルを入れる所と、使いみち       | `label`             |
| 診断         | 方眼紙に紺のインク                             | 16Personalities、Truity        | 結論、目標の線、7 日間の課題         | -                   |

どのサイトでも守ること:

- 最初の画面（PC で 1440×900、スマホで 390×844）に、そのサイトの使える中身がある。名前と説明だけで埋めない
- 色の変数の名前は下の表で全サイト共通（値はサイトの顔ごと）。共通部品（`/_common/`、`survey.css`、言語とダークのボタン）はこの名前だけで色を付ける
- 文字は地に対して 4.5:1 以上、入力欄とボタンの枠は 3:1 以上。ダークでは大きな面を白に近い色で塗らない
- 一覧の区画の色は、そのサイトの色と同じにする（`homepage/floor.css`）

#### AI っぽく見せない（2026-11-27）

ユーザーの周りで「全部 AI っぽい」と言われた。原因は色ではなく、どのサイトも同じ型をなぞっていたこと。次はしない:

- 標語の見出し（「同じニュースを、各社で読み比べ。」「〜を、〜まで。」「読む。学ぶ。調べる。」のような、句点で終わる 2 行の決め台詞）。見出しはサイト名・機能名・画面名にし、何ができるかは説明文に具体的に書く（媒体名・数・手順）
- 中身のない「大きな数字 3 つ」（「無料」「通算」「上位 %」「毎時」）。数字は本当に数えたものを、文の中か表に
- ✓ 付きの「登録不要・無料・スマホでも」の並び、英字の大文字のキッカー（YOUR DATA CENTER）、区画の上の小さな色文字（アイブロウ）を毎区画に置くこと
- 一覧に飾りで付ける 01・02・03 の番号（一覧の区画の番号は格納庫の床の表示なので例外）
- すべての区画を中央ぞろえにし、すべての文字を同じように下からふわっと出すこと。動きは要素ごとに見せ方を変える（下の「動き」）。ただし動きそのものを消さない: 2026-11-28 ユーザー「AI 感なくそうとしてデザイン性まで消してる」。サイトの顔に合う動きを必ず入れる
- 人のいない文（「〜できます」だけが続く宣伝文）。作っている人がいることがわかる中身（日付つきの「最近の変更」、何が作り物で何が本物か）を出す

| 変数                  | Hangar ライト         | Hangar ダーク         | 使いどころ                                     |
| --------------------- | --------------------- | --------------------- | ---------------------------------------------- |
| `--bg`                | `#b9beba`             | `#191c1b`             | ページの地。`theme-color` と manifest もこの色 |
| `--alt`               | `#aab0ab`             | `#232725`             | 一段沈めた面、ホバー                           |
| `--screen`            | `#e3e6e3`             | `#262a28`             | 入力欄・メニュー・持ち主の欄                   |
| `--ink`               | `#141614`             | `#dfe3df`             | 文字                                           |
| `--soft`              | `#373c39`             | `#a9b0ab`             | 補助の文字・説明文                             |
| `--line`              | `#8f9691`             | `#434a46`             | 区切りの線（入力欄やボタンの枠にはしない）     |
| `--edge`              | `#4b524e`             | `#7a837d`             | 入力欄・メニュー・副ボタンの枠                 |
| `--link`, `--on-link` | `#141614` / `#f3f4f2` | `#b7c2bb` / `#191c1b` | リンク・主ボタンの地と文字・フォーカスの輪     |
| `--sv-now`            | `#ffe38f`             | `#3b3413`             | 診断の「今日」の行（なければ `--alt`）         |
| `--sv-aim`            | `#d3201f`             | `#ff6b63`             | 診断の棒の目標の線（なければ `--ink`）         |

Hangar（[`homepage/portal.css`](../homepage/portal.css)、一覧ページだけの [`homepage/floor.css`](../homepage/floor.css)、持ち主のページだけの [`homepage/ownerpage.css`](../homepage/ownerpage.css)）の決まり:

- 名前は SVG の文字を窓の幅まで伸ばす（`pages.stencil`）。書体は Big Shoulders Stencil 900 の英大文字・数字だけ（[`homepage/fonts/`](../homepage/fonts/)、4 KB）。ほかの見出しは言語ごとの `--sans` の 800
- 区画（`.bay`）の中身の順: 番号と名前 → 1〜2 行の説明 → いまの中身（`preview`。1 本目を大きく）→ 検索欄 → よく使うページ → 入口のボタン。中身がないときは、よく使うページを行にして出す
- 持ち主のページ（`/owner`）は格納庫の計器盤: 黒い盤に灯りを並べ（緑 = 動いている、黄 = 確かめる、赤 = 止まっている）、数字はステンシル、確かめることは灯りの上に文で出す。色だけに意味を持たせない（状態の言葉か数字を必ず添える）。ログインは、シャッターの下りた扉に掛けた札
- 並べ方を窓でなく中身の幅で決めたいところは `@container` を使う（「文字の大きさ」が大きいと、同じ窓でも入る字が減る。`@media` は変わらない）
- 角は 0、影・グラデーション・ぼかしは使わない（固定のバーの地だけぼかす）。左右の余白は 1rem / 1.5rem（48rem 以上）/ 2rem（64rem 以上）で、どのページも左ぞろえ
- 文字: 本文に 0.875rem より小さい文字は使わない。見出しは `text-wrap: balance`
- 改行: 日本語・中国語は語の途中で折らない。どのブラウザでも同じになるよう、サーバーで文節の間に `<wbr>` を入れ（Home Page は [`homepage/phrases`](../homepage/phrases/__init__.py)。Google BudouX の学習済みモデル。中国語はモデルが確かな位置だけ使い、1 字だけの塊は隣とつなぐ。日本語は漢字と漢字の間で切らない。モデルが語の途中で切るもの（お気に入り、切り替え、重新啟動…）は `WORDS` に、数と単位（6件、6か月、33萬人、同一個）は `NUMBER` に入れてひとまとまりに。10 字を超える文節は、次に確かな位置でもう一度切る）、CSS は `word-break: keep-all; overflow-wrap: anywhere`。`word-break: auto-phrase` は Chrome だけなので頼らない。韓国語は `keep-all`、見出しと中央寄せの説明文は `text-wrap: balance`、本文は `pretty`。どのモデルを使うかはページの言語でなく文字で決める（英語のページの日本語の記事名も）。短い英字の名前（「Riot ID」）、英字・数字とその後の語（「Riot ID を」「約 1 分」「60 試験」）はノーブレークスペースで、閉じ括弧とその後の助詞（「）を」「]]를」）は U+2060 でつなぐ。「16 GB」のような値の並びは 1 つずつ `white-space: nowrap`。決まりは 4 つのリポジトリの `phrases/__init__.py` と CoreLab の `js/ui/wrap.js` で同じ（直すときはそろえる）。確かめるときは 360〜1920px × 4 言語で全テキストの改行位置を取り出し、語の途中・1 字だけの行がないことを見る
- 固定のバー（`.ln`）: 高さ 3.25rem。左に名前とポータルのページ（`page_links`、いまのページは下線）、右にダークモードと言語。48rem 未満は固定せず、ページのリンクを 2 段目に
- 操作の反応: 色と下線が 240ms の `cubic-bezier(0.25, 0.1, 0.25, 1)` で変わる。持ち上げたり影を付けたりしない。フォーカスは `outline: 2px solid`（`outline-offset: 2px`）
- 動き（いちばん大事）: そのサイトの顔に合う動きを CSS だけで作り、JavaScript は使わない。スクロールに結び付ける（`animation-timeline: view()`、`@supports` の中）ので、上へ戻ると逆に再生される。Hangar では区画のシャッターが巻き上がり（PC とタブレットでは開いたときに 1 回、スマホでは区画が見えてきたのに合わせて）、名前がスクロールにつれて床へ沈む。ずっと動き続けるものは置かない
- スクロールに結び付けた動きは、読める姿から始める: ずれた所や少し小さい所から始め、薄くも（`opacity`・`filter`）切り抜きも（`clip-path`）しない。ページ全体を写すスクリーンショット（iPhone の「フルページ」、Android の長いスクリーンショット、Chrome・Edge の取り込み）は、まだ見ていない部分を動きの始まりの姿で写すので、薄い所から始めると白く抜ける。隠したいもの（シャッター）は、始まりを開いた姿にして、見え始めた瞬間に閉じる（`floor.css` の `shutter-up`）。時間で 1 回だけの動きは薄い所から始めてよい。見張り: 各リポジトリの試験（`test_scroll_motion_…`、News は `tests/test_motion.py`、CoreLab は `tests/run-motion.js`）
- `animation-range` は長さで書く（`entry 0px entry min(14rem, 30vh)`）。% は要素の高さで決まるので、背の高い列では画面の半分が動きの途中のまま残る。動くものを囲む箱は `overflow: hidden` でなく `overflow: clip`（`hidden` は箱自身がスクロールの箱になり、`view()` がページの動きを見ない）
- `prefers-reduced-motion: reduce` では動きをすべて止める（`@media (prefers-reduced-motion: no-preference)` の中にだけ書く）。動きがなくても、スクロールに結び付けられないブラウザでも、すべてが最初から見えて使える

### ヘッダーと画面の幅

- ヘッダーは折り返さない。狭くなったら、なくても困らないものから順に隠す（説明文 → 補助の文字 → ラベルをアイコンだけに）
- 隠す幅は、いちばん長くなる英語で測る。ナビの文言や訳を変えたら測り直す
- スマホ幅（CoreLab は 760px 以下）はナビを画面下のタブバーに。入力中は隠す
- 確かめる幅の目安: 360・760・1000・1440px、4 言語、ライトとダーク。設定の「文字の大きさ」（`zoom`）を「とても大きい」にしたスマホは横 300px ほどの広さになるので、`localStorage["text-size"] = "xl"` でも見る（名前が欠けない、タブの字が重ならない、横にはみ出さない）

### 入口とのつながり

- `sites.toml` の `[[site]]` に登録する（静的なら `folder`、Python なら `python` と `entry`）。名前・説明・タグは `[site.ko]` などで 4 言語
- 区画に並べるいまの中身は `preview`（静的サイトは `portal.json`、文は `{"ja": …, "ko": …, "en-GB": …, "zh-TW": …}`）。`items` は `[文, 道]` か `[文, 道, 前に添える短い言葉]`（時刻・媒体・数字）、`image` はサイト内の絵の道（`paper` では記事の写真、`arena` では立ち絵）
- サイト内の検索があれば `search`（`{q}` 入りのアドレス）と `search_hint` で区画に検索欄を、よく使うページは `links` で並べる（どちらも 4 言語）。持ち主だけが開けるページは `owner_links`（同じ形、4 言語）に書くと、持ち主のページ（`/owner`）に並ぶ
- 全サイトの検索（`/search?q=`、`Ctrl+K` の欄、404 の欄。[`homepage/find.py`](../homepage/find.py)）に中身を出すには、Python のサイトは `site()` の返す `find(words, lang)` → `[(題名, サイト内の道, ひとこと), …]`（多くて 5 件、訪問者の言語で、2 秒以内に）、静的サイトは `find = "find.json"`（`[{"t": 題名, "p": 道, "n": ひとこと, "k": ほかの言葉}]`。`t` と `n` は `{"ja": …, "ko": …}` でもよい）。決まった形の言葉をそのまま受け取るサイトは `takes`（正規表現。Riot ID → VAL Tracker、YouTube のリンク → Y2 Converter）で、いちばん上に出る。検索がその形しか受け取らないサイトは `takes_only = true`（ほかの言葉では `find` の答えだけを出し、そのサイトの検索へは送らない）。名前のほかの呼び名は `called = "ニュース, 新聞"`（4 言語）。並びは題名の近い順で、同じアドレスは 1 度だけ
- 区画の顔は `bay`（`paper` / `console` / `arena` / `label` / `plain`。見た目は `homepage/floor.css`）
- folder のサイトのページで続けて並ぶ自前の `<script src="…" defer></script>` は、ポータルが 1 本（`_bundle/<版>.js`、1 年キャッシュ）にまとめて配る（CoreLab 57 本 → 1 本）。順番は同じなので動きは変わらない。まとめたくないスクリプトは `defer` を外すか、間に別の要素を挟む
- 「← サイト一覧」へ戻る道を必ず持つ（自前で持つなら `home_link = "own"`、なければポータルが左下に付ける）
- サイト一覧へ戻る道は、どのページでもスクロールせずに押せる所に置く（2026-11 「簡単に押せる位置にない」を受けて）:
  - スマホより広い画面: ヘッダーの最初（サイト名より左）。ヘッダーは上に留める（`position: sticky`）。アンカーへの移動がヘッダーの下に隠れないよう `scroll-padding-top`
  - スマホ（下にタブバーがある幅）: タブバーの最初のタブ。サイトのタブとは罫で区切る
  - いつも言葉つき（矢印 `←` だけにしない）。狭い所では矢印の下に言葉。押せる大きさは 44px 以上。名前は `サイト一覧`、読み上げは `サイト一覧へ戻る`
  - 実装: NewsBridge `base.html` の `.portal-link` / `.tab-home`、VAL Tracker `base.html` の `.home-link` / `.home-tab`
- 戻れないリンクを作らない（2026-12-31、「GitHub に飛べるリンクあったけど戻れない」を受けて）:
  - ほかのサイトへのリンクは、いつも新しいタブで開く（`target="_blank" rel="noopener"`）。文の中では `↗` を付ける（`.outlink`）。同じタブで開くのは自分のサイトの中と、サイトどうしの行き来だけ
  - 別の画面へ送るだけのアドレスは、履歴に残さない（`location.replace`。`location.hash = …` だと「戻る」のたびにまた送られて、前のページへ戻れない）
- ボタンやタブは、あった場所から消えない:
  - いま使えないものは薄くする（`disabled`）。画面が狭いときも消さず、折り返すか、アイコンにするか、メニューに入れる
  - 入力欄にカーソルがあるだけで何かを隠さない。隠してよいのは、スマホの画面のキーボードが実際に出ている間だけ（`visualViewport` と `pointer: coarse` で見る: VAL Tracker の `app.js` の `typing`、CoreLab の `data-keyboard`）
  - 時間のかかることには「やめる」を付け、画面を離れても続けて、戻ったら続きを見せる（Y2 Converter の変換）
- 見つからないページは訪問者の言語で、サイトのトップとサイト一覧へのリンク付き。ポータルが出すページ（404・500・503・ログイン・リリースノート・稼働状況）はどれも同じ枠（`homepage/pages.py` の `shell`: 上のバーに名前・ダークモード・言語）。訪問者が言語やテーマを変えられないページを作らない

### リリースノート（2026-11-30）

ユーザー「それぞれのサイトとアプリにリリースノートほしい」。どのリポジトリも最上位に `changes.json` を持ち、訪問者に見える変更を PR と同じコミットで 1 行足す。

```json
{ "changes": [{ "day": "2026-11-30", "kind": "new", "pr": [36], "ja": "…", "ko": "…", "en-GB": "…", "zh-TW": "…" }] }
```

- 新しい順。`kind` は `new`（できるようになったこと）・`better`（良くなったこと）・`fix`（直した不具合）。`day` は日本時間でマージした日
- 1 行は訪問者が気づく変更 1 つを、何がどう変わったかの普通の文で（「〜を足しました」「〜を直しました」）。CI・整形・保守・コードの整理だけの変更は書かない。宣伝文句・「大幅に」などの飾りは書かない（上の「AI っぽく見せない」）
- 4 言語とも書く。`pr` は PR 番号の並び（GitHub のリンクになる）。PC アプリ（Hangar・VAL Tracker）だけの変更は `"app": true`（ウェブのトップの「最近の変更」には出さず、`/changes` では「PC アプリ」の印が付く）
- 読む所: Home Page `/changes`（全サイト、`?site=/val` で 1 サイト、`?kind=new|better|fix` で種類、両方とも `/changes.atom` にも効く。1 ページは 25 行ほどで、前の日は `?before=2026-12-01`）とトップの「最近の変更」（1 サイト 2 行まで）・各サイトの区画の最新 1 行、NewsBridge `/news/changes`、CoreLab `#/changes`（`/infra/changes` は sites.toml の `aliases` でそこへ）、VAL Tracker `/val/changes`、Y2 Converter `/y2/changes`。どのサイトも `<mount>/changes` で開ける。PC アプリは更新のお知らせに、入っているビルドより後の行を出す
- 読み込みと形の検査は Home Page・News Site・VAL Tracker・Y2 Converter で同じ `changes.py`（Home Page は `homepage/changes.py`）、CoreLab は `js/ui/changes.js`。各リポジトリのテストが自分の `changes.json` を検査する（4 言語の抜け・日付の順・`kind`）

### 全サイト共通の部品（2026-12-17）

Home Page のサーバー（[`homepage/common.py`](../homepage/common.py)）が、どのサイトのどの HTML ページにも `</head>` の前で同じ部品を足す。各サイトのリポジトリは何もしなくてよいが、次は守る:

- ヘッダーにダークモードのボタン（`#theme`・`#theme-toggle`・`#themeBtn` のどれか）を `<button … id="…">` で置く。その前に全サイト横断検索の虫眼鏡が、サーバーで入る（最初の描画から場所がある。入らない幅では `common.js` が隠す）
- 見つからないページ（404）や失敗のページ（500・503）にも同じ部品が入る。印は `<meta name="common-error" content="404">`（最近見たものに残さず、初めての案内も出さない）
- `Ctrl+K` を自分で使うサイト（CoreLab・VAL Tracker）では、横断検索は `Ctrl+Shift+K`。新しく `Ctrl+K` を使うときは `common.js` の `ownCtrlK` に足す
- 色と書体は CONVENTIONS の変数名（`--bg`・`--screen`・`--ink`・`--soft`・`--line`・`--edge`・`--link`・`--on-link`・`--sans`・`--r`）で読む。名前を変えない
- CSP は Layer が `'self'` を足す（スクリプト・スタイル・fetch・Service Worker）。インラインのスクリプトは今までどおりハッシュで
- 文字の大きさは `<html data-text-size>` の `zoom`。`html` に `zoom` を書かない
- 窓の高さと幅に合わせる所は `calc(100vh / var(--view-zoom, 1) - …)` と書く（`svh`・`dvh`・`vw` も）。大きい文字では、`100vh` が Chrome と Firefox で窓より長くなり（`zoom` 1.3 なら 1.3 倍）、Safari ではならないので、何倍になるかを `early.js` が測って `--view-zoom` に置く。`position: fixed` の `%` と `inset` は窓そのものなので、使える所ではこちらを使う。スクリプトが `innerHeight`・`visualViewport`・`clientX` から決める px は `calc(… / var(--zoom, 1))` で書く（2026-12-25: CoreLab のターミナルの入力欄が、「とても大きい」の PC で画面の外に出ていた）
- `/settings`・`/survey`・`/sw.js`・`/_common/*`・`/push/*`・`/_corelab/*`（CoreLab の同期コードと解き方の比較、homepage/corelab.py）は一覧の持ち物（サイトのアドレスにしない）。Service Worker はページを電波がないとき用に取っておく: 個人のデータを返すページは `Cache-Control: no-store` か `private` で返す
- 貼ったリンクに出るもの: `og:title`・`og:description`・`og:url`・`og:site_name` は、ページに無ければ `<title>` と `<meta name="description">` から足す。絵は、トップ以外のページでは `<title>` から描いた共有カード（[`homepage/ogcard.py`](../homepage/ogcard.py)）に置き換わる（`og:image` がサイト共通の `og.png`・`icon-*.png` のとき。記事の写真など、そのページだけの絵はそのまま）。題名は「ページ名 · サイト名」「ページ名 | サイト名」の形にすると、サイト名が左上に分かれて入る（「題名｜読み比べ | NewsBridge」の「読み比べ」も）。地の色と印はサイトの顔（`ogcard.FACES`、最初の道 `/news`・`/infra`・`/val`・`/y2`・`/survey` で決まる）
  確かめるときは、読みに来るもののふりをする: `curl -A Twitterbot/1.0 -H 'Accept: */*' …`（X・Discord・LINE は `Accept: */*` で来て、`Sec-Fetch-Dest` も言語も言わない。2026-12-25: ページを開いたと見なされず、カードが 1 枚も出ていなかった。`homepage/crawlers.py` の `PREVIEW` で見分ける）
- 電波がないときのページ（`sw.js` の `offlinePage`）、サーバーが止まっているときのページ（`deploy/fallback`・`deploy/mirror`）、PC アプリの設定（`homepage/shell/settings.css`）の色も Hangar の表と同じ。表の色を変えたら 5 か所ともそろえる
- クッキー、localStorage、キャッシュ（Service Worker の `caches`）の置き場は、全サイトで 1 つ（同じオリジン）。共通のもの（`lang`、`theme`、`text-size`、`survey`、`recent`）のほかは、サイトの名前を前に付ける（`newsbridge-zone`、`corelab.sync`、`y2.choice`、`nb-kept`）。消すときも自分の名前のものだけにする（2026-12-25: `tz` を NewsBridge と VAL が別の形で書き合っていた。共通の Service Worker は、更新のたびに NewsBridge の保存した記事を消していた）

### ウェブと Hangar（PC アプリ）の見せ分け（2026-12-31）

ユーザー「サイト版では必要だけど Hangar では不要なもの、その逆も然りなものがあれば修正して」。ページは同じものを使い、違いは次の 4 つの方法で付ける:

- **ブラウザーで見ているときだけ役に立つもの**（「サイト一覧へ戻る」、RSS・Atom のリンク、ブラウザーの翻訳機能の案内など）には `class="web-only"` を付ける。Hangar はどのページにも [`shell/page.css`](../homepage/shell/page.css) を足し、そこで消す。中継する NewsBridge のページにも効く
- **サーバーが知っている違い**はテンプレートで分ける: Home Page は `Portal.desktop`、VAL Tracker は `desktop` と `bar`、Y2 Converter は `mode == "pc"`、CoreLab は `html.in-app`。持ち主向けのサーバーの状態、アプリの宣伝とダウンロード、「この機能は PC アプリで」はアプリの中に出さない
- **端末に残るもの**は「このブラウザ」ではなく「この端末」と書く（アプリにブラウザーは無い）。アプリのサーバーに残るものは「この PC」
- **ほかの人に渡すアドレス**（リンクのコピー、共有、画像に書く名前）は公開サイトのもの。`location.host` を画面や画像に書かず、`og:url` から取る。クリップボードと `navigator.share` に渡すものは [`shell/hangar.js`](../homepage/shell/hangar.js) が書き換える

逆に、ブラウザーなら付いてくるものは、アプリでは自分で用意する（WebView2 の右クリックのメニューとブラウザーのキーは切ってある）: 右クリックのコピーと貼り付け、ページ内検索（`Ctrl+F`）、印刷（`Ctrl+P`）、リンクのコピー、ブラウザーで開く（[`shell/page.js`](../homepage/shell/page.js)）、全サイトの検索（`Ctrl+K`、[`shell/bar.js`](../homepage/shell/bar.js)）。`common.js` が動かす部品（「パスワードを表示」など）は中継したページでは動かないので、`shell/hangar.js` にも足す。公開サイトだけが持つデータ（最新の記事、強いエージェント）は `desktop.py` の `Far` が `/_common/now.json` から取る。

### アカウント（2026-12-26）

ID とパスワードで入る（[`homepage/accounts.py`](../homepage/accounts.py)）。入らなくても、すべてのサイトがそのまま使える。

- 各サイトは今までどおり localStorage（NewsBridge の選択はクッキー）に書くだけ。入った端末では [`common/account.js`](../homepage/common/account.js) がアカウントの記録と合わせる。**残すものを足したら**、合わせ方の決まりを [`accountsync.py`](../homepage/accountsync.py) の `KEYS` に、名前を `account.js` の `KEYS` に足す（端末ごとの選択・下書き・控えは足さない）
- サーバーに人ごとのものを置くサイト（VAL Tracker の評価など）は、`environ["homepage.account"]` があれば呼んで番号を聞く（`""` は入っていない人）。置くのは番号の鍵付きハッシュだけ。クッキーは、どのサイトにも渡らない
- アカウントに入っても、各サイトから見れば訪問者のまま（`homepage.visitor`）。全部できるのは owner だけ
- PC アプリ（Hangar）の `/account` と同期は、公開サイトへ中継する（`homepage/desktop.py` の `Account`）。みんなで付けるもの（VAL Tracker のスキンの評価など）をアプリの中に置くと、ほかの人には見えない。アプリでは `environ["homepage.public"]`（公開サイトへ運ぶ WSGI アプリ。この窓のアカウントが付く）に頼む
- 端末の記録について「サーバーには送りません」と書かない（入った人のものは送る）

### 設問診断（2026-12-24）

各サイトの `/survey`（CoreLab は `#/survey`）が訪問者の好み・傾向・力を設問で出し、一覧の `/survey` が全サイトの結果を 1 ページにまとめる（[`homepage/survey.py`](../homepage/survey.py)）。

- `survey.js` と `survey.css` は 5 つのリポジトリで同じファイル。元は [`homepage/survey/`](../homepage/survey/)。直すときは 5 つともそろえる
- 設問・採点の点・結果の文は各サイトの `survey-data.js`（文は `[日本語, 한국어, English, 繁體中文]`、1 行に 1 つの選択肢。Prettier の対象から外す）。`href` はサイトの付け根からの道で、実際にあるページだけ（各リポジトリのテストが開く）
- 答えと結果はブラウザの localStorage `survey` に残す（サーバーへ行くのは、アカウントに入った人の同期だけ）。形: `{"/news": {v, at, answers, result}}`。`result` は文を 4 言語とも持つので、まとめは各サイトの設問を知らなくてよい。形を変えるときは `v` を上げる
- 共通の傾向（`depth`・`plan`・`people`・`check`・`steady`）は `survey.js` の `LEANS`。サイトをまたいで比べるのはこれだけ（まとめの「サイトごとの違い」は、2 つ以上のサイトに答えがあると出る）
- 新しいサイトに診断を足すときは `homepage/survey.py` の `SURVEYS` にも足す
- 性格や能力を決めつけない。「補うとよいところ」には、すぐできること 1 つとそのページを必ず付ける
- 結果は 7 日間の課題（`survey.js` の `planOf`）で終える。各サイトは `tasks: [{id, axis?, when?, min, text, pass, href}]` を書く: `axis` は弱い軸を補う課題、`when` は答えに合うときだけの課題、`min` は 1 回の分、`pass` は「これができたら終わり」の基準（数えられる形で）。1 日 1 つ、弱い軸から順に、7 日分に足りるだけ用意する。目標の点は `target`（なければ 70）
- 記録のあるサイトは `measured()`（軸 → 0〜100）を渡すと、設問 6・記録 4 で点を出し直す。`done(課題, 始めた時刻)` を渡すと、記録から終わった課題に印が付く
- 課題は `entry.plan`（`{start, items, done}`）に残り、一覧の「診断」の区画（`floor.js`）と `/survey` の「今日の課題」が読む

### リンクのプレビューとアイコン

- `og.png`（1200×630）、`apple-touch-icon.png`（180×180）、`favicon.svg`。ホーム画面に追加できるように manifest（192・512・maskable のアイコン、長押しのメニュー `shortcuts`）。リンクは `<link rel="manifest" href="…" crossorigin="use-credentials">`: 無いとブラウザは Cookie を付けずに頼むので、名前と説明が選んだ言語にならない
- `og:image`・`og:url` は相対で書いてよい（ポータルが訪問者のアドレスで補う）
- サイト一覧の og.png は一覧の顔（名前と区画の色）なので、サイトを足したら作り直す（1200×630 の HTML を Playwright で撮り、128 色に減色）

### 使いやすさ

- `:focus-visible` で、キーボードでの位置がいつも見える
- `prefers-reduced-motion` で動きを止める
- ナビの長いサイトは本文へ飛ぶリンクを先頭に（CoreLab の `.skip`）。アイコンだけのボタンには `aria-label` か `title`
- 目標は Lighthouse のアクセシビリティ 100

### 速さ

- VM は CPU 1/8。サーバーの仕事は軽く、静的ファイルは ETag と gzip（ポータルがやる）
- スクリプトは `defer`。読み込みでページがずれない（CLS ≒ 0）ように場所を先に取る。スクリプトが後で書く所は、はじめて来た人に出る文をページに書いておく（2026-12-25: CoreLab のトップは空の枠が 2 秒後に広がり、下が 1 画面ぶん動いていた）
- 書体（`.woff2`）は CSS に版（`?v=`）なしで書き、サーバーは 1 年保存で返す。中身を変えたら名前も変える（各リポジトリのテストが中身の指紋を見る）。最初の画面で使うものだけ、`<head>` に `<link rel="preload" as="font" type="font/woff2" crossorigin>` を置く。アドレスは CSS と同じにする（違うと 2 回読む）
- Lighthouse はモバイル・`--throttling-method=devtools`・`--chrome-flags=--lang=xx` で測る

### セキュリティ

- 公開の名前で開かれたページには、サーバーが HSTS を付ける（`homepage/server.py`）
- 静的サイトにはポータルが CSP（自分のファイルだけ）・`nosniff`・`X-Frame-Options` などを付ける。Python のサイトは自分で付ける（NewsBridge は `newsreader/web/security.py`）
- インラインスクリプトは原則なし。どうしても要るもの（テーマの初期化）は CSP の sha256 で許す
- 外部の CDN やフォントは読まない（すべて自分のファイル）

## このページを変えるとき

ルールを足したり変えたりしたら、設定ファイルと一緒にこのページも同じ PR で直す。ツールの版はテスト（`tests/test_conventions.py`）が `ci.yml`・`package.json` と照らし合わせる。
