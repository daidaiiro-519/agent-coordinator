# 開発者向けの詳細

[仕組みと構成に戻る](ARCHITECTURE.md)

## 役割と進め方

- コーディネーターは窓口だけを務めます。質問には記録から答え、作業の依頼はすべて、目的ごとにスレッドへ渡します。同じ目的のスレッドがあれば、そのスレッドに頼みます。
- コーディネーターは、プロジェクトの要点（ゴール、リポジトリごとの役割、CLAUDE.md の場所、作業の種類ごとに使う Agent と Skill、守ること）に沿って振り分けます。依存のある依頼は、スレッドの分け方と順を計画として自分で決め、理由と一緒に利用者に伝えます。スレッドのモデルは、ローカルでは、コーディネーターが作業に応じて選び、スレッドを立てるときに渡します（設計や判断が多い作業は opus、定型の小さな作業は haiku、それ以外は sonnet。利用者の指定が先）。Claude Projects では、利用者が指定したときだけ渡します。スレッドは自分でモデルを切り替えません。
- コーディネーターが利用者に上げるのは、3つのときだけです。ゴールに関わるとき（ゴールから逸れる、ゴールを変えた方が良い、プロジェクトの目標や進め方が変わる）、取り消せない操作やほかの人に影響が出る操作（main へのマージ、公開、削除など。自動レビューが通ったスレッドのプルリクエストのマージは含めない）、行き詰まったときです。ほかは、ゴールと要点に沿って自分で決め、決めたことと理由を伝えます。
- スレッドは、渡された目的を、完了条件を満たすまで受け持ちます。コーディネーターに上げるのは、目的や前提の変更、トレードオフ、取り消せない操作やほかの人に影響が出る操作、スレッドの Agent の定義が求める承認、行き詰まり、完成した結果のレビューだけです。
- ローカルのスレッドは、既定では `agent-coordinator:thread` で立てます。目的に合う Agent があり、その定義のツールに `Skill` と `SendMessage` があれば（`tools` が無ければ満たす）、その Agent で立てます。選んだ Agent と理由は、タスクの説明に残ります。
- スレッドは、クラウドでもローカルでも、環境にある Agent と Skill の説明を読み、作業に合う物を使います。Agent は、スレッドの中で起動して作業を任せ、スレッドが結果を検証します。利用者が名前を指定したら、それを使います。合う物が無ければ、スレッドが自分で行います。使った Agent と Skill の名前は、返信に書きます。
- 使った Agent と Skill は、コーディネーターが、作業の種類ごとに1行で要点に保存します。次の同じ種類の依頼では、その名前をスレッドに渡します。Claude Projects では、要点がプロジェクトの指示（利用者の設定）にあるため、初めて保存する前に、利用者に許可を聞きます。「今後も確認なしで」と答えると、次からは聞きません。同じ種類かは、コーディネーターが作業の内容で判断します。「次からレビューは〈名前〉で」のように頼むと、保存した行を書き換えます。保存した物が環境に無ければ、スレッドは別の方法で進め、無かったことを返信に書きます。
- 利用者の指摘のうち、プロジェクトの全部の作業に当てはまる物は、守る内容を1文にまとめ、要点の「守ること」に書きます。10項目までにし、近い内容の指摘を受けたら、増やさずに書き換えます。1つのリポジトリだけに当てはまる物は、そのリポジトリの文書に書きます。一度だけの変更の依頼は書きません。要点は、新しいスレッド、PC のスレッド、要約の後の会話に、Claude の標準の機能で読み込まれます。指示の変更は、標準の機能では動作中のスレッドに届きません（要約の後も、始めた時点の指示のままです）。そこで、コーディネーターが「守ること」を書き換えると hook が保存し、その前に始まった会話に、次の発言のときに1回と、要約のたびに渡します。設定の画面で直接書き換えた変更は、新しいスレッドから有効です。
- プロジェクトの要点は1か所に置き、コーディネーターだけが書き換えます。ローカルでは、memory（auto memory）の MEMORY.md の「## プロジェクトの要点」の節です（リポジトリには残りません）。Claude Projects では、プロジェクトの指示の「## プロジェクトの要点」です。スレッドは要点を書かず、返事に「要点の変更」を書きます。どちらも古い行を残しません。
- 渡した目的は、共有のタスク一覧に残ります。タスクの題名が「スレッドの名前: 目的」の形でなければ、フックがタスクの作成を取り消します。

## CLAUDE.md と要点の保存先の違い

| | リポジトリの CLAUDE.md | 要点の保存先（ローカルは memory の MEMORY.md、Claude Projects はプロジェクトの指示） |
|---|---|---|
| 書くこと | そのリポジトリで作業するときのルール（ビルド・テスト・書き方） | プロジェクトの要点（ゴール・リポジトリごとの役割・CLAUDE.md の場所・作業の種類ごとに使う Agent と Skill・守ること） |
| 書かないこと | 要点、作業の進み具合 | ルールの本文、作業の進み具合 |
| 書く人 | スレッド（コーディネーターが頼み、PR にする） | コーディネーター |
| コミット | する | しない（リポジトリに置かない） |

## ローカルでのスレッドの動き

スレッドは、コーディネーターがプラグインのコマンド `scripts/thread.py start` で立てます（中で `claude --bg --agent <Agent> --worktree <スレッドの名前> --settings …` を実行する）。スレッドは、起動したときから自分の worktree（origin の既定のブランチから作る）で作業し、作業ブランチに push してプルリクエストを開き、結果をプルリクエストの説明文に書きます。プルリクエストを作らない作業の結果と上げは、報告のファイル `$CLAUDE_JOB_DIR/tmp/report.md` に書きます。コーディネーターへのメッセージは、完了の合図（「完了：<URL>」）と上げだけで、届かなくても、コーディネーターはスレッドが止まった知らせか `thread.py list` から、プルリクエストと報告のファイルを読みます。自動レビューが通ったプルリクエストは、コーディネーターが `thread.py merge` でマージします（人の承認が要る PR と、食い違いのある PR と、チェックが通っていない PR は、機械が止めます）。マージの後は手元の既定のブランチを pull し、`thread.py sweep` か `end` でスレッドと worktree を消します。自動レビューが無いリポジトリでは、マージは利用者が行います。

`CLAUDE_CODE_TASK_LIST_ID` が空のセッションでは、フックは何も確かめません。

実行環境ごとの違いは、`scripts/drivers/` のファイル（ローカルは `claude.py`、Claude Projects は `projects.py`）だけが持ちます。Codex への対応は 0.60.0 で外しました。再び対応するときは、ここにファイルを足します（前の実装は、0.59.0 の `codex.py` ・ `codex_cloud.py`）。

## ルールの読み込み

ルールを呼ばせるために、プロジェクト指示に書くことはありません。Claude Projects の会話では環境変数 `CLAUDE_CODE_PROJECTS_SESSION` が `1` になり、プラグインの hook（`SessionStart` と、まだルールの skill を呼んでいない会話での `UserPromptSubmit`）が、コーディネーターには `coordinator-rules` と `coordinator-projects` を、スレッドには `thread-rules` を呼ぶよう伝えます。ローカルでは、agent 定義 `coordinator.md` が `coordinator-rules` と `coordinator-local` を呼ぶよう伝えます。プロジェクトの要点は、コーディネーターがプロジェクトの指示の「## プロジェクトの要点」に書きます。スレッドは、自分のブランチで作業して push し、プルリクエストを開きます（手元と同じルールで、thread-rules にあります）。Claude Projects では、マージするかを利用者が決め、承認のあとに、スレッドが MCP のツール `merge` で main にマージします。

ローカルでは、同じ hook が、セッションの役割のルールの本文を入れます。役割は、hook の入力の `agent_type` が `agent-coordinator:coordinator` なら `coordinator-rules` と `coordinator-local`、`agent-coordinator:thread` か、環境変数 `AGENT_COORDINATOR_ROLE` が `thread`（コーディネーターがスレッドを立てるときに `--settings` で渡す）なら `thread-rules` です。agent 定義の1行（ルールの skill を呼ぶ）を守らなかった会話や、前は普通の会話だったのをコーディネーターとして開き直した会話でも、ルールが会話に入ります。

この hook は、`SessionStart` と `UserPromptSubmit` で、会話で呼び済みのルールの skill（前に呼んだものすべて）を調べます。最後の compact 以降の会話に、その skill の今の版の本文が無いとき（compact で本文が付け直されないとき、プラグインの更新で版が変わったとき）、hook が今の本文を会話に入れます。Claude Projects では会話の記録（transcript）を読めないので、呼び済みかを操作のログで判断し、会話が要約されたときに、必ず今の本文を入れます。skill の本文の先頭の見出しにある版は、`plugin.json` の `version` と同じです。

共有のタスク一覧と、役割ごとに git やファイルの書き込みを止めるフックは、ローカル（Claude Code CLI）だけで働きます。

## 機械的に行うことと、AI に任せること

| 区分 | 内容 |
|---|---|
| 機械的に行う（毎回、同じ結果にする） | ルールの読み込みの判断と、要約の後と更新の後の再読み込み。操作のログ、発言、担当の保存と受け渡し。開いていないコメントの通知。担当の無い変更と、承認前のマージの停止 |
| AI が判断する（材料だけを渡す） | どの指摘を「守ること」にするか。変更する対象が重なるか。通知への返信。途中経過の伝え方。検証の範囲 |
| リポジトリに任せる | 開発の進め方と検証の方法（CLAUDE.md、AGENTS.md、Skill）。担当、返信、マージの進め方だけは、このプラグインのルールを優先する |

hook、Skill、Agent ごとの分け方は、次のとおりです。

| 名前 | 分け方 | 理由 |
|---|---|---|
| hook `restore_rules.py` | 機械的 | ルールと、変更後の「守ること」が会話にあることを、毎回同じにするため |
| hook `record_event.py` | 機械的 | 操作のログを、漏れなく残すため。途中経過は、時間だけを計り、送るかと内容は AI が決める（`progress.py`）。プラグインの更新の直後にツールが止まったときは、同じ操作を代わりに実行し、同じ結果を返す（マージは、コマンドの案内だけ） |
| hook `check_claims.py` | 機械的に渡し、AI が判断 | 一覧の提示と、担当の保存は毎回必要。対象が重なるかは、意味の判断のため |
| hook `check_notices.py` | 機械的に知らせ、AI が判断 | 届いた依頼に、作業の途中でも気づけるようにするため。操作は止めない |
| hook `check_handoff.py` | 機械的に渡し、AI が判断 | PC のスレッドは、クラウドのデータを読めないため。対象が重なるかは、意味の判断のため |
| hook `collect_export.py` | 機械的 | PC のログを、書き換えずにライブラリへ保存するため |
| hook `check_agent_call.py` | 機械的 | ローカルのコーディネーターが、作業をスレッドに渡さずに進めるのを防ぐため |
| hook `check_write.py` | 機械的 | 要点と成果物を書く役割を、毎回同じに分けるため |
| hook `check_git_write.py` | 機械的 | 承認の前のマージや、main への push を、毎回防ぐため |
| hook `write_report.py` | 機械的 | スレッドの報告を、一覧から読めるようにするため |
| hook `sweep_on_start.py` | 機械的 | マージ済みのスレッドの片づけを、毎回行うため |
| Skill `coordinator-rules` | AI が判断 | 振り分け、返事、エスカレーションは、依頼の意味で変わるため |
| Skill `coordinator-local` | AI が判断 | ローカルでの、スレッドの立て方と確認の手順 |
| Skill `coordinator-projects` | AI が判断 | Claude Projects での、スレッドの立て方と確認の手順 |
| Skill `thread-rules` | AI が判断 | 担当、検証、返信の進め方は、作業の内容で変わるため |
| Agent `coordinator` | 入口 | ローカルで、コーディネーターの役割で起動するため。中身は Skill に書く |
| Agent `thread` | 入口 | ローカルで、スレッドの役割で起動するため。中身は Skill に書く |

## クラウドのスレッドでの MCP のツール

クラウドのスレッドは、1 つずつ別のコンテナで動きます。コンテナの中の `claude` はサインインしていないので、そこから新しいスレッドは立てられません。GitHub の GraphQL（`gh pr`）も使えないので、PR は REST（`gh api`）で扱います。

| ツール | クラウドでの動き |
|---|---|
| `list` ・ `follow` | クラウドのスレッドが出した PR（ブランチ `claude/<名前>`）を見る。状態は PR の状態（open ・ merged ・ closed）で、スレッドが作業中かは分からない |
| `merge` | ローカルと同じ確認（承認 ・ 食い違い ・ チェック）をして、マージする。マージするかはいつも利用者が決めるので、承認のあとに `approved` を付けたときだけ。承認があれば、説明文に「人の承認が要るか」などの見出しが無い PR もマージする |
| `accept` | ローカルと同じ。受け入れで見つかった指摘を、スレッドごとの一覧にする |
| `events` | ログの行を、種類、スレッド、内容の語、失敗だけ、番号の後、の条件で取り出す。操作、利用者の発言、hook が止めた操作、担当、トークンの累積を含む。集計と分析は、返った行をもとに AI が行う。ログは、プロジェクトのライブラリ（`/mnt/project-files/agent-coordinator-logs/`）に、スレッドごとに 1 つの SQLite で保存する。読むときは全部のスレッドを合わせるので、終わったスレッドの分も読める。ライブラリに書けないときは、コンテナの中に保存する。クラウドのスレッドのトークンは、Claude がセッションログの取得のツール（`list_events`）を呼んだときに、hook が累積だけを保存する。端末の制御文字は、表示から除く。PC のスレッドにも渡された同じ発言は、1 件にする |
| `claim` ・ `claims` | スレッドが担当する作業（変更する対象と内容）を保存する ・ 終える ・ 一覧にする。全部のスレッドで共有する。依頼が届いたときに、hook が一覧を会話に足し、Claude が、変更する対象が重なるかを判断する。重なれば、担当中のスレッドに依頼を渡す。担当は、`claim` に `end` を渡したときと、スレッドを閉じたときに終わる。PC で動かす作業は、PC を使うスレッドが保存する。`claims` は、Claude Projects では、回答の無い確認のカードも返す（投稿、回答、取り下げを hook が保存し、機械的に差を取る。Overview の「Waiting on you」は、カードの後に作業が続くと、カードが残っていても外れることがあるため） |
| `export` | PC のツールをクラウドの会話から呼ぶ。PC の中のログから、そのプロジェクトのスレッドの分だけを返し、クラウドの hook がライブラリに保存する。PC が止まっていても、ログは PC に残るので、再開後に回収できる |
| `sweep` | 何もしない（スレッドは、プロジェクトの側で閉じる） |
| `start` ・ `resume` ・ `end` | 使えない。プロジェクトのスレッドのツールで行うよう返す |

プロジェクトにリポジトリがいくつもあるときは、`repo` にリポジトリのフォルダの名前を渡します。`list` は、渡さなければ全部について返します。`events` は、どのリポジトリのログも 1 か所にあるので、渡さなくても全部を返します。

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

## 構成

| パス | 内容 |
|---|---|
| `.claude-plugin/marketplace.json` | マーケットプレイスの定義 |
| `plugins/agent-coordinator/.claude-plugin/plugin.json` | プラグインの定義 |
| `plugins/agent-coordinator/skills/coordinator-rules/SKILL.md` | コーディネーターのルール。責務、判断表（要点の読み書き・返事の書き方・スレッドからのエスカレーションの受け方を含む）、エスカレーション条件、共通の言葉（プロジェクトの要点・計画・優先順の基準・依頼文）。場所に依らない |
| `plugins/agent-coordinator/skills/coordinator-local/SKILL.md` | コーディネーターのローカル（Claude Code CLI）の手順。要点をスレッドにまとめてもらい memory の MEMORY.md に書く手順、スレッドのコマンド（`thread.py`）で立てる・再開する・一覧にする・片づける手順、止まった知らせを受けてプルリクエストか報告のファイルを読む手順、自動レビューが通ったプルリクエストをマージする手順、背景に移った後に知らせを張り直す手順 |
| `plugins/agent-coordinator/skills/coordinator-projects/SKILL.md` | コーディネーターの Claude Projects の手順。要点をスレッドにまとめてもらい、プロジェクトの指示に書く手順、スレッドの結果をプルリクエストで受け取る手順 |
| `plugins/agent-coordinator/skills/thread-rules/SKILL.md` | スレッドのルール。エスカレーション条件、要点の変更の返し方、場所ごとの返信の送り先（ローカルでは最後に届いたメッセージの from）と報告のファイル、届かなかったときの扱い、結果の渡し方（作業ブランチ・プルリクエスト。判断表の「作業の始めと終わり」）、結果の書き方（共通の言葉の「結果」の項目） |
| `plugins/agent-coordinator/agents/coordinator.md` | コーディネーター。起動時に skill `coordinator-rules` と `coordinator-local` を呼ぶ（定義は `agents/coordinator/agent.json`、`coordinator.md` は描いた物） |
| `plugins/agent-coordinator/agents/thread.md` | スレッド。起動時に skill `thread-rules` を呼ぶ（定義は `agents/thread/agent.json`、`thread.md` は描いた物） |
| `plugins/agent-coordinator/hooks/record_event.py` ・ `scripts/events.py` | 回し方の記録。ツール・Skill・Agent・プロンプト・停止・要約などを、プラグインの保存場所（`~/.claude/plugins/data/…/events.db`、SQLite、追記のみ。リポジトリは repo 列で区別）に 1 行ずつ足す。Stop では、トークンの累積と文脈の大きさも足す。ツールの出力とプロンプトの全文は保存しない（要約は 200 文字）。Claude Projects で利用者が書いた発言は、本文を 1,000 文字まで保存する。プロジェクトの指示の「守ること」が変わったら、動作中のスレッドに渡すために保存する。`thread.py events` で見る。分析はしない |
| `plugins/agent-coordinator/hooks/progress.py` | Claude Projects で、途中経過を送る案内を作る（`record_event.py` と `check_notices.py` が呼ぶ）。最後の連絡から 15 分を過ぎてチェックリストが更新されたとき、終わっていない作業を残して 5 分以上連絡せずに待機に入るとき（1 回だけ止めて渡す）、プロジェクトの会話で最後の投稿から 30 分を過ぎ、その間にほかのスレッドの作業が進んだとき。案内の時刻も数えるので、同じ区切りで 2 回は案内しない |
| `scripts/events.py` の `context_text` と `hooks/restore_rules.py` | コーディネーターの起動時と compact のあとに、記録から、未完のスレッド（開始か再開のあと merge か end が無い。最大 10 件）と、最近のスレッドの操作 20 行（要約は 80 文字）を会話に入れる。ツールの行は入れない。受け入れの一覧も記録（accept と accept_done の行）に置く。保存先は環境変数 `AGENT_COORDINATOR_DATA` で変えられる |
| `plugins/agent-coordinator/hooks/check_write.py` | スレッドが memory（`~/.claude/projects/<プロジェクト>/memory/`）に Write・Edit・MultiEdit・NotebookEdit で書くのを止める。要点を書き換えるのはコーディネーターだけ。コーディネーターが、memory と `/tmp` のほかに書くのも止める。memory の場所を設定で変えた場合と、Bash で書く場合は止められない |
| `tests/measure_context.py` | 過去の会話の記録から、キャッシュと文脈の実測を出す（読むだけ）。同じスレッドで続けるかの判断（目的と文脈で決め、キャッシュの期限も使う）の費用を、見直すときに使う |
| `plugins/agent-coordinator/hooks/hooks.json` | `SessionStart`、`UserPromptSubmit`、`PreToolUse`（Write 系・Bash・SendMessage など）、`Stop` などにフックを結びつける |
| `plugins/agent-coordinator/hooks/check_git_write.py` | Bash の git・gh の書き込みを役割ごとに止めるフック。コーディネーターは commit・push・ブランチの作成、スレッドは強制の push・既定のブランチへの push・`gh pr merge` |
| `plugins/agent-coordinator/hooks/write_report.py` | スレッドが SendMessage で返す報告を、`$CLAUDE_JOB_DIR/tmp/report.md` に上書きで書くフック |
| `plugins/agent-coordinator/hooks/check_claims.py` | 依頼が届いたときに、担当中の作業を会話に足し、担当の無いスレッドの変更（ファイル ・ git の commit と push ・ アーティファクト）の前に、担当を保存させるフック。一度も保存していない会話では一度だけ止め、保存したことのある会話では、止めずに促す。スレッドを閉じたときに、担当を終える |
| `plugins/agent-coordinator/hooks/check_notices.py` | 作業中に届いた、本文の無いコメントの通知（番号だけの通知）を保存し、コメントを開くまで、1 分以上の間隔で 3 回まで、開くよう知らせるフック。操作は止めない。本文のある通知では知らせない。長い作業の間は、3 分ごとに、新しい通知の確認を促す。途中経過の案内（`progress.py`）も、待機に入る前に渡す |
| `plugins/agent-coordinator/hooks/check_handoff.py` | PC のセッションを始めるとき、ほかのスレッドが担当中の作業を示すフック。全部が依頼文に入るまで止める（3 回まで）。渡す物が無いときは止めない |
| `plugins/agent-coordinator/scripts/stops.py` ・ `tests/test_stops.py` | hook が操作を止めたことのログの保存と、その単体テスト。ファイルを書くツール、公開するページ、シェルのヒアドキュメントの本文は保存しない |
| `plugins/agent-coordinator/hooks/check_pending.py` ・ `check_reply_shape.py` ・ `check_artifact_read.py` | 0.71.0 で外した hook の、何もしないファイル。更新の前に始まった会話が呼んでも、止まらないようにする。その会話が無くなったら、消す |
| `plugins/agent-coordinator/hooks/sweep_on_start.py` | SessionStart のフック。コーディネーターが始まるとき、PR がマージ済みか閉じたスレッドを片づける（`thread.py sweep`。キャッシュが生きているスレッドは残る）。失敗しても開始を止めない |
| `plugins/agent-coordinator/hooks/check_agent_call.py` | コーディネーターが Agent ツールでサブエージェントを呼ぶのを止めるフック |
| `plugins/agent-coordinator/scripts/thread.py` | コーディネーターがスレッドを立てる（`start`：名前の形と重なりの確認、`--worktree`・`--settings`・依頼文の1行目）・再開する（`resume`：sessionId でフラグなし。動いているスレッドは断る）・一覧にする（`list`：状態・プルリクエスト・報告のファイル・最後の動きからの経過・文脈の大きさ・キャッシュが生きているか）・続きの頼み方を決める（`follow`：start・send・resume・new のどれか）・利用者の指摘を受け入れの一覧に足す（`accept`）・マージする（`merge`）・片づける（`end`・`sweep`）コマンド。最上位の `bin/` には置かない（claude.ai が受け付けないため） |
| `plugins/agent-coordinator/hooks/restore_rules.py` | 呼び済みのルールの skill と、ローカルのセッションの役割のルールの skill の今の本文が、最後の compact 以降の会話に無いとき、本文を入れるフック。Claude Projects の会話では、transcript を読めないので、ルールを呼んだかを操作のログで判断する。まだなら呼ぶよう伝え、呼んだ後は、会話が要約されたときと、プラグインの更新で呼んだルールの内容が変わったときに、今の本文を入れる。更新のときは、次の発言のときに 1 回だけ渡し、版の番号だけの変更では渡さない（会話にある内容の印を、操作のログに残して比べる）。ローカルのコーディネーターが背景に移ったか開き直したときは、スレッドの止まった知らせを張り直すよう伝える。入れる本文の `${CLAUDE_PLUGIN_ROOT}` はプラグインのパスに置き換える |
| `tests/test_check_git_write.py` ・ `tests/test_write_report.py` | `check_git_write.py` ・ `write_report.py` の単体テスト |
| `tests/test_check_claims.py` | 担当の保存 ・ 終了 ・ 一覧と、`check_claims.py` の単体テスト |
| `tests/test_check_notices.py` | `check_notices.py` の単体テスト |
| `tests/test_check_handoff.py` | `check_handoff.py` の単体テスト |
| `docs/VERIFY.md` ・ `tests/verify.py` ・ `.github/workflows/verify.yml` | 変更のたびに行う検証の手順、項目と関係するファイルの一覧、GitHub Actions での実行 |
| `tests/test_verify.py` | 項目の一覧と、検証が必要な項目の判定の単体テスト |
| `tests/smoke_events.py` | 発言、ツール、停止、サブエージェント、別の worktree のスレッドの会話が、操作のログに残ることを、実際のモデルで確認する |
| `tests/smoke_rules.py` | ルールと hook を変更した前後で、同じ依頼の結果を並べ、悪くならないことを実際のモデルで確認する（前の版のプラグインのフォルダを渡すと、両方を動かす。項目の名前を渡すと、その項目だけを動かす） |
| `tests/smoke_local.py` | ローカルだけで働く hook（書き込み、git、Agent、報告、片づけ）が、実際の Claude Code の会話で動くことを確認する |
| `tests/smoke_claims.py` | 同じ対象の変更の回避、重ならない作業の開始、担当の一覧を、本物のモデルで確かめる |
| `tests/smoke_notices.py` | 作業中に届いたコメントの確認と返信、内容が分かる通知での作業の継続を、本物のモデルで確かめる |
| `tests/smoke_repeat.py` | 途中で変わった「守ること」と途中経過を繰り返し、毎回同じ結果になることを、実際のモデルで確認する |
| `tests/smoke_handoff.py` | PC への依頼に担当が入ることと、担当が重なる依頼の受け渡しを、本物のモデルで確かめる |
| `tests/talk.py` | 本物のモデルで確かめるテストが使う、会話の起動と、代わりのツール |
| `plugins/agent-coordinator/scripts/pulls.py` ・ `scripts/drivers/projects.py` ・ `tests/test_projects.py` | GitHub の PR を探す ・ 読む ・ マージする（クラウドでは REST）、クラウドのスレッドのドライバー、その単体テスト |
| `tests/test_restore_rules.py` | `restore_rules.py` の単体テスト |
| `tests/test_standards.py` | 「守ること」の変更の保存と、動作中の会話に渡す回数の単体テスト |
| `tests/test_progress.py` | `progress.py` の単体テスト |
| `tests/test_thread.py` | `thread.py` の単体テスト |
| `tests/test_sweep_on_start.py` | `sweep_on_start.py` の単体テスト |
| `tests/test_check_agent_call.py` | `check_agent_call.py` の単体テスト |
| `tests/test_skill_size.py` | skill のファイルが 9000 バイト以下であること、skill がルールの4つだけであること、ルールの4つの見出しの版が `plugin.json` の版と同じであること、agent 定義の「起動時にすること」が skill を呼ぶ1行であること、ローカルのスレッドを `thread.py` で扱うこと、プラグインに最上位の `bin/` が無いこと、コーディネーターがマージと片づけをすること、スレッドが報告のファイルとプルリクエストの説明文に結果を書くこと、結果の渡し方が thread-rules だけにあること、背景に移った後の手順が coordinator-local の拡張にあることのテスト |
| `docs/handover-v0.40.0/` ・ `handover/agent-coordinator-handover.zip` | 作り直すための文書（原則、要件、設計、ファイルごとの仕様、受け入れ基準）。ソースコードは含まない。zip は、`docs/handover-v0.40.0/` と同じ文書を 1 つにまとめた物 |
| `README.md` ・ `docs/USAGE.md` ・ `docs/ARCHITECTURE.md` ・ `docs/images/` | 初めて見る人への紹介、使い方、仕組み、その図。図を中心に短くし、Claude Projects の標準の機能との違いを示す。詳しい説明は、この文書に書く。図は `docs/images/source/index.html` を直し、`node docs/images/source/render.js` で書き出す |
| `.github/workflows/claude-review.yml` ・ `REVIEW.md` | 下書き（Draft）でない PR を、標準の `/code-review` と `REVIEW.md` のルールでレビューし、コメントする。最後のコミットをレビューした記録が無いか、重要な指摘が残っていれば、チェックは失敗する。作業中の PR は下書きにし、修正が終わってから解除する。secret `CLAUDE_CODE_OAUTH_TOKEN`（`claude setup-token` で作る）が要る |

### 定義と描画

Skill 4 つと Agent 2 つは、定義の JSON（`skills/<名前>/skill.json`、`agents/<名前>/agent.json`）がマスターです。`SKILL.md` と `agents/<名前>.md` は、Builder（プラグイン agents-skills-builder）が JSON から描いた物で、手で直しません。直すときは JSON を直し、`check` で構成を確かめ、`render skill` か `render agent` で描き直します。試すケースは、`skills/<名前>/evals/scenarios/` と `agents/<名前>/evals/scenarios/` にあり、Builder の `evaluate` が動かします。

評価ケース（`claude plugin eval`）は使いません。ケースの frontmatter に、実行するエージェントを選ぶ項目が無いためです。

## MCP のツールを変えたとき

`.mcp.json` の `toolListing` は、MCP サーバーのツールの一覧のコピーです。Claude Projects のクラウドのスレッドは、これが無いとツールを出しません（公式の文書に無い欄なので、変わることがあります）。

ツールの名前・説明・引数を変えたら `python3 scripts/sync_tool_listing.py` で書き直し、一緒にコミットします。ずれていると、PR の check が失敗します。

## 更新の届け方

main にマージした内容が、入れてある所に届きます。届けたい変更では、プラグインの版（`plugin.json` と、ルールの Skill の見出しと `skill.json` の版）を上げます。

## テスト

```
python3 -m unittest discover -s tests
```

MCP サーバーは公式の MCP SDK で動くので、MCP のやり取りの試験は SDK のある環境で動きます（無いと飛ばす）。全部を動かすときは、次のようにします。

```
uv run --with 'mcp>=2.4,<3' python -m unittest discover -s tests
```

判断の場面は、各定義の `evals/scenarios/` に置いてあります。`responsibility_ref` は、ルールの判断表の行の番号（0 から）なので、行を足すか消したら、番号も直します。Builder の `evaluate` で動かし、`review acceptance` で採点基準を判定します。
