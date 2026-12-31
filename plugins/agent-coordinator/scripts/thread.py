#!/usr/bin/env python3
"""コーディネーターのスレッドを立てる・再開する・一覧にする・片づける。

スレッドを動かすコーディングエージェントごとの違い（立て方 ・ 一覧 ・ 続き ・ 片づけ）は、drivers/ のドライバーが持つ。このファイルは、どのドライバーも同じ形で呼ぶ。
スレッドの実行環境：環境変数 AGENT_COORDINATOR_TOOL（claude ・ projects）で決める。無ければ、Claude Projects のクラウドの中なら projects、それ以外は claude。
- claude：Claude Code の背景のセッション。.claude/worktrees/<名前>（ブランチ worktree-<名前>）で動く。
- projects：Claude Projects のクラウドのスレッド。渡された PR を見る ・ マージするだけで、立てる ・ 続き ・ 片づけは、プロジェクトのスレッドのツールで行う。

thread.py help    コマンドと引数の一覧を出す
thread.py start <名前> <Agent> <モデル> <依頼文>    Agent とモデルは、選ばなければ default
thread.py resume <名前> <続きの依頼>
thread.py follow <名前>    続きの頼み方を 1 行で出す（先頭の語、タブ、理由）。語は start（その名前のスレッドが無い）・send（キャッシュが有効で動いている）・resume（キャッシュが有効で止まっている）・new（キャッシュが無い。前の会話を使う作業なら同じスレッドに頼み、使わない作業なら、別の名前で新しく start し、前のスレッドの PR と報告の場所を依頼文に書く）。
thread.py list    名前・状態・sessionId・PR・報告のファイル・最後の動きからの経過・文脈の大きさ・キャッシュが生きているか
thread.py wait <名前> [<秒>]    スレッドの状態が working でなくなるまで 5 秒おきに見て、変わったら「<名前> <状態>」を 1 行出して終わる（スレッドの一覧を見るだけで、モデルは呼ばない）。<秒> を渡すと、その秒数を過ぎても working なら「<名前> working」を出して終わる。
    状態は done（終わった）・blocked（承認などで止まった）・stopped・failed など。一覧に出なくなったときは「<名前> 見つからない」。
    立てた直後に Monitor（timeout_ms は 1800000）で張る。Monitor が時間で切れて、出力が無かったときは、張り直す。スレッドに次の作業を頼んだ後も、張り直す。
thread.py end <名前>
thread.py accept <名前> <指摘>    利用者の指摘を受け入れの一覧に足し、一覧の全部を出す
thread.py accept <名前> --done <番号>    その番号の指摘を確認済みにし、一覧の全部を出す
thread.py merge <名前> [--approved <コミット>]    承認 ・ 食い違い ・ チェックを確かめてマージし、git pull --ff-only をする。--approved は、利用者が結果を承認した後に、承認を求めたときの PR の最新のコミットを渡す（その後に変更があれば、マージしない）
thread.py events [件数] [--kind <種類>] [--thread <スレッド>] [--text <語>] [--failed] [--after <番号>]    条件に合うログの行を、日時 ・ スレッド ・ 番号を付けて、古い順で出す（既定は新しい方から 30）。--after は、その行の後の、同じ会話の行
thread.py claims    担当中の作業を、スレッド ・ 対象 ・ 開始日時を付けて、始めた順で出す（終えた作業は含まない）。Claude Projects では、回答の無い確認のカードも出す
thread.py claim <対象> <内容>    この会話が担当する作業を保存し、ほかのスレッドが担当中の作業を出す
thread.py claim --end [<番号>]    この会話の担当を終える（番号を渡せば、その 1 件）
thread.py export <プロジェクトの id> [<番号>]    PC で、そのプロジェクトのスレッドの記録を、ライブラリに保存するための文にして出す（番号より後の分）
thread.py sweep    PR が MERGED か CLOSED のスレッドを片づける（変更の残る worktree は残して知らせる）
"""
import datetime, os, pathlib, re, subprocess, sys, time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import events
import pulls
from drivers import DRIVERS
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "hooks"))

PLUGIN = pathlib.Path(__file__).resolve().parent.parent


def tool():
    """スレッドの実行環境（ドライバーの名前）。環境変数 AGENT_COORDINATOR_TOOL で決める。無ければ、Claude Projects のクラウドの中なら projects、それ以外は claude。"""
    chosen = os.environ.get("AGENT_COORDINATOR_TOOL", "")
    if chosen in DRIVERS:
        return chosen
    return "projects" if pulls.cloud() else "claude"


NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def usage():
    """コマンドと引数の一覧（この文書の、コマンドの行から後ろ）。"""
    return __doc__[__doc__.index("thread.py help"):].strip()


def fail(msg):
    print(msg, file=sys.stderr)
    sys.exit(1)


def repo():
    r = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        fail("git のリポジトリの中で実行してください（コーディネーターを起動したリポジトリの直下）。")
    return pathlib.Path(r.stdout.strip())


def log(root, kind, thread, summary, **extra):
    """スレッドの操作を記録する。記録の失敗は、操作を止めない。"""
    try:
        events.record_here(repo=events.repo_root(root), kind=kind, thread=thread, role="coordinator", summary=summary, **extra)
    except Exception:
        pass


def export(project, after=0):
    if pulls.cloud():
        fail("export は、PC のツールで行う（クラウドのログは、もうライブラリにある）")
    text, sent, left, last = events.export(events.db_path(), project, after)
    if not sent:
        print("このプロジェクトのスレッドのログは、PC に無い")
        return
    print(f"PC のログ {sent} 件。残り {left} 件" + (f"（続けて、after に {last} を渡して export を呼ぶ）" if left else ""))
    print(text)


def show_claims():
    found, unread = events.claims(events.db_path(), events.repo_root(os.getcwd()), events.session_id())
    print(f"担当中の作業 {len(found)} 件")
    for c in found:
        print(f"- {events.claim_line(c)}、番号 {c['key']}{'（この会話）' if c['mine'] else ''}")
    waiting = events.cards(events.db_path(), events.session_id())
    if waiting:
        print(f"\n回答の無いカード {len(waiting)} 件")
        for c in waiting:
            print(f"- {events.card_line(c)}")
    if unread:
        print(f"読めなかったログ：{'、'.join(unread)}")


KINDS = {
    "tool": "操作", "said": "利用者の発言", "hook_stop": "hook が止めた操作（ツールの欄は hook の名前）", "stop": "応答の終わり（トークンの累積）", "usage": "クラウドのスレッドのトークンの累積",
    "prompt": "届いた知らせ", "claim": "担当の開始", "claim_end": "担当の終了", "compact": "会話の要約", "thread_start": "ローカルのスレッドの開始", "thread_merge": "マージ", "accept": "受け入れの指摘",
}
OPTIONS = ("kind", "thread", "text", "after")


def show_events(a):
    """ログの行を、条件で取り出す。集計はしない。"""
    given, count = {}, 30
    while a:
        if a[0].isdigit():
            count, a = int(a[0]), a[1:]
        elif a[0] == "--failed":
            given["failed"], a = True, a[1:]
        elif a[0].removeprefix("--") in OPTIONS and a[0].startswith("--") and len(a) > 1:
            given[a[0][2:]], a = a[1], a[2:]
        else:
            fail(usage())
    if given.get("after") and events.find(events.db_path(), after=given["after"])[1] is None:
        fail(f"番号 {given['after']} の行が無い。番号は、ツール events の結果の、行の終わりにある")
    root = subprocess.run(["git", "rev-parse"], capture_output=True).returncode == 0 and events.repo_root(os.getcwd()) or None
    found, size, unread = events.find(events.db_path(), count, repo=root, **given)
    print(f"条件に合うログ {size} 件（時刻は {datetime.datetime.now().astimezone().tzname()}）" + (f"のうち、{'古い' if given.get('after') else '新しい'}方から {len(found)} 件" if size > len(found) else ""))
    for r in found:
        when = datetime.datetime.fromtimestamp(r["ts"]).astimezone().strftime("%m-%d %H:%M:%S")
        used = "、".join(f"{name} {r[c]:,}" for name, c in (("入力", "input_tokens"), ("キャッシュの読み", "cache_read_tokens"), ("書き", "cache_write_tokens"), ("出力", "output_tokens")) if r[c] is not None)
        parts = [when, r["name"], r["kind"], r["tool"], {1: "成功", 0: "失敗"}.get(r["success"]), r["duration_ms"] and f"{r['duration_ms']} ms", events.plain(r["summary"]), r["error"] and f"エラー：{r['error']}", used and f"トークンの累積（{r['model'] or 'モデル不明'}）：{used}"]
        print("- " + "、".join(str(p) for p in parts if p) + f"、番号 {r['key']}")
    if not size:
        print("種類（kind）：" + "、".join(f"{k} は{v}" for k, v in KINDS.items()))
    if unread:
        print(f"読めなかったログ：{'、'.join(sorted(set(unread)))}")
    if given.get("kind") == "usage" and events.library():
        print('クラウドのスレッドのトークンは、最後に取得した時点の累積。最新にするには、list_events に session_id（スレッドのセッションの id。cse_ は session_ に変える）、kinds ["result"]、limit 100 を渡す（hook が保存する）。結果が 0 件なら、before_id で前のページを取得する')
    if pcs := events.collected(events.db_path()):
        print("回収済みの PC のログ：" + "、".join(f"{pc} は番号 {last} まで" for pc, last in pcs.items()))


def claim(target, work):
    if not target.strip() or not work.strip():
        fail("対象と内容を渡す")
    root, session = events.repo_root(os.getcwd()), events.session_id()
    print("担当を保存した" if events.save_claim(root, session, target, work) else "この会話が担当中の対象")
    others = [c for c in events.claims(events.db_path(), root, session)[0] if not c["mine"]]
    if others:
        print("\nほかのスレッドが担当中の作業。同じ対象を先に始めたスレッドがあれば、end で担当を終え、変更せずに依頼を渡す")
        print("\n".join("- " + events.claim_line(c) for c in others))


def end_claim(key=None):
    ended = events.end_claims(events.repo_root(os.getcwd()), events.session_id(), key)
    if key and not ended:
        fail(f"番号 {key} の担当が無い。claims で番号を確認する")
    print(f"担当を終えた {len(ended)} 件")


def sessions(root, only=None):
    """このリポジトリのスレッドの行（どの実行環境の物も）。only があれば、その実行環境だけを見る。

    使っていない実行環境は、ツールが入っていないことがあるので、読めなくても止めない。使っている実行環境が読めず、ほかにも行が無いときだけ、失敗にする。
    """
    rows, failed = [], None
    for name, driver in DRIVERS.items():
        if only and name != only:
            continue
        try:
            rows += driver.rows(root)
        except (OSError, subprocess.CalledProcessError, ValueError) as e:
            if name == (only or tool()):
                failed = e
    if failed and not rows:
        raise failed
    return sorted(rows, key=lambda r: r.get("startedAt", 0))


def find(root, name):
    rows = [r for r in sessions(root) if r.get("name") == name and r.get("sessionId")]
    return rows[-1] if rows else None


def start(name, agent, model, body):
    if not NAME.match(name):
        fail(f"名前「{name}」は使えません。小文字の英数字をハイフンでつないだ名前にしてください。")
    root = repo()
    if find(root, name):
        fail(f"名前「{name}」のスレッドがすでにあります。続きなら resume、新しい目的なら別の名前で start してください。")
    driver = DRIVERS[tool()]
    found, why = driver.start(root, name, agent, model, body)
    if not found:
        fail(why)
    print(f"session: {found}")
    log(root, "thread_start", name, f"tool={driver.NAME} agent={agent} model={model} session={found}", model=model)


def resume(name, body):
    root = repo()
    row = find(root, name)
    if not row:
        fail(f"スレッド「{name}」が見つかりません。thread.py list で名前を確かめてください。")
    why = DRIVERS[row["tool"]].resume(root, row, body)
    if why:
        fail(why)
    print(f"session: {row['sessionId']}")
    log(root, "thread_resume", name, f"session={row['sessionId']}")


def record_usage(root, name, row):
    """スレッドが使ったトークンの累積を、実績の記録に足す（実行環境が、自分で記録しないときだけ）。同じスレッドを何度記録しても、実績は最後の累積を使う。"""
    try:
        used = DRIVERS[row["tool"]].usage(row)
    except Exception:
        used = None
    if used:
        log(root, "stop", name, "", session=row.get("sessionId"), model=row.get("model"), **used)


def wait(name, limit=None, interval=5):
    """state が working でなくなったら「<名前> <state>」を出して終わる。一時的な失敗では終わらず、次の回で見直す。limit（秒）を過ぎても working なら、そう出して終わる。"""
    root = repo()
    where = None  # スレッドが見つかった後は、その実行環境だけを見る
    until = None if limit is None else time.time() + limit
    while True:
        if until is not None and time.time() >= until:
            print(f"{name} working（まだ動いている。もう一度 wait を行う）", flush=True)
            return
        try:
            rows = [r for r in sessions(root, where) if r.get("name") == name]
        except (subprocess.CalledProcessError, ValueError):
            time.sleep(interval)
            continue
        if not rows:
            print(f"{name} 見つからない", flush=True)
            return
        where = rows[-1]["tool"]
        if rows[-1].get("state") != "working":
            record_usage(root, name, rows[-1])
            step = next_step(name, rows[-1])
            print(f"{name} {rows[-1].get('state')}" + (f"（{step}）" if step else ""), flush=True)
            return
        time.sleep(interval)


def next_step(name, row=None):
    """止まったスレッドに開いている PR があれば、マージを自分で行うか、ユーザーに頼むかを 1 文で返す。"""
    info = pr_info(name, row)
    if not info or info["state"] != "OPEN":
        return ""
    try:
        checks = pulls.view(info["url"]).get("statusCheckRollup")
    except ValueError:
        return ""
    if checks:
        return f"{info['url']} にはチェックがある。差分を確かめて、thread.py merge を行う"
    return f"{info['url']} には自動レビューもチェックも無い。thread.py merge を試さずに、差分を確かめて、ユーザーにマージを頼む"


def pr(name, row=None):
    info = pr_info(name, row)
    return f"{info['url']} {info['state']}" if info else "-"


def activity_columns(row, now=None):
    a = DRIVERS[row["tool"]].activity(row)
    if not a:
        return "経過 -\t文脈 -\tキャッシュ -"
    ts, ctx, ttl = a
    age = (now if now is not None else time.time()) - ts
    return f"経過 {int(age // 60)}分\t文脈 {ctx // 1000}k\tキャッシュ {'有' if age < ttl else '無'}"


def list_threads():
    root = repo()
    for row in sessions(root):
        if row.get("name"):
            report = DRIVERS[row["tool"]].report(root, row) or "-"
            print(f"{row['name']}\t{row.get('state')}\t{row.get('sessionId')}\tPR {pr(row['name'], row)}\t報告 {report}\t{activity_columns(row)}")


def follow(name):
    """続きの頼み方を 1 行（先頭の語、タブ、理由）で出す。"""
    row = find(repo(), name)
    if not row:
        print("start\tその名前のスレッドが無いので、start で立てる。")
        return
    print("\t".join(DRIVERS[row["tool"]].follow(row)))


def accept(name, text, done=None):
    """受け入れの一覧に、利用者の指摘を足す（done があれば、その番号の指摘を確認済みにする）。一覧は、記録（events.db）から求める。"""
    root = repo()
    if not find(root, name):
        fail(f"スレッド「{name}」が見つかりません。thread.py list で名前を確かめてください。")
    db, key = events.db_path(), events.repo_root(root)
    if done is not None:
        item = {n: d for n, _, d in events.acceptance(db, key, name)}
        if done not in item:
            fail(f"番号 {done} の指摘がありません。一覧を確かめてください。")
        if item[done]:
            fail(f"番号 {done} は、もう確認済みです。")
        log(root, "accept_done", name, str(done))
    else:
        log(root, "accept", name, text)
    for n, item_text, finished in events.acceptance(db, key, name):
        print(f"{n}. [{'x' if finished else ' '}] {item_text}")


def branch(root, name, row=None):
    """スレッドの worktree が、いま居るブランチ。同じスレッドに続きを頼むと、新しいブランチに移るので、名前から決めない。"""
    row = row or find(root, name)
    tree = row.get("tree") if row else None
    if tree and pathlib.Path(tree).exists():
        r = subprocess.run(["git", "-C", str(tree), "branch", "--show-current"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    return f"worktree-{name}"


def pr_info(name, row=None):
    root = repo()
    row = row or find(root, name)
    return (row or {}).get("pr") or pulls.find(branch(root, name, row))


def needs_approval(body):
    m = re.search(r"人の承認が要るか[\s:：#*]*(要らない|要る)", re.sub(r"<!--.*?-->", "", body or "", flags=re.S))
    return None if not m else m.group(1) == "要る"


def merge(name, approved=None):
    root = repo()
    info = pr_info(name)
    if not info or info["state"] != "OPEN":
        fail(f"スレッド「{name}」に、開いている PR がありません。thread.py list で確かめてください。")
    url = info["url"]
    try:
        v = pulls.view(url)
    except ValueError as error:
        fail(str(error))
    head = str(v.get("head") or "")
    # 利用者がマージを承認していれば、説明文の見出しは求めない（見出しは、承認が要るかをコーディネーターが判断するための物）
    need = needs_approval(v.get("body"))
    if need is None and not approved and not pulls.cloud():
        fail("PR の説明文に「人の承認が要るか」がありません。スレッドに書き足すよう頼んでください。マージしません。")
    if need and not approved:
        fail(f"人の承認が要る PR です。{url} と、変更の要点、検証結果を添えて、利用者に承認を頼んでください。承認が返ったら --approved {head}（今の最新のコミット。承認の後に調べ直さない）を付けて再実行します。マージしません。")
    if pulls.cloud() and not approved:  # Claude Projects では、マージするかは、いつも利用者が決める（skill coordinator-projects）
        fail(f"Claude Projects では、マージは利用者が決めます。{url} を添えて、結果とマージの承認を利用者に頼んでください。返事が来たら --approved {head}（今の最新のコミット。承認の後に調べ直さない）を付けて再実行します。マージしません。")
    if not (v.get("statusCheckRollup") or []) and not approved:
        fail(f"自動レビューもチェックも無い PR です。{url} を添えて、結果とマージの承認を利用者に頼んでください。返事が来たら --approved {head}（今の最新のコミット。承認の後に調べ直さない）を付けて再実行します。マージしません。")
    if approved and not (re.fullmatch(r"[0-9a-f]{7,40}", approved) and head.startswith(approved)):  # 承認した内容と、マージする内容を同じにする
        fail(f"承認を求めたときのコミット（{approved}）と、PR の最新のコミット（{head}）が違います。承認の後に内容が変わっていれば、変わった点を添えて、利用者にもう一度承認を頼んでください。マージしません。")
    if v.get("mergeable") == "CONFLICTING":
        fail("食い違い（CONFLICTING）があります。スレッドに解消を頼み、チェックが通り直すのを待ってください。マージしません。")
    if v.get("mergeable") != "MERGEABLE":
        fail("mergeable がまだ決まっていません。少し待って再実行してください。マージしません。")
    results = [(c.get("name") or c.get("context"), c.get("conclusion") or c.get("state")) for c in v.get("statusCheckRollup") or []]
    passed = {name for name, result in results if result == "SUCCESS"}  # 同じコミットで 2 回始まり、片方が中止されたチェックは、もう片方の結果で決める
    if again := sorted({str(name) for name, result in results if result == "CANCELLED" and name in passed}):
        print(f"同じコミットで合格しているので、中止された方を数えないチェック：{', '.join(again)}")
    bad = [name for name, result in results if result not in ("SUCCESS", "NEUTRAL", "SKIPPED") and not (result == "CANCELLED" and name in passed)]
    if bad:
        fail(f"チェックが通っていません：{', '.join(map(str, bad))}。マージしません。")
    merged, output = pulls.merge(url, v.get("head"))
    if output:
        print(output)
    if not merged:
        fail("マージに失敗しました。直さずに、理由を利用者に伝えてください。")
    print(f"merged: {url}")
    log(root, "thread_merge", name, f"{url} approved={approved or False}")
    if not pulls.cloud():  # クラウドのコンテナは、自分の作業ブランチに居る。main の作業コピーは無い
        r = subprocess.run(["git", "pull", "--ff-only"], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
        print((r.stdout + r.stderr).strip())
        if r.returncode:
            fail("マージは済んでいますが、手元の main の更新（git pull --ff-only）に失敗しました。直さずに、理由を利用者に伝えてください。")
    try:
        sweep()
    except (Exception, SystemExit):  # マージは終わっている。片づけの失敗（fail）で、失敗したことにしない
        pass


def sweep():
    root = repo()
    for row in sessions(root):
        name = row.get("name")
        if not name or row["tool"] == "projects":  # クラウドのスレッドは、プロジェクトの側で閉じる
            continue
        info = pr_info(name, row)
        if not info or info["state"] not in ("MERGED", "CLOSED"):
            continue
        tree = row.get("tree")
        if tree and pathlib.Path(tree).exists():
            s = subprocess.run(["git", "-C", str(tree), "status", "--porcelain"], capture_output=True, text=True, encoding="utf-8", errors="replace")
            if s.stdout.strip():
                print(f"残す：{name}（PR は {info['state']} だが、worktree に変更が残っている。スレッドに push を頼んでください）")
                continue
        act = DRIVERS[row["tool"]].activity(row) if row.get("sessionId") else None
        if act and time.time() - act[0] < act[2]:
            print(f"残す：{name}（PR は {info['state']} だが、キャッシュが生きているので、続きを同じスレッドに頼める）")
            continue
        print(f"片づける：{name}（PR は {info['state']}）")
        end(name, row)


def end(name, row=None):
    root = repo()
    row = row or find(root, name)
    if not row:
        fail(f"スレッド「{name}」が見つかりません。thread.py list で名前を確かめてください。")
    if row["tool"] == "projects":
        fail(DRIVERS["projects"].end(root, row))
    record_usage(root, name, row)
    log(root, "thread_end", name, f"id={row['id']}")
    why = DRIVERS[row["tool"]].end(root, row)
    if why:
        fail(why)


def main(a):
    if a[:1] == ["start"] and len(a) == 5:
        start(*a[1:])
    elif a[:1] == ["resume"] and len(a) == 3:
        resume(*a[1:])
    elif a[:1] == ["follow"] and len(a) == 2:
        follow(a[1])
    elif a[:1] == ["wait"] and len(a) in (2, 3) and (len(a) == 2 or a[2].isdigit()):
        wait(a[1], *(int(x) for x in a[2:]))
    elif a[:1] == ["end"] and len(a) == 2:
        end(a[1])
    elif a == ["list"]:
        list_threads()
    elif a[:1] == ["accept"] and len(a) == 4 and a[2] == "--done" and a[3].isdigit():
        accept(a[1], None, int(a[3]))
    elif a[:1] == ["accept"] and len(a) == 3 and a[2] != "--done":
        accept(a[1], a[2])
    elif a[:1] == ["merge"] and (len(a) == 2 or len(a) == 4 and a[2] == "--approved"):
        merge(a[1], a[3] if a[3:] else None)
    elif a[:1] == ["events"]:
        show_events(a[1:])
    elif a == ["claims"]:
        show_claims()
    elif a[:2] == ["claim", "--end"] and len(a) in (2, 3):
        end_claim(*a[2:])
    elif a[:1] == ["claim"] and len(a) == 3:
        claim(a[1], a[2])
    elif a[:1] == ["export"] and len(a) in (2, 3) and (len(a) == 2 or a[2].isdigit()):
        export(a[1], *(int(x) for x in a[2:]))
    elif a == ["sweep"]:
        sweep()
    elif a == ["help"]:
        print(usage())
    else:
        fail(usage())


def run(a):
    """main を動かし、実行環境が読めない ・ ツールが入っていないときは、長いエラーの出力でなく、次にすることの文で終える。"""
    try:
        main(a)
    except FileNotFoundError as error:
        if error.filename not in DRIVERS:
            raise
        fail(f"{error.filename} のコマンドが見つからない。{error.filename} が入っていないなら、ほかの実行環境でスレッドを立ててください（環境変数 AGENT_COORDINATOR_TOOL。付けなければ、今のコーディングエージェントで立てる）。")
    except ValueError as error:
        fail(str(error))


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    run(sys.argv[1:])
