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

[uv](https://docs.astral.sh/uv/)、Python 3.11以上、[GitHub CLI](https://cli.github.com/)（`gh`）を使います。

1. Claude Code で、プラグインを入れる。

```
/plugin marketplace add daidaiiro-519/agent-coordinator
/plugin install agent-coordinator@agent-coordinator
```

2. コーディネーターを起動し、依頼する。`<一覧の名前>` は、スレッドと共有するタスク一覧の名前。

```
CLAUDE_CODE_TASK_LIST_ID=<一覧の名前> CLAUDE_CODE_ENABLE_TODO_TOOLS=1 claude --agent agent-coordinator:coordinator
```

この入れ方では、自分のすべてのリポジトリで有効になります。

<details>
<summary><b>1つのリポジトリだけで使う、毎回の起動コマンドを省く</b></summary>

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

</details>

## 更新

- **Claude（claude.ai・Claude Projects）:** [プラグインの設定](https://claude.ai/customize/plugins)の「Add」→「Manage marketplaces」で、このマーケットプレイスの「Sync automatically」を入れると、main への push のたびに届きます。入れていなければ「Check for updates」で取り込みます。
- **Claude Code（コマンドで入れた物）:** `claude plugin marketplace update agent-coordinator` のあと `claude plugin update <名前>@agent-coordinator`
