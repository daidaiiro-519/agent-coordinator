# 使い方

[READMEに戻る](../README.md)

## インストール

```
/plugin marketplace add daidaiiro-519/agent-coordinator
/plugin install agent-coordinator@agent-coordinator
```

この入れ方は、既定ではユーザースコープです。自分のすべてのリポジトリで、このプラグインが有効になります。1つのリポジトリでだけ使うときは、この節ではなく、下の「既存のリポジトリに入れる」の手順で入れます。

## 既存のリポジトリに入れる

どのリポジトリにも、次の4つで入れられます。

1. リポジトリの `.claude/settings.json`（コミットする）に、プラグインを書きます。このリポジトリでプラグインが有効になります。

```json
{
  "extraKnownMarketplaces": {
    "agent-coordinator": {
      "source": { "source": "github", "repo": "daidaiiro-519/agent-coordinator" }
    }
  },
  "enabledPlugins": { "agent-coordinator@agent-coordinator": true }
}
```

2. 使う人は、clone ごとに1回、リポジトリの直下で次を実行して、マーケットプレイスを登録し、プラグインを入れます。このコマンドは `.claude/settings.json` を整形し直すので、中身が変わっていなければ、その差分はコミットしません。手順 1 と 2 の振る舞いは、Claude Code 2.1.339 で確かめました。

```
claude plugin marketplace add daidaiiro-519/agent-coordinator
claude plugin install agent-coordinator@agent-coordinator --scope project
```

3. コーディネーターとして使う人は、リポジトリの `.claude/settings.local.json`（コミットしない）に次を書きます。そのリポジトリで `claude` を起動すると、コーディネーターとして始まります。

```json
{
  "agent": "agent-coordinator:coordinator",
  "env": {
    "CLAUDE_CODE_TASK_LIST_ID": "<一覧の名前>",
    "CLAUDE_CODE_ENABLE_TODO_TOOLS": "1"
  }
}
```

4. リポジトリの `.gitignore` に、`.claude/settings.local.json` を足します。

| 項目 | 保存先 | 役割 |
|---|---|---|
| `extraKnownMarketplaces`・`enabledPlugins` | `.claude/settings.json` | このリポジトリでプラグインを有効にする。本体は入れない |
| プラグインの本体とインストールの記録 | `~/.claude/plugins/cache/`・`~/.claude/plugins/installed_plugins.json` | 手順 2 のコマンドが、使う人の手元に置く |
| `agent` | `.claude/settings.local.json` | 起動したセッションをコーディネーターにする。`settings.json` に書くと、このリポジトリで起動した全員がコーディネーターになるので、書かない |
| `env` | `.claude/settings.local.json` | 共有のタスク一覧の名前を決め、タスクのツール（`TaskCreate` など）を使えるようにする |

## コマンドで起動する

設定を置かずに使うときは、次のコマンドで起動します。`CLAUDE_CODE_TASK_LIST_ID` はプラグインからは設定できないので、環境変数かリポジトリの設定で渡します。

```
CLAUDE_CODE_TASK_LIST_ID=<一覧の名前> CLAUDE_CODE_ENABLE_TODO_TOOLS=1 claude --agent agent-coordinator:coordinator
```

スレッドは、コーディネーターがプラグインのコマンド `scripts/thread.py start` で立てます（中で `claude --bg --agent <Agent> --worktree <スレッドの名前> --settings …` を実行する）。スレッドは、起動したときから自分の worktree（origin の既定のブランチから作る）で作業し、作業ブランチに push してプルリクエストを開き、結果をプルリクエストの説明文に書きます。プルリクエストを作らない作業の結果と上げは、報告のファイル `$CLAUDE_JOB_DIR/tmp/report.md` に書きます。コーディネーターへのメッセージは、完了の合図（「完了：<URL>」）と上げだけで、届かなくても、コーディネーターはスレッドが止まった知らせか `thread.py list` から、プルリクエストと報告のファイルを読みます。自動レビューが通ったプルリクエストは、コーディネーターが `thread.py merge` でマージします（人の承認が要る PR と、食い違いのある PR と、チェックが通っていない PR は、機械が止めます）。マージの後は手元の既定のブランチを pull し、`thread.py sweep` か `end` でスレッドと worktree を消します。自動レビューが無いリポジトリでは、マージは利用者が行います。

`CLAUDE_CODE_TASK_LIST_ID` が空のセッションでは、フックは何も確かめません。

実行環境ごとの違いは、`scripts/drivers/` のファイル（ローカルは `claude.py`、Claude Projects は `projects.py`）だけが持ちます。Codex への対応は 0.60.0 で外しました。再び対応するときは、ここにファイルを足します（前の実装は、0.59.0 の `codex.py` ・ `codex_cloud.py`）。

## Claude Projects で使う

同じ skill が Claude Projects でも使えます。

1. claude.ai/customize/plugins で、マーケットプレイス `daidaiiro-519/agent-coordinator` を追加し、`agent-coordinator` を入れる。
2. プロジェクトを作る。

ルールを呼ばせるために、プロジェクト指示に書くことはありません。Claude Projects の会話では環境変数 `CLAUDE_CODE_PROJECTS_SESSION` が `1` になり、プラグインの hook（`SessionStart` と、まだルールの skill を呼んでいない会話での `UserPromptSubmit`）が、コーディネーターには `coordinator-rules` と `coordinator-projects` を、スレッドには `thread-rules` を呼ぶよう伝えます。ローカルでは、agent 定義 `coordinator.md` が `coordinator-rules` と `coordinator-local` を呼ぶよう伝えます。プロジェクトの要点は、コーディネーターがプロジェクトの指示の「## プロジェクトの要点」に書きます。スレッドは、自分のブランチで作業して push し、プルリクエストを開きます（手元と同じルールで、thread-rules にあります）。Claude Projects では、マージするかを利用者が決め、承認のあとに、スレッドが MCP のツール `merge` で main にマージします。

ローカルでは、同じ hook が、セッションの役割のルールの本文を入れます。役割は、hook の入力の `agent_type` が `agent-coordinator:coordinator` なら `coordinator-rules` と `coordinator-local`、`agent-coordinator:thread` か、環境変数 `AGENT_COORDINATOR_ROLE` が `thread`（コーディネーターがスレッドを立てるときに `--settings` で渡す）なら `thread-rules` です。agent 定義の1行（ルールの skill を呼ぶ）を守らなかった会話や、前は普通の会話だったのをコーディネーターとして開き直した会話でも、ルールが会話に入ります。

この hook は、`SessionStart` と `UserPromptSubmit` で、会話で呼び済みのルールの skill（前に呼んだものすべて）を調べます。最後の compact 以降の会話に、その skill の今の版の本文が無いとき（compact で本文が付け直されないとき、プラグインの更新で版が変わったとき）、hook が今の本文を会話に入れます。Claude Projects では会話の記録（transcript）を読めないので、呼び済みかを操作のログで判断し、会話が要約されたときに、必ず今の本文を入れます。skill の本文の先頭の見出しにある版は、`plugin.json` の `version` と同じです。

共有のタスク一覧と、役割ごとに git やファイルの書き込みを止めるフックは、ローカル（Claude Code CLI）だけで働きます。

## 更新の届き方

main にマージした内容が、入れてある所に届きます。届けたい変更では、プラグインの版（`plugin.json` 2 つと、ルールの Skill の見出しと `skill.json` の版）を上げます。

- **Claude（claude.ai・Claude Projects）:** [プラグインの設定](https://claude.ai/customize/plugins)の「Add」→「Manage marketplaces」で、このマーケットプレイスの「Sync automatically」を入れると、main への push のたびに届きます。入れていなければ「Check for updates」で取り込みます。
- **Claude Code（コマンドで入れた物）:** `claude plugin marketplace update agent-coordinator` のあと `claude plugin update <名前>@agent-coordinator`
