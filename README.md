<p align="center">
  <img src="docs/images/hero.png" width="640" alt="あなたが依頼すると、コーディネーターが目的ごとに分けてスレッドに渡し、スレッドが作業、検証、PRの作成まで進めて、結果を返す">
</p>

<p align="center">
  Claude Projects と Claude Code で、任せた作業を毎回同じように進めるための、薄いプラグインです。
</p>

<p align="center">
  <a href="#始める"><b>始める</b></a> ・ <a href="docs/USAGE.md">使い方</a> ・ <a href="docs/ARCHITECTURE.md">仕組みと構成</a>
</p>

## Claude Projects との違い

分担や並行作業は、Claude Projects の機能をそのまま使います。このプラグインは、指示だけでは毎回守られるとは限らない部分を、仕組みで補います。

<p align="center">
  <img src="docs/images/why.png" width="640" alt="Claude Projects ができること：スレッドへの分担、並行作業、PRの作成と修正、指示とメモリ、一覧の表示。agent-coordinator が足すこと：会話の要約後のルールの入れ直し、重なる作業の照合、守ることの整理、PCの作業への受け渡し、操作のログの保存、作業に合うAgentとSkillの使用、ローカルでの同じ運用">
</p>

- **あなた**は、同じ説明を繰り返さず、判断に集中できます。
- **AI**は、必要な情報を持って作業を始め、進め方は自分で決められます。

## 依頼から完了まで

<p align="center">
  <img src="docs/images/flow.png" width="640" alt="1 依頼する。2 分担する。3 並行して進める。4 承認してマージ">
</p>

## 始める

**Claude Projects（クラウド）**

[プラグインの設定](https://claude.ai/customize/plugins)で、マーケットプレイス `daidaiiro-519/agent-coordinator` を追加し、`agent-coordinator` を入れます。あとは、プロジェクトで依頼するだけです。

**Claude Code（ローカル）**

[uv](https://docs.astral.sh/uv/)、Python 3.11以上、[GitHub CLI](https://cli.github.com/)（`gh`）を使います。プラグインを入れます。

```
/plugin marketplace add daidaiiro-519/agent-coordinator
/plugin install agent-coordinator@agent-coordinator
```

コーディネーターを使うリポジトリの `.claude/settings.local.json` に、次を1回だけ書きます。自分のPCだけで使う設定なので、コミットしません。`<一覧の名前>` は、スレッドと共有するタスク一覧の名前です。

```json
{
  "env": {
    "AGENT_COORDINATOR_ROLE": "coordinator",
    "CLAUDE_CODE_TASK_LIST_ID": "<一覧の名前>",
    "CLAUDE_CODE_ENABLE_TODO_TOOLS": "1"
  }
}
```

あとは、そのリポジトリで `claude` を起動して、依頼するだけです。

普通の Claude として使う方法と、1つのリポジトリだけで使う設定は[使い方](docs/USAGE.md)にあります。

## 責務の範囲

<p align="center">
  <img src="docs/images/scope.png" width="640" alt="受け持つこと：依頼の振り分け、担当と重複の確認、守ることの整理、承認後のマージ、操作のログと発言の保存と取り出し。受け持たないこと：何を作るかの決定、成果物の受け入れ、設計とデザイン、開発と検証の方法、保存したデータの分析と活用">
</p>

## ライセンス

[MIT](LICENSE)
