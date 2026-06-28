# 开放问题（Open Problems）

> 当前未解决的关键问题。这里只记问题本身与已知约束/缓解路径；完整构想见 [`../thinking/`](../thinking/)。

## 1. 编码幻觉（Encoding Hallucination）

**问题**：`compress_and_store()` 在 Experience → Fragment 的压缩阶段**没有 Narrative Field 参与**——LLM 只看到原始文本，因此可能凭空捏造原文中不存在的事实（如玩家问"老板女儿怎么样"，却压缩出"我是老板女儿的父亲"），并写入长期记忆。

**为何比回答幻觉更严重**：回答幻觉是一次性的，下一轮可纠正；编码幻觉的错误**持久化**进 Belief/Goal，污染所有下游推理。

**对照**：`reconsolidate()` 已具备接地约束（`activate` 邻居 + 信念上下文 + `grounded_in` 防混淆 + confidence 门槛），而压缩阶段没有任何这类保护。

**已知约束（设计纪律，不可破坏）**：
- 任何修复都必须保持数值**结构派生**——LLM 只给候选 + 置信度，不给数值。
- 迭代收敛 ≠ 复用在线 Focus 系统（Focus 是无状态单次通过）。

**缓解路径（L1 → L2 → L3，见 [`../thinking/`](../thinking/)）**：
- **L1**：grounding-port——让压缩能看到 `activate` 邻居与信念上下文。
- **L2**：迭代收敛——收敛判据已明确为 **Global Narrative Revision Cost**（整体叙事修正成本），见 [`../thinking/11-from-narrative-memory-to-narrative-cognition.md`](../thinking/11-from-narrative-memory-to-narrative-cognition.md) §9。其度量实现仍依赖 L3。
- **L3**：最小修订 / Narrative Constraint Engine——least-revision 原则（信息论基础见同文 §8）。

**详见**：
- 问题与缓解路径（问题侧）：[`../thinking/10-encoding-hallucination-and-narrative-convergence.md`](../thinking/10-encoding-hallucination-and-narrative-convergence.md)
- 哲学推进（Memory→Cognition、双 Focus、Assimilation、Revision Cost）：[`../thinking/11-from-narrative-memory-to-narrative-cognition.md`](../thinking/11-from-narrative-memory-to-narrative-cognition.md)
- 行动级拆解：[`../thinking/action-encoding-hallucination.md`](../thinking/action-encoding-hallucination.md)
- 当前代码定位与限制：[`../../CLAUDE.md`](../../CLAUDE.md)「Known Limitations」段
