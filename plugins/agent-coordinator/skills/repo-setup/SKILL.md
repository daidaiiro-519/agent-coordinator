---
name: "repo-setup"
description: "利用者が、リポジトリに agent-coordinator を入れたい（そのリポジトリでコーディネーターを使えるようにしたい）と頼んだときに使う。それ以外では使わない。"
---

# リポジトリに agent-coordinator を入れる手順

## 目的

そのリポジトリで、コーディネーターを使えるようにする。

## 事前条件

- 手順 1〜4 は、リポジトリの直下（`git rev-parse --show-toplevel`）で行う。

## 主成功シナリオ

| 手順 | すること |
|---|---|
| 1 書く（コミットする） | `.claude/settings.json` に、`extraKnownMarketplaces` の `agent-coordinator`（`{"source": {"source": "github", "repo": "daidaiiro-519/agent-coordinator"}}`）と、`enabledPlugins` の `"agent-coordinator@agent-coordinator": true` を足す。ファイルが無ければ作る |
| 2 入れる | `claude plugin marketplace add daidaiiro-519/agent-coordinator` と `claude plugin install agent-coordinator@agent-coordinator --scope project` を実行する。後者は `.claude/settings.json` を整形し直す（中身は変わらない） |
| 3 書く（コミットしない） | `.claude/settings.local.json` に、`"agent": "agent-coordinator:coordinator"` と、`env` の `"CLAUDE_CODE_TASK_LIST_ID": "<リポジトリのフォルダの名前>"`、`"CLAUDE_CODE_ENABLE_TODO_TOOLS": "1"` を足す |
| 4 無視する | `.gitignore` に `.claude/settings.local.json` が無ければ足す |
| 5 返信に書く | 次の 4 つを書く。<br>1. 変えたファイルと、足した中身。<br>2. `.claude/settings.json` と `.gitignore` は、コミットが要ること。コミットや PR にするかは、利用者に聞く。<br>3. タスク一覧の名前に使ったもの。<br>4. claude を起動し直すと、このリポジトリではコーディネーターとして始まること。設定は起動したときにだけ読まれるので、いまのセッションは変わらない |
| 6 聞く | PR の自動レビューも入れるかを聞く（skill `review-setup`） |

## 拡張（失敗と分岐）

| どの手順で | 条件 | 対処 |
|---|---|---|
| 3 | 既に `agent` か `CLAUDE_CODE_TASK_LIST_ID` に別の値がある | 書き換えずに、返信で扱いを聞く |

## 品質ゲート

- `.claude/settings.json` に、`extraKnownMarketplaces` の `agent-coordinator` と、`enabledPlugins` の `"agent-coordinator@agent-coordinator": true` が足されている。
- `.claude/settings.local.json` が `.gitignore` に入っている。
- `.claude/settings.json` と `.claude/settings.local.json` の、既存のキーと値が消えていない。
- 返信に、変えたファイルと、`.claude/settings.json` と `.gitignore` はコミットが要ることが書かれている。

## ガードレール

- `.claude/settings.json` と `.claude/settings.local.json` の、ほかのキーと値は消さない。
- main（既定のブランチ）には push しない。
