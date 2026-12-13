#!/usr/bin/env bash
# 記録の実機の確認（単体試験とは別。必要なときに手で走らせる）。
# このリポジトリの中で、前景（-p）と背景（--bg --worktree）のセッションを 1 本ずつ走らせ、events.db に行が入るかを見る。
# 使い捨ての worktree とセッションは、最後に片づける。haiku を使う。
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
plugin="$root/plugins/agent-coordinator"
cd "$root"
echo "== 前景"
claude -p --model haiku --plugin-dir "$plugin" "Bash で echo ok を実行して、ok とだけ答えて" --allowedTools Bash </dev/null | tail -1
echo "== 背景 + worktree"
claude --bg --plugin-dir "$plugin" --model haiku -n smoke-events --worktree smoke-events \
  --settings '{"env":{"AGENT_COORDINATOR_ROLE":"thread"}}' "Bash で echo ok を実行して、ok とだけ答えて" | tail -1
for _ in $(seq 1 30); do
  sleep 4
  working=$(claude agents --json --all | python3 -c "import json,sys;print(sum(1 for x in json.load(sys.stdin) if x.get('name')=='smoke-events' and x.get('state')=='working'))")
  [ "$working" = 0 ] && break
done
echo "== サブエージェントと失敗したツール（前景）"
claude -p "Agent ツール（subagent_type は general-purpose）で、サブエージェントに「ok とだけ答えて」と頼み、続けて Read ツールで存在しないファイル /nonexistent/zzz.txt を読んで（失敗してよい）。終わったら done と答えて。" \
  --model haiku --plugin-dir "$plugin" --allowedTools "Agent,Read" </dev/null | tail -1
python3 "$plugin/scripts/thread.py" events 12
id=$(claude agents --json --all | python3 -c "import json,sys;print(next((x['id'] for x in json.load(sys.stdin) if x.get('name')=='smoke-events'),''))")
if [ -n "$id" ]; then claude stop "$id" >/dev/null 2>&1 || true; claude rm "$id" | tail -1; fi
echo "期待：サブエージェントの停止（subagent_stop）の行と、失敗した Read（成功の欄が NG）の行も入る"
echo "期待：前景と背景の両方で prompt・tool(Bash)・stop の行が入り、背景の role は thread、stop の行にモデルと文脈の大きさが入る"
