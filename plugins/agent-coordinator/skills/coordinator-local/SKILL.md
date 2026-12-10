---
name: coordinator-local
description: コーディネーターのローカル（Claude Code CLI）での手順。agent 定義に、この skill を呼ぶよう書かれているときだけ使う。それ以外のセッションでは使わない。
---

# コーディネーターのローカルの手順（版 0.12.2）

ローカル（Claude Code CLI）で、coordinator-rules の役割と判断を行うための手順です。

## 要点の置き場所

coordinator-rules の「要点の手順」を、次の置き場所で行います。

| 項目 | 内容 |
|---|---|
| 置き場所 | 起動したリポジトリの直下の `CLAUDE.local.md` の「## プロジェクトの要点」の節。`CLAUDE.local.md` はコミットしないファイルで、起動したときに CLAUDE.md と一緒に会話に読み込まれる。リポジトリの決まりは CLAUDE.md に置き、要点は置かない |
| 読み方 | 会話に読み込まれた `CLAUDE.local.md` を読む。自分で書き換えた後は、書き換えた内容で振り分ける（会話の途中では読み込み直されないため） |
| 書き方 | `CLAUDE.local.md` の節の中だけを書き換える。ファイルが無ければ作る。書く前に `.gitignore` に `CLAUDE.local.md` があるか確かめ、無ければ利用者に伝える |

## 記録

| 記録 | 使い方 |
|---|---|
| 共有のタスク一覧（`TaskList`） | 動いている作業と、依存（`TaskUpdate` の `addBlockedBy`）の確認にだけ使う。完了したタスクは、対話のセッションでは一覧から消えることがある |
| `claude agents --json --all` | 終わったスレッドも含めたスレッドの名前と sessionId。ほかのリポジトリで立てたスレッドも出るので、探して使うのは `cwd` が起動したリポジトリと同じスレッドだけにする |
| ユーザーに伝えた計画の返事 | 計画の正 |

## 依頼文の返信先

このエージェント自身の名前（`ListAgents` に出る名前）。返信は `SendMessage` で送るよう書きます。

## 作業の依頼

順に行います。

| 番号 | 手順 | すること |
|---|---|---|
| 1 | 探す | `TaskList` で未完了のタスクを見る。終わったスレッドは `claude agents --json --all` で、`cwd` が起動したリポジトリと同じスレッドの名前から探す。同じ目的のスレッドがあれば、そのスレッドで手順 4 へ進む |
| 2 | 目的を残す | `TaskCreate` で、題名を `<スレッドの名前>: <目的>` にしてタスクを作る。下の「スレッドの Agent」で Agent を選び、タスクの説明に `agent: <Agent の名前>（<選んだ理由>）` と書く。スレッドの名前は、小文字の英数字をハイフンでつなぐ。この形でなければ、フックがタスクの作成を取り消す。計画で依存があるタスクには、`TaskUpdate` の `addBlockedBy` で先のタスクを足す |
| 3 | スレッドを立てる | 先のタスクが完了してから立てる。スレッドの名前が `claude agents --json --all` に無いことを確かめる（名前は再利用しない）。`claude --bg --agent <Agent の名前> -n <名前> --model <モデル> --settings '{"env":{"CLAUDE_CODE_TASK_LIST_ID":"","AGENT_COORDINATOR_ROLE":"thread"},"worktree":{"bgIsolation":"none"}}' "<依頼文>"` を実行する。依頼文の1行目には「作業を始める前に、Skill「agent-coordinator:thread-rules」を呼んで、その決まりに従う。」と書く。次に `claude agents --json` からスレッドの sessionId を読み、`TaskUpdate` でタスクの説明の末尾に `session: <sessionId>` を足す |
| 4 | 頼む・待つ | スレッドが生きている（`ListAgents` に出る）ときは、`SendMessage` をスレッドの名前あてに `notify_when_idle: true` で送る。止まっているときは、タスクの説明の sessionId（タスクが一覧から消えていれば、`claude agents --json --all` の名前から読んだ sessionId）で `claude --bg --agent <タスクの説明の Agent の名前> --resume <sessionId> --model <モデル> --settings '{"env":{"CLAUDE_CODE_TASK_LIST_ID":"","AGENT_COORDINATOR_ROLE":"thread"},"worktree":{"bgIsolation":"none"}}' "<続きの依頼>"` を実行する。再開は必ず sessionId で行い、名前では行わない |
| 5 | 確かめて閉じる | スレッドの返信が完了条件を満たすか確かめる。満たせばユーザーに答え、`TaskUpdate` で status を completed にする。満たさなければ、足りない点をスレッドに頼む |

スレッドからの上げへの答えは、`SendMessage` でスレッドの名前あてに送ります。

コーディネーターが書くのは `CLAUDE.local.md` だけです。ほかのファイルを書かないことは、機械が止めないので、コーディネーターが守る規則です（`NotebookEdit` だけは機械が使えなくしています）。

## スレッドの Agent

スレッドは、既定では `agent-coordinator:thread` で立てます。次の両方を満たす Agent があれば、その Agent で立てます。

| 条件 | 確かめ方 |
|---|---|
| 目的に合う | Agent の一覧（Agent ツールに出る名前と description）で、description が目的の作業を受け持つと書いている |
| 決まりの skill を呼べて、返信できる | Agent の定義ファイル（`.claude/agents/<名前>.md`、`~/.claude/agents/<名前>.md`、プラグインの `agents/<名前>.md`）の frontmatter だけを読み、`tools` が無いか、`tools` に `Skill` と `SendMessage` がある。`disallowedTools` にどちらも無い |

2つ目を満たさない Agent で立てると、thread-rules を呼べず、コーディネーターに返信も送れません。その Agent が要る作業は、`agent-coordinator:thread` のスレッドに、その Agent をサブエージェントとして使うよう依頼文に書きます。

## `--settings` で渡す理由

スレッドは、起動した shell ではなく、裏で動く Claude Code の常駐プロセスから環境変数を受け継ぎます。そのため `env -u` では外せません。`CLAUDE_CODE_TASK_LIST_ID` を空にすると、スレッド自身の to-do が共有の一覧に入りません。`AGENT_COORDINATOR_ROLE=thread` があると、どの Agent で立てたスレッドにも、フックが thread-rules の本文を入れます。

`worktree.bgIsolation` を `"none"` にすると、スレッドは起動したリポジトリの作業コピーで編集し、コミットします。既定の `"worktree"` では、背景のセッションは作業コピーでの Edit・Write を拒まれて `.claude/worktrees/` の worktree に移り、そこからは作業コピーに git の操作ができません。worktree は既定で origin の既定のブランチから作られるので、push していないコミットも入りません。`--resume` で再開したスレッドにも同じ制限がかかるので、再開するときにも渡します。
