#!/usr/bin/env python3
"""会話の記録（~/.claude/projects/*/*.jsonl）から、キャッシュと文脈の実測を出す。同じスレッドで続けるかの判断の費用を、見直すときに使う（今の規則は、キャッシュが切れているかだけで決める）。

読むだけで、何も書かない。出力：初回と最後の文脈の大きさ、ターン数、5 分超の間隔の後のキャッシュ読み書き（1 時間の期限の確認）、文脈の大きさごとの 1 ターンの費用（基準入力トークン換算：読み 0.1、1 時間書き 2、5 分書き 1.25、出力 5）。
"""
import json, glob, os, statistics as st, datetime, collections
files = glob.glob(os.path.expanduser("~/.claude/projects/*/*.jsonl"))
def ts(s):
    try: return datetime.datetime.fromisoformat(s.replace("Z","+00:00")).timestamp()
    except Exception: return None
sessions = []
for f in files:
    seen=set(); msgs=[]
    try:
        for l in open(f, encoding="utf-8"):
            try: d=json.loads(l)
            except ValueError: continue
            m=d.get("message") or {}
            if not isinstance(m,dict) or m.get("role")!="assistant" or not isinstance(m.get("usage"),dict): continue
            if d.get("isSidechain"): continue
            mid=m.get("id")
            if mid in seen: continue
            seen.add(mid)
            u=m["usage"]; t=ts(d.get("timestamp",""))
            if t is None: continue
            cc=u.get("cache_creation") or {}
            msgs.append(dict(t=t,i=u.get("input_tokens") or 0,r=u.get("cache_read_input_tokens") or 0,w=u.get("cache_creation_input_tokens") or 0,o=u.get("output_tokens") or 0,w1=cc.get("ephemeral_1h_input_tokens") or 0,w5=cc.get("ephemeral_5m_input_tokens") or 0))
    except OSError: continue
    msgs.sort(key=lambda x:x["t"])
    if len(msgs)>=3: sessions.append((f,msgs))
print("sessions", len(sessions), "assistant msgs", sum(len(m) for _,m in sessions))
ctx=lambda x:x["i"]+x["r"]+x["w"]
# 1. first-turn context (new thread's initial cost)
first=[ctx(m[0]) for _,m in sessions]
print("初回の文脈 中央値 %d  p25 %d  p75 %d"%(st.median(first), st.quantiles(first,n=4)[0], st.quantiles(first,n=4)[2]))
# 2. final context and turn counts
fin=[ctx(m[-1]) for _,m in sessions]; turns=[len(m) for _,m in sessions]
print("最後の文脈 中央値 %d p75 %d p90 %d 最大 %d"%(st.median(fin), st.quantiles(fin,n=4)[2], st.quantiles(fin,n=10)[8], max(fin)))
print("ターン数 中央値 %d p75 %d p90 %d"%(st.median(turns), st.quantiles(turns,n=4)[2], st.quantiles(turns,n=10)[8]))
# 3. gaps
gaps=[]
for f,m in sessions:
    for a,b in zip(m,m[1:]):
        g=b["t"]-a["t"]
        if g>300: gaps.append((g,ctx(a),b["r"],b["w"],a["w1"]>0 or a["w5"]==0))
print("5分超の間隔", len(gaps))
for lo,hi,label in ((300,3600,"5分〜1時間"),(3600,10**9,"1時間超")):
    s=[x for x in gaps if lo<=x[0]<hi and x[1]>5000]
    if not s: continue
    rew=[x[3]/x[1] for x in s]  # 書き直し比
    rd=[x[2]/x[1] for x in s]
    print(f"{label}: 件数 {len(s)}  次のターンのキャッシュ書き込み/直前の文脈 中央値 {st.median(rew):.2f}  キャッシュ読み/直前の文脈 中央値 {st.median(rd):.2f}")
# 4. cost per turn by context bucket (warm turns): read share
buckets=collections.defaultdict(list)
for f,m in sessions:
    for a,b in zip(m,m[1:]):
        if b["t"]-a["t"]<=300:
            c=ctx(b); k=min(c//20000,9)
            buckets[k].append((b["r"]*0.1+b["w1"]*2+b["w5"]*1.25+max(b["w"]-b["w1"]-b["w5"],0)*1.25+b["i"]+b["o"]*5))
print("温かいターンの費用（基準入力トークン換算。読み 0.1、1 時間書き 2、5 分書き 1.25、出力 5）")
for k in sorted(buckets):
    v=buckets[k]; print(f"  文脈 {k*20}–{(k+1)*20}k: ターン数 {len(v)} 中央値 {st.median(v):.0f}")
