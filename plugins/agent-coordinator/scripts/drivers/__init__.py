"""スレッドを動かすコーディングエージェントごとの違いを、1 つずつのファイル（ドライバー）に持つ。

thread.py は、どのドライバーも同じ形で呼ぶ。ドライバーが持つ物：
- NAME：スレッドの置き場所の名前（行の tool に入る）。
- rows(root)：このリポジトリのスレッドの行。name ・ sessionId ・ id ・ state（working か、止まった状態）・ startedAt ・ tool ・ tree（スレッドの worktree。無ければ None）を持つ。
- start(root, name, agent, model, body)：(sessionId, None) か (None, 理由)。
- resume(root, row, body)：None か理由。
- follow(row)：(続きの頼み方の語, 理由)。
- report(root, row)：報告のファイルの場所か None。
- activity(row)：(最後の動きの時刻, 文脈の大きさ, キャッシュの有効時間) か None。
- usage(row)：スレッドが使ったトークンの累積（input_tokens ・ cache_read_tokens ・ cache_write_tokens ・ output_tokens）。置き場所が自分で記録するとき、または読めないときは None。
- end(root, row)：None か理由。
行の pr（url ・ state）は、置き場所が PR を知っているときだけ持つ。無ければ、thread.py がブランチから探す。
"""
import pathlib, subprocess

PLUGIN = pathlib.Path(__file__).resolve().parents[2]


def common_dir(root):
    """git の共通のフォルダ（worktree からでも同じ場所。リポジトリには入らない）。"""
    r = subprocess.run(["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return pathlib.Path(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else pathlib.Path(root) / ".git"


from . import claude, codex, codex_cloud, projects  # noqa: E402（上の PLUGIN と common_dir を、ドライバーが使う）

DRIVERS = {module.NAME: module for module in (claude, codex, codex_cloud, projects)}
