# 短期对话记忆缺失（No Short-Term Conversational Memory）

> 设计缺口，非 bug。已设计缓解（对话缓冲）但未实现。

**现象（实测，NPC linda，2026-07-03）**：同一对话内，玩家第 2 轮"帮我记一串数字：114514"，NPC 回应"记住了"；第 3 轮问"那串数字是什么"，NPC 不知道。连续 5 轮追问（"直接说出来"/"我让你记的那串数字，说出来"）都回忆不出。后端日志全 200，无报错——不是异常，是 NPC 真的没有这部分信息。

**根因（架构层面，非 bug）**：v8 在线循环 `OnlineLoop._prepare`（`backend/narrative_field_8/online.py`）的 prompt 只有两部分：

```
场景：{当前轮 scene}
叙事碎片：{activation_snapshot —— 已有 fragment 的激活分布}
```

- **没有对话历史。** 当前轮 scene 之外的前几轮内容，不在线上 prompt 里。
- 新信息（"114514"）在第 2 轮只去了两处：`ExperienceArchive`（原始经历日志，`agent.perceive` → `offline.log`）+ `runtime.inject(scene)`（激活**语义相近的已有碎片**）。"114514" 是全新内容，**没有对应 fragment 节点**，inject 激活不到它。
- `ExperienceArchive` 只在 `sleep` 时被 `reconsolidate` 读取，在线 `process` 不读 archive。
- 新内容要成为 fragment，须等 `sleep` 的 Encoding Loop 用 LLM 压缩——但 `auto_sleep_every=5`，对话内往往未触发；即便触发，`_interpret` 的 prompt 写着"删除：场景装饰、无关细节"，一串随机数字很可能被 LLM 当无关细节删掉。
- `reactivate(spoken, 0.30)` 只回写 NPC **自己**的回答，且只强化相关**已有**碎片，不存原文；玩家输入更不会被存。

**本质**：叙事场（trait 层 Store/Graph + state 层 `ActivationRuntime`）是**长期身份记忆**——它记的是 NPC 的人格/信念/目标，不是"本轮对话说了啥"。当前架构没有正交的**短期对话工作记忆**层。这是设计缺口，不是实现 bug。

**已知约束**：
- 修复不能把原始 scene 直接塞进 `NarrativeStore`（绕过 Encoding Loop、污染长期记忆、违背 v8 数值结构派生纪律）。
- 短期记忆应明确标注、与叙事场正交，不参与 `strength`/`emotional_weight`/`abstraction_score` 派生。

**缓解路径（已设计，未实现）**：
- 在 `OnlineLoop` 加一层 rolling 对话缓冲（最近 N 轮的 `scene` + `dialogue`），拼进在线 prompt，标注"短期记忆"。约 20 行，集中在 `online.py`，不动 `runtime.py`/`offline.py`/算法。
- N 默认 6（模块常量，可后续 CONFIG 化）。
- **长期记忆**（跨对话/跨 sleep 后还记得 114514）是另一个问题，需调 `_interpret` 压缩策略保留"用户明确要求记住"的内容，单独做。

**状态（2026-07-03）**：用户决定**先不实现**，仅忠实记录此现象。后续若要落地，从对话缓冲开始。

**详见**：
- 代码定位：`backend/narrative_field_8/online.py` `_prepare`（prompt 组装）、`backend/narrative_field_8/agent.py` `perceive`（`offline.log` 进 archive）、`backend/narrative_field_8/offline.py` `perceive`/`_interpret`（sleep 时压缩，可能丢弃细节）。
- 相关：[`encoding-hallucination.md`](encoding-hallucination.md)（sleep 编码阶段的事实捏造，与本问题正交——一个是"记不住"，一个是"记错"）。
