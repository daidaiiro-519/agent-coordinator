---
name: "approval-screen"
description: "人の承認が要る PR（承認の表の条件に当たる PR）の、承認するかを決めるための画面を、JSON から 1 枚の HTML にして作るときに使う。承認が要らない PR には使わない。"
compatibility: "出力を確かめて描く scripts は jsonschema（4.24 以上）と jinja2 を使い、uv run で動く"
---

# 承認画面を作る

## 目的

人が PR を承認するかを決めるための画面を、毎回同じ節の順・同じ色と文字・同じ部品で作る。入力は JSON、出力は 1 枚の HTML（Artifact でそのまま開ける）。

## 事前条件

- 承認の表に当たる PR だけに作る。承認点は増やさない。追認のためには作らない。
- 画面から返事を送る仕組みは無い。利用者の返事は、端末への返信で受ける。
- 動かすのに要るのは、`uv`（`uv run` で、`jsonschema` と `jinja2` が入る）。

## 主成功シナリオ

| 手順 | すること |
|---|---|
| 1 JSON を書き始める | 形は `schemas/output/approval-screen.schema.json`、実例は `example/pr53.json`。値は、確かめた物だけを書く。確かめていない物は、`unchecked` に書く。文の中の `` `名前` `` は、等幅で出る。HTML は書かない（escape される） |
| 2 見出しと、利用者に見える変化を書く | 見出し：必須の項目は、`pr`（番号・題・URL・状態・自動レビュー）と、`recommendation`（推奨・理由 1 つ以上）。上に推奨を置く。理由に、承認の表のどの条件に当たるか（または当たらないか）を書く。利用者に見える変化：必須の項目は `visible_change.summary`。利用者が気づく違いを、要求の言葉で書く。前後を図で見せるとよい |
| 3 振る舞いの変化と、構造の変化を書く | 振る舞いの変化：必須の項目は `behavior.rows`（場面・前・後・確かさ 1〜5）。確かさ：5 = 動く実物で再現、4 = 実際のコードを実行、3 = 失敗が届かないと示した、2 = 行を指した、1 = 言っただけ。構造の変化：必須の項目は `structure`（要約・変わった・変わらない）。変わらない物を書くと、触れていない範囲が分かる |
| 4 危うさと、確かめた物・確かめていない物を書く | 危うさ：必須の項目は `risks.items`（何が・確率・費用・確かめ）と `risks.ok_checked`。確率は 低い／中／高い。確かめは 確認済み／未確認／問題あり（`text` で言い換えられる）。危うさが無ければ、`items` は空、`ok_checked` も空でよい。確かめた物と、確かめていない物：必須の項目は `verification.checked` と `verification.unchecked`。確かめていない物が無いときは、空にする（画面に「なし」と出る） |
| 5 証拠を書く | 必須の項目は `evidence`（名前・説明。URL は任意）。PR・自動レビュー・試験の結果を書く |
| 6 図を付ける | `visible_change`・`behavior`・`structure`・`risks`・`verification` の、どの節にも、`diagram` を 1 つ付けられる。要らない節は、省く。`diagram` の項目は、`claim`（この図で何が分かるか、1 文。図の下に出る）、`svg`（SVG 本体。`<svg viewBox=…>` から。図の形・色の使い方・数は自由。凡例が要るなら、図の中に書く）、`alt`（図の代替の文）で、3 つとも必須 |
| 7 確かめて描く | `uv run ${CLAUDE_SKILL_DIR}/scripts/cli.py render approval-screen 入力.json --out 出力.html` を実行する（MCP の `render` でもよい）。形に合わなければ、描かずに違反が返る。節の順は固定で、見出し、利用者に見える変化、振る舞いの変化、構造の変化、危うさ、確かめた物と確かめていない物、証拠の順に出る |
| 8 開く | 出力の HTML を、Artifact で開く。承認を求める返事は、証拠の URL を先頭の 1 行に置く |

## 拡張（失敗と分岐）

| どの手順で | 条件 | 対処 |
|---|---|---|
| 1 | 承認の表に当たらない PR（承認が要らない PR）である | 承認画面を作らない |
| 7 | 入力の JSON が、スキーマの形に合わない（必須の項目が欠けている、図の `claim` が空、SVG に `script`・`on…=`・`javascript:` がある など） | 描かずに、違反（位置と理由）が返る。直して、もう一度描く |
| 8 | Artifact で開けない | 出力の HTML の場所を、返事の先頭の 1 行にする |

## 品質ゲート

- 出力の HTML は、節が固定の順に並んでいる。
- 承認を求める返事の先頭の 1 行に、証拠の URL（開けないときは HTML の場所）がある。
- `python3 -m unittest tests.test_approval_screen` が通る（断る物、節の順、図の枠、PR #53 の見本との節立ての一致を見る）。

## ガードレール

- JSON の値は、確かめた物だけを書く。確かめていない物は、`unchecked` に書く。
- SVG の中の `id`（矢印の `marker` など）は、画面の中で重ならないようにする。
- 図の色は、`var(--ok)` などのトークンで書き、ダークテーマに合わせる。
- 色・文字・部品は、`assets/tokens.json` の固定の物を使う。

## 同梱のファイル

| ファイル | 役目 |
|---|---|
| `example/pr53.json` | 入力の実例（PR #53） |

## 道具

MCP（サーバー `approval-screen`）か CLI（この Skill のフォルダで `uv run scripts/cli.py <道具>`）で呼ぶ。MCP の道具と CLI のサブコマンドは、同じ名前で 1 対 1 に対応する。引数の詳細と詳しい動きは `<道具> --help`。

| 道具 | すること | 必須の引数 |
|---|---|---|
| check | 出力の JSON が、その出力のスキーマ（JSON Schema 2020-12）の形かを確かめる | name、file |
| render | 出力の JSON の形を確かめ、合えば、出力のテンプレートで描いて、out のファイルに書く。形に合わないときは、書かずに違反を返す | name、file、out |

## 出力と参照

描き分けの指定をする出力のテンプレートは `assets/templates/output/<名前>/<指定>.<拡張子>.j2`。拡張子が複数あれば、render の format で選ぶ。

| 名前 | 種類 | スキーマ | テンプレートとデータ |
|---|---|---|---|
| approval-screen | 出力 | schemas/output/approval-screen.schema.json | assets/templates/output/approval-screen.<拡張子>.j2 |
