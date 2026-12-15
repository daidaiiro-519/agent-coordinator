# 04 補助の skill

決まりのほかに、3 つの skill があります。導入（repo-setup）、自動レビューの導入（review-setup）、承認画面（approval-screen）です。本文は利用者とモデルへの手順そのものなので、言い回しまで同じにします。3 つとも、定義の JSON（`skills/<名前>/skill.json`、種類は `procedure`）が正本で、`SKILL.md` は Builder が描いた物です（03_エージェントと決まり.md の「定義の形と描画」）。

| skill | 呼ばれるとき | 同じフォルダに置く物 |
|---|---|---|
| repo-setup | 利用者が、リポジトリにこのプラグインを入れたいと頼んだとき | なし |
| review-setup | 利用者が、PR の自動レビューを入れたいと頼んだとき | `claude-review.yml`（リポジトリの `.github/workflows/claude-review.yml` とバイト単位で同じ。試験が確かめる） |
| approval-screen | コーディネーターが、人の承認が要る PR で merge が止まったとき（coordinator-local の拡張。手順 5 で「人の承認が要る」で止まった） | 描く道具、スキーマ、トークンの CSS、見本の JSON |

## repo-setup（リポジトリに入れる）

ファイル：`plugins/agent-coordinator/skills/repo-setup/SKILL.md`

frontmatter（YAML の先頭の区切りの中）に置く値：

| キー | 値 |
|---|---|
| `name` | repo-setup |
| `description` | 利用者が、リポジトリに agent-coordinator を入れたい（そのリポジトリでコーディネーターを使えるようにしたい）と頼んだときに使う。それ以外では使わない。 |

`daidaiiro-519/agent-coordinator` は、自分のマーケットプレイスの owner/repo に置き換えます。

本文（Builder が `skill.json`（種類は `procedure`）から描いた SKILL.md の本文を、そのまま写した物。frontmatter の後に置く。見出しの段だけ、この文書に合わせて下げてある。元の段は、最初の見出しが `#`、ほかが `##`）：

### リポジトリに agent-coordinator を入れる手順

#### 目的

そのリポジトリで、コーディネーターを使えるようにする。

#### 事前条件

- 手順 1〜4 は、リポジトリの直下（`git rev-parse --show-toplevel`）で行う。

#### 主成功シナリオ

| 手順 | すること |
|---|---|
| 1 書く（コミットする） | `.claude/settings.json` に、`extraKnownMarketplaces` の `agent-coordinator`（`{"source": {"source": "github", "repo": "daidaiiro-519/agent-coordinator"}}`）と、`enabledPlugins` の `"agent-coordinator@agent-coordinator": true` を足す。ファイルが無ければ作る |
| 2 入れる | `claude plugin marketplace add daidaiiro-519/agent-coordinator` と `claude plugin install agent-coordinator@agent-coordinator --scope project` を実行する。後者は `.claude/settings.json` を整形し直す（中身は変わらない） |
| 3 書く（コミットしない） | `.claude/settings.local.json` に、`"agent": "agent-coordinator:coordinator"` と、`env` の `"CLAUDE_CODE_TASK_LIST_ID": "<リポジトリのフォルダの名前>"`、`"CLAUDE_CODE_ENABLE_TODO_TOOLS": "1"` を足す |
| 4 無視する | `.gitignore` に `.claude/settings.local.json` が無ければ足す |
| 5 返信に書く | 次の 4 つを書く。<br>1. 変えたファイルと、足した中身。<br>2. `.claude/settings.json` と `.gitignore` は、コミットが要ること。コミットや PR にするかは、利用者に聞く。<br>3. タスク一覧の名前に使ったもの。<br>4. claude を起動し直すと、このリポジトリではコーディネーターとして始まること。設定は起動したときにだけ読まれるので、いまのセッションは変わらない |
| 6 聞く | PR の自動レビューも入れるかを聞く（skill `review-setup`） |

#### 拡張（失敗と分岐）

| どの手順で | 条件 | 対処 |
|---|---|---|
| 3 | 既に `agent` か `CLAUDE_CODE_TASK_LIST_ID` に別の値がある | 書き換えずに、返信で扱いを聞く |

#### 品質ゲート

- `.claude/settings.json` に、`extraKnownMarketplaces` の `agent-coordinator` と、`enabledPlugins` の `"agent-coordinator@agent-coordinator": true` が足されている。
- `.claude/settings.local.json` が `.gitignore` に入っている。
- `.claude/settings.json` と `.claude/settings.local.json` の、既存のキーと値が消えていない。
- 返信に、変えたファイルと、`.claude/settings.json` と `.gitignore` はコミットが要ることが書かれている。

#### ガードレール

- `.claude/settings.json` と `.claude/settings.local.json` の、ほかのキーと値は消さない。
- main（既定のブランチ）には push しない。

## review-setup（PR の自動レビューを入れる）

ファイル：`plugins/agent-coordinator/skills/review-setup/SKILL.md`

frontmatter（YAML の先頭の区切りの中）に置く値：

| キー | 値 |
|---|---|
| `name` | review-setup |
| `description` | 利用者が、リポジトリに PR の自動レビュー（PR を開いたときと push したときに、GitHub Actions で Claude がレビューする仕組み）を入れたいと頼んだときに使う。それ以外では使わない。 |

同じフォルダに `claude-review.yml` を置きます（中身は 09_自動レビュー.md）。

本文（Builder が `skill.json`（種類は `procedure`）から描いた SKILL.md の本文を、そのまま写した物。frontmatter の後に置く。見出しの段だけ、この文書に合わせて下げてある。元の段は、最初の見出しが `#`、ほかが `##`）：

### PR の自動レビューを入れる手順

#### 目的

そのリポジトリで、PR を開いたときと push したときに、GitHub Actions で Claude が PR をレビューするようにする。

#### 事前条件

- 対象のリポジトリの中で行う。
- secret を置くコマンドは、`tr -d '\r\n ' | gh secret set CLAUDE_CODE_OAUTH_TOKEN -R <owner>/<repo>`。改行を取り除いてから、`CLAUDE_CODE_OAUTH_TOKEN` に置く。

#### 主成功シナリオ

| 手順 | すること |
|---|---|
| 1 置く | この skill のフォルダの `claude-review.yml` を、対象のリポジトリの `.github/workflows/claude-review.yml` に、中身を変えずに置く |
| 2 PR にする | ブランチを切って PR にする |
| 3 返信に書く（利用者がすること） | 次の 3 つを、この順に書く。<br>1. Claude の GitHub App（https://github.com/apps/claude）が、このリポジトリに入っているか確かめる。https://github.com/settings/installations の Claude の Configure で、Repository access が All repositories か、このリポジトリを含むこと。<br>2. secret を置く。手元で `claude setup-token` を実行する。別の端末で、事前条件に書いたコマンドを打つ。トークンを貼り付けて Enter を押し、Ctrl+D を押す。トークンをコピーすると、端末の折り返しで改行が入ることがあり、改行が入ったトークンは使えない。このコマンドは改行を取り除く。Claude Code の `!` からは入力できないので、別の端末で打つ。<br>3. PR をマージする |
| 4 返信に書く（知らせること） | 次の 3 つの知らせを書く。<br>1. このワークフローを足す PR 自身では、レビューは動かない。マージした後に開いた PR から動く（Action は、既定のブランチにあるワークフローと同じ中身のときだけ動くため）。<br>2. レビューは Pro・Max のサブスクリプションの使用量で動く。1回あたり約 0.6 ドル相当（実測）（トークンは `claude setup-token` で作った、サブスクリプションのものであるため）。<br>3. 公式のプラグイン code-review は、Claude がすでにコメントした PR と、レビューの要らない PR（自動の PR、明らかに正しい小さな変更）を飛ばす。飛ばされた PR にコメントが付かないのは、故障ではない |

#### 拡張（失敗と分岐）

| どの手順で | 条件 | 対処 |
|---|---|---|
| 1 | 同じパスに、中身の違うファイルがある | 上書きせずに、違いを返信に書いて扱いを聞く |

#### 品質ゲート

- `.github/workflows/claude-review.yml` の中身が、この skill のフォルダの `claude-review.yml` と同じである。
- 返信に、利用者がすること 3 つ（App の確認・secret・PR のマージ）と、知らせること 3 つが書かれている。

#### ガードレール

- main（既定のブランチ）には push しない。

#### 同梱のファイル

| ファイル | 役目 |
|---|---|
| `claude-review.yml` | 対象のリポジトリへ、中身を変えずに置く、自動レビューの GitHub Actions のワークフロー |

## approval-screen（承認画面）

ファイル：`plugins/agent-coordinator/skills/approval-screen/SKILL.md`

frontmatter（YAML の先頭の区切りの中）に置く値：

| キー | 値 |
|---|---|
| `name` | approval-screen |
| `description` | 人の承認が要る PR（承認の表の条件に当たる PR）の、承認するかを決めるための画面を、JSON から 1 枚の HTML にして作るときに使う。承認が要らない PR には使わない。 |

同じフォルダに `render.py`・`schema.json`・`tokens.css`・`example/pr53.json` を置きます（仕様は下の節と 08_データ仕様.md）。`${CLAUDE_SKILL_DIR}` は Claude Code が skill のフォルダに置き換えます。

本文（Builder が `skill.json`（種類は `procedure`）から描いた SKILL.md の本文を、そのまま写した物。frontmatter の後に置く。見出しの段だけ、この文書に合わせて下げてある。元の段は、最初の見出しが `#`、ほかが `##`）：

### 承認画面を作る

#### 目的

人が PR を承認するかを決めるための画面を、毎回同じ節の順・同じ色と文字・同じ部品で作る。入力は JSON、出力は 1 枚の HTML（Artifact でそのまま開ける）。

#### 事前条件

- 承認の表に当たる PR だけに作る。承認点は増やさない。追認のためには作らない。
- 画面から返事を送る仕組みは無い。利用者の返事は、端末への返信で受ける。
- 動かすのに要るのは、Python 3 の標準ライブラリだけ（`uv run` も不要）。

#### 主成功シナリオ

| 手順 | すること |
|---|---|
| 1 JSON を書き始める | 形は `schema.json`、実例は `example/pr53.json`。値は、確かめた物だけを書く。確かめていない物は、`unchecked` に書く。文の中の `` `名前` `` は、等幅で出る。HTML は書かない（escape される） |
| 2 見出しと、利用者に見える変化を書く | 見出し：必須の項目は、`pr`（番号・題・URL・状態・自動レビュー）と、`recommendation`（推奨・理由 1 つ以上）。上に推奨を置く。理由に、承認の表のどの条件に当たるか（または当たらないか）を書く。利用者に見える変化：必須の項目は `visible_change.summary`。利用者が気づく違いを、要求の言葉で書く。前後を図で見せるとよい |
| 3 振る舞いの変化と、構造の変化を書く | 振る舞いの変化：必須の項目は `behavior.rows`（場面・前・後・確かさ 1〜5）。確かさ：5 = 動く実物で再現、4 = 実際のコードを実行、3 = 失敗が届かないと示した、2 = 行を指した、1 = 言っただけ。構造の変化：必須の項目は `structure`（要約・変わった・変わらない）。変わらない物を書くと、触れていない範囲が分かる |
| 4 危うさと、確かめた物・確かめていない物を書く | 危うさ：必須の項目は `risks.items`（何が・確率・費用・確かめ）と `risks.ok_checked`。確率は 低い／中／高い。確かめは 確認済み／未確認／問題あり（`text` で言い換えられる）。危うさが無ければ、`items` は空、`ok_checked` も空でよい。確かめた物と、確かめていない物：必須の項目は `verification.checked` と `verification.unchecked`。確かめていない物が無いときは、空にする（画面に「なし」と出る） |
| 5 証拠を書く | 必須の項目は `evidence`（名前・説明。URL は任意）。PR・自動レビュー・試験の結果を書く |
| 6 図を付ける | `visible_change`・`behavior`・`structure`・`risks`・`verification` の、どの節にも、`diagram` を 1 つ付けられる。要らない節は、省く。`diagram` の項目は、`claim`（この図で何が分かるか、1 文。図の下に出る）、`svg`（SVG 本体。`<svg viewBox=…>` から。図の形・色の使い方・数は自由。凡例が要るなら、図の中に書く）、`alt`（図の代替の文）で、3 つとも必須 |
| 7 描く | `python3 ${CLAUDE_SKILL_DIR}/render.py 入力.json -o 出力.html` を実行する。節の順は固定で、見出し、利用者に見える変化、振る舞いの変化、構造の変化、危うさ、確かめた物と確かめていない物、証拠の順に出る |
| 8 開く | 出力の HTML を、Artifact で開く。承認を求める返事は、証拠の URL を先頭の 1 行に置く |

#### 拡張（失敗と分岐）

| どの手順で | 条件 | 対処 |
|---|---|---|
| 1 | 承認の表に当たらない PR（承認が要らない PR）である | 承認画面を作らない |
| 7 | 必須の項目が欠けているか、図の `claim` が空である | 描かずに断り（終了コード 2）、直すところを 1 行ずつ出す。直して、もう一度描く |
| 6 | SVG に `script`・`on…=`・`javascript:` を書いた | 使えない。書かずに、図を描き直す |
| 8 | Artifact で開けない | 出力の HTML の場所を、返事の先頭の 1 行にする |

#### 品質ゲート

- 出力の HTML は、節が固定の順に並んでいる。
- 承認を求める返事の先頭の 1 行に、証拠の URL（開けないときは HTML の場所）がある。
- `python3 -m unittest tests.test_approval_screen` が通る（断る物、節の順、図の枠、PR #53 の見本との節立ての一致を見る）。

#### ガードレール

- JSON の値は、確かめた物だけを書く。確かめていない物は、`unchecked` に書く。
- SVG の中の `id`（矢印の `marker` など）は、画面の中で重ならないようにする。
- 図の色は、`var(--ok)` などのトークンで書き、ダークテーマに合わせる。
- 色・文字・部品は、`tokens.css` の固定の物を使う。

#### 入出力

| 入力のスキーマ | `schema.json` |
|---|---|
| 描く | `python3 ${CLAUDE_SKILL_DIR}/render.py 入力.json -o 出力.html` |
| 出力 | 承認画面の HTML のページ（1 枚。Artifact でそのまま開ける） |

#### 同梱のファイル

| ファイル | 役目 |
|---|---|
| `render.py` | JSON から HTML を描く道具。必須の項目が欠けているか、図の主張が空なら、描かずに断る |
| `schema.json` | 入力の JSON の形 |
| `example/pr53.json` | 入力の実例（PR #53） |
| `tokens.css` | 色・テーマ・文字・図の部品の固定の定義。色は `--bg --surface --ink --muted --line --accent`、状態の色は `--ok`（良い）`--warn`（注意）`--bad`（悪い）と、それぞれの `-soft`。明るい・暗いは `prefers-color-scheme` で切り替え、`data-theme` で固定もできる。本文は Noto Sans JP 15px、等幅は IBM Plex Mono。図の部品の class は、`.bx` ふつうの箱、`.bg` 良い箱、`.bb` 悪い箱、`.ar` 矢印、`.m` 小さい注の文字（SVG の中で使う） |

以下の 4 つの節（節の順 ・ 図の枠 ・ トークンと部品 ・ 試験）は、本文の外の、描く道具と見た目の仕様の補足です（本文に、必須の項目の要約があります）。

#### 節の順（固定）

| 節 | 必須の項目 | 中身 |
|---|---|---|
| 見出し | `pr`（番号・題・URL・状態・自動レビュー）、`recommendation`（推奨・理由 1 つ以上） | 上に推奨を置く。理由に、承認の表のどの条件に当たるか（または当たらないか）を書く |
| 利用者に見える変化 | `visible_change.summary` | 利用者が気づく違いを、要求の言葉で書く。前後を図で見せるとよい |
| 振る舞いの変化 | `behavior.rows`（場面・前・後・確かさ 1〜5） | 確かさ：5 = 動く実物で再現、4 = 実際のコードを実行、3 = 失敗が届かないと示した、2 = 行を指した、1 = 言っただけ |
| 構造の変化 | `structure`（要約・変わった・変わらない） | 変わらない物を書くと、触れていない範囲が分かる |
| 危うさ | `risks.items`（何が・確率・費用・確かめ）、`risks.ok_checked` | 確率は 低い／中／高い。確かめは 確認済み／未確認／問題あり（`text` で言い換えられる）。無ければ `items` は空、`ok_checked` も空でよい |
| 確かめた物と、確かめていない物 | `verification.checked`、`verification.unchecked` | 確かめていない物が無いときは、空にする（画面に「なし」と出る） |
| 証拠 | `evidence`（名前・説明。URL は任意） | PR・自動レビュー・試験の結果 |

文の中の `` `名前` `` は、等幅で出る。HTML は書かない（escape される）。

#### 図の枠（自由）

`visible_change`・`behavior`・`structure`・`risks`・`verification` の、どの節にも、`diagram` を 1 つ付けられる。要らない節は、省く。

| 項目 | 必須 | 内容 |
|---|---|---|
| `claim` | はい | この図で何が分かるか、1 文。図の下に出る。空だと断る |
| `svg` | はい | SVG 本体（`<svg viewBox=…>` から）。図の形・色の使い方・数は自由。凡例が要るなら、図の中に書く |
| `alt` | はい | 図の代替の文 |

SVG の決まり：`script`・`on…=`・`javascript:` は使えない。`id`（矢印の `marker` など）は、画面の中で重ならないようにする。色は、`var(--ok)` などのトークンで書くと、ダークテーマに合う。

#### トークンと部品（固定、`tokens.css`）

| 物 | 内容 |
|---|---|
| 色 | `--bg --surface --ink --muted --line --accent`。状態の色は `--ok`（良い）`--warn`（注意）`--bad`（悪い）と、それぞれの `-soft` |
| テーマ | 明るい・暗いを、`prefers-color-scheme` で切り替える。`data-theme` で固定もできる |
| 文字 | 本文 Noto Sans JP 15px、等幅 IBM Plex Mono |
| 図の部品の class | `.bx` ふつうの箱、`.bg` 良い箱、`.bb` 悪い箱、`.ar` 矢印、`.m` 小さい注の文字（SVG の中で使う） |

#### 試験

`python3 -m unittest tests.test_approval_screen`。断る物、節の順、図の枠、PR #53 の見本との節立ての一致を見る。

## 承認画面の描く道具（render）の仕様

コマンド：`render.py 入力.json [-o 出力.html]`（出力の既定は `approval.html`）。Python 3 の標準ライブラリだけで作る。成功すると出力のパスを標準出力に 1 行出し、終了コード 0。

### 処理の順

1. 入力の JSON を読む。読めない・解析できないときは、標準エラーに「入力を読めない：<理由>」を出し、終了コード 2。
2. スキーマ（08_データ仕様.md の「承認画面の JSON」）で検べる。検べる道具は、このスキーマで使う部分だけを実装した小さな検証器です。対応する語：`$ref`（`#/` から始まる文書内の参照）、`allOf`、`type`（object・array・string・integer・number・boolean。integer と number では真偽値を数として認めない）、`enum`、`pattern`（部分一致の検索）、`minimum`、`maximum`、`required`、`properties`、`additionalProperties: false`、`items`、`minItems`。誤りは全部集める（最初で止めない）。型が違うときは、その場所の下は検べない。
3. 誤りの文言（`<場所>` は `$` から始まり、`.キー` と `[番号]` でつなぐ）：
   - 型：「<場所>: <型> であるべき」
   - enum：「<場所>: <候補の一覧> のどれかであるべき（<値>）」
   - pattern：「<場所>: 空、または形が違う」
   - minimum・maximum：「<場所>: <値> 以上であるべき」「<場所>: <値> 以下であるべき」
   - required：「<場所>.<キー>: 必須の項目が無い」
   - 余計な項目：「<場所>.<キー>: 決められていない項目」
   - minItems：「<場所>: <数> 個以上であるべき」
4. スキーマが通ったら、図を検べる。対象の節は visible_change・behavior・structure・risks・verification の順。各節の `diagram.svg` について：
   - `<script`、空白の後の `on<英数字>=`、`javascript:` のどれかがあれば（大文字小文字を問わない）：「$.<節>.diagram.svg: script・イベント属性・javascript: は使えない」
   - 文字列 `viewBox` が無ければ：「$.<節>.diagram.svg: viewBox が要る」
   - ` id="…"` の値が、前の図の id と同じなら：「$.<節>.diagram.svg: id「<id>」が <前の節> の図と重なる（図ごとに変える）」
5. 誤りがあれば、標準エラーに「描かずに断る。直すところ：」を出し、続けて誤りを 1 行ずつ、先頭に空白 2 つを付けて出す。終了コード 2。出力ファイルは作らない。
6. 誤りが無ければ HTML を書く。

### HTML の組み立て

文の escape：すべての文は HTML の escape（引用符も）をしてから、`` `…` `` で囲まれた部分を `<span class="mono">…</span>` に置き換える。SVG の本体は escape せずにそのまま入れる（前後の空白は取る）。URL は属性として escape する。

文書は次の順に並べる（`<html>`・`<head>`・`<body>` の外枠は書かない。Artifact がそのまま開ける断片の形）。

| 順 | 物 | 中身 |
|---|---|---|
| 1 | `<title>` | 「承認画面 PR <番号>」 |
| 2 | meta `claude:search` | 「PR #<番号> <題>：<推奨>。承認を決めるための画面。推奨、利用者に見える変化、振る舞い、構造、危うさ、確かめ、証拠を上から順に並べる。」 |
| 3 | meta `claude:viewport-fit-sides` | `cover` |
| 4 | フォントの stylesheet | Google Fonts の Noto Sans JP（400・500・700）と IBM Plex Mono（400・500）、display=swap |
| 5 | `<style>` | トークンの CSS の全文（下の表） |
| 6 | `<main>` の中 | 見出し、6 つの節、足元。節の間は空行 |

見出し（`<header class="card">`）：
- `<h1>`：「PR #<番号> <題>」
- `pr.note` があれば、`<p class="muted small">` で注
- `<div class="meta">` に順に：「状態：<status>」、`files` があれば「<files> ファイル　+<added> −<removed>」（数は等幅。added・removed が無ければ 0）、「自動レビュー：」と丸札（指摘なし → 良い色、指摘あり → 注意の色、なし → 淡い色）、「PR を開く」のリンク
- `<div class="reco">`：太字の「推奨：<verdict>」と、理由の箇条書き

節（各節は `<section aria-label="<名前>">` と `<h2><名前></h2>`）：

| 節の名前 | 中身 |
|---|---|
| 利用者に見える変化 | 要約の段落、図 |
| 振る舞いの変化 | 確かさの段階の説明（5 つの目盛りと「5 = 動く実物で再現、4 = 実際のコードを実行、3 = 失敗が届かないと示した、2 = 行を指した、1 = 言っただけ」）、表（場面・前・後・確かさ）、図。確かさは 5 つの目盛りのうち値の数だけ塗り、続けて数を出す |
| 構造の変化 | 要約、図、2 つの箱「変わった」「変わらない」の箇条書き |
| 危うさ | 図、表（何が起きうるか・確率・起きたときの費用・確かめ）。確率は丸札（低い → 淡い、中 → 注意、高い → 悪い）と注、確かめは丸札（確認済み → 良い、未確認 → 注意、問題あり → 悪い）で、文は `text` があればそれ、無ければ状態の語。項目が空なら「見つかっている危うさは、ない。」。`ok_checked` があれば「確かめて、問題なかった物：」と、項目を「／」でつないだ段落 |
| 確かめた物と、確かめていない物 | 図、2 つの箱。見出しは丸札「確かめた」（良い）と「確かめていない」（注意）。確かめていない物が空なら「なし」 |
| 証拠 | 箇条書き。URL があれば名前をリンクにし、「<名前>：<説明>」 |

図（`diagram` があるときだけ）：`<figure class="fig" role="img" aria-label="<alt>">` に SVG と、`<figcaption class="muted small">` に主張。

足元：「この画面の決め方：上から、「承認するか決めるのに要る物」を並べる。決めるのは、あなた。返事は、コーディネーターへの返信で返す。」

### トークンと見た目（tokens.css の中身）

色のトークン：

| トークン | 明るい | 暗い |
|---|---|---|
| `--bg` | #f5f6f4 | #141917 |
| `--surface` | #ffffff | #1c2320 |
| `--ink` | #1d2421 | #e7ece9 |
| `--muted` | #5b6660 | #9aa7a0 |
| `--line` | #d9ddd8 | #2f3935 |
| `--accent` | #1f5f55 | #7cc7b8 |
| `--accent-soft` | #e3efec | #1c3530 |
| `--ok` | #1f6b45 | #7fd1a0 |
| `--ok-soft` | #e1f1e8 | #173326 |
| `--warn` | #8a5a00 | #e6bd6b |
| `--warn-soft` | #fbf0d9 | #352b14 |
| `--bad` | #9c3328 | #f0988b |
| `--bad-soft` | #f8e3df | #3a1f1b |

テーマの切り替え：既定は明るい。OS が暗いを好み、文書の根に `data-theme="light"` が無ければ暗い。根に `data-theme="dark"` があれば常に暗い。`color-scheme` もそれぞれに合わせる。

文字：`--sans` は "Noto Sans JP", system-ui, -apple-system, sans-serif。`--mono` は "IBM Plex Mono", ui-monospace, Menlo, monospace。

配置と部品：

| 物 | 見た目 |
|---|---|
| 本文 | 背景 `--bg`、文字 `--ink`、15px、行の高さ 1.75。上 20px・下 56px、左右は 16px と安全域の大きい方 |
| main | 幅 860px まで、中央、縦の格子、間 16px |
| h1 | 1.45rem、行の高さ 1.35、太字、balance で折り返す |
| h2 | 1rem、下 8px、太字、字間 .02em |
| 段落 | 上下 6px |
| `.muted`・`.small` | 色 `--muted`・.84rem |
| リンク | `--accent` |
| 等幅（code・`.mono`） | `--mono`、.84em、どこでも折り返す |
| 節と見出しの枠 | 背景 `--surface`、1px の `--line` の枠、角 10px、内側 16px 18px |
| `.meta` | 横並びで折り返し、間 6px 14px、上 8px、.84rem、`--muted` |
| `.reco` | 上 14px、内側 12px 14px、背景 `--accent-soft`、角 8px、左に 4px の `--accent` の線。太字 1.02rem。箇条は上 6px、左 1.2em |
| 丸札 `.pill` | .76rem、太字、内側 1px 8px、丸い角、折り返さない。`.p-ok`・`.p-warn`・`.p-bad` は背景が各 `-soft`、文字が各色。`.p-mu` は背景 `--bg`、文字 `--muted`、1px の `--line` の枠 |
| 表 | 横に溢れたら枠（`.tw`、上 6px）の中で横に動く。幅 100%、最小 560px、.86rem。セルは下に 1px の線、内側 8px 10px、左寄せ、上寄せ。見出しのセルは .76rem、`--muted`、中くらいの太さ、字間 .04em、折り返さない |
| 図 `.fig` | 上 8px、横に溢れたら動く。SVG は幅 100%、最小 600px、高さは自動 |
| SVG の文字 | `--sans`、12.5px、塗り `--ink`。`.m` は塗り `--muted`、11.5px |
| 図の箱 | `.bx` 塗り `--surface`・線 `--muted` 1.2。`.bg` 塗り `--ok-soft`・線 `--ok` 1.5。`.bb` 塗り `--bad-soft`・線 `--bad` 1.5。`.ar` 線 `--muted` 1.4・塗り無し |
| 確かさの目盛り `.ladder` | 横並び、間 3px、右 6px。目盛りは 9px 角、角 2px、`--line`。塗った目盛りは `--accent` |
| 2 つの箱 `.two` | 2 列、間 12px。幅 620px 以下で 1 列 |
| 箱 `.box` | 1px の `--line` の枠、角 8px、内側 10px 12px。見出し .84rem、箇条は左 1.15em |
| 足元 | `--muted`、.8rem |
| すべての要素 | box-sizing は border-box、最小幅 0 |

### 見本（example/pr53.json）

実在の PR #53（compact の直後に規則が付け直されない不具合を直した PR、0.31.0）を題材にした、すべての節と図を使う見本。`pr.note` に「この PR は、人の承認が要らない PR でした。承認画面の中身を決めるための、実物の見本として使っています。本来は、受信箱には出ません。」とある。試験は、見本が検証を通り、描いた HTML の節の順が固定の順と一致することを確かめる。新しく作る側は、自分の PR を題材に同じ形の見本を 1 つ用意します。
