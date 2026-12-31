# 使い方

[READMEに戻る](../README.md)

<p align="center">
  <img src="images/setup.png" width="640" alt="1 プラグインを入れる。2 コーディネーターを開く。3 依頼する">
</p>

## 頼み方

決まった書き方はありません。

<p align="center">
  <img src="images/ask.png" width="640" alt="「この3件、お願い」で分担、「今、何が動いてる？」で担当中の作業の一覧、「確認待ちはある？」で答えを待っている物の一覧、「次からは、こうして」で守ることをプロジェクトの指示に保存、「マージして」でチェックを確認してからマージ">
</p>

## Claude Projects（クラウド）

1. [プラグインの設定](https://claude.ai/customize/plugins)で、マーケットプレイス `daidaiiro-519/agent-coordinator` を追加し、`agent-coordinator` を入れる。
2. プロジェクトを作り、依頼する。プロジェクトの指示に、このプラグインのルールを書く必要はない。

## Claude Code（ローカル）

1. Claude Code で、プラグインを入れる。

```
/plugin marketplace add daidaiiro-519/agent-coordinator
/plugin install agent-coordinator@agent-coordinator
```

2. コーディネーターを使うリポジトリで `claude` を起動し、準備のコマンドを1回だけ実行する。

```
/agent-coordinator:setup
```

3. Claude Code を開き直し、依頼する。

準備のコマンドが行うことは、次のとおりです。もう一度実行しても、前からある設定は変わりません。

| すること | 内容 |
|---|---|
| 必要な物の確認 | Git、[uv](https://docs.astral.sh/uv/)、Python 3.11以上、[GitHub CLI](https://cli.github.com/)（`gh`）とそのサインイン。足りなければ、入れ方を表示する |
| 設定の保存 | `.claude/settings.local.json` の `env` に、次の3つを足す |
| Git の対象から外す | `.gitignore` に `.claude/settings.local.json` を足す（すでに外れていれば、何もしない） |

```json
{
  "env": {
    "AGENT_COORDINATOR_ROLE": "coordinator",
    "CLAUDE_CODE_TASK_LIST_ID": "<スレッドと共有するタスク一覧の名前。リポジトリのフォルダの名前になる>",
    "CLAUDE_CODE_ENABLE_TODO_TOOLS": "1"
  }
}
```

共有の `settings.json` に書くと、このリポジトリを使う全員がコーディネーターになるので、書きません。

普通の Claude として使うときは、その会話だけ設定を外します。設定の無いフォルダでは、いつも普通の Claude です。

```
claude --settings '{"env":{"AGENT_COORDINATOR_ROLE":""}}'
```

設定したリポジトリでも、スレッド、サブエージェント、Claude Projects の会話（クラウドと、Remote Control で PC を使う物）は、コーディネーターになりません。

0.75.0 以前の `claude --agent agent-coordinator:coordinator` と、設定の `"agent": "agent-coordinator:coordinator"` は使えません。その設定を消し、準備のコマンドを実行してから、起動し直します。

プラグインは、自分のすべてのリポジトリで有効になります。

<details>
<summary><b>1つのリポジトリだけでプラグインを使う</b></summary>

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

3. コーディネーターとして使う人は、上の準備のコマンドも実行します。

| 項目 | 保存先 | 役割 |
|---|---|---|
| `extraKnownMarketplaces`・`enabledPlugins` | `.claude/settings.json` | このリポジトリでプラグインを有効にする。本体は入れない |
| プラグインの本体とインストールの記録 | `~/.claude/plugins/cache/`・`~/.claude/plugins/installed_plugins.json` | 手順 2 のコマンドが、使う人の手元に置く |
| `env` | `.claude/settings.local.json` | 起動した会話をコーディネーターにし、共有のタスク一覧の名前を決め、タスクのツール（`TaskCreate` など）を使えるようにする |

</details>

## 更新

- **Claude（claude.ai・Claude Projects）:** [プラグインの設定](https://claude.ai/customize/plugins)の「Add」→「Manage marketplaces」で、このマーケットプレイスの「Sync automatically」を入れると、main への push のたびに届きます。入れていなければ「Check for updates」で取り込みます。
- **Claude Code（コマンドで入れた物）:** `claude plugin marketplace update agent-coordinator` のあと `claude plugin update <名前>@agent-coordinator`
