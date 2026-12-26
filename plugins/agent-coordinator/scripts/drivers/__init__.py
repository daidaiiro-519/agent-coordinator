"""スレッドを動かすコーディングエージェントごとの違いを、1 つずつのファイル（ドライバー）に持つ。

thread.py は、どのドライバーも同じ形で呼ぶ。ドライバーが持つ物：
- NAME：スレッドの実行環境の名前（行の tool に入る）。
- rows(root)：このリポジトリのスレッドの行。name ・ sessionId ・ id ・ state（working か、止まった状態）・ startedAt ・ tool ・ tree（スレッドの worktree。無ければ None）を持つ。
- start(root, name, agent, model, body)：(sessionId, None) か (None, 理由)。
- resume(root, row, body)：None か理由。
- follow(row)：(続きの頼み方の語, 理由)。
- report(root, row)：報告のファイルの場所か None。
- activity(row)：(最後の動きの時刻, 文脈の大きさ, キャッシュの有効時間) か None。
- usage(row)：スレッドが使ったトークンの累積（input_tokens ・ cache_read_tokens ・ cache_write_tokens ・ output_tokens）。実行環境が自分で記録するとき、または読めないときは None。
- end(root, row)：None か理由。
行の pr（url ・ state）は、実行環境が PR を知っているときだけ持つ。無ければ、thread.py がブランチから探す。
"""
import os, pathlib, subprocess

PLUGIN = pathlib.Path(__file__).resolve().parents[2]


def common_dir(root):
    """git の共通のフォルダ（worktree からでも同じ場所。リポジトリには入らない）。"""
    r = subprocess.run(["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return pathlib.Path(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else pathlib.Path(root) / ".git"


def alive(pid):
    """プロセスが動いているか。Windows の os.kill(pid, 0) は、確認ではなく Ctrl+C の送信になるので、使わない。"""
    if not pid:
        return False
    if os.name == "nt":
        return alive_on_windows(pid)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:  # 終わって、まだ回収されていないプロセスは、動いていない
        return pathlib.Path(f"/proc/{pid}/stat").read_text().split(") ")[-1][:1] != "Z"
    except OSError:
        return True


def alive_on_windows(pid):
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes, kernel.OpenProcess.restype = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD), wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes, kernel.WaitForSingleObject.restype = (wintypes.HANDLE, wintypes.DWORD), wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        return ctypes.get_last_error() == 5  # 権限が無いだけなら、プロセスはある
    try:
        return kernel.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT：まだ終わっていない
    finally:
        kernel.CloseHandle(handle)


def stop(pid):
    """start_new_session で起動したプロセスを、子のプロセスごと止める。"""
    if os.name == "nt":  # os.killpg が無い
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        return
    try:
        os.killpg(pid, 15)
    except OSError:
        pass


from . import claude, codex, codex_cloud, projects  # noqa: E402（上の物を、ドライバーが使う）

DRIVERS = {module.NAME: module for module in (claude, codex, codex_cloud, projects)}
