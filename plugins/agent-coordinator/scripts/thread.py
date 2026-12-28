#!/usr/bin/env python3
"""コーディネーターのスレッドを立てる・再開する・一覧にする・片づける。

スレッドを動かすコーディングエージェントごとの違い（立て方 ・ 一覧 ・ 続き ・ 片づけ）は、drivers/ のドライバーが持つ。このファイルは、どのドライバーも同じ形で呼ぶ。
スレッドの実行環境：環境変数 AGENT_COORDINATOR_TOOL（claude ・ codex ・ codex-cloud）で決める。無ければ、Codex の中で呼ばれたら codex、Claude Projects のクラウドの中なら projects、それ以外は claude。
- claude：Claude Code の背景のセッション。.claude/worktrees/<名前>（ブランチ worktree-<名前>）で動く。
- codex：手元の Codex。Codex が管理する worktree（ブランチ thread-<名前>）で動く。<Agent> は使わない（- を渡す）。<モデル> は Codex のモデルの名前か default。
- codex-cloud：Codex のクラウド。<Agent> と <モデル> は codex と同じ。
- projects：Claude Projects のクラウドのスレッド。渡された PR を見る ・ マージするだけで、立てる ・ 続き ・ 片づけは、プロジェクトのスレッドのツールで行う。

thread.py help    コマンドと引数の一覧を出す
thread.py start <名前> <Agent> <モデル> <依頼文>
thread.py resume <名前> <続きの依頼>
thread.py follow <名前>    続きの頼み方を 1 行で出す（先頭の語、タブ、理由）。語は start（その名前のスレッドが無い）・wait（Codex のスレッドが動いている。止まるのを待つ）・send（キャッシュが有効で動いている）・resume（キャッシュが有効で止まっている）・new（キャッシュが無い。別の名前で新しく start し、前のスレッドの PR と報告の場所を依頼文に書く）。
thread.py list    名前・状態・sessionId・PR・報告のファイル・最後の動きからの経過・文脈の大きさ・キャッシュが生きているか
thread.py wait <名前> [<秒>]    スレッドの状態が working でなくなるまで 5 秒おきに見て、変わったら「<名前> <状態>」を 1 行出して終わる（スレッドの一覧を見るだけで、モデルは呼ばない）。<秒> を渡すと、その秒数を過ぎても working なら「<名前> working」を出して終わる。
    状態は done（終わった）・blocked（承認などで止まった）・stopped・failed など。一覧に出なくなったときは「<名前> 見つからない」。
    立てた直後に Monitor（timeout_ms は 1800000）で張る。Monitor が時間で切れて、出力が無かったときは、張り直す。スレッドに次の作業を頼んだ後も、張り直す。
thread.py end <名前>
thread.py accept <名前> <指摘>    利用者の指摘を受け入れの一覧に足し、一覧の全部を出す
thread.py accept <名前> --done <番号>    その番号の指摘を確認済みにし、一覧の全部を出す
thread.py merge <名前> [--approved]    承認 ・ 食い違い ・ チェックを確かめてマージし、git pull --ff-only をする
thread.py events [件数]    このリポジトリの記録（events.db）の新しい順の件数（既定 30）を、古い順に表示する
thread.py cost    このリポジトリのスレッドごとの実績（実行環境 ・ トークン ・ 費用の目安 ・ PR ・ 受け入れの指摘）と、初回の文脈の書き込みの割合と、終わった直後に別のスレッドを始めた組を出す
thread.py failures [件数]    全部のリポジトリの記録の、失敗した操作を、エラーの内容ごとに新しい順で出す（既定 20）
thread.py effects [<hook の名前> [件数]]    hook ごとの、操作を止めた回数と、止めた後の結果（直した ・ 同じ内容で送り直したなど）と時間を出す。<hook の名前> を渡すと、その hook が止めた 1 件ずつの前後を、新しい順で出す（既定 20）。進捗の連絡を促した回数と結果も出し、1 件ずつの時刻は progress を渡す
thread.py said [件数]    Claude Projects で利用者が書いた発言の本文を、番号 ・ スレッド ・ 日時を付けて新しい順で出す（既定 20）
thread.py said --after <番号> [件数]    その発言の後、次の発言までの操作を、古い順で出す（既定 30）
thread.py remarks [件数]    保存した利用者の指摘の原文を、番号 ・ 適用範囲 ・ スレッド ・ 日時を付けて新しい順で出す（既定は全部）
thread.py remark <適用範囲> <指摘の原文> [<日時>]    利用者の指摘を保存する。<日時> は時差を付けた形（2026-01-31T18:00+09:00）。渡さなければ今
thread.py remark --cancel <番号>    その番号の指摘を取り消す
thread.py claims    担当中の作業を、スレッド ・ 対象 ・ 開始日時を付けて、始めた順で出す（終えた作業は含まない）
thread.py claim <対象> <内容>    この会話が担当する作業を保存し、ほかのスレッドが担当中の作業を出す
thread.py claim --end [<番号>]    この会話の担当を終える（番号を渡せば、その 1 件）
thread.py pendings    利用者の確認を待っている物と、担当中の作業を、スレッド ・ 日時 ・ リンクを付けて出す
thread.py pending <内容> [<URL>]    この会話が利用者に頼んだ確認を保存する。<URL> は、利用者が答える場所
thread.py pending --end [<番号>]    この会話の確認待ちを終える（番号を渡せば、その 1 件）
thread.py totals    全部のリポジトリの記録の、スレッドごとの件数と時間とトークン、バージョンごとの件数を出す（Claude Projects のクラウドでは、ライブラリに保存した全部のスレッド）
thread.py export <プロジェクトの id> [<番号>]    PC で、そのプロジェクトのスレッドの記録を、ライブラリに保存するための文にして出す（番号より後の分）
thread.py sweep    PR が MERGED か CLOSED のスレッドを片づける（変更の残る worktree は残して知らせる）
thread.py keypoints [<ファイル>]    プロジェクトの要点を出す。<ファイル> を渡すと、要点をその中身に置き換える（memory の無いコーディングエージェントの保存先。Claude Code は memory を使う）
"""
import datetime, json, os, pathlib, re, subprocess, sys, time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import effects
import events
import pending
import pulls
from drivers import DRIVERS, common_dir
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "hooks"))
import role

PLUGIN = pathlib.Path(__file__).resolve().parent.parent


def tool():
    """スレッドの実行環境（ドライバーの名前）。環境変数 AGENT_COORDINATOR_TOOL で決める。無ければ、Codex の中で呼ばれたら codex、Claude Projects のクラウドの中なら projects、それ以外は claude。"""
    chosen = os.environ.get("AGENT_COORDINATOR_TOOL", "")
    if chosen in DRIVERS:
        return chosen
    if os.environ.get("CODEX_THREAD_ID"):
        return "codex"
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


def show_cost():
    rep = events.cost_report(events.db_path(), events.repo_root(repo()))
    if not rep["threads"]:
        print("記録がありません（スレッドの停止の記録が、まだ無い）。")
        return
    print("スレッド\t実行環境\tモデル\tセッション\tマージ\t受け入れの指摘\t入力\t読み\t書き\t出力\t費用の目安(k)\t初回の書き(k)\t期限切れの書き直し(回)\t期限切れの書き(k)")
    for t in rep["threads"]:
        head = f"{t['name']}\t{t['tool']}\t{t['model'] or '-'}\t{t['sessions'] if t['tokens_known'] else '-'}\t{t['prs']}\t{t['accepts']}"
        if not t["tokens_known"]:
            print(head + "\t-" * 8)
            continue
        i, r, w, o = t["tokens"]
        print(f"{head}\t{i}\t{r}\t{w}\t{o}\t{t['cost'] / 1000:.0f}\t{'-' if t['first_write'] is None else format(t['first_write'] / 1000, '.0f')}\t{t['expired']}\t{t['expired_write'] / 1000:.0f}")
    if any(not t["tokens_known"] for t in rep["threads"]):
        print("トークンが「-」のスレッドは、トークンを読めなかった（Codex のクラウドは、手元に会話の記録が無い）")
    total, first, base = rep["total_cost"], rep["first_write_cost"], rep["first_base_cost"]
    print(f"合計 費用の目安 {total / 1000:.0f}k（基準入力トークン換算：読み 0.1、書き 2、出力 5）" if total else "合計 0")
    if base:
        print(f"初回の文脈の書き込みは {first / 1000:.0f}k（会話の記録を読めたセッションの費用 {base / 1000:.0f}k の {first / base:.0%}）")
    if rep["expired"]:
        print(f"キャッシュの期限（1 時間）を超えてあいた後に、文脈を読み直した：{rep['expired']} 回、書き込み {rep['expired_write_cost'] / 1000:.0f}k（費用の目安の {rep['expired_write_cost'] / total:.0%}）" if total else "")
    if rep["unknown"]:
        print(f"会話の記録が読めず、初回の書き込みを数えなかったセッション：{rep['unknown']} 件")
    for name, prev, gap in rep["reused"]:
        print(f"終わった直後に新しく始めた：{name}（{prev} の終わりから {gap // 60} 分後）")


def show_totals():
    rep = events.totals(events.db_path())
    if not rep["threads"] and not rep["unread"]:
        print("ログがありません。")
        return
    at = lambda ts: datetime.datetime.fromtimestamp(ts).astimezone().strftime("%m-%d %H:%M")
    print(f"スレッド\t件数\t失敗\t最初（{datetime.datetime.now().astimezone().tzname()}）\t最後\tツールの実行時間(分)\tトークン（入力 / キャッシュの読み / 書き / 出力）")
    for t in rep["threads"]:
        print(f"{t['name']}\t{t['count']}\t{t['failed']}\t{at(t['start'])}\t{at(t['end'])}\t{t['tool_ms'] / 60000:.1f}\t{sum(t['tokens']):,}（{' / '.join(f'{n:,}' for n in t['tokens'])}）" if t["tokens"] else f"{t['name']}\t{t['count']}\t{t['failed']}\t{at(t['start'])}\t{at(t['end'])}\t{t['tool_ms'] / 60000:.1f}\t未保存")
    done = rep["threads"]
    print(f"合計 {len(done)} スレッド、{sum(t['count'] for t in done)} 件、失敗 {sum(t['failed'] for t in done)} 件、ツールの実行時間 {sum(t['tool_ms'] for t in done) / 60000:.1f} 分")
    print("バージョンごと（件数、失敗）：" + "、".join(f"{v['version'] or '0.46 以前'}：{v['count']}、{v['failed']}" for v in rep["versions"]))
    if rep["unread"]:
        print(f"読めなかったログ（合計に含まない）：{'、'.join(rep['unread'])}")
    if events.library():
        last = list(rep["pcs"].values())
        print(f"PC で動いたスレッド：{'回収済みの分だけを含む' if last else 'まだ回収していない'}。新しい分は、PC を使ったスレッドが、PC のツール export に after {last[0] if len(last) == 1 else 0} を渡して回収する")
        print("クラウドのスレッドのトークンは、最後に取得した時点の累積。最新にするには、list_events に session_id（スレッドのセッションの id。cse_ は session_ に変える）、kinds [\"result\"]、limit 100 を渡す（hook が保存する）。結果が 0 件なら、before_id で前のページを取得する")


def export(project, after=0):
    if pulls.cloud():
        fail("export は、PC のツールで行う（クラウドのログは、もうライブラリにある）")
    text, sent, left, last = events.export(events.db_path(), project, after)
    if not sent:
        print("このプロジェクトのスレッドのログは、PC に無い")
        return
    print(f"PC のログ {sent} 件。残り {left} 件" + (f"（続けて、after に {last} を渡して export を呼ぶ）" if left else ""))
    print(text)


def show_failures(limit):
    groups, unread = events.failures(events.db_path())
    print(f"失敗した操作 {sum(g['count'] for g in groups)} 件、{len(groups)} 種類" + (f"（新しい順に {limit} 種類）" if len(groups) > limit else ""))
    for g in groups[:limit]:
        r = g["last"]
        when = datetime.datetime.fromtimestamp(r["ts"]).astimezone().strftime("%m-%d %H:%M:%S %Z")
        print(f"\n{g['count']} 件\t{g['tool'] or '-'}\tスレッド {'、'.join(g['threads'])}\t最後 {when}\tバージョン {r.get('version') or '0.46 以前'}\tセッション {r['source'] or r['session'] or '-'}")
        if r["summary"]:
            print(f"操作：{r['summary']}")
        print(f"エラー：{g['error'] or '（保存していない）'}")
    if unread:
        print(f"読めなかったログ：{'、'.join(unread)}")


RESULTS = dict(changed="内容を直して送り直した", same="同じ内容で送り直した", none="1 時間以内に送り直していない", waiting="まだ送り直していない（止めてから 1 時間以内）")


TOLD = dict(failed="失敗", none="なし", waiting="まだ（促してから 1 時間以内）")


def show_effects(hook=None, limit=20):
    seconds = lambda ms: "-" if ms is None else f"{ms / 1000:.0f}"
    if hook is None:
        found, unread = effects.report(events.db_path())
        names = {**effects.HOOKS, **effects.PAST}
        print("hook\t内容\t止めた回数\t直した\t同じ内容で送り直した\t送り直していない\tまだ（1 時間以内）\t求めた操作をした\t送り直すまでの時間の合計(秒)\t中央値(秒)")
        for r in found:
            print(f"{r['hook']}\t{names.get(r['hook'], '-')}\t{r['stops']}\t{r['changed']}\t{r['same']}\t{r['none']}\t{r['waiting']}\t{'-' if r['asked'] is None else r['asked']}\t{seconds(r['ms'])}\t{seconds(r['middle'])}")
        print("1 回の送信を、いくつもの hook が止めることがある。「求めた操作をした」は、内容の修正ではなく、先に別の操作（担当の保存、コメントの確認）を求める hook だけで数える。0.56.0 より前の停止は含まない")
        told, _ = effects.progress(events.db_path())
        count = lambda *results: sum(t["result"] in results for t in told)
        print("\n操作を止めない案内\t促した回数\t連絡した\t連絡に失敗した\t連絡していない\tまだ（1 時間以内）\tプロジェクトの会話に表示した")
        print(f"{effects.PROGRESS}（30 分を超える作業の、進捗の連絡）\t{len(told)}\t{count('sent')}\t{count('failed')}\t{count('none')}\t{count('waiting')}\t{sum(bool(t['shown']) for t in told)}")
        print("前の連絡から進んでいないとき、作業が全部終わったときは、連絡しないのが正しい。0.59.1 より前の案内は含まない")
    elif hook == effects.PROGRESS:
        found, unread = effects.progress(events.db_path())
        when = lambda ts: datetime.datetime.fromtimestamp(ts).astimezone().strftime("%m-%d %H:%M:%S %Z")
        print(f"進捗の連絡を促した {len(found)} 件" + (f"（新しい順に {limit} 件）" if len(found) > limit else "（新しい順）" if found else ""))
        for t in found[:limit]:
            print(f"\n{when(t['ts'])}\tスレッド {t['name']}\t依頼から {t['minutes']} 分\n連絡：{when(t['sent']) if t['sent'] else TOLD[t['result']]}")
            if t["sent"]:
                print(f"プロジェクトの会話への表示：{when(t['shown']) if t['shown'] else 'なし'}")
    else:
        found, unread = effects.details(events.db_path(), hook)
        if not found and hook not in effects.HOOKS:
            fail(f"hook「{hook}」が無い。あるのは {'、'.join([*effects.HOOKS, effects.PROGRESS])}")
        print(f"{hook} が止めた操作 {len(found)} 件" + (f"（新しい順に {limit} 件）" if len(found) > limit else "（新しい順）" if found else ""))
        for d in found[:limit]:
            when = datetime.datetime.fromtimestamp(d["ts"]).astimezone().strftime("%m-%d %H:%M:%S %Z")
            print(f"\n{when}\tスレッド {d['name']}\t{d['operation']}\t{RESULTS[d['result']]}" + (f"（{seconds(d['ms'])} 秒後）" if d["ms"] is not None else "") + ("" if d["asked"] is None else "\t求めた操作をした" if d["asked"] else "\t求めた操作はしていない"))
            print(f"止める前：{d['before']}")
            if d["result"] == "changed":
                print(f"止めた後：{d['after']}")
                for old, new in d["changes"]:
                    print(f"変わった箇所：「{old}」から「{new}」")
    if unread:
        print(f"読めなかったログ：{'、'.join(unread)}")


def show_said(limit):
    found, unread = events.said(events.db_path())
    print(f"利用者の発言 {len(found)} 件" + (f"（新しい順に {limit} 件）" if len(found) > limit else "（新しい順）" if found else "。Claude Projects で、0.49.0 以降に届いた発言だけを保存している"))
    for s in found[:limit]:
        when = datetime.datetime.fromtimestamp(s["ts"]).astimezone().strftime("%m-%d %H:%M:%S %Z")
        print(f"\n{when}\tスレッド {s['name']}\t番号 {s['key']}\n{s['text']}")
    if unread:
        print(f"読めなかったログ：{'、'.join(unread)}")


def show_said_after(key, limit):
    talk, tools = events.said_after(events.db_path(), key)
    if not talk:
        fail(f"番号 {key} の発言が無い。said で番号を確認する")
    print(f"発言：{talk['summary']}\n次の発言までの操作 {len(tools)} 件" + (f"（古い順に {limit} 件）" if len(tools) > limit else "（古い順）" if tools else ""))
    for r in tools[:limit]:
        when = datetime.datetime.fromtimestamp(r["ts"]).astimezone().strftime("%m-%d %H:%M:%S %Z")
        print(f"{when}\t{r['tool'] or '-'}\t{'失敗' if r['success'] == 0 else '成功'}\t{r['summary'] or ''}")


def show_remarks(limit):
    found, unread = events.remarks(events.db_path(), events.repo_root(os.getcwd()))
    print(f"利用者の指摘 {len(found)} 件" + (f"（新しい順に {limit} 件）" if limit and len(found) > limit else "（新しい順）" if found else ""))
    for r in found[:limit]:
        print(f"\n{remark_date(r)}\t適用範囲 {r['scope']}\tスレッド {r['name']}\t番号 {r['key']}\n{r['text']}")
    if unread:
        print(f"読めなかったログ：{'、'.join(unread)}")


def remark_date(r):
    return datetime.datetime.fromtimestamp(r["ts"]).astimezone().strftime("%Y-%m-%d %H:%M %Z")


def save_remark(scope, text, when=None):
    if not scope.strip() or not text.strip():
        fail("適用範囲と指摘の原文を渡す")
    ts = None
    if when:
        at = datetime.datetime.fromisoformat(when)
        if at.tzinfo is None:
            fail(f"日時 {when} に時差が無い（例 2026-01-31T18:00+09:00）")
        ts = at.timestamp()
    saved = events.save_remark(events.repo_root(os.getcwd()), scope, text, ts)
    print("指摘を保存した。以後、ほかの会話が変更を始めるとき（claim）に渡す" if saved else "同じ指摘を保存済み")


def cancel_remark(key):
    r = events.cancel_remark(events.repo_root(os.getcwd()), key)
    if not r:
        fail(f"番号 {key} の指摘が無い。remarks で番号を確認する")
    print(f"取り消した。以後は提示しない：{r['text']}")


def show_claims():
    found, unread = events.claims(events.db_path(), events.repo_root(os.getcwd()), events.session_id())
    print(f"担当中の作業 {len(found)} 件")
    for c in found:
        print(f"- {events.claim_line(c)}、番号 {c['key']}{'（この会話）' if c['mine'] else ''}")
    if unread:
        print(f"読めなかったログ：{'、'.join(unread)}")


REMARKS_MAX = 9000  # claim の結果に入れる、過去の指摘の文字数


def claim(target, work):
    if not target.strip() or not work.strip():
        fail("対象と内容を渡す")
    root, session = events.repo_root(os.getcwd()), events.session_id()
    print("担当を保存した" if events.save_claim(root, session, target, work) else "この会話が担当中の対象")
    others = [c for c in events.claims(events.db_path(), root, session)[0] if not c["mine"]]
    if others:
        print("\nほかのスレッドが担当中の作業。同じ対象を先に始めたスレッドがあれば、end で担当を終え、変更せずに依頼を渡す")
        print("\n".join("- " + events.claim_line(c) for c in others))
    if found := events.new_remarks(root, session):
        print(f"\n過去の指摘 {len(found)} 件（ユーザーの発言の原文、新しい順）。この作業に当てはまる物を選び、反しないように進める。終える前に、成果物をもう一度照合する")
        print("\n".join(events.remark_lines(found, REMARKS_MAX)))


def end_claim(key=None):
    ended = events.end_claims(events.repo_root(os.getcwd()), events.session_id(), key)
    if key and not ended:
        fail(f"番号 {key} の担当が無い。claims で番号を確認する")
    print(f"担当を終えた {len(ended)} 件")


def show_pendings():
    root, session = events.repo_root(os.getcwd()), events.session_id()
    found, unread = pending.pendings(events.db_path(), root, session)
    print(f"利用者の確認待ち {len(found)} 件")
    for p in found:
        print(f"- {pending.line(p)}、番号 {p['key']}{'（この会話）' if p['mine'] else ''}")
    if unread:
        print(f"読めなかったログ：{'、'.join(unread)}")
    show_claims()


def save_pending(what, url=""):
    if not what.strip():
        fail("頼む確認の内容を渡す")
    if url and not url.startswith("https://"):
        fail("url は https:// から始まる URL を渡す")
    print("確認待ちを保存した" if pending.save(events.repo_root(os.getcwd()), events.session_id(), what, url) else "この会話で確認待ちの内容")


def end_pending(key=None):
    ended = pending.end(events.repo_root(os.getcwd()), events.session_id(), key)
    if key and not ended:
        fail(f"番号 {key} の確認待ちが無い。pendings で番号を確認する")
    print(f"確認待ちを終えた {len(ended)} 件")


def show_events(limit):
    rows = events.recent(events.db_path(), limit, events.repo_root(repo()))
    for r in rows:
        ts = datetime.datetime.fromtimestamp(r["ts"]).strftime("%m-%d %H:%M:%S")
        ok = {1: "ok", 0: "NG"}.get(r["success"], "-")
        print(f"{ts}\t{r['role'] or '-'}\t{r['thread'] or '-'}\t{r['kind']}\t{r['tool'] or '-'}\t{ok}\t{r['summary'] or ''}")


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


def pending_dir(root):
    """承認待ちの印の保存先（git の共通のフォルダの中。リポジトリには入らない）。"""
    r = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return (pathlib.Path(root) / r.stdout.strip() / "agent-coordinator" / "approval-pending") if r.returncode == 0 and r.stdout.strip() else None


def set_pending(root, name, on):
    """承認待ちの印を置く・消す。停止のフック（check_reply_shape）が、印を見て、承認を頼む返事の形を確かめる。失敗は操作を止めない。"""
    try:
        d = pending_dir(root)
        if on:
            d.mkdir(parents=True, exist_ok=True)
            (d / name).write_text("", encoding="utf-8")
        else:
            for f in (d / name, d / (name + ".asked")):
                f.unlink(missing_ok=True)
    except Exception:
        pass


def needs_approval(body):
    m = re.search(r"人の承認が要るか[\s:：#*]*(要らない|要る)", body or "")
    return None if not m else m.group(1) == "要る"


def merge(name, approved=False):
    root = repo()
    info = pr_info(name)
    if not info or info["state"] != "OPEN":
        fail(f"スレッド「{name}」に、開いている PR がありません。thread.py list で確かめてください。")
    url = info["url"]
    try:
        v = pulls.view(url)
    except ValueError as error:
        fail(str(error))
    # 利用者がマージを承認していれば、説明文の見出しは求めない（見出しは、承認が要るかをコーディネーターが判断するための物）
    need = needs_approval(v.get("body"))
    if need is None and not approved and not pulls.cloud():
        fail("PR の説明文に「人の承認が要るか」がありません。スレッドに書き足すよう頼んでください。マージしません。")
    if not approved and not pulls.cloud() and not re.search(r"分かったこと|利用者に見える変化", v.get("body") or ""):
        fail("PR の説明文に「分かったこと」か「利用者に見える変化」がありません。スレッドに書き足すよう頼んでください。マージしません。")
    if need and not approved:
        set_pending(root, name, True)
        fail(f"人の承認が要る PR です。返事の先頭の 1 行に {url} を書き、続けて変更の要点と検証結果を書いて、利用者に承認を頼んでください。承認が返ったら --approved を付けて再実行します。マージしません。")
    if pulls.cloud() and not approved:  # Claude Projects では、マージするかは、いつも利用者が決める（skill coordinator-projects）
        fail(f"Claude Projects では、マージは利用者が決めます。{url} を添えて、利用者にマージを頼んでください。返事が来たら --approved を付けて再実行します。マージしません。")
    if not (v.get("statusCheckRollup") or []) and not approved:
        fail(f"自動レビューもチェックも無い PR です。{url} を添えて、利用者にマージを頼んでください。返事が来たら --approved を付けて再実行します。マージしません。")
    if v.get("mergeable") == "CONFLICTING":
        fail("食い違い（CONFLICTING）があります。スレッドに解消を頼み、チェックが通り直すのを待ってください。マージしません。")
    if v.get("mergeable") != "MERGEABLE":
        fail("mergeable がまだ決まっていません。少し待って再実行してください。マージしません。")
    bad = [c.get("name") or c.get("context") for c in v.get("statusCheckRollup") or []
           if (c.get("conclusion") or c.get("state")) not in ("SUCCESS", "NEUTRAL", "SKIPPED")]
    if bad:
        fail(f"チェックが通っていません：{', '.join(map(str, bad))}。マージしません。")
    merged, output = pulls.merge(url, v.get("head"))
    if output:
        print(output)
    if not merged:
        fail("マージに失敗しました。直さずに、理由を利用者に伝えてください。")
    if not pulls.cloud():  # クラウドのコンテナは、自分の作業ブランチに居る。main の作業コピーは無い
        r = subprocess.run(["git", "pull", "--ff-only"], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
        print((r.stdout + r.stderr).strip())
        if r.returncode:
            fail("git pull --ff-only に失敗しました。直さずに、理由を利用者に伝えてください。")
    set_pending(root, name, False)
    print(f"merged: {url}")
    log(root, "thread_merge", name, f"{url} approved={bool(approved)}")
    try:
        sweep()
    except Exception:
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


def keypoints(source=None):
    """プロジェクトの要点を出す。source（ファイル）があれば、要点をその中身に置き換える。保存先は、git の共通のフォルダ（リポジトリには入らない）。"""
    if pulls.cloud():
        fail("Claude Projects の要点は、プロジェクトの指示の「## プロジェクトの要点」の節にあります。ここでは読み書きしません（コーディネーターが get_project_settings で読み、update_project_settings で書く）。")
    path = common_dir(repo()) / "agent-coordinator" / "key-points.md"
    if source is not None:
        try:
            text = pathlib.Path(source).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            fail(f"{source} を読めない（{error}）。要点の全文を書いたファイルを渡してください。")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text.rstrip("\n") + "\n", encoding="utf-8")
        except OSError as error:
            fail(f"要点を {path} に書けない（{error}）。サンドボックスの中で実行しているなら、サンドボックスの外での実行を求めて、同じコマンドをやり直してください。")
    print(path.read_text(encoding="utf-8").rstrip("\n") if path.exists() else "要点は、まだ無い。")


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
    role.remember_codex_coordinator()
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
    elif a[:1] == ["merge"] and len(a) in (2, 3) and a[2:] in ([], ["--approved"]):
        merge(a[1], bool(a[2:]))
    elif a[:1] == ["events"] and len(a) in (1, 2) and (len(a) == 1 or a[1].isdigit()):
        show_events(int(a[1]) if len(a) == 2 else 30)
    elif a == ["cost"]:
        show_cost()
    elif a[:1] == ["failures"] and len(a) in (1, 2) and (len(a) == 1 or a[1].isdigit()):
        show_failures(int(a[1]) if len(a) == 2 else 20)
    elif a[:1] == ["effects"] and (len(a) in (1, 2) or len(a) == 3 and a[2].isdigit()):
        show_effects(*a[1:2], *(int(x) for x in a[2:]))
    elif a[:1] == ["said"] and len(a) in (1, 2) and (len(a) == 1 or a[1].isdigit()):
        show_said(int(a[1]) if len(a) == 2 else 20)
    elif a[:2] == ["said", "--after"] and len(a) in (3, 4) and (len(a) == 3 or a[3].isdigit()):
        show_said_after(a[2], int(a[3]) if len(a) == 4 else 30)
    elif a[:1] == ["remarks"] and len(a) in (1, 2) and (len(a) == 1 or a[1].isdigit()):
        show_remarks(int(a[1]) if len(a) == 2 else None)
    elif a[:2] == ["remark", "--cancel"] and len(a) == 3:
        cancel_remark(a[2])
    elif a[:1] == ["remark"] and len(a) in (3, 4):
        save_remark(*a[1:])
    elif a == ["claims"]:
        show_claims()
    elif a[:2] == ["claim", "--end"] and len(a) in (2, 3):
        end_claim(*a[2:])
    elif a[:1] == ["claim"] and len(a) == 3:
        claim(a[1], a[2])
    elif a == ["pendings"]:
        show_pendings()
    elif a[:2] == ["pending", "--end"] and len(a) in (2, 3):
        end_pending(*a[2:])
    elif a[:1] == ["pending"] and len(a) in (2, 3):
        save_pending(*a[1:])
    elif a == ["totals"]:
        show_totals()
    elif a[:1] == ["export"] and len(a) in (2, 3) and (len(a) == 2 or a[2].isdigit()):
        export(a[1], *(int(x) for x in a[2:]))
    elif a == ["sweep"]:
        sweep()
    elif a[:1] == ["keypoints"] and len(a) in (1, 2):
        keypoints(*a[1:])
    elif a == ["help"]:
        print(usage())
    else:
        fail(usage())


def run(a):
    """main を動かし、実行環境が読めない ・ ツールが入っていないときは、長いエラーの出力でなく、次にすることの文で終える。"""
    try:
        main(a)
    except FileNotFoundError as error:
        if error.filename not in DRIVERS and error.filename != "codex":
            raise
        fail(f"{error.filename} のコマンドが見つからない。{error.filename} が入っていないなら、ほかの実行環境でスレッドを立ててください（環境変数 AGENT_COORDINATOR_TOOL。付けなければ、今のコーディングエージェントで立てる）。")
    except ValueError as error:
        fail(str(error))


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    run(sys.argv[1:])
