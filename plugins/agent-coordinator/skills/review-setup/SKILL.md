---
name: review-setup
description: 利用者が、リポジトリに PR の自動レビュー（PR を開いたときと push したときに、GitHub Actions で Claude がレビューする仕組み）を入れたいと頼んだときに使う。それ以外では使わない。
---

# PR の自動レビューを入れる手順

| 手順 | すること |
|---|---|
| 1 置く | この skill のフォルダにある `claude-review.yml` を、対象のリポジトリの `.github/workflows/claude-review.yml` に、中身を変えずに置く。同じパスに中身の違うファイルがあれば、上書きせずに、違いを返信に書いて、利用者に、どう扱うかを聞く |
| 2 PR にする | ブランチを切って、置いたファイルを PR にする。main（既定のブランチ）には push しない |
| 3 返信に書く（利用者がすること） | 下の 3 つを、この順に書く |
| 4 返信に書く（知らせること） | 下の 3 つの知らせを書く |

## 手順 3：利用者がすること

1. Claude の GitHub App（https://github.com/apps/claude）が、このリポジトリに入っているか確かめる。https://github.com/settings/installations の Claude の Configure で、Repository access が All repositories か、このリポジトリを含む設定になっているか確かめる。
2. secret を置く。手元で `claude setup-token` を実行する。別の端末で、次を打つ。

```
tr -d '\r\n ' | gh secret set CLAUDE_CODE_OAUTH_TOKEN -R <owner>/<repo>
```

トークンを貼り付けて Enter を押し、Ctrl+D を押す。トークンをコピーすると、端末の折り返しで改行が入ることがあり、改行が入ったトークンは使えない。上のコマンドは改行を取り除く。Claude Code の `!` からは入力できないので、別の端末で打つ。

3. 手順 2 の PR をマージする。

## 手順 4：知らせること

| 知らせること | 理由 |
|---|---|
| このワークフローを足す PR 自身では、レビューは動かない。この PR をマージした後に開いた PR から動く | GitHub Actions は、既定のブランチにあるワークフローと同じ中身のときだけ動く |
| レビューは Pro・Max のサブスクリプションの使用量で動く。1 回あたり約 0.6 ドル相当（実測） | トークンは `claude setup-token` で作った、サブスクリプションのもの |
| 公式のプラグイン code-review は、Claude がすでにコメントした PR と、レビューの要らない PR（自動の PR、明らかに正しい小さな変更）を飛ばす | 飛ばされた PR にコメントが付かないのは、故障ではない |
