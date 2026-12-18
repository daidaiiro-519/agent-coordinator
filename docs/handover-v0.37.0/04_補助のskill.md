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

同じフォルダに、出力のスキーマ（`schemas/output/approval-screen.schema.json`）・テンプレートと色の定義（`assets/`）・Builder の `install` が置く口（`scripts/`）・`example/pr53.json` を置きます（仕様は下の節と 08_データ仕様.md）。`${CLAUDE_SKILL_DIR}` は Claude Code が skill のフォルダに置き換えます。

本文（Builder が `skill.json`（種類は `procedure`）から描いた SKILL.md の本文を、そのまま写した物。frontmatter の後に置く。見出しの段だけ、この文書に合わせて下げてある。元の段は、最初の見出しが `#`、ほかが `##`）：

### 承認画面を作る

#### 目的

人が PR を承認するかを決めるための画面を、毎回同じ節の順・同じ色と文字・同じ部品で作る。入力は JSON、出力は 1 枚の HTML（Artifact でそのまま開ける）。

#### 事前条件

- 承認の表に当たる PR だけに作る。承認点は増やさない。追認のためには作らない。
- 画面から返事を送る仕組みは無い。利用者の返事は、端末への返信で受ける。
- 動かすのに要るのは、`uv`（`uv run` で、`jsonschema` と `jinja2` が入る）。

#### 主成功シナリオ

| 手順 | すること |
|---|---|
| 1 JSON を書き始める | 形は `schemas/output/approval-screen.schema.json`、実例は `example/pr53.json`。値は、確かめた物だけを書く。確かめていない物は、`unchecked` に書く。文の中の `` `名前` `` は、等幅で出る。HTML は書かない（escape される） |
| 2 見出しと、利用者に見える変化を書く | 見出し：必須の項目は、`pr`（番号・題・URL・状態・自動レビュー）と、`recommendation`（推奨・理由 1 つ以上）。上に推奨を置く。理由に、承認の表のどの条件に当たるか（または当たらないか）を書く。利用者に見える変化：必須の項目は `visible_change.summary`。利用者が気づく違いを、要求の言葉で書く。前後を図で見せるとよい |
| 3 振る舞いの変化と、構造の変化を書く | 振る舞いの変化：必須の項目は `behavior.rows`（場面・前・後・確かさ 1〜5）。確かさ：5 = 動く実物で再現、4 = 実際のコードを実行、3 = 失敗が届かないと示した、2 = 行を指した、1 = 言っただけ。構造の変化：必須の項目は `structure`（要約・変わった・変わらない）。変わらない物を書くと、触れていない範囲が分かる |
| 4 危うさと、確かめた物・確かめていない物を書く | 危うさ：必須の項目は `risks.items`（何が・確率・費用・確かめ）と `risks.ok_checked`。確率は 低い／中／高い。確かめは 確認済み／未確認／問題あり（`text` で言い換えられる）。危うさが無ければ、`items` は空、`ok_checked` も空でよい。確かめた物と、確かめていない物：必須の項目は `verification.checked` と `verification.unchecked`。確かめていない物が無いときは、空にする（画面に「なし」と出る） |
| 5 証拠を書く | 必須の項目は `evidence`（名前・説明。URL は任意）。PR・自動レビュー・試験の結果を書く |
| 6 図を付ける | `visible_change`・`behavior`・`structure`・`risks`・`verification` の、どの節にも、`diagram` を 1 つ付けられる。要らない節は、省く。`diagram` の項目は、`claim`（この図で何が分かるか、1 文。図の下に出る）、`svg`（SVG 本体。`<svg viewBox=…>` から。図の形・色の使い方・数は自由。凡例が要るなら、図の中に書く）、`alt`（図の代替の文）で、3 つとも必須 |
| 7 描く | `uv run ${CLAUDE_SKILL_DIR}/scripts/cli.py render approval-screen 入力.json --out 出力.html` を実行する。節の順は固定で、見出し、利用者に見える変化、振る舞いの変化、構造の変化、危うさ、確かめた物と確かめていない物、証拠の順に出る |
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
- 色・文字・部品は、`assets/tokens.json` の固定の物を使う。

#### 入出力

| 入力のスキーマ | `schemas/output/approval-screen.schema.json` |
|---|---|
| 描く | `uv run ${CLAUDE_SKILL_DIR}/scripts/cli.py render approval-screen 入力.json --out 出力.html` |
| 出力 | 承認画面の HTML のページ（1 枚。Artifact でそのまま開ける） |

#### 同梱のファイル

| ファイル | 役目 |
|---|---|
| `example/pr53.json` | 入力の実例（PR #53） |
| `assets/tokens.json` | 色・テーマ・文字・図の部品の固定の定義。色は `--bg --surface --ink --muted --line --accent`、状態の色は `--ok`（良い）`--warn`（注意）`--bad`（悪い）と、それぞれの `-soft`。明るい・暗いは `prefers-color-scheme` で切り替え、`data-theme` で固定もできる。本文は Noto Sans JP 15px、等幅は IBM Plex Mono。図の部品の class は、`.bx` ふつうの箱、`.bg` 良い箱、`.bb` 悪い箱、`.ar` 矢印、`.m` 小さい注の文字（SVG の中で使う） |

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

#### トークンと部品（固定、`assets/tokens.json`）

| 物 | 内容 |
|---|---|
| 色 | `--bg --surface --ink --muted --line --accent`。状態の色は `--ok`（良い）`--warn`（注意）`--bad`（悪い）と、それぞれの `-soft` |
| テーマ | 明るい・暗いを、`prefers-color-scheme` で切り替える。`data-theme` で固定もできる |
| 文字 | 本文 Noto Sans JP 15px、等幅 IBM Plex Mono |
| 図の部品の class | `.bx` ふつうの箱、`.bg` 良い箱、`.bb` 悪い箱、`.ar` 矢印、`.m` 小さい注の文字（SVG の中で使う） |

#### 試験

`python3 -m unittest tests.test_approval_screen`。断る物、節の順、図の枠、PR #53 の見本との節立ての一致を見る（Skill 自身の口を動かす）。

## 承認画面を描く仕組み

描くのは、Skill 自身の口（`scripts/cli.py` の `check` と `render`、MCP の同名の道具。Builder の `install` が作るときに 1 回だけ置いた物で、Builder が無くても動く）です。入力はスキーマ（`schemas/output/approval-screen.schema.json`）で確かめ、合わなければ、描かずに違反（位置と理由）を返します。描く形は、テンプレート（`assets/templates/output/approval-screen.html.j2`）と、固定の文言（`_phrases.j2`）と、色と書体の定義（`assets/tokens.json`）が決めます。節の見出しと表の見出しは、スキーマの `title` から出ます。

### 見本（example/pr53.json）

実在の PR #53（compact の直後に規則が付け直されない不具合を直した PR、0.31.0）を題材にした、すべての節と図を使う見本。`pr.note` に「この PR は、人の承認が要らない PR でした。承認画面の中身を決めるための、実物の見本として使っています。本来は、受信箱には出ません。」とある。試験は、見本が検証を通り、描いた HTML の節の順が固定の順と一致することを確かめる。新しく作る側は、自分の PR を題材に同じ形の見本を 1 つ用意します。
