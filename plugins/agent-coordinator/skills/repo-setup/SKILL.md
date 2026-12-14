---
name: repo-setup
description: 利用者が、リポジトリに agent-coordinator を入れたい（そのリポジトリでコーディネーターを使えるようにしたい）と頼んだときに使う。それ以外では使わない。
---

# リポジトリに agent-coordinator を入れる手順

手順 1〜4 は、リポジトリの直下（`git rev-parse --show-toplevel`）で実行する。

| 手順 | すること |
|---|---|
| 1 ファイルに書く（コミットする） | `.claude/settings.json` に、次の 2 つを足す。`extraKnownMarketplaces` の `agent-coordinator`（`{"source": {"source": "github", "repo": "daidaiiro-519/agent-coordinator"}}`）と、`enabledPlugins` の `"agent-coordinator@agent-coordinator": true`。ファイルが無ければ作る。ほかのキーと、その値は消さない |
| 2 入れる | `claude plugin marketplace add daidaiiro-519/agent-coordinator` と `claude plugin install agent-coordinator@agent-coordinator --scope project` を実行する。後者は `.claude/settings.json` を整形し直す（中身は変わらない） |
| 3 ファイルに書く（コミットしない） | `.claude/settings.local.json` に、`"agent": "agent-coordinator:coordinator"` と、`env` の `"CLAUDE_CODE_TASK_LIST_ID": "<リポジトリのフォルダ名>"`、`"CLAUDE_CODE_ENABLE_TODO_TOOLS": "1"` を足す。ほかのキーと、その値は消さない。すでに `agent` か `CLAUDE_CODE_TASK_LIST_ID` に別の値があれば、書き換えずに、利用者への返信で、どう扱うかを聞く |
| 4 無視する | `.gitignore` に `.claude/settings.local.json` の行が無ければ、その行を足す |
| 5 返信に書く | 下の 4 つを書く |

## 手順 5：返信に書くこと

1. 変えたファイルと、足した中身。
2. `.claude/settings.json` と `.gitignore` は、コミットが要ること。コミットするか PR にするかは、利用者に聞く。main（既定のブランチ）には push しない。
3. タスク一覧の名前に使ったもの。
4. 利用者が claude を起動し直すと、このリポジトリではコーディネーターとして始まること。設定は起動したときにだけ読まれるので、いまのセッションは変わらない。

最後に、PR の自動レビューも入れるかを聞く（skill `review-setup`）。
