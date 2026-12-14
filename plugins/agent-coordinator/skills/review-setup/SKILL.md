---
name: "review-setup"
description: "利用者が、リポジトリに PR の自動レビュー（PR を開いたときと push したときに、GitHub Actions で Claude がレビューする仕組み）を入れたいと頼んだときに使う。それ以外では使わない。"
---

# PR の自動レビューを入れる手順

## 目的

そのリポジトリで、PR を開いたときと push したときに、GitHub Actions で Claude が PR をレビューするようにする。

## 事前条件

- 対象のリポジトリの中で行う。
- secret を置くコマンドは、`tr -d '\r\n ' | gh secret set CLAUDE_CODE_OAUTH_TOKEN -R <owner>/<repo>`。改行を取り除いてから、`CLAUDE_CODE_OAUTH_TOKEN` に置く。

## 主成功シナリオ

| 手順 | すること |
|---|---|
| 1 置く | この skill のフォルダの `claude-review.yml` を、対象のリポジトリの `.github/workflows/claude-review.yml` に、中身を変えずに置く |
| 2 PR にする | ブランチを切って PR にする |
| 3 返信に書く（利用者がすること） | 次の 3 つを、この順に書く。<br>1. Claude の GitHub App（https://github.com/apps/claude）が、このリポジトリに入っているか確かめる。https://github.com/settings/installations の Claude の Configure で、Repository access が All repositories か、このリポジトリを含むこと。<br>2. secret を置く。手元で `claude setup-token` を実行する。別の端末で、事前条件に書いたコマンドを打つ。トークンを貼り付けて Enter を押し、Ctrl+D を押す。トークンをコピーすると、端末の折り返しで改行が入ることがあり、改行が入ったトークンは使えない。このコマンドは改行を取り除く。Claude Code の `!` からは入力できないので、別の端末で打つ。<br>3. PR をマージする |
| 4 返信に書く（知らせること） | 次の 3 つの知らせを書く。<br>1. このワークフローを足す PR 自身では、レビューは動かない。マージした後に開いた PR から動く（Action は、既定のブランチにあるワークフローと同じ中身のときだけ動くため）。<br>2. レビューは Pro・Max のサブスクリプションの使用量で動く。1回あたり約 0.6 ドル相当（実測）（トークンは `claude setup-token` で作った、サブスクリプションのものであるため）。<br>3. 公式のプラグイン code-review は、Claude がすでにコメントした PR と、レビューの要らない PR（自動の PR、明らかに正しい小さな変更）を飛ばす。飛ばされた PR にコメントが付かないのは、故障ではない |

## 拡張（失敗と分岐）

| どの手順で | 条件 | 対処 |
|---|---|---|
| 1 | 同じパスに、中身の違うファイルがある | 上書きせずに、違いを返信に書いて扱いを聞く |

## 品質ゲート

- `.github/workflows/claude-review.yml` の中身が、この skill のフォルダの `claude-review.yml` と同じである。
- 返信に、利用者がすること 3 つ（App の確認・secret・PR のマージ）と、知らせること 3 つが書かれている。

## ガードレール

- main（既定のブランチ）には push しない。

## 同梱のファイル

| ファイル | 役目 |
|---|---|
| `claude-review.yml` | 対象のリポジトリへ、中身を変えずに置く、自動レビューの GitHub Actions のワークフロー |
