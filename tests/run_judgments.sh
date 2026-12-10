#!/usr/bin/env bash
# 判断のシナリオを、対応するエージェントとして RUNS 回（既定は3回）ずつ実行し、返信をファイルに書く。
# シナリオの agent が none のときは、エージェントを指定せずに実行し、Skill の呼び出しが分かるように run<番号>.jsonl に書く。
# 使い方: [RUNS=<回数>] tests/run_judgments.sh [出力先のディレクトリ [シナリオの名前...]]（シナリオを省くと全部）
# 判定: 出力先の <シナリオ>/run<番号>.txt（agent が none のシナリオは run<番号>.jsonl）を、tests/judgments/<シナリオ>/grader.md の基準で読んで判定する。
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
out="${1:-$root/tests/judgments-results/$(date +%Y%m%d-%H%M%S)}"
runs="${RUNS:-3}"
shift || true
names=("$@")
if [ ${#names[@]} -eq 0 ]; then
  for dir in "$root"/tests/judgments/*/; do names+=("$(basename "$dir")"); done
fi
for name in "${names[@]}"; do
  dir="$root/tests/judgments/$name/"
  if [ ! -d "$dir" ]; then echo "シナリオ $name がありません。tests/judgments の下の名前を渡してください" >&2; exit 1; fi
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
