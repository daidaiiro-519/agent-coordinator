#!/usr/bin/env bash
# 判断のシナリオを、対応するエージェントとして RUNS 回（既定 3 回）ずつ実行し、返信をファイルに書く。
# シナリオの agent が none のときは、エージェントを指定せずに実行し、Skill の呼び出しが分かるように run<番号>.jsonl に書く。
# 使い方: [RUNS=<回数>] tests/run_judgments.sh [出力先のディレクトリ] [シナリオの名前...]（名前を書かなければ全部）
# 判定: 出力先の <シナリオ>/run<番号>.txt（agent が none のシナリオは run<番号>.jsonl）を、tests/judgments/<シナリオ>/grader.md の基準で読んで判定する。
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
out="${1:-$root/tests/judgments-results/$(date +%Y%m%d-%H%M%S)}"
shift || true
runs="${RUNS:-3}"
if [ "$#" -gt 0 ]; then
  dirs=()
  for name in "$@"; do
    [ -d "$root/tests/judgments/$name" ] || { echo "シナリオ $name がありません。tests/judgments/ の名前を書いてください。" >&2; exit 1; }
    dirs+=("$root/tests/judgments/$name/")
  done
else
  dirs=("$root"/tests/judgments/*/)
fi
for dir in "${dirs[@]}"; do
  name="$(basename "$dir")"
  agent="$(cat "$dir/agent")"
  mkdir -p "$out/$name"
  for i in $(seq 1 "$runs"); do
    if [ "$agent" = "none" ]; then
      claude -p --plugin-dir "$root/plugins/agent-coordinator" \
        "$(cat "$dir/prompt.md")" \
        --allowedTools Skill --output-format stream-json --verbose > "$out/$name/run$i.jsonl"
    else
      claude -p --plugin-dir "$root/plugins/agent-coordinator" \
        --agent "agent-coordinator:$agent" \
        "$(cat "$dir/prompt.md")" --allowedTools Skill > "$out/$name/run$i.txt"
    fi
  done
  echo "$name: $runs 回の返信を $out/$name に書いた。基準は $dir/grader.md"
done
