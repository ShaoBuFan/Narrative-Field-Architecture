# 编码幻觉（Encoding Hallucination）

> **状态**：L1+L2 已由 v8 Encoding Loop 实现（压缩现在注入场 + 迭代收敛）；**L3（Narrative Constraint Engine / least-revision）未做**。本条仍开放于 L3。

## 问题

编码幻觉：Experience → Fragment 的压缩阶段，LLM 可能凭空捏造原文不存在的事实（如玩家问"老板女儿怎么样"，却压缩出"我是老板女儿的父亲"），并写入长期记忆。

为何比回答幻觉更严重：回答幻觉是一次性的，下一轮可纠正；编码幻觉的错误**持久化**进 Belief/Goal，污染所有下游推理。

## v7 的缺口（v8 之前）

v7 的 `compress_and_store()` 压缩时**没有 Narrative Field 参与**——LLM 只看 raw 文本，无接地、无迭代、无 confidence floor。这与 `reconsolidate()`（已具备 `activate` 邻居 + 信念上下文 + `grounded_in` 防混淆 + confidence 门槛）形成对照。

## v8 的缓解（L1+L2 已落地）

v8 把 `compress_and_store` 重写为 `OfflineLoop.perceive`（Encoding Loop），落地了 L1+L2：

- **L1 grounding-port**：新经历先 `runtime.inject` 注入持久场，LLM 在 `activation_snapshot`（场此刻真实激活分布）中同化新经历，而非看裸文本。冷启动/空场不阻塞。
- **L2 迭代收敛**：≤3 次迭代——`_interpret`（LLM 同化）→ `_prediction_error`（解释 embedding vs `field_center` cosine）→ 误差高则 `reactivate` → 收敛判据：`pred_error < 0.45` 或 `convergence_score ≥ 0.85`（最近两步激活分布余弦）→ 提交。

详见 [`../settled/v8-migration.md`](../settled/v8-migration.md) 与 [`../thinking/11-from-narrative-memory-to-narrative-cognition.md`](../thinking/11-from-narrative-memory-to-narrative-cognition.md) §9。

## 剩余：L3 未做

L1+L2 大幅缓解但未完全消除编码幻觉——LLM 仍可能在场激活下编造（grounding 降低概率，未根除）。**L3（Narrative Constraint Engine / least-revision）**：对一条 Experience 生成 K 个候选解释，代码对每个算结构修改成本（新增碎片数、翻转信念极性数、新增边数、与 semantic_center 对齐、与现有信念矛盾数），选 cost 最小者写入。"修改成本"可结构派生，是项目纪律（LLM 不提供数值）与一致性压力的交汇点。未实现。

## 已知约束（设计纪律，不可破坏）

- 数值必须结构派生——LLM 只给候选 + 置信度，不给数值。
- L3 的成本度量全部由图结构派生。

## 详见

- 问题与缓解路径（问题侧）：[`../thinking/10-encoding-hallucination-and-narrative-convergence.md`](../thinking/10-encoding-hallucination-and-narrative-convergence.md)
- 哲学推进（Memory→Cognition、双 Focus、Assimilation、Revision Cost）：[`../thinking/11-from-narrative-memory-to-narrative-cognition.md`](../thinking/11-from-narrative-memory-to-narrative-cognition.md)
- 行动级拆解（v7 时期，L1/L2 部分已被 v8 超越）：[`../thinking/action-encoding-hallucination.md`](../thinking/action-encoding-hallucination.md)
- v8 落地记录：[`../settled/v8-migration.md`](../settled/v8-migration.md)
- 当前代码定位与限制：[`../../CLAUDE.md`](../../CLAUDE.md)「Known Limitations」段
