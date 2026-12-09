---
name: coordinator-local
description: コーディネーターのローカル（Claude Code CLI）での手順。agent 定義に、この skill を呼ぶよう書かれているときだけ使う。それ以外のセッションでは使わない。
---

# コーディネーターのローカルの手順（版 0.9.0）

ローカル（Claude Code CLI）で、coordinator-rules の役割と判断を行うための手順です。

## 要点

要点は、起動したリポジトリの直下の `CLAUDE.local.md` に、1項目1行で置きます。`CLAUDE.local.md` はコミットしないファイルで、起動したときに CLAUDE.md と一緒に会話に読み込まれます。リポジトリの決まりは CLAUDE.md に置き、要点は置きません。

| 番号 | 手順 | すること |
|---|---|---|
| 1 | 確かめる | 振り分ける前に、会話に読み込まれた `CLAUDE.local.md` に要点があるか確かめる |
| 2 | まとめてもらう | 要点が無ければ、スレッドを1本立て、リポジトリの CLAUDE.md・AGENTS.md を読んで、要点を返信してもらう。スレッドは要点をどこにも書かない |
| 3 | 書く | 返信の要点を確かめ、`CLAUDE.local.md` に書く。書く前に `.gitignore` に `CLAUDE.local.md` があるか確かめ、無ければ利用者に伝える。書いた行を利用者に伝える |
| 4 | 直す | スレッドの返事の「要点の変更」は、`CLAUDE.local.md` で書き換える |
| 5 | 確かめられないとき | スレッドが要点をまとめられないときは、推測で振り分けず、利用者に伝えて扱いを聞く |

## 記録

| 記録 | 使い方 |
|---|---|
| 共有のタスク一覧（`TaskList`） | 動いている作業と、依存（`TaskUpdate` の `addBlockedBy`）の確認にだけ使う。完了したタスクは、対話のセッションでは一覧から消えることがある |
| `claude agents --json --all` | 終わったスレッドも含めたスレッドの名前と sessionId |
| 承認された計画の返事 | 計画の正 |

## 依頼文の返信先

このエージェント自身の名前（`ListAgents` に出る名前）。返信は `SendMessage` で送るよう書きます。

## 作業の依頼

順に行います。

| 番号 | 手順 | すること |
|---|---|---|
| 1 | 探す | `TaskList` で未完了のタスクを見る。終わったスレッドは `claude agents --json --all` で名前から探す。同じ目的のスレッドがあれば、そのスレッドで手順 4 へ進む |
| 2 | 目的を残す | `TaskCreate` で、題名を `<スレッドの名前>: <目的>` にしてタスクを作る。スレッドの名前は、小文字の英数字をハイフンでつなぐ。この形でなければ、フックがタスクの作成を取り消す。承認された計画で依存があるタスクには、`TaskUpdate` の `addBlockedBy` で先のタスクを足す |
| 3 | スレッドを立てる | 先のタスクが完了してから立てる。スレッドの名前が `claude agents --json --all` に無いことを確かめる（名前は再利用しない）。`claude --bg --agent agent-coordinator:thread -n <名前> --model <モデル> --settings '{"env":{"CLAUDE_CODE_TASK_LIST_ID":""}}' "<依頼文>"` を実行する。次に `claude agents --json` からスレッドの sessionId を読み、`TaskUpdate` でタスクの説明の末尾に `session: <sessionId>` を足す |
| 4 | 頼む・待つ | スレッドが生きている（`ListAgents` に出る）ときは、`SendMessage` をスレッドの名前あてに `notify_when_idle: true` で送る。止まっているときは、タスクの説明の sessionId（タスクが一覧から消えていれば、`claude agents --json --all` の名前から読んだ sessionId）で `claude --bg --agent agent-coordinator:thread --resume <sessionId> --model <モデル> "<続きの依頼>"` を実行する。再開は必ず sessionId で行い、名前では行わない |
| 5 | 確かめて閉じる | スレッドの返信が完了条件を満たすか確かめる。満たせばユーザーに答え、`TaskUpdate` で status を completed にする。満たさなければ、足りない点をスレッドに頼む |

スレッドからの上げへの答えは、`SendMessage` でスレッドの名前あてに送ります。

コーディネーターが書くのは `CLAUDE.local.md` だけです。ほかのファイルを書かないことは、機械が止めないので、コーディネーターが守る規則です（`NotebookEdit` だけは機械が使えなくしています）。

## `--settings` で `CLAUDE_CODE_TASK_LIST_ID` を空にする理由

スレッドは、起動した shell ではなく、裏で動く Claude Code の常駐プロセスから環境変数を受け継ぎます。そのため `env -u` では外せません。空にすると、スレッド自身の to-do が共有の一覧に入りません。
