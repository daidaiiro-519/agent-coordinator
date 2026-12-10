---
name: coordinator-local
description: コーディネーターのローカル（Claude Code CLI）での手順。agent 定義に、この skill を呼ぶよう書かれているときだけ使う。それ以外のセッションでは使わない。
---

# コーディネーターのローカルの手順（版 0.14.0）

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

依頼文を書く直前に `ListAgents` で今の名前を読み、「## 返信先」に「このコーディネーター。いまの名前は <今の名前>。名前は変わることがある。1行目が「[agent-coordinator] <スレッドの名前> のコーディネーター」のメッセージが届いたら、その from-name を返信先にする」と書きます。スレッドへのメッセージは、どれも1行目を目印にします。

## 背景に移った後

会話を背景に移すか開き直すと、名前とプロセスが変わり、前に張った `notify_when_idle` は届きません。フックがそう伝えたら、未完了のタスクのスレッドのうち `ListAgents` に出るものへ、目印を付けて「返信先の確認」を `notify_when_idle: true` で送ります。

## 作業の依頼

順に行います。

| 番号 | 手順 | すること |
|---|---|---|
| 1 | 探す | `TaskList` で未完了のタスクを見る。終わったスレッドは `claude agents --json --all` から探す。同じ目的のスレッドがあれば、そのスレッドで手順 4 へ進む |
| 2 | 目的を残す | `TaskCreate` で、題名を `<スレッドの名前>: <目的>` にしてタスクを作る。下の「スレッドの Agent」で Agent を選び、タスクの説明に `agent: <Agent の名前>（<選んだ理由>）` と書く。スレッドの名前は、小文字の英数字をハイフンでつなぐ。この形でなければ、フックがタスクの作成を取り消す。計画で依存があるタスクには、`TaskUpdate` の `addBlockedBy` で先のタスクを足す |
| 3 | スレッドを立てる | 先のタスクが完了してから立てる。スレッドの名前が `claude agents --json --all` に無いことを確かめる（名前は再利用しない）。`claude --bg --agent <Agent の名前> -n <名前> --worktree <名前> --model <モデル> --settings '{"env":{"CLAUDE_CODE_TASK_LIST_ID":"","AGENT_COORDINATOR_ROLE":"thread"}}' "<依頼文>"` を実行する。依頼文の1行目には「作業を始める前に、Skill「agent-coordinator:thread-rules」を呼んで、その決まりに従う。」と書く。次に `claude agents --json` からスレッドの sessionId を読み、`TaskUpdate` でタスクの説明の末尾に `session: <sessionId>` を足す。続けて、メッセージなしの `notify_when_idle: true` をスレッドに送り、止まった知らせが来て返信が無ければ、目印を付けて「返信先の確認」を送る |
| 4 | 頼む・待つ | スレッドが生きている（`ListAgents` に出る）ときは、`SendMessage` をスレッドの名前あてに `notify_when_idle: true` で送る。止まっているときは、タスクの説明の sessionId（タスクが一覧から消えていれば、`claude agents --json --all` の名前から読んだ sessionId）で `claude --bg --resume <sessionId> "<続きの依頼>"` を実行する。フラグは付けない（立てたときの設定・名前・worktree のまま、同じ sessionId で続く）。再開は必ず sessionId で行い、名前では行わない。出力に `started a copy as <id>` があれば、タスクの説明の `session:` をその id に書き直す |
| 5 | 確かめて取り込む | スレッドの返信が完了条件を満たすか確かめる。満たさなければ、足りない点をスレッドに頼む。満たし、自動レビューの指摘が無いか直してあり、`gh pr checks <URL>` が通っていれば、`gh pr merge <URL> --squash --delete-branch` でマージし、起動したリポジトリで `git pull --ff-only` をしてから、URL を添えてユーザーに答え、手順 6 へ進む。自動レビューが無いときは、URL を添えてユーザーにマージを頼む。マージか pull が失敗したら、直さずに理由をユーザーに伝える。マージしないときは `TaskUpdate` でタスクの説明の末尾に `pr: <URL>` を足す |
| 6 | 片づける | マージした後と、手順 1 のたびに `pr:` のあるタスクを `gh pr view <URL> --json state` で見て MERGED か CLOSED のとき、`claude stop <sessionId>` と `claude rm <sessionId>` を実行し、status を completed にする。`claude rm` が消さなかったら、スレッドに push を頼む |

スレッドからの上げへの答えは、`SendMessage` でスレッドの名前あてに送ります。

コーディネーターが書くのは `CLAUDE.local.md` だけです。手順 5 のマージと pull は、ファイルを書く作業ではなく、レビューの通った結果を取り込む操作として行います。ほかの git の操作（コミット・push・ブランチを作る）はしません。ほかのファイルを書かないことは、機械が止めないので、コーディネーターが守る規則です（`NotebookEdit` だけは機械が使えなくしています）。

## スレッドの Agent

スレッドは、既定では `agent-coordinator:thread` で立てます。次の両方を満たす Agent があれば、その Agent で立てます。

| 条件 | 確かめ方 |
|---|---|
| 目的に合う | Agent の一覧（Agent ツールに出る名前と description）で、description が目的の作業を受け持つと書いている |
| 決まりの skill を呼べて、返信できる | Agent の定義ファイル（`.claude/agents/<名前>.md`、`~/.claude/agents/<名前>.md`、プラグインの `agents/<名前>.md`）の frontmatter だけを読み、`tools` が無いか、`tools` に `Skill` と `SendMessage` がある。`disallowedTools` にどちらも無い |

2つ目を満たさない Agent で立てると、thread-rules を呼べず、コーディネーターに返信も送れません。その Agent が要る作業は、`agent-coordinator:thread` のスレッドに、その Agent をサブエージェントとして使うよう依頼文に書きます。

## `--settings` で渡す理由

スレッドは、起動した shell ではなく、裏で動く Claude Code の常駐プロセスから環境変数を受け継ぎます。そのため `env -u` では外せません。`CLAUDE_CODE_TASK_LIST_ID` を空にすると、スレッド自身の to-do が共有の一覧に入りません。`AGENT_COORDINATOR_ROLE=thread` があると、どの Agent で立てたスレッドにも、フックが thread-rules の本文を入れます。

## 作業場所

`--worktree <名前>` を付けると、スレッドは起動したときから `.claude/worktrees/<名前>` の worktree（ブランチ `worktree-<名前>`、origin の既定のブランチから作る）で動き、元の作業コピーへの書き込みと git の操作を拒まれます。再開でフラグを付けると、設定を持たない写しが元の作業コピーで始まります。worktree はセッションが動いている間ロックされ、`claude rm` で消えます。
