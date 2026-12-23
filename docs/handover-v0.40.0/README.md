# agent-coordinator を作り直すための文書（版 0.40.0）

この文書だけを受け取れば、`agent-coordinator` と全く同じ物（同じふるまい、同じ文、同じ試験の結果）を作れるように、原則・要件・設計と、全ファイルの作り方を書いた物です。**ソースコードは含みません。** 処理は手順の文で、設定や値は表で書いています。

## 何を作るのか

コーディングエージェント（Claude Code、Codex）と Claude Projects で動くプラグインです。利用者の窓口になる「コーディネーター」と、1 つの目的を受け持つ「スレッド」の、2 つの役割を作ります。

- コーディネーターは窓口に徹し、作業の依頼を目的ごとにスレッドへ渡す。質問には記録から答え、結果は PR で受け取って確かめ、マージする。
- スレッドは、自分の worktree で作業し、作業ブランチに push して PR を開き、結果を PR の説明文に書く。
- 守らせたい約束（窓口が自分で書かない、承認の無いマージをしない、など）は、文章だけに頼らず、hook とコマンドで守らせる。

## 対象の版

| 項目 | 内容 |
|---|---|
| 元のリポジトリ | `daidaiiro-519/agent-coordinator`（公開。既定のブランチは `main`） |
| 対象の版 | プラグインの版 0.40.0（main のコミット `01c5db1`、2026-12-22） |
| 文書を書いた日 | 2026-12-23 |
| 元の試験の状態 | 単体試験 314 件が全部通る（この文書を書くときに走らせて確かめた） |
| 評価シナリオ | 53 件 |
| 作り直しの試し | この文書だけを読んで、Python のファイル、決まりの本文、評価シナリオ、承認画面の値などを作り、元の試験 314 件を当てた。313 件が一度で通り、残る 1 件は、原因だった文（[04_承認画面.md](04_承認画面.md) の `autoescape`）を直して通った。そのとき見つかった書き足りない所も、足してある。試験のファイル、設定、ワークフロー、承認画面のテンプレートは、試しでは元の物を使った |

## 読む順

| 順 | 文書 | 中身 |
|---|---|---|
| 1 | [00_原則.md](00_原則.md) | 設計と運用の原則。何を大事にし、何をしないか、その理由 |
| 2 | [01_要件.md](01_要件.md) | 目的、利用者、機能の要件、制約、非機能の要件 |
| 3 | [02_アーキテクチャ.md](02_アーキテクチャ.md) | 全体の構成、部品、置き場所（Claude Code・Codex・Codex のクラウド・Claude Projects）ごとの違い、主な流れ |
| 4 | [11_実装手順.md](11_実装手順.md) | 作る順、作り終えたことの確かめ、つまずきやすい点、元のリポジトリの食い違い |
| 5 | [08_データ仕様.md](08_データ仕様.md) | リポジトリの配置、設定ファイル、環境変数、外から受け取る形、状態のファイル |
| 6 | [03_エージェントと決まり.md](03_エージェントと決まり.md) | Skill 6 本と Agent 2 本の定義の形、分け方、大きさの上限、直し方 |
| 7 | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) | Skill と Agent の本文の全文 |
| 8 | [05_フック.md](05_フック.md) | hook の登録と、hook の道具 9 つと共通の部分 2 つ（`role.py`・`utf8.py`）の仕様 |
| 9 | [07_記録と費用.md](07_記録と費用.md) | 記録のデータベース、記録の要約、受け入れの一覧、費用の集計 |
| 10 | [13_ドライバー.md](13_ドライバー.md) | コーディングエージェントごとの違いを受け持つ部分（Claude Code・Codex・Codex のクラウド） |
| 11 | [06_スレッドのコマンド.md](06_スレッドのコマンド.md) | スレッドを立てる・再開する・一覧にする・マージする・片づけるコマンド |
| 12 | [14_MCPサーバー.md](14_MCPサーバー.md) | スレッドのコマンドを道具として出す MCP サーバー |
| 13 | [04_承認画面.md](04_承認画面.md) | 承認画面の道具、テンプレートの作り、スタイル |
| 14 | [17_承認画面の値.md](17_承認画面の値.md) | 承認画面のスキーマ、色と書体、見本の入力の値 |
| 15 | [09_自動レビュー.md](09_自動レビュー.md) | PR の自動レビューのワークフロー |
| 16 | [18_READMEの本文.md](18_READMEの本文.md) | リポジトリの README.md の全文 |
| 17 | [10_受け入れ基準.md](10_受け入れ基準.md) | 合格の基準、試験の走らせ方と共通の作り、評価、実機の確かめの道具 |
| 18 | [19_フックと定義の単体試験.md](19_フックと定義の単体試験.md) | 単体試験の全件（hook、役割、定義、承認画面） |
| 19 | [20_コマンドと記録の単体試験.md](20_コマンドと記録の単体試験.md) | 単体試験の全件（スレッドのコマンド、ドライバー、記録、MCP サーバー） |
| 20 | [16_評価シナリオ.md](16_評価シナリオ.md) | 評価シナリオ 53 件の全文 |
| 21 | [12_設計判断と経緯.md](12_設計判断と経緯.md) | 設計判断とその理由、捨てた案、版ごとの経緯 |

## リポジトリのファイルと、読む文書の対応

リポジトリの全ファイルが、どれかの文書に載っています。`<プラグイン>` は `plugins/agent-coordinator` です。

| ファイル | 読む文書 |
|---|---|
| `.claude-plugin/marketplace.json` | [08_データ仕様.md](08_データ仕様.md) |
| `.github/workflows/claude-review.yml` | [09_自動レビュー.md](09_自動レビュー.md) |
| `.gitignore` | [08_データ仕様.md](08_データ仕様.md) |
| `README.md` | [18_READMEの本文.md](18_READMEの本文.md) |
| `handover/agent-coordinator-handover.zip` | この文書一式を入れた zip（受け取った zip をそのまま置く） |
| `docs/handover-v0.40.0/` | この文書一式（zip を開いた物をそのまま置く） |
| `<プラグイン>/.claude-plugin/plugin.json` | [08_データ仕様.md](08_データ仕様.md) |
| `<プラグイン>/.mcp.json` | [08_データ仕様.md](08_データ仕様.md) |
| `<プラグイン>/agents/coordinator.md` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/agents/coordinator/agent.json` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/agents/thread.md` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/agents/thread/agent.json` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/hooks/check_agent_call.py` | [05_フック.md](05_フック.md) |
| `<プラグイン>/hooks/check_artifact_read.py` | [05_フック.md](05_フック.md) |
| `<プラグイン>/hooks/check_git_write.py` | [05_フック.md](05_フック.md) |
| `<プラグイン>/hooks/check_reply_shape.py` | [05_フック.md](05_フック.md) |
| `<プラグイン>/hooks/check_write.py` | [05_フック.md](05_フック.md) |
| `<プラグイン>/hooks/hooks.json` | [05_フック.md](05_フック.md) |
| `<プラグイン>/hooks/record_event.py` | [05_フック.md](05_フック.md) |
| `<プラグイン>/hooks/restore_rules.py` | [05_フック.md](05_フック.md) |
| `<プラグイン>/hooks/role.py` | [05_フック.md](05_フック.md) |
| `<プラグイン>/hooks/sweep_on_start.py` | [05_フック.md](05_フック.md) |
| `<プラグイン>/hooks/utf8.py` | [05_フック.md](05_フック.md) |
| `<プラグイン>/hooks/write_report.py` | [05_フック.md](05_フック.md) |
| `<プラグイン>/mcp.json` | [08_データ仕様.md](08_データ仕様.md) |
| `<プラグイン>/plugin.json` | [08_データ仕様.md](08_データ仕様.md) |
| `<プラグイン>/scripts/drivers/__init__.py` | [13_ドライバー.md](13_ドライバー.md) |
| `<プラグイン>/scripts/drivers/claude.py` | [13_ドライバー.md](13_ドライバー.md) |
| `<プラグイン>/scripts/drivers/codex.py` | [13_ドライバー.md](13_ドライバー.md) |
| `<プラグイン>/scripts/drivers/codex_cloud.py` | [13_ドライバー.md](13_ドライバー.md) |
| `<プラグイン>/scripts/events.py` | [07_記録と費用.md](07_記録と費用.md) |
| `<プラグイン>/scripts/mcp.py` | [14_MCPサーバー.md](14_MCPサーバー.md) |
| `<プラグイン>/scripts/thread.py` | [06_スレッドのコマンド.md](06_スレッドのコマンド.md) |
| `<プラグイン>/skills/approval-screen/SKILL.md` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/approval-screen/assets/templates/output/_phrases.j2` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/assets/templates/output/approval-screen.html.j2` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/assets/tokens.json` | [17_承認画面の値.md](17_承認画面の値.md) |
| `<プラグイン>/skills/approval-screen/example/pr53.json` | [17_承認画面の値.md](17_承認画面の値.md) |
| `<プラグイン>/skills/approval-screen/schemas/output/approval-screen.schema.json` | [17_承認画面の値.md](17_承認画面の値.md) |
| `<プラグイン>/skills/approval-screen/scripts/cli.py` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/scripts/json_schema_library/__init__.py` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/scripts/mcp.py` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/scripts/skill_outputs/__init__.py` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/scripts/skill_outputs/definition/__init__.py` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/scripts/skill_outputs/definition/escaping.py` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/scripts/skill_outputs/definition/tokens.py` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/scripts/skill_outputs/entries/__init__.py` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/scripts/skill_outputs/entries/cli.py` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/scripts/skill_outputs/entries/interface.py` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/scripts/skill_outputs/entries/mcp_server.py` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/scripts/skill_outputs/entries/skill_tools.py` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/scripts/skill_outputs/usecases/__init__.py` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/scripts/skill_outputs/usecases/check.py` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/scripts/skill_outputs/usecases/declaration.py` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/scripts/skill_outputs/usecases/errors.py` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/scripts/skill_outputs/usecases/render.py` | [04_承認画面.md](04_承認画面.md) |
| `<プラグイン>/skills/approval-screen/skill.json` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/coordinator-codex/SKILL.md` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/coordinator-codex/skill.json` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/coordinator-local/SKILL.md` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/coordinator-local/skill.json` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/coordinator-projects/SKILL.md` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/coordinator-projects/skill.json` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/coordinator-rules/SKILL.md` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/coordinator-rules/details/key-points.md` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/coordinator-rules/details/model.md` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/coordinator-rules/details/plan.md` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/coordinator-rules/skill.json` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/thread-rules/SKILL.md` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/thread-rules/details/finish.md` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/thread-rules/details/pr-body.md` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/thread-rules/details/promises.md` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/thread-rules/details/reply.md` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `<プラグイン>/skills/thread-rules/skill.json` | [15_決まりと手順の本文.md](15_決まりと手順の本文.md) |
| `tests/fixtures/approval-sample-v2.html` | [04_承認画面.md](04_承認画面.md) |
| `tests/fixtures/transcript.jsonl` | [10_受け入れ基準.md](10_受け入れ基準.md) |
| `tests/measure_context.py` | [10_受け入れ基準.md](10_受け入れ基準.md) |
| `tests/smoke_events.sh` | [10_受け入れ基準.md](10_受け入れ基準.md) |
| `tests/test_approval_screen.py` | [19_フックと定義の単体試験.md](19_フックと定義の単体試験.md) |
| `tests/test_check_agent_call.py` | [19_フックと定義の単体試験.md](19_フックと定義の単体試験.md) |
| `tests/test_check_artifact_read.py` | [19_フックと定義の単体試験.md](19_フックと定義の単体試験.md) |
| `tests/test_check_git_write.py` | [19_フックと定義の単体試験.md](19_フックと定義の単体試験.md) |
| `tests/test_check_reply_shape.py` | [19_フックと定義の単体試験.md](19_フックと定義の単体試験.md) |
| `tests/test_check_write.py` | [19_フックと定義の単体試験.md](19_フックと定義の単体試験.md) |
| `tests/test_drivers.py` | [20_コマンドと記録の単体試験.md](20_コマンドと記録の単体試験.md) |
| `tests/test_events.py` | [20_コマンドと記録の単体試験.md](20_コマンドと記録の単体試験.md) |
| `tests/test_mcp.py` | [20_コマンドと記録の単体試験.md](20_コマンドと記録の単体試験.md) |
| `tests/test_restore_rules.py` | [19_フックと定義の単体試験.md](19_フックと定義の単体試験.md) |
| `tests/test_role.py` | [19_フックと定義の単体試験.md](19_フックと定義の単体試験.md) |
| `tests/test_skill_size.py` | [19_フックと定義の単体試験.md](19_フックと定義の単体試験.md) |
| `tests/test_sweep_on_start.py` | [19_フックと定義の単体試験.md](19_フックと定義の単体試験.md) |
| `tests/test_thread.py` | [20_コマンドと記録の単体試験.md](20_コマンドと記録の単体試験.md) |
| `tests/test_utf8_io.py` | [19_フックと定義の単体試験.md](19_フックと定義の単体試験.md) |
| `tests/test_write_report.py` | [19_フックと定義の単体試験.md](19_フックと定義の単体試験.md) |
| `<プラグイン>/agents/coordinator/evals/scenarios/<id>.json`（31 件） | [16_評価シナリオ.md](16_評価シナリオ.md) |
| `<プラグイン>/agents/thread/evals/scenarios/<id>.json`（16 件） | [16_評価シナリオ.md](16_評価シナリオ.md) |
| `<プラグイン>/skills/approval-screen/evals/scenarios/<id>.json`（1 件） | [16_評価シナリオ.md](16_評価シナリオ.md) |
| `<プラグイン>/skills/coordinator-local/evals/scenarios/<id>.json`（1 件） | [16_評価シナリオ.md](16_評価シナリオ.md) |
| `<プラグイン>/skills/coordinator-projects/evals/scenarios/<id>.json`（1 件） | [16_評価シナリオ.md](16_評価シナリオ.md) |
| `<プラグイン>/skills/coordinator-rules/evals/scenarios/<id>.json`（2 件） | [16_評価シナリオ.md](16_評価シナリオ.md) |
| `<プラグイン>/skills/thread-rules/evals/scenarios/<id>.json`（1 件） | [16_評価シナリオ.md](16_評価シナリオ.md) |

## この文書の決まり

- **ソースコードを含みません。** Python、シェルスクリプト、SQL、テンプレート、HTML、CSS、JSON、YAML の本文は載せていません。処理は手順の文、データと設定は表です。
- **文章そのものが成果物のファイルは、原文のまま写しています。** モデルが読む決まりの本文、評価シナリオ、README、承認画面の見出しと値、画面やコマンドに出る固定の文です。言い換えるとふるまいが変わるので、1 字も変えないでください。
- 関数・引数・キー・環境変数の名前は、試験が名前で呼ぶので、書いてあるとおりにします。
- 説明の文（docstring）とコメントは載せていません。自由に書いてかまいません。出力に出る物は `thread.py` のモジュールの説明の文だけで、その文は [06_スレッドのコマンド.md](06_スレッドのコマンド.md) にあります。
- `<名前>` のように山かっこで囲んだ所は、実際の値に置き換わる所です。
- ほかの文書を指すときは、リンクで示しています。同じことが 2 か所にあるように見えて食い違うときは、「読む文書の対応」の表の文書を正とします。
