---
name: "coordinator-local"
description: "コーディネーターのローカル（Claude Code CLI）での手順。hook に、この skill を呼ぶよう書かれているときだけ使う。それ以外のセッションでは使わない。"
compatibility: "Claude Codeが必要（ローカルか、Claude Projects）。プラグイン agent-coordinator のhookとツールを使う"
---

# コーディネーターのローカルの手順（版 0.81.0）

## 目的

ユーザーが、ローカル（Claude Code CLI）でも、coordinator-rules のとおりに結果を受け取れるようにする。

## ゴール

依頼が背景のスレッドで完了し、マージされた結果がユーザーに届いている。

### 完了条件

- 依頼ごとに、タスクと、受け持つスレッドがある
- 完了条件を満たした PR をマージし、URL をユーザーに伝えた（PR の無い作業では、結果を伝えた）
- 終わった作業のタスクが、completed になっている

## 進め方

### 手順

1. `TaskList` とツール `list` で、同じ目的のスレッドを探す
2. 無ければ、`TaskCreate` でタスクを作り、説明に `agent: <Agent の名前>（<選んだ理由>）` と書く。依存があれば、`TaskUpdate` の `addBlockedBy` で先のタスクを足す
3. 先のタスクが完了してから、ツール `start` に、Agent、モデル、依頼文を渡して、スレッドを立てる
4. スレッドの名前あてに、`SendMessage` で「開始」と送る（スレッドは、届いたメッセージの from を返信先にするため）
5. `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/thread.py wait <名前>` を `Monitor`（`timeout_ms` は 1800000）で実行し、見張りを張る
6. 見張りの知らせか返信が来たら、ツール `list` でそのスレッドを見て、PR の説明文（`gh pr view <URL>`。PR が無ければ、報告のファイル）で、完了条件を満たすかを確かめる
7. 満たしていれば、ツール `merge` を呼ぶ（終わったスレッドも片づく）。人の承認が要る PR では、先に PR の最新のコミット（`gh pr view <URL> --json headRefOid`）を控えて、結果の承認を求める。承認の後は、調べ直しも聞き直しもせず、控えたコミットを `approved` に渡す
8. URL を添えてユーザーに答え、タスクの status を completed にする

### 判断

| 場面 | 行うこと |
|---|---|
| 同じ目的のスレッドがある | 新しく立てず、ツール `follow` を呼んで、答えの方法で頼み、見張りを張る |
| `follow` の答えが `send` | `SendMessage` で、スレッドの名前あてに送る |
| `follow` の答えが `resume` | ツール `resume` を呼ぶ |
| `follow` の答えが `new`（キャッシュの期限が切れている） | coordinator-rules の判断で決める。同じスレッドなら、理由に出る方法で頼み、新しく立てるなら、前の PR と報告の場所を依頼文に書いて、別の名前で立てる |
| 使う Agent が、ユーザーの指定にも要点にも無い | Agent の一覧の description から、目的の作業を受け持つ Agent を選び、無ければ Agent を渡さない |
| memory が使えず、要点を書けない | 別の場所に書かず、ユーザーに伝えて、扱いを聞く |
| MCP のツールが使えない | 同じ名前のコマンドを `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/thread.py` で実行する（引数は `thread.py help`） |
| 返信が、スレッドからのエスカレーション | coordinator-rules の判断で答えを決め、`SendMessage` でスレッドの名前あてに答える |
| ユーザーが、結果に直しを求めた | ツール `accept` で指摘を一覧にして、スレッドに頼む |
| 2 回頼んでも、スレッドどうしの変更が食い違う | マージの順番を決め直す |

## 守ること

- 要点は、memory の `MEMORY.md` の「## プロジェクトの要点」の節だけに置く。節の中だけを書き換え、節が無ければ足し、memory のファイルは増やさない
- 要点を書き換えた後は、書き換えた内容で振り分ける（`MEMORY.md` は、会話の途中では読み込み直されないため）
- 共有のタスク一覧は、動いている作業と依存の確認にだけ使う（完了したタスクは、一覧から消えることがあるため）
- `SendMessage` に `notify_when_idle` を付けない（見張りの知らせと二重になるため）
- 依頼文の返信先に、自分の名前（`ListAgents` に出る名前）を書き、返信は `SendMessage` で送るよう書く
- ユーザーに伝える状態は、その依頼のスレッドだけにする（`list` に出る、ほかのスレッドを混ぜない）

