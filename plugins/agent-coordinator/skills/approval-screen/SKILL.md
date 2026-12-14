---
name: approval-screen
description: 人の承認が要る PR（承認の表の条件に当たる PR）について、承認するかを決める画面を、JSON から 1 枚の HTML にして作るときに使う。承認が要らない PR には使わない。
---

# 承認画面を作る

人が PR を承認するかを決めるための画面を、毎回同じ節の順・同じ色と文字・同じ部品で作る。入力は JSON、出力は 1 枚の HTML（Artifact でそのまま開ける）。

| 決まり | 内容 |
|---|---|
| 使う場面 | 承認の表に当たる PR だけ。承認点は増やさない。追認のためには作らない |
| 返事 | 画面から返事を送る仕組みは無い。利用者の返事は、端末への返信で受ける |
| 依存 | Python 3 の標準ライブラリだけ（`uv run` も不要） |

## 手順

1. JSON を書く（形は `schema.json`、実例は `example/pr53.json`）。値は、確かめたことだけを書く。確かめていないことは、`verification.unchecked` に書く
2. `python3 ${CLAUDE_SKILL_DIR}/render.py 入力.json -o 出力.html` で描く。必須の項目が欠けているか、図の主張が空なら、render.py は描かずに断り（終了コード 2）、直すところを 1 行ずつ出す。JSON を直して、もう一度描く
3. 出力の HTML を、Artifact で開く。承認を求めるときは、返事の先頭の 1 行に証拠の URL を置く

## 節の順（固定）

| 節 | 必須の項目 | 中身 |
|---|---|---|
| 見出し | `pr`（番号・題・URL・状態・自動レビュー）、`recommendation`（推奨・理由 1 つ以上） | 上に推奨を置く。理由に、承認の表のどの条件に当たるか（または当たらないか）を書く |
| 利用者に見える変化 | `visible_change.summary` | 利用者が気づく違いを、要求の言葉で書く。前後を図で見せるとよい |
| 振る舞いの変化 | `behavior.rows`（場面・前・後・確かさ 1〜5） | 確かさ：5 = 動く実物で再現、4 = 実際のコードを実行、3 = 失敗が届かないと示した、2 = 行を指した、1 = 言っただけ |
| 構造の変化 | `structure`（要約・変わった・変わらない） | 変わらないものを書くと、触れていない範囲が分かる |
| 危うさ | `risks.items`（何が・確率・費用・確かめ）、`risks.ok_checked` | 確率は 低い／中／高い。確かめは 確認済み／未確認／問題あり（`text` で言い換えられる）。危うさが無ければ、`items` は空、`ok_checked` も空でよい |
| 確かめた物と、確かめていない物 | `verification.checked`、`verification.unchecked` | 確かめていない点が無いときは、`verification.unchecked` を空にする（画面に「なし」と出る） |
| 証拠 | `evidence`（名前・説明。URL は任意） | PR・自動レビュー・試験の結果 |

文の中の `` `名前` `` は、等幅で出る。HTML は書かない（escape される）。

## 図の枠（自由）

`visible_change`・`behavior`・`structure`・`risks`・`verification` の、どの節にも、`diagram` を 1 つ付けられる。要らない節は、省く。

| 項目 | 必須 | 内容 |
|---|---|---|
| `claim` | はい | この図で何が分かるか、1 文。図の下に出る。空だと断る |
| `svg` | はい | SVG 本体（`<svg viewBox=…>` から）。図の形・色の使い方・数は自由。凡例が要るなら、図の中に書く |
| `alt` | はい | 図の代替テキスト |

SVG の決まり：`script`・`on…=`・`javascript:` は使えない。`id`（矢印の `marker` など）は、画面の中で重複しないようにする。色は、`var(--ok)` などのトークンで書くと、ダークテーマに合う。

## トークンと部品（固定、`tokens.css`）

| 項目 | 内容 |
|---|---|
| 色 | `--bg --surface --ink --muted --line --accent`。状態の色は `--ok`（良い）`--warn`（注意）`--bad`（悪い）と、それぞれの `-soft` |
| テーマ | 明るい・暗いを、`prefers-color-scheme` で切り替える。`data-theme` で固定もできる |
| 文字 | 本文 Noto Sans JP 15px、等幅 IBM Plex Mono |
| 図の部品の CSS クラス | `.bx` ふつうの箱、`.bg` 良い箱、`.bb` 悪い箱、`.ar` 矢印、`.m` 小さい注の文字（SVG の中で使う） |

## 試験

`python3 -m unittest tests.test_approval_screen`。断る入力、節の順、図の枠、PR #53 の見本との節立ての一致を確かめる。
