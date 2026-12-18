# 04 補助の skill

決まりのほかに、skill が 1 つあります。承認画面（approval-screen）です。本文は利用者とモデルへの手順そのものなので、言い回しまで同じにします。定義の JSON（`skills/approval-screen/skill.json`、種類は `procedure`）が正本で、`SKILL.md` は Builder が描いた物です（03_エージェントと決まり.md の「定義の形と描画」）。

| skill | 呼ばれるとき | 同じフォルダに置く物 |
|---|---|---|
| approval-screen | コーディネーターが、人の承認が要る PR で merge が止まったとき（coordinator-local の拡張。手順 5 で「人の承認が要る」で止まった） | 描く道具、スキーマ、トークンの CSS、見本の JSON |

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
| 2 見出しと、利用者に見える変化を書く | 上に推奨を置く。理由に、承認の表のどの条件に当たるか（または当たらないか）を書く。利用者に見える変化は、利用者が気づく違いを、要求の言葉で書く。前後を図で見せるとよい |
| 3 振る舞いの変化と、構造の変化を書く | 場面ごとの確かさは、書いた根拠の強さで選ぶ。変わらない物も書くと、触れていない範囲が分かる |
| 4 危うさと、確かめた物・確かめていない物を書く | 危うさが無ければ、`items` も `ok_checked` も空でよい。確かめていない物が無ければ、`unchecked` を空にする |
| 5 証拠を書く | PR・自動レビュー・試験の結果を、開ける URL つきで書く |
| 6 確かめて描く | `uv run ${CLAUDE_SKILL_DIR}/scripts/cli.py render approval-screen 入力.json --out 出力.html` を実行する（MCP の `render` でもよい）。形に合わなければ、描かずに違反が返る。節の順は固定で、見出し、利用者に見える変化、振る舞いの変化、構造の変化、危うさ、確かめた物と確かめていない物、証拠の順に出る |
| 7 開く | 出力の HTML を、Artifact で開く。承認を求める返事は、証拠の URL を先頭の 1 行に置く |

#### 拡張（失敗と分岐）

| どの手順で | 条件 | 対処 |
|---|---|---|
| 1 | 承認の表に当たらない PR（承認が要らない PR）である | 承認画面を作らない |
| 6 | 入力の JSON が、スキーマの形に合わない（必須の項目が欠けている、図の `claim` が空、SVG に `script`・`on…=`・`javascript:` がある など） | 描かずに、違反（位置と理由）が返る。直して、もう一度描く |
| 7 | Artifact で開けない | 出力の HTML の場所を、返事の先頭の 1 行にする |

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

`visible_change`・`behavior`・`structure`・`risks`・`verification` の、どの節にも、`diagrams`（図の並び）を付けられる。何枚でもよい。要らない節は、省く。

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
