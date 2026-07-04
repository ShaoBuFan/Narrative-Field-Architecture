# 开放问题（Open Problems）

> 当前未解决的关键问题。这里只记问题本身与已知约束/缓解路径；完整构想见 [`../thinking/`](../thinking/)。

## 问题清单

- [编码幻觉（Encoding Hallucination）](encoding-hallucination.md) —— L1+L2 已由 v8 Encoding Loop 实现（压缩注入场 + 迭代收敛）；L3（Narrative Constraint Engine）未做。
- [短期对话记忆缺失（No Short-Term Conversational Memory）](short-term-conversation-memory.md) —— 在线 prompt 只有当前轮 scene + 已有碎片激活，无对话历史；同一对话内刚说的内容（如一串数字）在 sleep 编码前回忆不出。设计缺口，非 bug。
- [信念强度不追踪经由 tension 中转的背叛（Belief Strength Ignores Tension-Mediated Contradiction）](belief-strength-tension-gap.md) —— strength 只数 neutral 事件、contradicts 不翻转符号，tension 承载的矛盾对信念强度零贡献；linda 实测 trust 在被 6 条 tension contradicts（均触顶 3.0）否定时反升至 0.78。
