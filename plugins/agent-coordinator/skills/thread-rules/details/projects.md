# マージするとき、PC のログを保存するとき（Claude Projects）

## マージ

ツール `merge` に、次の値を渡す。

- `name`：PR のブランチの `claude/` から後ろ
- `approved`：true

## PC のログ

PC のツール `export`（名前が `mcp__remote-devices__` で始まる）に、次の値を渡し、残りが 0 件になるまで呼ぶ。

- `project`：プロジェクトの id
- `after`：ツール `events` の最後に出る、回収済みの番号（無ければ 0）
