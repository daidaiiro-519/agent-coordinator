# agent-coordinator

ユーザーの窓口になるエージェント（コーディネーター）と、1つの目的を受け持つエージェント（スレッド）を提供する Claude Code のプラグインです。

- コーディネーターは窓口だけを務めます。質問には記録から答え、作業の依頼はすべて、目的ごとにスレッドへ渡します。同じ目的のスレッドがあれば、そのスレッドに頼みます。
- コーディネーターは、プロジェクトの要点（ゴール、リポジトリごとの役割、CLAUDE.md の場所）に沿って振り分けます。依存のある依頼は、スレッドの分け方と順を計画として自分で決め、理由と一緒に利用者に伝えます。スレッドのモデルは、コーディネーターが作業に応じて選び、スレッドを立てるときに渡します（設計や判断が多い作業は opus、定型の小さな作業は haiku、それ以外は sonnet。利用者の指定が先）。スレッドは自分でモデルを切り替えません。
- コーディネーターが利用者に上げるのは、3つのときだけです。ゴールに関わるとき（ゴールから逸れる、ゴールを変えた方が良い、プロジェクトの目標や進め方が変わる）、取り消せない操作やほかの人に影響が出る操作（main へのマージ、公開、削除など。自動レビューが通ったスレッドのプルリクエストのマージは含めない）、行き詰まったときです。ほかは、ゴールと要点に沿って自分で決め、決めたことと理由を伝えます。
- スレッドは、渡された目的を、完了条件を満たすまで受け持ちます。コーディネーターに上げるのは、目的や前提の変更、トレードオフ、取り消せない操作やほかの人に影響が出る操作、スレッドの Agent の定義が求める承認、行き詰まり、完成した結果のレビューだけです。
- スレッドは、既定では `agent-coordinator:thread` で立てます。目的に合う Agent があり、その定義の道具に `Skill` と `SendMessage` があれば（`tools` が無ければ満たす）、その Agent で立てます。選んだ Agent と理由は、タスクの説明に残ります。
- プロジェクトの要点は1か所に置き、コーディネーターだけが書き換えます。ローカルでは、memory（auto memory）の MEMORY.md の「## プロジェクトの要点」の節です（リポジトリには残りません）。Claude Projects では、プロジェクトの指示の「## プロジェクトの要点」です。スレッドは要点を書かず、返事に「要点の変更」を書きます。どちらも古い行を残しません。
- 渡した目的は、共有のタスク一覧に残ります。タスクの題名が「スレッドの名前: 目的」の形でなければ、フックがタスクの作成を取り消します。

### CLAUDE.md と要点の置き場所の違い

| | リポジトリの CLAUDE.md | 要点の置き場所（ローカルは memory の MEMORY.md、Claude Projects はプロジェクトの指示） |
|---|---|---|
| 書くこと | そのリポジトリで作業するときの決まり（ビルド・テスト・書き方） | プロジェクトの要点（ゴール・リポジトリごとの役割・CLAUDE.md の場所） |
| 書かないこと | 要点、作業の進み具合 | 決まりの本文、作業の進み具合 |
| 書く人 | スレッド（コーディネーターが頼み、PR にする） | コーディネーター |
| コミット | する | しない（リポジトリに置かない） |

## インストール

```
/plugin marketplace add daidaiiro-519/agent-coordinator
/plugin install agent-coordinator@agent-coordinator
```

この入れ方は、既定ではユーザースコープです。自分のすべてのリポジトリで、このプラグインが有効になります。1つのリポジトリでだけ使うときは、この節ではなく、下の「既存のリポジトリに入れる」の手順で入れます。

## 使い方

### 既存のリポジトリに入れる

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

スレッドは、コーディネーターがプラグインのコマンド `scripts/thread.py start` で立てます（中で `claude --bg --agent <Agent> --worktree <スレッドの名前> --settings …` を実行する）。スレッドは、起動したときから自分の worktree（origin の既定のブランチから作る）で作業し、作業ブランチに push してプルリクエストを開き、結果をプルリクエストの説明文に書きます。プルリクエストを作らない作業の結果と上げは、報告のファイル `$CLAUDE_JOB_DIR/tmp/report.md` に書きます。コーディネーターへのメッセージは、完了の合図（「完了：<URL>」）と上げだけで、届かなくても、コーディネーターはスレッドが止まった知らせか `thread.py list` から、プルリクエストと報告のファイルを読みます。自動レビューが通ったプルリクエストは、コーディネーターが `thread.py merge` でマージします（人の承認が要る PR と、食い違いのある PR と、チェックが通っていない PR は、機械が止めます）。マージの後は手元の既定のブランチを pull し、`thread.py sweep` か `end` でスレッドと worktree を消します。自動レビューが無いリポジトリでは、マージは利用者が行います。

`CLAUDE_CODE_TASK_LIST_ID` が空のセッションでは、フックは何も確かめません。

## Codex で使う

Codex でも、コーディネーターがスレッドに仕事を渡せます。Codex で「コーディネーターとして動いて」と頼むと、skill `coordinator-codex` の手順で、`thread.py` がスレッドを Codex のスレッドとして立てます。

- スレッドの置き場所は、環境変数 `AGENT_COORDINATOR_TOOL` で決めます。`codex` は手元の Codex（`codex exec --worktree`。Codex が管理する worktree で動き、ブランチは `thread-<名前>`）、`codex-cloud` は Codex のクラウド（`codex exec --cloud`）、`claude` は Claude Code です。無ければ、Codex の中で呼ばれたら `codex`、それ以外は `claude` です。
- 手元の Codex のスレッドは、Codex の標準の機能で扱います。一覧と状態は `codex app-server`（thread/list と thread/read）、名前は thread/name/set、続きは `codex queue --resume`、片づけは `codex archive` と worktree の削除です。最後の返事は、git の共通ディレクトリの `agent-coordinator/reports/<名前>.md` に書きます。
- クラウドのスレッドは、手元の Codex の一覧に出ないので、git の共通ディレクトリの `agent-coordinator/codex/` に記録します（状態、出力、最後の返事を書いた報告のファイル）。続きは、`codex exec resume --cloud <id>` で頼みます。
- コーディングエージェントごとの違いは、`scripts/drivers/` の 1 つずつのファイル（`claude.py` ・ `codex.py` ・ `codex_cloud.py`）にあります。`thread.py` は、どれも同じ形で呼びます。
- hook は、Claude Code の形だけです。Codex では、hook が守らせている決まり（返事の形、元の作業コピーへの書き込みの禁止など）は、仕組みでは守られません。
- クラウドのスレッドは、プラグインが Codex のアカウントで有効になっているときだけ、決まりの skill を読めます。クラウドのスレッドの PR は、`thread.py list` の PR の列に出ません（ブランチの名前が分からないため）。報告のファイルで見ます。

## Claude Projects で使う

同じ skill が Claude Projects でも使えます。

1. claude.ai/customize/plugins で、マーケットプレイス `daidaiiro-519/agent-coordinator` を追加し、`agent-coordinator` を入れる。
2. プロジェクトを作る。

決まりを呼ばせるために、プロジェクト指示に書くことはありません。Claude Projects の会話では環境変数 `CLAUDE_CODE_PROJECTS_SESSION` が `1` になり、プラグインの hook（`SessionStart` と、まだ決まりの skill を呼んでいない会話での `UserPromptSubmit`）が、コーディネーターには `coordinator-rules` と `coordinator-projects` を、スレッドには `thread-rules` を呼ぶよう伝えます。ローカルでは、agent 定義 `coordinator.md` が `coordinator-rules` と `coordinator-local` を呼ぶよう伝えます。プロジェクトの要点は、コーディネーターがプロジェクトの指示の「## プロジェクトの要点」に書きます。スレッドは、自分のブランチで作業して push し、プルリクエストを開きます（手元と同じ決まりで、thread-rules にあります）。Claude Projects では、main へのマージは利用者が行います。

ローカルでは、同じ hook が、セッションの役割の決まりの本文を入れます。役割は、hook の入力の `agent_type` が `agent-coordinator:coordinator` なら `coordinator-rules` と `coordinator-local`、`agent-coordinator:thread` か、環境変数 `AGENT_COORDINATOR_ROLE` が `thread`（コーディネーターがスレッドを立てるときに `--settings` で渡す）なら `thread-rules` です。agent 定義の1行（決まりの skill を呼ぶ）を守らなかった会話や、前は普通の会話だったのをコーディネーターとして開き直した会話でも、決まりが会話に入ります。

この hook は、`SessionStart` と `UserPromptSubmit` で、会話で呼び済みの決まりの skill（4つのうち前に呼んだものすべて）を調べます。最後の compact 以降の会話に、その skill の今の版の本文が無いとき（compact で本文が付け直されないとき、プラグインの更新で版が変わったとき）、hook が今の本文を会話に入れます。これはローカルでも Claude Projects でも働きます。skill の本文の先頭の見出しにある版は、`plugin.json` の `version` と同じです。

Claude Projects の会話では、フックに役割の情報（`agent_type`）が渡らないので、コーディネーターとスレッドを見分けられません。そこで、どちらもしてはいけない次の物だけを、`check_git_write.py` が止めます。

- main への push（1 つもブランチが無い、空のリポジトリへの最初の push は止めない）
- 強制の push（作業ブランチへの `--force-with-lease` は止めない）
- `gh pr merge` と、`gh api` でのマージ（マージは、利用者の承認のあとに、道具 `merge` で行う）

次の物は止めません。引用符・ヒアドキュメント・コメントの中に書いた文章、`--dry-run`、タグだけの push、手元のフォルダと wiki への push、同じコマンドの中で作業ブランチに移った後の push。

ほかの止めるフックと共有のタスク一覧は、ローカル（Claude Code CLI）だけで働きます。

### クラウドのスレッドでの MCP の道具

クラウドのスレッドは、1 つずつ別のコンテナで動きます。コンテナの中の `claude` はサインインしていないので、そこから新しいスレッドは立てられません。GitHub の GraphQL（`gh pr`）も使えないので、PR は REST（`gh api`）で扱います。

| 道具 | クラウドでの動き |
|---|---|
| `list` ・ `follow` ・ `wait` | クラウドのスレッドが出した PR（ブランチ `claude/<名前>`）を見る。状態は PR の状態（open ・ merged ・ closed）で、スレッドが作業中かは分からない |
| `merge` | 承認 ・ 食い違い ・ チェックを確かめて、マージする。マージするかはいつも利用者が決めるので、承認のあとに `approved` を付けたときだけ。`name` には、スレッドの名前のほか、PR の番号か URL を渡せ、どのリポジトリの PR もマージできる。説明文の見出しは、承認が要るかを読むための物なので、承認がいつも要るここでは、無くても止めない。`approved` を付けずに呼ぶと、足りない説明や通っていないチェックを、承認を頼む前に知らせる。通っていないチェックがあると知ったうえで利用者が承認したときは、`despite_checks` も付ける |
| `accept` ・ `events` ・ `cost` | 動く。記録はそのコンテナの中だけで、ほかのスレッドからは見えず、コンテナが片づくと消える |
| `keypoints` | 使えない。要点はプロジェクトの指示にあると返す |
| `sweep` | 何もしない（スレッドは、プロジェクトの側で閉じる） |
| `start` ・ `resume` ・ `end` | 使えない。プロジェクトのスレッドのツールで行うよう返す |

プロジェクトにリポジトリがいくつもあるときは、`repo` にリポジトリのフォルダの名前を渡します。`list` ・ `events` ・ `cost` は、渡さなければ全部について返します。

## 規則の長さの根拠

規則の長さの上限は、compact（会話の要約）の後に規則が残る仕組みから決めています。確かめた物と、確かめていない物を分けて書きます。

### 確かめた物

公式文書より：

- compact の後、呼び出し済みの Skill は、1 つにつき 5,000 トークン（先頭を残して切られる）、全体で 25,000 トークンまで付け直されます。
- hook の追加の文脈（`additionalContext`）は 10,000 文字までです。超えると、ファイルに保存され、先頭 2,000 文字のプレビューだけが渡ります。

実測と実機より：

| 項目 | 確かめたこと |
|---|---|
| skill の長さ | `claude -p` の入力トークンから基準を引いて測りました。`coordinator-rules` の本文 8,711 バイト（3,519 文字）が、Sonnet で約 3,080 トークン、Haiku と Opus で 3,120 トークンです。1 文字約 0.9 トークン、1 バイト約 0.35 トークンで、5,000 トークンは約 14,000 バイトです。0.38.0 の `coordinator-rules` は 4,984 バイトです。`tests/test_skill_size.py` の 9,000 バイトは、これに対して約 1.5 倍の余裕があります |
| hook の経路の余裕 | 規則 2 つ（`coordinator-rules` と `coordinator-local`）で 4,044 文字（0.38.0 で数え直した値）、記録の節が最悪で約 1,600 文字、合計 5,644 文字です。上限に近づいたときは `restore_rules.py` の `fit_events` が、記録の節を、余裕 500 文字（`HOOK_MARGIN`）を残した残りに収めます（上限は `HOOK_LIMIT`）。`tests/test_restore_rules.py` の `HookLimit` が見ます |
| compact の時点の記録 | `SessionStart`（compact）の時点では、会話の記録に、新しい `compact_boundary` の行が、まだ無いことを実機で確かめました。そのため、境目の位置ではなく、compact の回数（state の `_compacts`）と、記録にある境目の数を比べます。位置は、記録した値と実際の値がずれました（62 と 63） |
| 標準の付け直し | 1 つのプロセスの中で、モデルが Skill を呼び出していれば、Claude Code が自分で付け直します（hook を外して、自動の compact を起こして確認）。再開（`--resume`、`thread.py resume`）した新しいプロセスでは、呼び出した記録を忘れて、付け直しません。hook が入れる経路（コーディネーターの役割による起動時の差し込み）は、モデルが Skill を呼んだ記録が無いので、標準の付け直しの対象にならず、hook が要ります |
| 二重になる場合 | hook が有効で、モデルが同じプロセスの中で Skill を自分で呼び出すと、compact の後に規則が 2 回入ります（約 3,100 トークンの無駄）。コーディネーターの普通の経路では起きません。今は直しません |

### 確かめていない物

- 対話（ターミナル）での自動の compact。上の実機の確認は、対話ではない実行で行いました。
- claude.ai の Projects での挙動。利用者が別に実験します。

## 構成

| パス | 内容 |
|---|---|
| `.claude-plugin/marketplace.json` | マーケットプレイスの定義 |
| `plugins/agent-coordinator/.claude-plugin/plugin.json` | プラグインの定義 |
| `plugins/agent-coordinator/skills/coordinator-rules/SKILL.md` | コーディネーターの決まり。責務、判断表（要点の読み書き・返事の書き方・スレッドからのエスカレーションの受け方を含む）、エスカレーション条件、共通の言葉（プロジェクトの要点・計画・優先順の基準・依頼文）。場所に依らない |
| `plugins/agent-coordinator/skills/coordinator-local/SKILL.md` | コーディネーターのローカル（Claude Code CLI）の手順。要点をスレッドにまとめてもらい memory の MEMORY.md に書く手順、スレッドのコマンド（`thread.py`）で立てる・再開する・一覧にする・片づける手順、止まった知らせを受けてプルリクエストか報告のファイルを読む手順、自動レビューが通ったプルリクエストをマージする手順、背景に移った後に知らせを張り直す手順 |
| `plugins/agent-coordinator/skills/coordinator-projects/SKILL.md` | コーディネーターの Claude Projects の手順。要点をスレッドにまとめてもらい、プロジェクトの指示に書く手順、スレッドの結果をプルリクエストで受け取る手順 |
| `plugins/agent-coordinator/skills/thread-rules/SKILL.md` | スレッドの決まり。エスカレーション条件、要点の変更の返し方、場所ごとの返信の送り先（ローカルでは最後に届いたメッセージの from）と報告のファイル、届かなかったときの扱い、結果の渡し方（作業ブランチ・プルリクエスト。判断表の「作業の始めと終わり」）、結果の書き方（共通の言葉の「結果」の項目）、成果物の言葉 |
| `plugins/agent-coordinator/skills/approval-screen/` | 承認画面を作る Builder。JSON（`schemas/output/approval-screen.schema.json` で検証）を、固定の節の順・色と文字（`assets/tokens.json`）・部品で、1 枚の HTML にする（Skill 自身の口 `scripts/cli.py` の `check` と `render`。Builder が無くても動く）。図は節ごとに自由（主張・SVG・代替の文が必須）。`example/pr53.json` が実例。まだ、どの手順からも呼ばれない（使い方の接続は別の PR） |
| `tests/test_approval_screen.py` | 必須が欠けたら断ること、図の主張が空なら断ること、節が順に出ること、PR #53 の見本と同じ節立てになることのテスト |
| `plugins/agent-coordinator/agents/coordinator.md` | コーディネーター。起動時に skill `coordinator-rules` と `coordinator-local` を呼ぶ（定義は `agents/coordinator/agent.json`、`coordinator.md` は描いた物） |
| `plugins/agent-coordinator/agents/thread.md` | スレッド。起動時に skill `thread-rules` を呼ぶ（定義は `agents/thread/agent.json`、`thread.md` は描いた物） |
| `plugins/agent-coordinator/hooks/record_event.py` ・ `scripts/events.py` | 回し方の記録。ツール・Skill・Agent・プロンプト・停止・要約などを、プラグインの保存場所（`~/.claude/plugins/data/…/events.db`、SQLite、追記のみ。リポジトリは repo 列で区別）に 1 行ずつ足す。Stop では、トークンの累積と文脈の大きさも足す。ツールの出力とプロンプトの全文は保存しない（要約は 200 文字）。`thread.py events` で見る。分析はしない |
| `scripts/events.py` の `context_text` と `hooks/restore_rules.py` | コーディネーターの起動時と compact のあとに、記録から、未完のスレッド（開始か再開のあと merge か end が無い。最大 10 件）と、最近のスレッドの操作 20 行（要約は 80 文字）を会話に入れる。ツールの行は入れない。受け入れの一覧も記録（accept と accept_done の行）に置く。置き場所は環境変数 `AGENT_COORDINATOR_DATA` で変えられる |
| `plugins/agent-coordinator/hooks/check_write.py` | スレッドが memory（`~/.claude/projects/<プロジェクト>/memory/`）に Write・Edit・MultiEdit・NotebookEdit で書くのを止める。要点を書き換えるのはコーディネーターだけ。コーディネーターが、memory と `/tmp` のほかに書くのも止める。memory の場所を設定で変えた場合と、Bash で書く場合は止められない |
| `tests/measure_context.py` | 過去の会話の記録から、キャッシュと文脈の実測を出す（読むだけ）。同じスレッドで続けるかの判断（今は、キャッシュが切れているかだけで決める）の費用を、見直すときに使う |
| `scripts/events.py` の `cost_report` と `thread.py cost` | スレッドごとの実績（トークン、費用の目安、マージした数、受け入れの指摘）と、初回の文脈の書き込みの割合（最初の応答が書いたキャッシュを、会話の記録から読む。停止の記録は、1 回のターンで終わるスレッドでは 1 件しか無く、初回と全体を分けられない）、前の応答から 1 時間（キャッシュの期限）を超えてあいた後に、文脈を読み直した回数と書き込み（これも会話の記録の時刻から読む。人の待ちも含むので、スレッドごとに見る）、終わった直後に別のスレッドを新しく始めた組を出す。事実だけで、調整はしない。スレッドの記録の行には、`thread.py start` が渡す環境変数 `AGENT_COORDINATOR_THREAD` で名前が付く |
| `plugins/agent-coordinator/hooks/hooks.json` | `SessionStart`、`UserPromptSubmit`、`PreToolUse`（Artifact・Write 系・Bash・SendMessage）、`Stop` などにフックを結びつける |
| `plugins/agent-coordinator/hooks/check_git_write.py` | Bash の git・gh の書き込みを役割ごとに止めるフック。コーディネーターは commit・push・ブランチの作成、スレッドは強制の push・既定のブランチへの push・`gh pr merge`。Claude Projects の会話では、main への push・強制の push・gh でのマージ |
| `plugins/agent-coordinator/hooks/check_reply_shape.py` | Stop のフック。コーディネーターの、承認を頼む返事の先頭 1 行が承認画面の場所でなければ、言い直させる（終了コード 2） |
| `plugins/agent-coordinator/hooks/write_report.py` | スレッドが SendMessage で返す報告を、`$CLAUDE_JOB_DIR/tmp/report.md` に上書きで書くフック |
| `plugins/agent-coordinator/hooks/sweep_on_start.py` | SessionStart のフック。コーディネーターが始まるとき、PR がマージ済みか閉じたスレッドを片づける（`thread.py sweep`。キャッシュが生きているスレッドは残る）。失敗しても開始を止めない |
| `plugins/agent-coordinator/hooks/check_artifact_read.py` | コーディネーターが Artifact の本文を読むのを止めるフック |
| `plugins/agent-coordinator/hooks/check_agent_call.py` | コーディネーターが Agent ツールでサブエージェントを呼ぶのを止めるフック |
| `plugins/agent-coordinator/scripts/thread.py` | コーディネーターがスレッドを立てる（`start`：名前の形と重なりの確認、`--worktree`・`--settings`・依頼文の1行目）・再開する（`resume`：sessionId でフラグなし。動いているスレッドは断る）・一覧にする（`list`：状態・プルリクエスト・報告のファイル・最後の動きからの経過・文脈の大きさ・キャッシュが生きているか）・続きの頼み方を決める（`follow`：start・send・resume・new のどれか）・利用者の指摘を受け入れの一覧に足す（`accept`）・マージする（`merge`）・片づける（`end`・`sweep`）コマンド。最上位の `bin/` には置かない（claude.ai が受け付けないため） |
| `plugins/agent-coordinator/hooks/restore_rules.py` | 呼び済みの決まりの skill と、ローカルのセッションの役割の決まりの skill の今の本文が、最後の compact 以降の会話に無いとき、本文を入れるフック。Claude Projects の会話では、skill を呼ぶよう伝える。ローカルのコーディネーターが背景に移ったか開き直したときは、スレッドの止まった知らせを張り直すよう伝える。入れる本文の `${CLAUDE_PLUGIN_ROOT}` はプラグインのパスに置き換える |
| `tests/test_check_git_write.py` ・ `tests/test_check_reply_shape.py` ・ `tests/test_write_report.py` | `check_git_write.py` ・ `check_reply_shape.py` ・ `write_report.py` の単体テスト |
| `plugins/agent-coordinator/scripts/pulls.py` ・ `scripts/drivers/projects.py` ・ `tests/test_projects.py` | GitHub の PR を探す ・ 読む ・ マージする（クラウドでは REST）、クラウドのスレッドのドライバー、その単体テスト |
| `tests/test_restore_rules.py` | `restore_rules.py` の単体テスト |
| `tests/test_thread.py` | `thread.py` の単体テスト |
| `tests/test_sweep_on_start.py` | `sweep_on_start.py` の単体テスト |
| `tests/test_check_artifact_read.py` | `check_artifact_read.py` の単体テスト |
| `tests/test_check_agent_call.py` | `check_agent_call.py` の単体テスト |
| `tests/test_skill_size.py` | skill のファイルが 9000 バイト以下であること、skill が決まりの4つと `approval-screen` であること、決まりの4つの見出しの版が `plugin.json` の版と同じであること、agent 定義の「起動時にすること」が skill を呼ぶ1行であること、ローカルのスレッドを `thread.py` で扱うこと、プラグインに最上位の `bin/` が無いこと、コーディネーターがマージと片づけをすること、スレッドが報告のファイルとプルリクエストの説明文に結果を書くこと、結果の渡し方が thread-rules だけにあること、背景に移った後の手順が coordinator-local の拡張にあることのテスト |
| `docs/handover-v0.40.0/` ・ `handover/agent-coordinator-handover.zip` | 作り直すための文書（原則、要件、設計、ファイルごとの仕様、受け入れ基準）。ソースコードは含まない。zip は、`docs/handover-v0.40.0/` と同じ文書を 1 つにまとめた物 |
| `.github/workflows/claude-review.yml` | PR を開いたときと push したときに、Anthropic 公式のプラグイン `code-review` で差分をレビューし、確かな指摘だけをコメントする。Claude がすでにコメントした PR は飛ばす。リポジトリに Claude の GitHub App と、secret `CLAUDE_CODE_OAUTH_TOKEN`（`claude setup-token` で作る）が要る |

### 定義と描画

Skill 7 本と Agent 2 本は、定義の JSON（`skills/<名前>/skill.json`、`agents/<名前>/agent.json`）が正本です。`SKILL.md` と `agents/<名前>.md` は、Builder（agents-skills-schema の `plugins/builder`）が JSON から描いた物で、手で直しません。直すときは JSON を直し、`check` で構成を確かめ、`render`（Skill）か `render_agent`（Agent）で描き直します。試すケースは、`skills/<名前>/evals/cases/` と `agents/<名前>/evals/cases/` にあり、Builder の `evaluate` が動かします。

評価ケース（`claude plugin eval`）は使いません。ケースの frontmatter に、実行するエージェントを選ぶ項目が無いためです。

## MCP の道具を変えたとき

`.mcp.json` の `toolListing` は、MCP サーバーの道具の一覧の写しです。Claude Projects のクラウドのスレッドは、これが無いと道具を出しません（公式の文書に無い欄なので、変わることがあります）。

道具の名前・説明・引数を変えたら `python3 scripts/sync_tool_listing.py` で書き直し、一緒にコミットします。ずれていると、PR の check が失敗します。

## 更新の届き方

main にマージした内容が、入れてある所に届きます。届けたい変更では、プラグインの版（`plugin.json` 2 つと、決まりの Skill の見出しと `skill.json` の版）を上げます。

- **Claude（claude.ai・Claude Projects）:** [プラグインの設定](https://claude.ai/customize/plugins)の「Add」→「Manage marketplaces」で、このマーケットプレイスの「Sync automatically」を入れると、main への push のたびに届きます。入れていなければ「Check for updates」で取り込みます。
- **Claude Code（コマンドで入れた物）:** `claude plugin marketplace update agent-coordinator` のあと `claude plugin update <名前>@agent-coordinator`

## テスト

```
python3 -m unittest discover -s tests
```

MCP サーバーは公式の MCP SDK で動くので、MCP のやり取りの試験は SDK のある環境で動きます（無いと飛ばす）。全部を動かすときは、次のようにします。

```
uv run --with 'mcp>=2.4,<3' python -m unittest discover -s tests
```

判断の場面は、各定義の `evals/scenarios/` に置いてあります。Builder の `evaluate` で動かし、`review acceptance` で採点基準を判定します。
