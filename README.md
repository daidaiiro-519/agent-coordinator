# agent-coordinator

ユーザーの窓口になるエージェント（コーディネーター）と、1つの目的を受け持つエージェント（スレッド）を提供する Claude Code のプラグインです。

- コーディネーターは窓口だけを務めます。質問には記録から答え、作業の依頼はすべて、目的ごとにスレッドへ渡します。同じ目的のスレッドがあれば、そのスレッドに頼みます。
- スレッドは、渡された目的をゴールまで受け持ちます。コーディネーターに上げるのは、目的や前提の変更、トレードオフ、取り消せない操作や外部に出る操作、完成した結果のレビューだけです。
- 渡した目的は、共有のタスク一覧に残ります。タスクの題名が「スレッドの名前: 目的」の形でなければ、フックがタスクの作成を取り消します。

## インストール

```
/plugin marketplace add daidaiiro-519/agent-coordinator
/plugin install agent-coordinator@agent-coordinator
```

## 使い方

### リポジトリをコーディネーターの場所にする

リポジトリの `.claude/settings.json` に次を置きます。そのリポジトリで `claude` を起動すると、コーディネーターとして始まります。

```json
{
  "agent": "agent-coordinator:coordinator",
  "env": {
    "CLAUDE_CODE_TASK_LIST_ID": "<一覧の名前>",
    "CLAUDE_CODE_ENABLE_TODO_TOOLS": "1"
  },
  "extraKnownMarketplaces": {
    "agent-coordinator": {
      "source": { "source": "github", "repo": "daidaiiro-519/agent-coordinator" }
    }
  },
  "enabledPlugins": { "agent-coordinator@agent-coordinator": true }
}
```

| 項目 | 役割 |
|---|---|
| `agent` | 起動したセッションをコーディネーターにする |
| `env` | 共有のタスク一覧の名前を決め、タスクのツール（`TaskCreate` など）を使えるようにする |
| `extraKnownMarketplaces`・`enabledPlugins` | このリポジトリでプラグインを使えるようにする |

### コマンドで起動する

設定を置かずに使うときは、次のコマンドで起動します。`CLAUDE_CODE_TASK_LIST_ID` はプラグインからは設定できないので、環境変数かリポジトリの設定で渡します。

```
CLAUDE_CODE_TASK_LIST_ID=<一覧の名前> CLAUDE_CODE_ENABLE_TODO_TOOLS=1 claude --agent agent-coordinator:coordinator
```

スレッドは、コーディネーターが `claude --bg --agent agent-coordinator:thread` で立てます。

`CLAUDE_CODE_TASK_LIST_ID` が空のセッションでは、フックは何も確かめません。

## 構成

| パス | 内容 |
|---|---|
| `.claude-plugin/marketplace.json` | マーケットプレイスの定義 |
| `plugins/agent-coordinator/.claude-plugin/plugin.json` | プラグインの定義 |
| `plugins/agent-coordinator/agents/coordinator.md` | コーディネーター。手順と、質問か作業か・目的は1つか・同じ目的かの判断 |
| `plugins/agent-coordinator/agents/thread.md` | スレッド。上げる4つの場合と、返信の書き方 |
| `plugins/agent-coordinator/hooks/hooks.json` | `TaskCreated` にフックを結びつける |
| `plugins/agent-coordinator/hooks/check_task_subject.py` | タスクの題名の形を確かめるフック |
| `tests/test_check_task_subject.py` | フックの単体テスト |
| `tests/judgments/` | 4つの判断のシナリオ。`agent` が実行するエージェント、`prompt.md` が場面、`grader.md` が判定の基準 |
| `tests/run_judgments.sh` | 各シナリオを対応するエージェントとして3回ずつ実行し、返信をファイルに書く |

評価ケース（`claude plugin eval`）は使いません。ケースの frontmatter に、実行するエージェントを選ぶ項目が無いためです。

## テスト

```
python3 -m unittest discover -s tests
tests/run_judgments.sh
```

`run_judgments.sh` が書いた返信を、各 `grader.md` の基準で読んで判定します。
