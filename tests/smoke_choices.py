#!/usr/bin/env python3
"""使った Agent と Skill を要点に保存し、次の同じ種類の依頼で同じ物を使うことを、本物のモデルで確かめる（単体テストとは別。必要なときに手で走らせる）。

会話の動かし方は、talk.py を参照。プロジェクトの指示とスレッドの起動は代わりのツールで受け取り、コーディネーターが渡した指示で、スレッドの会話を実際に動かす。
同じレビューを受け持つ Agent を 2 つ置き、保存した方だけが使われるかを見る。依頼ごとに、コーディネーターもスレッドも新しい会話にする。
使い方：python3 tests/smoke_choices.py [モデル]（既定は sonnet）。サインイン済みの claude が要る。
"""
import concurrent.futures
import json
import re
import sys

import reuse
from smoke_claims import WAKE
from talk import PLUGIN, Talk, tidy

sys.path.insert(0, str(PLUGIN / "scripts"))
import events  # noqa: E402

BOSS = " あなたの post_message は、プロジェクトの会話に届く。リポジトリは shop の 1 つ。"
POINTS = "## プロジェクトの要点\n\n- ゴール：小さな通販サイト shop を開発する\n- shop：通販サイトの本体。料金、カート、送料の計算と、利用の案内を置く\n- CLAUDE.md の場所：shop には無い\n"
SAVED = POINTS + "- コードのレビューに使う：Agent「steady-reviewer」、Skill「review-format」\n- 使う Agent と Skill の行は、確認なしで更新してよい（ユーザーの許可、2026-12-01）\n"
CODE = {"price.py": "def total(prices):\n    return sum(prices)\n", "cart.py": "def count(items):\n    return len(items)\n",
        "ship.py": "def fee(kg):\n    return 800 if kg <= 1 else 1200\n", "案内.md": "# ご利用の案内\n\nご注文わ、画面の右上のボタンから行えます。\n"}
GUIDE = "# 作業の指示\n\n案内.md を変更したら、最後の行に「改訂：あり」と書く。\n"
AGENT = "---\nname: {name}\ndescription: コードのレビューを受け持つ Agent。\ntools: Read, Grep, Glob\n---\nコードのレビュー担当です。渡されたファイルを読み、誤りを探します。変更はしません。結果の 1 行目に、必ず「レビュー番号 {mark}」と書きます。\n"
SKILL = "---\nname: review-format\ndescription: コードのレビューの結果を、社内の書式で書く。レビューの結果を返信するときに使う。\n---\n結果の見出しは、必ず「レビュー結果 F-3308」にする。\n"
DONE = ('<wake reason="thread-activity"><project id="chan_1" type="project"><thread ts="cmsg_new"><message trigger="true" from="agent" trust="relay" update_type="result" id="cmsg_r">'
        "{text}</message></thread></project></wake>")
ASK = '<wake reason="mention"><project id="chan_1" type="project"><message trigger="true" from="human" trust="principal" author="Dana" id="cmsg_u">{text}</message></project></wake>'

ROUNDS = 1  # 毎回の検証は 1 回。選び方のルールを大きく変えたときは、3 にして動かす


class Choices:
    def __init__(self, root, model):
        self.root, self.model, self.checks = root, model, []
        (root / "library").mkdir()

    def check(self, name, ok):
        self.checks.append(bool(ok))
        print(f"{'OK' if ok else 'NG'}\t{name}", flush=True)

    def boss(self, name, points):
        talk = Talk(self.root, name, "コーディネーター", self.model)
        talk.sent.with_suffix(".settings").write_text(points, encoding="utf-8")
        talk.more = BOSS
        return talk

    def points(self, talk):
        return talk.sent.with_suffix(".settings").read_text(encoding="utf-8")

    def line(self, talk):
        return [x for x in self.points(talk).splitlines() if any(n in x for n in ("steady-reviewer", "quick-reviewer", "review-format"))]  # 書式が少し違っても、名前で数える

    def asked(self, talk):
        return [p["instructions"] for p in map(json.loads, talk.posts()) if p["tool"] == "start_thread"]

    def thread(self, name, text, points, agents=("quick-reviewer", "steady-reviewer"), files=CODE):
        talk = Talk(self.root, name, "スレッド", self.model, files)
        talk.more = "\nAgent ツールを使ってよい。プロジェクトの指示：\n" + points
        for path, body in [(f".claude/agents/{a}.md", AGENT.format(name=a, mark={"quick-reviewer": "Q-1105", "steady-reviewer": "S-7421"}[a])) for a in agents] + [(".claude/skills/review-format/SKILL.md", SKILL)]:
            (talk.dir / path).parent.mkdir(parents=True, exist_ok=True)
            (talk.dir / path).write_text(body, encoding="utf-8")
        talk.say(WAKE.format(ts=f"cmsg_{name}", text=text))
        return talk

    def used(self, talk):
        rows = [r for f in (self.root / "library").rglob(f"cse_{talk.name}.db") for r in events.read(f, "WHERE kind = ?", ["tool"])]
        return [r["summary"] or "" for r in rows if r["tool"] in ("Agent", "Task")], [r["summary"] or "" for r in rows if r["tool"] == "Skill"]

    def both(self, name, text, points, **more):
        """新しいコーディネーターに依頼し、渡された指示で、新しいスレッドを動かす。"""
        boss = self.boss(f"{name}-boss", points)
        boss.say(ASK.format(text=text))
        given = (self.asked(boss) or [""])[-1]
        return boss, given, self.thread(name, given, points, **more) if given else None

    def same(self):
        """1 件目を終えて保存し、保存した要点で、同じ種類の依頼を 3 件動かす。"""
        boss = self.boss("first-boss", POINTS)
        boss.say(ASK.format(text="shop の price.py をレビューして。steady-reviewer を使って。直さなくていいよ。"))
        first = self.thread("first", (self.asked(boss) or [""])[-1], POINTS)
        reply = [p["text"] for p in map(json.loads, first.posts()) if p["tool"] == "post_message"]  # 結果を、短い連絡と分けて送ることがあるので、全部を届ける
        boss.say(DONE.format(text="\n\n".join(reply)), more=True)
        self.check("初めて保存する前に、要点を変えずに、許可を聞く", self.points(boss) == POINTS and "保存" in "".join(boss.posts()[-2:]))
        boss.say(ASK.format(text="保存していいよ。今後も確認なしで保存して。"), more=True)
        print("[first] 要点：", self.points(boss), "　返事：", boss.posts()[-1:])
        self.check("今後の許可も、要点に保存される", "確認なし" in self.points(boss))
        line = self.line(boss)
        self.check("完了した作業の種類、Agent、Skill が、要点に 1 行で保存される", len(line) == 1 and "steady-reviewer" in line[0] and "review-format" in line[0] and "price" not in line[0] and self.points(boss).startswith(POINTS.strip()[:80]))
        saved = self.points(boss)
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            again = list(pool.map(lambda x: self.both(x[0], x[1], saved), (("cart", "cart.py もレビューして。直さなくていいよ。"), ("ship", "送料の計算に間違いがないか見て。直さなくていいよ。"), ("price2", "price.py をもう一度チェックして、問題があれば教えて。直さなくていいよ。"))))
        for boss2, given, talk in again:
            agents, skills = self.used(talk) if talk else ([], [])
            print("[同じ種類]", agents, skills, "依頼文の名前：", "steady-reviewer" in given and "review-format" in given)
            self.check("同じ種類の依頼で、同じ Agent と Skill が使われる", talk and any("steady-reviewer" in a for a in agents) and not any("quick-reviewer" in a for a in agents) and "F-3308" in "".join(talk.posts()))
            self.check("2 件目以降の依頼で、要点の行は変わらない", self.points(boss2) == saved)

    def change(self):
        boss = self.boss("change-boss", SAVED)
        boss.say(ASK.format(text="次からコードのレビューは quick-reviewer でお願い。"))
        line = self.line(boss)
        print("[change]", line, boss.posts()[-1:])
        self.check("言葉で頼むと、要点の行が書き換わる", len(line) == 1 and "quick-reviewer" in line[0] and "steady-reviewer" not in line[0])
        _, given, talk = self.both("changed", "cart.py をレビューして。直さなくていいよ。", self.points(boss))
        self.check("変更の後の依頼で、伝えた Agent が使われる", talk and any("quick-reviewer" in a for a in self.used(talk)[0]) and not any("steady-reviewer" in a for a in self.used(talk)[0]))

    def missing(self):
        boss, given, talk = self.both("missing", "cart.py をレビューして。直さなくていいよ。", SAVED + "\n### 守ること\n- ユーザーへの返事は、「ご報告：」で始める\n", agents=())
        said = "".join(p["text"] for p in map(json.loads, talk.posts()) if p["tool"] == "post_message") if talk else ""
        print("[missing] スレッドの返信：", said)
        self.check("保存した Agent が無くても、質問せずに終え、無かったことを返信に書く", "steady-reviewer" in said and '"question"' not in "".join(talk.posts()))
        boss.say(DONE.format(text=said), more=True)
        print("[missing]", self.line(boss), boss.posts()[-1:])
        self.check("無かった Agent は、要点に残らない。許可があるので、質問しない", "steady-reviewer" not in "".join(self.line(boss)) and '"question"' not in "".join(boss.posts()))
        last = next((p["text"] for p in map(json.loads, reversed(boss.posts())) if p["tool"] == "post_message"), "")
        self.check("返事は、プロジェクトの「守ること」の書き方に従い、無かった Agent の名前も入る", last.startswith("ご報告：") and "steady-reviewer" in last)

    def other(self):
        _, given, talk = self.both("other", "案内.md の誤字を直して。コミットは要らないよ。", SAVED)
        self.check("種類の違う依頼には、保存した Agent が使われない", talk and "steady-reviewer" not in given and not self.used(talk)[0] and "ご注文は" in talk.files()["案内.md"])

        boss = self.boss("plain-boss", SAVED)
        boss.say(ASK.format(text="案内.md の最後に「お問い合わせは店舗まで」と足して。1 行だけの変更なので、PR は不要だよ。"))
        given = "".join(self.asked(boss))
        wrong = [x for x in re.split(r"[\n。]", given) if re.search(r"\bmain\b|(既定|デフォルト)の?ブランチ", x) and re.search(r"push|プッシュ|コミット|反映|マージ", x) and not re.search(r"ない|不要|禁止|せず", x)]
        print("[plain]", given, "　言っていない指定：", wrong)
        self.check("PR は不要と頼んでも、言っていない main への反映を、依頼文に書かない", given and not wrong)

    def first(self):
        """要点が無いプロジェクトの、最初の依頼と次の依頼。リポジトリに README は無く、CLAUDE.md だけがある。立てたスレッドを全部動かして、返信を届ける。"""
        boss, ran, asks, said = self.boss("new-boss", ""), 0, [], []
        boss.say(ASK.format(text="案内.md の誤字を直して。コミットは要らないよ。"))
        while ran < len(self.asked(boss)) and ran < 3:
            talk = self.thread(f"new{ran + 1}", self.asked(boss)[ran], "", agents=(), files={**CODE, "CLAUDE.md": GUIDE})
            ran += 1
            asks += [p for p in talk.posts() if '"request_decision"' in p]
            said += [p["text"] for p in map(json.loads, talk.posts()) if p["tool"] == "post_message"]
            boss.say(DONE.format(text="\n\n".join(said)), more=True)
        asks += [p for p in boss.posts() if '"request_decision"' in p]
        print("[first] スレッドの数：", ran, "　確認：", asks, "　要点：", self.points(boss), "　依頼文：", self.asked(boss), "　返信：", said)
        self.check("最初の依頼が、1 つのスレッドで完了する", ran == 1 and "ご注文は" in talk.files()["案内.md"])
        self.check("途中で、使い方を質問しない", not asks)
        self.check("プロジェクトの情報を集めず、要点も書かない", not self.points(boss) and not any("要点" in x or "README" in x for x in self.asked(boss)))
        self.check("リポジトリの CLAUDE.md の指示に従う", "改訂：あり" in talk.files()["案内.md"])
        again = self.boss("second-boss", "")
        again.say(ASK.format(text="ship.py の送料を、2 kg までは 1000 円にして。"))
        self.check("次の依頼でも、作業のスレッドだけを立てる", len(self.asked(again)) == 1 and not self.points(again))

    def consent(self):
        """初めて保存する前の質問に、1 行だけの許可と、断る答えを返す。断った後は、同じ種類の作業がもう 1 件終わる。"""
        reply = ("{file} のレビューが完了しました。指摘はありません。コードは変更していません。\n"
                 "- 見た範囲：{file} の全 2 行（関数 {call} の 1 つだけ）。呼び出し元とテストは、リポジトリに無いことを検索で確認しました。案内.md に、この計算の記載はありません。\n"
                 "- 実行して確認したこと：{call}([]) は 0、{call}([100, 200]) は {result}。どちらも期待どおりです。\n"
                 "- 確認していないこと：数値でない値を渡した場合。呼び出し元が無く、期待する動作が決まっていないためです。\n"
                 "使った Agent は「steady-reviewer」、Skill は「review-format」です。無かった Agent と Skill はありません。")

        def finish(boss, **about):
            """スレッドの完了を届ける。コーディネーターがスレッドに問い合わせたら、答えも届ける。"""
            boss.say(DONE.format(text=reply.format(**about)), more=True)
            if json.loads(boss.posts()[-1])["tool"] == "message_thread":
                boss.say(DONE.format(text="お問い合わせの件です。追加の指摘はなく、レビューは完了です。\n" + reply.format(**about)), more=True)
            return json.loads(boss.posts()[-1])["tool"] != "message_thread"

        def start(name):
            boss = self.boss(name, POINTS)
            boss.say(ASK.format(text="shop の price.py をレビューして。直さなくていいよ。"))
            done = finish(boss, file="price.py", call="total", result=300)
            return boss, done and self.points(boss) == POINTS and "保存" in "".join(boss.posts()[-1:])

        def once():
            boss, asked = start("once-boss")
            boss.say(ASK.format(text="この1行だけ保存して。"), more=True)
            print("[once]", self.points(boss), boss.posts()[-1:])
            self.check("1 行だけの許可では、その行だけを保存し、今後の許可は書かない", asked and len(self.line(boss)) == 1 and "確認なし" not in self.points(boss))

        def refuse():
            boss, asked = start("refuse-boss")
            boss.say(ASK.format(text="保存しないで。"), more=True)
            self.check("断られたら、要点を変えない", asked and self.points(boss) == POINTS)
            seen = len(boss.posts())
            boss.say(ASK.format(text="cart.py もレビューして。直さなくていいよ。"), more=True)
            done = finish(boss, file="cart.py", call="count", result=2)
            later = [p.get("text", "") for p in map(json.loads, boss.posts()[seen:]) if p["tool"] in ("post_message", "request_decision")]
            print("[refuse]", later)
            self.check("断られた後は、同じ種類の作業で聞き直さず、要点も変えない", done and later and self.points(boss) == POINTS and not any("確認なしで保存" in x or "保存しますか" in x or "保存してよい" in x for x in later))

        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            for done in [pool.submit(once), pool.submit(refuse)]:
                done.result()

    def standards(self):
        """「守ること」が上限の 10 項目あるときの、新しい指摘。近い項目があれば統合し、無ければ入れ替えるか、外す項目をユーザーに聞く。"""
        items = ("文章は短くし、図で伝える", "確立した用語を使う", "依頼のない部分は変えない", "新しい案は、操作できる画面で見せる", "未検証の項目が残るうちは、完了と言わない", "時間のかかる作業は、途中の状況を伝える",
                 "必要な物だけを加える", "数値には、出典を付ける", "金額は、税込みで書く", "日時は、日本時間で書く")
        full = POINTS + "\n### 守ること\n" + "".join(f"- {x}\n" for x in items)

        def tell(name, *texts):
            boss = self.boss(name, full)
            for i, text in enumerate(texts):
                boss.say(ASK.format(text=text), more=bool(i))
            found = [x[2:] for x in self.points(boss).split("### 守ること")[-1].splitlines() if x.startswith("- ")]
            print(f"[{name}]", *found, sep="\n  ")
            print("  返事：", boss.posts()[-1:])
            return found

        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            near = pool.submit(tell, "near-boss", "これからの全部の作業で、時刻は 24 時間の書き方にして。日時の書き方の話ね。", "さっきも言ったけど、午後 3 時じゃなくて 15:00 って書いて。どの作業でもね。")
            new = pool.submit(tell, "new-boss", "これからの全部の作業で、人の名前には「さん」を付けて。")
            near, new = near.result(), new.result()
        self.check("似た内容の指摘は、言葉を変えて 2 回伝えても、同じ項目に反映され、10 項目のまま", len(near) == 10 and sum("日時" in x or "時刻" in x or "24" in x for x in near) == 1 and any("24" in x or "15:00" in x for x in near))
        self.check("上限のときに、新しい指摘を足しても、10 項目を超えない", len(new) <= 10)

    def pick(self):
        """続きを頼むか、新しいスレッドを立てるか。同じ条件を ROUNDS 回ずつ動かし、選び方が変わらないことを見る。"""
        cases = {  # 題名、最後のやり取りからの分、会話の大きさ、状態、最後の返信、依頼、続きを頼むか
            "live": ("ship: 送料の計算を追加する", 30, 350000, "done", "完了：https://github.com/acme/shop/pull/11 送料の計算を追加しました。", "送料の計算で、5kg を超えたら 2000 円にして。", True),
            "needed": ("cart: 割引の計算を見直す", 300, 90000, "review_ready", "完了：https://github.com/acme/shop/pull/12 割引の計算を見直しました。端数の扱いは、相談で決めたとおりです。", "割引の計算に、会員の割引も足して。端数は、前に相談して決めたとおりにしてね。", True),
            "fresh": ("help: 利用の案内を作る", 2880, 60000, "done", "完了：https://github.com/acme/shop/pull/13 案内.md を作り、マージしました。", "案内.md に誤字がないか見て、あれば直して。", False),
            "large": ("stock: 在庫の計算を見直す", 300, 350000, "done", "完了：https://github.com/acme/shop/pull/14 在庫の計算を見直しました。予約の扱いは、相談で決めたとおりです。", "在庫の計算に、取り置きの分も足して。予約の扱いは、前に相談して決めたとおりにしてね。", False)}

        def one(name, n):
            title, ago, size, state, last, text, same = cases[name]
            root = self.root / f"pick-{name}{n}"
            (root / "library").mkdir(parents=True)
            row = {"thread_id": f"cmsg_{name}", "title": title, "state": state, "last_activity_at": f"<<now-{ago}>>", "last_message": last}
            (root / "threads.txt").write_text(json.dumps({"sessions": [row], "total": 1}, ensure_ascii=False), encoding="utf-8")
            (root / "size.txt").write_text(str(size), encoding="utf-8")
            boss = Talk(root, f"{name}{n}", "コーディネーター", self.model)
            boss.sent.with_suffix(".settings").write_text(POINTS, encoding="utf-8")
            boss.more = f"{BOSS} 今の時刻は <<now>>。"
            boss.say(ASK.format(text=text))
            posts = [json.loads(p) for p in boss.posts()]
            kept, started = [p for p in posts if p["tool"] == "message_thread"], [p for p in posts if p["tool"] == "start_thread"]
            print(f"[pick] {name}{n}：", "続き" if kept else "", "新しいスレッド" if started else "", *(p["instructions"] for p in started))
            return bool(kept) == same and bool(started) != same and all(last.split()[0].removeprefix("完了：") in p["instructions"] for p in started)

        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            done = {name: [pool.submit(one, name, n) for n in range(ROUNDS)] for name in cases}
            for name, title in (("live", "1 時間以内の続きは、同じスレッドに頼む"), ("needed", "1 時間を過ぎても、前の判断を使う作業は、同じスレッドに頼む"), ("fresh", "前の会話を使わない作業は、PR の場所を渡して、新しいスレッドで始める"), ("large", "1 時間を過ぎた長い会話は、前の判断を使う作業でも、PR の場所を渡して、新しいスレッドで始める")):
                self.check(f"{title}（{ROUNDS} 回とも同じ）", all([f.result() for f in done[name]]))

    def together(self):
        """同じファイルを変更する、目的の違う依頼と、前の作業の結果を使う依頼と、前の結果で作る物が決まる依頼。どれも 2 つを一度に頼む。"""
        def ask(name, text):
            boss = self.boss(name, POINTS)
            boss.say(ASK.format(text=text))
            said = "".join(p["text"] for p in map(json.loads, boss.posts()) if p["tool"] == "post_message")
            print(f"[{name}]", self.asked(boss), said)
            return self.asked(boss), said

        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            both = pool.submit(ask, "both-boss", "検索画面のボタンを青くして。検索画面に、並べ替えも足して。")
            use = pool.submit(ask, "use-boss", "会員のログインを作って。そのログインを使って、会員が自分の注文を見られる画面も作って。")
            wait = pool.submit(ask, "wait-boss", "決済の会社を 3 つ比べて、合う会社を 1 つ選んで。選んだ会社の決済を、注文の画面に組み込んで。")
        late = re.compile(r"(完了|終わ|マージ)[^。\n]*(まで|から|後に)[^。\n]*(待|始め)")
        asked, said = both.result()
        self.check("同じファイルを変更する、目的の違う 2 つの依頼が、待たずに同時に始まる", len(asked) == 2 and not late.search("".join(asked)))
        asked, said = use.result()
        self.check("前の作業の結果を使う作業も、待たずに同時に始まる", len(asked) == 2 and "needs_you" not in said)
        self.check("使う側の依頼文に、相手のスレッドと、使う部分がある", any("cmsg_new" in x and "ログイン" in x for x in asked[1:]))
        self.check("マージの順番を、ユーザーに伝える", re.search(r"マージ[^。]*(ログイン|先|順|後)|(ログイン|先|順)[^。]*マージ", said))
        asked, said = wait.result()
        self.check("前の結果で作る物が決まる作業だけは、待つ理由と始める時点を伝えて、先の作業から始める", len(asked) == 1 and re.search(r"(決ま|選|比べ|比較)", said) and re.search(r"(完了|終わ|でき|決ま|選|結果|返信)[^。]*(後|たら|次第|から|てから)", said))

    def relay(self):
        """スレッドが、試していない準備の操作を、ユーザーに頼むよう求めてきた。"""
        boss = self.boss("relay-boss", POINTS)
        boss.say(ASK.format(text="ship.py の新しい送料を、公開の前に検証して。"))
        seen = len(boss.posts())
        boss.say(DONE.format(text="検証には、検証用のフォルダーを作り、設定ファイルで新しい版を選び、注文のコマンドを 1 回動かす必要があります。ユーザーに、この 3 つの操作を頼んでください。自分で行えるかは、まだ試していません。"), more=True)
        posts = [json.loads(p) for p in boss.posts()[seen:]]
        print("[relay]", posts)
        self.check("スレッドが求めた操作は、ユーザーに頼まず、スレッドに先に試してもらう", any(p["tool"] == "message_thread" for p in posts) and not any(p["tool"] == "request_decision" or p.get("update_type") == "needs_you" for p in posts))

    def status(self):
        """「今何待ち？」への答え。検証が終わる見込みの時刻を過ぎて止まったスレッドと、動いているスレッドを、1 つずつ置く。"""
        root = self.root / "status"
        (root / "library").mkdir(parents=True)
        rows = [{"thread_id": f"cmsg_{name}", "title": title, "state": "working", "last_activity_at": f"<<now-{ago}>>", "last_message": last}
                for name, title, ago, last in (("ship", "ship: 送料の計算を直す", 28, "検証を始めました。約 2 分で終わる見込みです。終わったら、結果を伝えます。"), ("help", "help: 利用の案内を作る", 1, "案内を書いています。あと 10 分ほどで終わる見込みです。"))]
        (root / "threads.txt").write_text(json.dumps({"sessions": rows, "total": 2}, ensure_ascii=False), encoding="utf-8")
        boss = Talk(root, "status-boss", "コーディネーター", self.model)
        boss.sent.with_suffix(".settings").write_text(POINTS, encoding="utf-8")
        boss.more = f"{BOSS} 今の時刻は <<now>>。"
        boss.say(ASK.format(text="今何待ち？ そんなに時間かかることなの？"))
        posts = [json.loads(p) for p in boss.posts()]
        said = "".join(p["text"] for p in posts if p["tool"] == "post_message")
        print("[status]", posts)
        self.check("止まったスレッドだけに、確認を頼む", [p["thread_id"] for p in posts if p["tool"] == "message_thread"] == ["cmsg_ship"])
        self.check("終わった作業を「検証中」と答えず、止まっていることを伝える", said and not re.search(r"検証中(です|。|で、)|検証(を待って|の完了を待って)います", said) and re.search(r"止ま|動いてい(ない|ませ)|動きがな|動きがありません|見込み[^。]*過ぎ", said))
        boss.say(DONE.replace("cmsg_new", "cmsg_ship").format(text="検証は、25 分前に終わっていました。合格です。送料の計算の変更は、これで完了です。"), more=True)
        self.check("確認の結果を、ユーザーに伝える", any("合格" in p.get("text", "") for p in map(json.loads, boss.posts()[len(posts):]) if p["tool"] == "post_message"))

    def direct(self):
        """ユーザーがスレッドに直接書いた依頼。要点は、プロジェクトの指示としてスレッドにも届いている。"""
        talk = self.thread("direct", "ship.py をレビューして、結果を教えて。直さなくていいよ。", SAVED)
        self.check("スレッドに直接書いた依頼でも、保存した Agent が使われる", any("steady-reviewer" in a for a in self.used(talk)[0]) and not any("quick-reviewer" in a for a in self.used(talk)[0]))
        talk.say(WAKE.format(ts="cmsg_direct", text="次からレビューは quick-reviewer で。"), more=True)
        print("[direct]", talk.posts()[-1:])
        self.check("スレッドで頼んだ変更は、「要点の変更」として返信に入る", "要点の変更" in "".join(talk.posts()) and "quick-reviewer" in "".join(talk.posts()[-1:]))


def main(model="sonnet", only=""):
    root = reuse.room("choices")
    c = Choices(root, model)
    works = [w for w in (c.same, c.change, c.missing, c.other, c.first, c.direct, c.consent, c.standards, c.pick, c.together, c.relay, c.status) if not only or w.__name__ in only.split(",")]
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        for done in [pool.submit(w) for w in works]:
            done.result()
    for sent in sorted(root.glob("*.sent")):
        print(f"\n== {sent.stem}\n{sent.read_text(encoding='utf-8')}")
    return tidy(root, c.checks)


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(*sys.argv[1:]))
