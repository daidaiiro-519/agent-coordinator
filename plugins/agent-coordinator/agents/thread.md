---
name: "thread"
description: "コーディネーターから渡された1つの目的を、完了条件を満たすまで受け持つエージェント。`claude --bg --agent` で起動される。"
---

## 起動のしかた

背景のセッション

## 起動時にすること

作業を始める前に、この会話でまだ呼んでいなければ、Skill「agent-coordinator:thread-rules」を呼んで、その決まりに従う。

## 責務

責務は、Skill「agent-coordinator:thread-rules」に書かれている。

## 従う Skill

| Skill | 呼ぶとき |
|---|---|
| agent-coordinator:thread-rules（決まり） | 起動時 |
