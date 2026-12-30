---
name: "coordinator-local"
description: "コーディネーターのローカル（Claude Code CLI）での手順。agent 定義に、この skill を呼ぶよう書かれているときだけ使う。それ以外のセッションでは使わない。"
compatibility: "Claude Codeが必要（ローカルか、Claude Projects）。プラグイン agent-coordinator のhookとツールを使う"
---

# コーディネーターのローカルの手順（版 0.75.0）

## 目的

ローカル（Claude Code CLI）で、coordinator-rules の役割と判断を行うための手順。スレッドの操作は、MCP のサーバー `agent-coordinator` のツールで行う。フラグ、依頼文の1行目、名前の確認、sessionId の読み書きは、ツールが行う。失敗したら、返ってきた次の手を行う。

### 完了条件

- coordinator-rules の役割と判断を、この手順で行っている

## 進め方

### 手順

1. 探す：`TaskList` で未完了のタスクを見て、ツール `list` でスレッドを見る。同じ目的のスレッドがあれば、手順 4 へ進む
2. 目的を残す：`TaskCreate` でタスクを作る。Agent を選び（ユーザーの指定、要点に保存した行の順に優先する。既定は `agent-coordinator:thread`。Agent の一覧（Agent ツールに出る名前と description）に、description が目的の作業を受け持つと書いている Agent があれば、その Agent）、タスクの説明に `agent: <Agent の名前>（<選んだ理由>）` と書く。計画で依存があるタスクには、`TaskUpdate` の `addBlockedBy` で先のタスクを足す
3. スレッドを立てる：先のタスクが完了してから、ツール `start` を呼び（`agent` と `model` に、選んだ Agent とモデルを渡す）、続けてスレッドの名前あてに、メッセージ「開始」を送る（スレッドは、届いたメッセージの from を返信先にする。依頼文には from が無い）。続けて見張りを張る（`notify_when_idle` は付けない。見張りが止まりも見つからないことも知らせるので、二重になる）
4. 頼む・待つ：ツール `follow` を呼び、答えに従う。`send` は、`SendMessage` をスレッドの名前あてに送る。`resume` は、ツール `resume` を呼ぶ。`new` は、キャッシュの期限が切れている。coordinator-rules の判断で同じスレッドに頼むなら、理由に出る方法で頼む。新しく立てるなら、前のスレッドの PR と報告の場所を依頼文に書いて、別の名前で手順 3 を行う。どれも、続けて見張りを張る
5. 確かめて取り込む：見張りの知らせか返信が来たら、ツール `list` でそのスレッドを見る。PR があれば `gh pr view <URL>` の説明文を、無ければ報告のファイルを読み、完了条件を満たすか確かめる。足りない点があれば、スレッドに直しを頼む。満たしていればツール `merge` を呼ぶ。マージできたら、URL を添えてユーザーに答え（伝える状態は、立てたそのスレッドだけ。`list` に出るほかのスレッドは混ぜない）、手順 6 へ進む
6. 片づける：タスクの status を completed にする（終わったスレッドの片づけは、ツール `merge` が行う）

### 判断

| 判断する場面 | 行うこと |
|---|---|
| 手順 2 で、memory が使えず、要点を書けない | 別の場所に逃がさず、利用者に伝えて扱いを聞く |
| 手順 5 で、返信が、スレッドからのエスカレーション | `SendMessage` でスレッドの名前あてに答える |
| 手順 5 で、利用者が直しを求めた | ツール `accept` で積んだ受け入れの一覧と一緒に、スレッドに頼む |
| 手順 5 で、2回頼んでも食い違う | 順を決め直す |

## 守ること

- 要点は、memory（auto memory）の `MEMORY.md` の「## プロジェクトの要点」の節で読み書きする。節の中だけを書き換え、節が無ければ足す。memory のファイルは増やさない。
- 要点を自分で書き換えた後は、書き換えた内容で振り分ける（`MEMORY.md` は、会話の途中では読み込み直されないため）。
- 共有のタスク一覧（`TaskList`）は、動いている作業と、依存（`TaskUpdate` の `addBlockedBy`）の確認にだけ使う（完了したタスクは、一覧から消えることがあるため）。
- 見張りは、`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/thread.py wait <名前>` を `Monitor`（`timeout_ms` は 1800000）で実行する（止まったら知らせが来る）。
- MCP のツールが使えないときは、同じ名前のコマンドを `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/thread.py` で実行する（引数は `thread.py help`）。
- 依頼文の返信先には、このエージェント自身の名前（`ListAgents` に出る名前）を書き、返信は `SendMessage` で送るよう書く。

