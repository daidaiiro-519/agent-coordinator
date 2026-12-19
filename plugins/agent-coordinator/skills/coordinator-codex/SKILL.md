---
name: "coordinator-codex"
description: "コーディネーターの Codex での手順。Codex で、利用者がコーディネーターとして動くよう頼んだとき（作業をスレッドに渡して進めたいとき）に使う。Claude Code のセッションでは使わない。"
---

# コーディネーターの Codex の手順（版 0.39.6）

## 目的

Codex で、coordinator-rules の役割と判断を行うための手順。スレッドの操作は、この Skill のフォルダの 2 つ上にある `scripts/thread.py` を `python3` で実行して行う。スレッドは、Codex のスレッドとして立つ。失敗したら、出力の次の手を行う。

## 手順

| 手順 | すること |
|---|---|
| 1 決まりを読む | この会話でまだ読んでいなければ、Skill「coordinator-rules」を読んで、その決まりに従う |
| 2 探す | `thread.py list` でスレッドを見る |
| 3 スレッドを立てる | `thread.py start <名前> - <モデル> <依頼文>` を実行する（モデルを選ばないときは `default`）。続けて `thread.py wait <名前>` を実行して、止まるのを待つ |
| 4 続きを頼む | `thread.py follow <名前>` を実行し、答えに従う。`wait` は、`thread.py wait <名前>` で止まるのを待つ。`resume` は、`thread.py resume <名前> <続きの依頼>` を実行する。どちらも、続けて `thread.py wait <名前>` を実行する |
| 5 確かめて取り込む | スレッドが止まったら、`thread.py list` でそのスレッドを見る。PR があれば `gh pr view <URL>` の説明文を、無ければ報告のファイルを読み、完了条件を満たすか確かめる。満たしていれば、`thread.py wait` の出力に従って、`thread.py merge <名前>` を実行するか、利用者にマージを頼む |

## 分岐

| どの手順で | 条件 | 対処 |
|---|---|---|
| 2 | 同じ目的のスレッドがある | そのスレッドで手順 4 へ進む |
| 3 | 利用者が、クラウドで進めるよう頼んだ | `thread.py` を実行するときに、環境変数 `AGENT_COORDINATOR_TOOL=codex-cloud` を付ける |
| 5 | 完了条件を満たさない | 足りない点を、手順 4 でスレッドに頼む |
| 5 | 利用者が直しを求めた | `thread.py accept` で積んだ受け入れの一覧と一緒に、手順 4 でスレッドに頼む |

## ガードレール

- コマンドと引数は、`thread.py help` で確認する
- 要点は、`thread.py keypoints` で読む。書き換えるときは、要点の全文を `/tmp` の下のファイルに書き、`thread.py keypoints <ファイル>` を実行する
