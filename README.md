# agent-coordinator

ユーザーの窓口になるエージェント（コーディネーター）と、1つの目的を受け持つエージェント（スレッド）を提供する Claude Code のプラグインです。

- コーディネーターは窓口だけを務めます。質問には記録から答え、作業の依頼はすべて、目的ごとにスレッドへ渡します。同じ目的のスレッドがあれば、そのスレッドに頼みます。
- コーディネーターは、プロジェクトの要点（ゴール、リポジトリごとの役割、CLAUDE.md の場所）に沿って振り分けます。依存のある依頼は、スレッドの分け方と順を計画として自分で決め、理由と一緒に利用者に伝えます。スレッドのモデルは、コーディネーターが作業に応じて選び、スレッドを立てるときに渡します（設計や判断が多い作業は opus、定型の小さな作業は haiku、それ以外は sonnet。利用者の指定が先）。スレッドは自分でモデルを切り替えません。
- コーディネーターが利用者に上げるのは、3つのときだけです。ゴールに関わるとき（ゴールから逸れる、ゴールを変えた方が良い、プロジェクトの目標や進め方が変わる）、取り消せない操作やほかの人に影響が出る操作（main へのマージ、公開、削除など。自動レビューが通ったスレッドのプルリクエストのマージは含めない）、行き詰まったときです。ほかは、ゴールと要点に沿って自分で決め、決めたことと理由を伝えます。
- スレッドは、渡された目的を、完了条件を満たすまで受け持ちます。コーディネーターに上げるのは、目的や前提の変更、トレードオフ、取り消せない操作やほかの人に影響が出る操作、スレッドの Agent の定義が求める承認、行き詰まり、完成した結果のレビューだけです。
- スレッドは、既定では `agent-coordinator:thread` で立てます。目的に合う Agent があり、その定義の道具に `Skill` と `SendMessage` があれば（`tools` が無ければ満たす）、その Agent で立てます。選んだ Agent と理由は、タスクの説明に残ります。
- プロジェクトの要点は1か所に置き、コーディネーターだけが書き換えます。ローカルでは、起動したリポジトリの直下の CLAUDE.local.md（コミットしない）の「## プロジェクトの要点」の節です。Claude Projects では、プロジェクトの指示の「## プロジェクトの要点」です。スレッドは要点を書かず、返事に「要点の変更」を書きます。どちらも古い行を残しません。
- 渡した目的は、共有のタスク一覧に残ります。タスクの題名が「スレッドの名前: 目的」の形でなければ、フックがタスクの作成を取り消します。

### CLAUDE.md と要点の置き場所の違い

| | リポジトリの CLAUDE.md | 要点の置き場所（ローカルは CLAUDE.local.md、Claude Projects はプロジェクトの指示） |
|---|---|---|
| 書くこと | そのリポジトリで作業するときの決まり（ビルド・テスト・書き方） | プロジェクトの要点（ゴール・リポジトリごとの役割・CLAUDE.md の場所） |
| 書かないこと | 要点、作業の進み具合 | 決まりの本文、作業の進み具合 |
| 書く人 | スレッド（コーディネーターが頼み、PR にする） | コーディネーター |
| コミット | する | しない |

## インストール

```
/plugin marketplace add daidaiiro-519/agent-coordinator
/plugin install agent-coordinator@agent-coordinator
```

この入れ方は、既定ではユーザースコープです。自分のすべてのリポジトリで、このプラグインが有効になります。1つのリポジトリでだけ使うときは、この節ではなく、下の「既存のリポジトリに入れる」の手順で入れます。

## 使い方

### 既存のリポジトリに入れる

プラグインをユーザースコープで入れてあれば（「インストール」の節）、そのリポジトリで Claude に「このリポジトリに agent-coordinator を入れて」と頼むと、skill `repo-setup` が次の手順 1〜4 を行います。下の手順は、手で入れるときの手順です。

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

4. リポジトリの `.gitignore` に、`.claude/settings.local.json` と `CLAUDE.local.md` を足します。

| 項目 | 置き場所 | 役割 |
|---|---|---|
| `extraKnownMarketplaces`・`enabledPlugins` | `.claude/settings.json` | このリポジトリでプラグインを有効にする。本体は入れない |
| プラグインの本体とインストールの記録 | `~/.claude/plugins/cache/`・`~/.claude/plugins/installed_plugins.json` | 手順 2 のコマンドが、使う人の手元に置く |
| `agent` | `.claude/settings.local.json` | 起動したセッションをコーディネーターにする。`settings.json` に書くと、このリポジトリで起動した全員がコーディネーターになるので、書かない |
| `env` | `.claude/settings.local.json` | 共有のタスク一覧の名前を決め、タスクのツール（`TaskCreate` など）を使えるようにする |

### コマンドで起動する

設定を置かずに使うときは、次のコマンドで起動します。`CLAUDE_CODE_TASK_LIST_ID` はプラグインからは設定できないので、環境変数かリポジトリの設定で渡します。

```
CLAUDE_CODE_TASK_LIST_ID=<一覧の名前> CLAUDE_CODE_ENABLE_TODO_TOOLS=1 claude --agent agent-coordinator:coordinator
```

スレッドは、コーディネーターがプラグインのコマンド `scripts/thread.py start` で立てます（中で `claude --bg --agent <Agent> --worktree <スレッドの名前> --settings …` を実行する）。スレッドは、起動したときから自分の worktree（origin の既定のブランチから作る）で作業し、作業ブランチに push してプルリクエストを開き、結果をプルリクエストの説明文に書きます。プルリクエストを作らない作業の結果と上げは、報告のファイル `$CLAUDE_JOB_DIR/tmp/report.md` に書きます。コーディネーターへのメッセージは、完了の合図（「完了：<URL>」）と上げだけで、届かなくても、コーディネーターはスレッドが止まった知らせか `thread.py list` から、プルリクエストと報告のファイルを読みます。自動レビューが通ったプルリクエストは、コーディネーターが `gh pr merge --squash --delete-branch` でマージし、手元の既定のブランチを pull して、`thread.py end` でスレッドと worktree を消します。自動レビューが無いリポジトリでは、マージは利用者が行います。

`CLAUDE_CODE_TASK_LIST_ID` が空のセッションでは、フックは何も確かめません。

### PR の自動レビューを入れる

どのリポジトリでも、Claude に「PR の自動レビューを入れて」と頼むと、skill `review-setup` がワークフローを置いて PR にします。そのあと、利用者がすること（Claude の GitHub App の確認、secret `CLAUDE_CODE_OAUTH_TOKEN` を置く）を伝えます。

## Claude Projects で使う

同じ skill が Claude Projects でも使えます。

1. claude.ai/customize/plugins で、マーケットプレイス `daidaiiro-519/agent-coordinator` を追加し、`agent-coordinator` を入れる。
2. プロジェクトを作る。

決まりを呼ばせるために、プロジェクト指示に書くことはありません。Claude Projects の会話では環境変数 `CLAUDE_CODE_PROJECTS_SESSION` が `1` になり、プラグインの hook（`SessionStart` と、まだ決まりの skill を呼んでいない会話での `UserPromptSubmit`）が、コーディネーターには `coordinator-rules` と `coordinator-projects` を、スレッドには `thread-rules` を呼ぶよう伝えます。ローカルでは、agent 定義 `coordinator.md` が `coordinator-rules` と `coordinator-local` を呼ぶよう伝えます。プロジェクトの要点は、コーディネーターがプロジェクトの指示の「## プロジェクトの要点」に書きます。スレッドは、自分のブランチで作業して push し、プルリクエストを開きます（手元と同じ決まりで、thread-rules にあります）。Claude Projects では、main へのマージは利用者が行います。

ローカルでは、同じ hook が、セッションの役割の決まりの本文を入れます。役割は、hook の入力の `agent_type` が `agent-coordinator:coordinator` なら `coordinator-rules` と `coordinator-local`、`agent-coordinator:thread` か、環境変数 `AGENT_COORDINATOR_ROLE` が `thread`（コーディネーターがスレッドを立てるときに `--settings` で渡す）なら `thread-rules` です。agent 定義の1行（決まりの skill を呼ぶ）を守らなかった会話や、前は普通の会話だったのをコーディネーターとして開き直した会話でも、決まりが会話に入ります。

この hook は、`SessionStart` と `UserPromptSubmit` で、会話で呼び済みの決まりの skill（4つのうち前に呼んだものすべて）を調べます。最後の compact 以降の会話に、その skill の今の版の本文が無いとき（compact で本文が付け直されないとき、プラグインの更新で版が変わったとき）、hook が今の本文を会話に入れます。これはローカルでも Claude Projects でも働きます。skill の本文の先頭の見出しにある版は、`plugin.json` の `version` と同じです。

フック（`TaskCreated`）と共有のタスク一覧は、ローカル（Claude Code CLI）だけで働きます。

## 構成

| パス | 内容 |
|---|---|
| `.claude-plugin/marketplace.json` | マーケットプレイスの定義 |
| `plugins/agent-coordinator/.claude-plugin/plugin.json` | プラグインの定義 |
| `plugins/agent-coordinator/skills/coordinator-rules/SKILL.md` | コーディネーターの決まり。役割、言葉の意味（プロジェクトの要点・計画・優先順の基準）、判断、依頼文に書くこと、スレッドからの上げの受け方。場所に依らない |
| `plugins/agent-coordinator/skills/coordinator-local/SKILL.md` | コーディネーターのローカル（Claude Code CLI）の手順。要点をスレッドにまとめてもらい CLAUDE.local.md に書く手順、スレッドのコマンド（`thread.py`）で立てる・再開する・一覧にする・片づける手順、止まった知らせを受けてプルリクエストか報告のファイルを読む手順、自動レビューが通ったプルリクエストをマージする手順、背景に移った後に知らせを張り直す手順、ユーザーに上げるときに決める画面の skill（`decision-screen`）を呼ぶこと |
| `plugins/agent-coordinator/skills/coordinator-projects/SKILL.md` | コーディネーターの Claude Projects の手順。要点をスレッドにまとめてもらい、プロジェクトの指示に書く手順、スレッドの結果をプルリクエストで受け取る手順 |
| `plugins/agent-coordinator/skills/thread-rules/SKILL.md` | スレッドの決まり。上げる場合、要点の変更の返し方、場所ごとの返信の送り先（ローカルでは最後に届いたメッセージの from）と報告のファイル、届かなかったときの扱い、結果の渡し方（作業ブランチ・プルリクエスト）、結果の書き方 |
| `plugins/agent-coordinator/skills/repo-setup/SKILL.md` | リポジトリに agent-coordinator を入れる手順。「既存のリポジトリに入れる」の手順 1〜4 を行い、変えたファイル、コミットが要るもの、タスク一覧の名前、起動し直すとコーディネーターになることを返信に書き、PR の自動レビューも入れるかを聞く |
| `plugins/agent-coordinator/skills/review-setup/SKILL.md` | PR の自動レビューを入れる手順。ワークフローを置いて PR にし、利用者がすること（GitHub App の確認、secret を置く、PR のマージ）と知らせることを返信に書く |
| `plugins/agent-coordinator/skills/review-setup/claude-review.yml` | 入れるワークフロー。`.github/workflows/claude-review.yml` と中身が同じ |
| `plugins/agent-coordinator/skills/decision-screen/` | 決める画面。判断待ちの事項の JSON を、スキーマ（`schemas/output/decision.schema.json`）で確かめてからテンプレート（`assets/templates/output/decision.html.j2`、構成の図は `_figure.j2`）とトークン（`assets/tokens.json`）で描く skill。推奨を選んだ状態で開き、選んだ結果を端末に返す 1 行を出す。PR の承認では、意図・振る舞いの前後・構成の前後（図と、変わった所ごとの説明とその差分）・信じてよいか・影響を描く。差分は `scripts/hunks.py` が `gh pr diff` から書き入れ、Markdown は描いた姿に変わった語の印を付けて、HTML を描くファイルは添えた画面（`--preview`）で見せる。`SKILL.md` は `skill.json` から Agents Skills Builder の render で描く。`scripts/` の描く口は Builder の install で写した物で、写した物の一覧とハッシュは `scripts/skill_outputs.installed.json` にある。描くには uv が要る（uv が jsonschema と jinja2 を入れる） |
| `plugins/agent-coordinator/agents/coordinator.md` | コーディネーター。skill `coordinator-rules` と `coordinator-local` を呼ぶ1文だけを持つ |
| `plugins/agent-coordinator/agents/thread.md` | スレッド。skill `thread-rules` を呼ぶ1文だけを持つ |
| `plugins/agent-coordinator/hooks/hooks.json` | `TaskCreated`、`SessionStart`、`UserPromptSubmit` にフックを結びつける |
| `plugins/agent-coordinator/hooks/check_task_subject.py` | タスクの題名の形を確かめるフック |
| `plugins/agent-coordinator/scripts/thread.py` | コーディネーターがスレッドを立てる（`start`：名前の形と重なりの確認、`--worktree`・`--settings`・依頼文の1行目）・再開する（`resume`：sessionId でフラグなし。動いているスレッドは断る）・一覧にする（`list`：状態・プルリクエスト・報告のファイル）・片づける（`end`）コマンド。最上位の `bin/` には置かない（claude.ai が受け付けないため） |
| `plugins/agent-coordinator/hooks/inject_rules.py` | 呼び済みの決まりの skill と、ローカルのセッションの役割の決まりの skill の今の本文が、最後の compact 以降の会話に無いとき、本文を入れるフック。Claude Projects の会話では、skill を呼ぶよう伝える。ローカルのコーディネーターが背景に移ったか開き直したときは、スレッドの止まった知らせを張り直すよう伝える。入れる本文の `${CLAUDE_PLUGIN_ROOT}` はプラグインのパスに置き換える |
| `tests/test_check_task_subject.py` | `check_task_subject.py` の単体テスト |
| `tests/test_inject_rules.py` | `inject_rules.py` の単体テスト |
| `tests/test_thread.py` | `thread.py` の単体テスト |
| `tests/test_decision_screen.py`・`tests/decision/sample.json`・`tests/decision/review-sample.json` | 決める画面の試験（見本が描けて推奨を選んだ状態で開くこと、文字がエスケープされること、根拠なしの事項は推奨を持てないこと、違反の 12 ケースが描かれずに落ちること、PR の承認の見本が描けることと、その違反が落ちること、写した部品が Builder の記録と同じこと）と、その見本。uv が無ければ描く試験を飛ばす |
| `tests/test_skill_size.py` | skill のファイルが 9000 バイト以下であること、skill が決まりの4つと `review-setup` と `repo-setup` と `decision-screen` であること、決まりの4つの見出しの版が `plugin.json` の版と同じであること、`review-setup` のワークフローが `.github/workflows/claude-review.yml` と同じ中身であること、agent 定義の本文が skill を呼ぶ1行であること、ローカルのスレッドを `thread.py` で扱うこと、プラグインに最上位の `bin/` が無いこと、コーディネーターがマージと片づけをすること、スレッドが報告のファイルとプルリクエストの説明文に結果を書くこと、結果の渡し方が thread-rules だけにあることのテスト |
| `tests/judgments/` | 28の判断のシナリオ。`agent` が実行するエージェント（`none` はエージェントなし）、`prompt.md` が場面、`grader.md` が判定の基準 |
| `tests/run_judgments.sh` | 各シナリオ（名前を渡せば、そのシナリオだけ）を対応するエージェントとして `RUNS` 回（既定 3 回）ずつ実行し、返信をファイルに書く。`agent` が `none` のシナリオは、Skill の呼び出しが分かるように `run<番号>.jsonl` に書く |
| `handover/agent-coordinator-handover.zip` | 引き継ぎ書（`HANDOVER.md`）。この環境（プラグイン、入れたリポジトリ、PR の自動レビュー、テスト、進め方）を同じ形で作り直す手順と、その理由 |
| `.github/workflows/claude-review.yml` | PR を開いたときと push したときに、Anthropic 公式のプラグイン `code-review` で差分をレビューし、確かな指摘だけをコメントする。Claude がすでにコメントした PR は飛ばす。リポジトリに Claude の GitHub App と、secret `CLAUDE_CODE_OAUTH_TOKEN`（`claude setup-token` で作る）が要る |

評価ケース（`claude plugin eval`）は使いません。ケースの frontmatter に、実行するエージェントを選ぶ項目が無いためです。

## テスト

```
python3 -m unittest discover -s tests
tests/run_judgments.sh
```

`run_judgments.sh` が書いた返信を、各 `grader.md` の基準で読んで判定します。

`tests/test_decision_screen.py` の描く試験は、uv で jsonschema と jinja2 を入れて動きます。uv が無ければ飛ばします。

## 決める画面の部品の写し方

`skills/decision-screen/scripts/` の描く口（`cli.py`・`mcp.py`・`skill_outputs/`・`json_schema_library/`）は、Agents Skills Builder（`daidaiiro-dev` の `agents-skills-builder/plugin/skills/agents-skills-builder/`）の install で写した物です。手で直しません。写した物と、そのハッシュは `scripts/skill_outputs.installed.json` にあります。Builder の部品が変わったら、Builder のフォルダで次を実行して写し直し、試験を通します。

```
uv run scripts/cli.py install --dry-run <decision-screen のフォルダ>   # 写した物がいまの Builder と同じか
uv run scripts/cli.py install <decision-screen のフォルダ>             # 写し直す
uv run scripts/cli.py render skill <decision-screen のフォルダ>/skill.json --out <decision-screen のフォルダ>/SKILL.md
uv run scripts/cli.py check <decision-screen のフォルダ> --root <このリポジトリ>
```

`SKILL.md` は手で書かず、`skill.json` を直して上の `render skill` で描き直します。
