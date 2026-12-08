# agent-coordinator

いまのセッション（親）の目的から外れた作業を、別のセッション（子）に任せる Claude Code のプラグインです。任せた目的は、共有のタスク一覧に残ります。

- 本題から外れた依頼が来たら、親は子のセッションを立てて任せます。
- 同じ目的の子がすでにあれば、新しく立てず、その子に頼みます。
- タスクの題名が「子の名前: 目的」の形でなければ、フックがタスクの作成を取り消します。

## インストール

```
/plugin marketplace add daidaiiro-519/agent-coordinator
/plugin install agent-coordinator@agent-coordinator
```

## 使い方

親のセッションは、環境変数 `CLAUDE_CODE_TASK_LIST_ID` を設定して起動します。プラグインからは設定できません。

```
CLAUDE_CODE_TASK_LIST_ID=<一覧の名前> claude
```

タスクのツール（`TaskCreate` など）が使えないモデルでは、`CLAUDE_CODE_ENABLE_TODO_TOOLS=1` も設定します。

`CLAUDE_CODE_TASK_LIST_ID` が空のセッションでは、フックは何も確かめません。

## 構成

| パス | 内容 |
|---|---|
| `.claude-plugin/marketplace.json` | マーケットプレイスの定義 |
| `plugins/agent-coordinator/.claude-plugin/plugin.json` | プラグインの定義 |
| `plugins/agent-coordinator/skills/agent-coordinator/SKILL.md` | 手順と、分けるか・同じ目的かの判断 |
| `plugins/agent-coordinator/hooks/hooks.json` | `TaskCreated` にフックを結びつける |
| `plugins/agent-coordinator/hooks/check_task_subject.py` | タスクの題名の形を確かめるフック |
| `plugins/agent-coordinator/evals/` | 判断を確かめる評価ケース（`claude plugin eval`） |
| `tests/test_check_task_subject.py` | フックの単体テスト |

## テスト

```
python3 -m unittest discover -s tests
claude plugin eval plugins/agent-coordinator
```
