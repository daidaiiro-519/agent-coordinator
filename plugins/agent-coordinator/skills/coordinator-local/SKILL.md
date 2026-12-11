---
name: coordinator-local
description: コーディネーターのローカル（Claude Code CLI）での手順。agent 定義に、この skill を呼ぶよう書かれているときだけ使う。それ以外のセッションでは使わない。
---

# コーディネーターのローカルの手順（版 0.15.0）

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
| `thread.py list`（下の「スレッドのコマンド」） | 終わったスレッドも含めた、起動したリポジトリのスレッドの名前・状態・PR・報告のファイル |
| ユーザーに伝えた計画の返事 | 計画の正 |

## 依頼文の返信先

このエージェント自身の名前（`ListAgents` に出る名前）。返信は `SendMessage` で送るよう書きます。

## スレッドのコマンド

スレッドを立てる・再開する・一覧にする・片づける操作は、`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/thread.py` で行います。フラグ（`--worktree`・`--settings`）、依頼文の1行目、名前の形と重なりの確認、sessionId の読み書きは、このコマンドが行います。失敗したら、出力に書かれた次の手を行います。

| コマンド | すること |
|---|---|
| `thread.py start <名前> <Agent> <モデル> "<依頼文>"` | スレッドを立てる |
| `thread.py resume <名前> "<続きの依頼>"` | 止まったスレッドを、同じ設定と worktree で続ける |
| `thread.py list` | 起動したリポジトリのスレッドの、名前・状態（`working`・`blocked`・`done` など）・PR・報告のファイルを出す |
| `thread.py end <名前>` | `claude stop` と `claude rm` を行う |

## 背景に移った後

会話を背景に移すか開き直すと、前に張った `notify_when_idle` は届きません。フックがそう伝えたら、`thread.py list` を実行し、`working` のスレッドに、メッセージ「返信先の更新：このメッセージの from を返信先にしてください」と `notify_when_idle: true` を送り直し（開き直すと、前の from には届かないため）、ほかのスレッドは手順 5 を行います。

## 作業の依頼

順に行います。

| 番号 | 手順 | すること |
|---|---|---|
| 1 | 探す | `TaskList` で未完了のタスクを見て、`thread.py list` でスレッドを見る。同じ目的のスレッドがあれば、そのスレッドで手順 4 へ進む |
| 2 | 目的を残す | `TaskCreate` で、題名を `<スレッドの名前>: <目的>` にしてタスクを作る。下の「スレッドの Agent」で Agent を選び、タスクの説明に `agent: <Agent の名前>（<選んだ理由>）` と書く。スレッドの名前は、小文字の英数字をハイフンでつなぐ。この形でなければ、フックがタスクの作成を取り消す。計画で依存があるタスクには、`TaskUpdate` の `addBlockedBy` で先のタスクを足す |
| 3 | スレッドを立てる | 先のタスクが完了してから、`thread.py start` を実行し、続けてスレッドの名前あてに、メッセージ「開始」と `notify_when_idle: true` を送る（スレッドは、届いたメッセージの from を返信先にする。依頼文には from が無い） |
| 4 | 頼む・待つ | スレッドが生きている（`ListAgents` に出る）ときは、`SendMessage` をスレッドの名前あてに `notify_when_idle: true` で送る。止まっているときは `thread.py resume` を実行し、続けて手順 3 と同じく `notify_when_idle` を張る |
| 5 | 確かめて取り込む | 止まった知らせか返信が来たら、`thread.py list` でそのスレッドを見る。`working` なら（背景のコマンドを待っている）、`notify_when_idle` を張り直して待つ。ほかの状態なら、PR があれば `gh pr view <URL>` の説明文を、無ければ報告のファイルを読み、完了条件を満たすか確かめる。上げならスレッドに答える。満たさなければ、足りない点をスレッドに頼む。満たし、自動レビューの指摘が無いか直してあり、`gh pr checks <URL>` が通っていれば`gh pr merge <URL> --squash --delete-branch`（説明の「人の承認が要るか」が「要る」なら、「決める画面」のマージ）でマージし、起動したリポジトリで `git pull --ff-only` をしてから、URL を添えてユーザーに答え、手順 6 へ進む。自動レビューが無いときは、URL を添えてユーザーにマージを頼む。マージか pull が失敗したら、直さずに理由をユーザーに伝える |
| 6 | 片づける | マージした後と、手順 1 で PR が MERGED か CLOSED のスレッドは、`thread.py end <名前>` を実行し、タスクの status を completed にする。`end` が worktree を消さなかったら、スレッドに push を頼む |

スレッドからの上げへの答えは、`SendMessage` でスレッドの名前あてに送ります。

コーディネーターが書くのは `CLAUDE.local.md` と、決める画面のファイルだけです。手順 5 のマージと pull は、ファイルを書く作業ではなく、レビューの通った結果を取り込む操作として行います。ほかの git の操作（コミット・push・ブランチを作る）はしません。ほかのファイルを書かないことは、機械が止めないので、コーディネーターが守る規則です（`NotebookEdit` だけは機械が使えなくしています）。

## 決める画面

coordinator-rules の「ユーザーに上げること」で聞くときと、スレッドの PR の説明の「人の承認が要るか」が「要る」のときは、Skill「agent-coordinator:decision-screen」を呼び、決める画面に描いて Artifact で開きます。PR の承認では、PR の説明と差分から review を書き（欄は Skill のスキーマのとおり）、描くときの先頭のコミットを `gh pr view <URL> --json headRefOid` で控えます。ユーザーが `D1-A` を返したら `gh pr merge <URL> --squash --delete-branch --match-head-commit <控えたコミット>` でマージし（先頭が動いていたら描き直す）、`D1-B` なら直す点を端末でユーザーに聞き、その言葉のままスレッドに頼みます。JSON と HTML は、セッションの scratchpad のディレクトリに、PR ごとに同じ名前（例 `pr33.html`）で書き、描き直しは同じ URL を更新します。ユーザーは画面で選び、画面に出る 1 行（例 `D1-A`）を端末に返します。

## スレッドの Agent

スレッドは、既定では `agent-coordinator:thread` で立てます。次の両方を満たす Agent があれば、その Agent で立てます。

| 条件 | 確かめ方 |
|---|---|
| 目的に合う | Agent の一覧（Agent ツールに出る名前と description）で、description が目的の作業を受け持つと書いている |
| 決まりの skill を呼べて、返信できる | Agent の定義ファイル（`.claude/agents/<名前>.md`、`~/.claude/agents/<名前>.md`、プラグインの `agents/<名前>.md`）の frontmatter だけを読み、`tools` が無いか、`tools` に `Skill` と `SendMessage` がある。`disallowedTools` にどちらも無い |

2つ目を満たさない Agent で立てると、thread-rules を呼べず、コーディネーターに返信も送れません。その Agent が要る作業は、`agent-coordinator:thread` のスレッドに、その Agent をサブエージェントとして使うよう依頼文に書きます。
