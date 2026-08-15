# Narrative Field 思想沉淀（一）—— 从「叙事记忆」到「叙事认知」

> 版本：2026-06-28 思想沉淀 v1.0
>
> 本文并非功能设计文档，而是对近期关于 Narrative Field 底层认知哲学讨论的总结。它回答的是：Narrative Field 到底是什么，它为什么这样设计，以及未来应该朝什么方向演化。
>
> 性质：思考沉淀类文档，描述方向与构想，**不保证与当前代码一致**。与 [`design/`](../design/) 描述性文档（与源码 1:1 核对）区分。
>
> 与同目录 [`10-encoding-hallucination-and-narrative-convergence.md`](./10-encoding-hallucination-and-narrative-convergence.md) 的关系：那篇提出"编码幻觉"问题与 L1→L2→L3 缓解路径；本篇是其**哲学层面的进一步推进**——把问题从 Memory 重新定位为 Perception，给出两个 Focus 的划分、Assimilation 的重命名、Least Revision 的信息论基础，以及 L2 收敛判据（Global Narrative Revision Cost）的真正答案。

## 前言

过去一段时间，我们一直在优化 Narrative Field。

最开始，我们关注的是：

- Memory 如何存储？
- Fragment 如何组织？
- Graph 如何构建？
- Belief 如何形成？
- Goal 如何更新？

这些问题都属于记忆系统（Memory System）。

直到最近的实验，我们遇到了一个以前从未真正意识到的问题。

玩家输入：

> 老板女儿怎么样？

系统却编码成：

> 玩家是老板女儿的父亲。

这个错误不是发生在回答阶段。

而是在长期记忆形成之前。

也就是说：系统在理解世界的时候，就已经理解错了。

这意味着：问题已经不属于 Memory，而属于 **Perception（感知）**。

也是这一刻，我们意识到：Narrative Field 需要的不只是 Memory，它需要真正的 **Narrative Cognition（叙事认知）**。

---

## 一、真正的问题不是幻觉，而是编码幻觉

LLM 的普通幻觉发生在：

```
Memory → Reasoning → Language
```

这类错误通常不会污染长期记忆。

但是现在的问题不同。Narrative Field 当前流程：

```
Experience → Compression → Fragment → Store
```

Compression 由 LLM 完成。如果 Compression 出错，错误直接写入长期记忆。

之后：

```
Belief → Goal → Planning → Conversation
```

全部建立在错误 Narrative 上。

因此：**Encoding Hallucination 比普通幻觉危险得多**——它污染的是整个认知系统。

---

## 二、为什么会产生编码幻觉？

根本原因不是 Prompt，也不是 Fragment。

真正原因只有一句话：

> **Experience 被孤立理解了。**

例如「老板女儿怎么样？」——Compression 看见的只有这一句话。于是 LLM 只能依赖自己的统计规律。它理解的是互联网，而不是 NPC 当前拥有的人生。

所以它会自动补全："玩家就是父亲。"

这并不是 AI 在"撒谎"，而是：它没有任何 Narrative 可以约束自己的解释。

---

## 三、人类为什么很少这样理解？

我们最初提出一个观点：人类也是依靠记忆抵抗幻觉。后来我们意识到这句话其实还不完整。

真正的人脑不是：

```
听一句话 → 理解 → 想起记忆
```

而是：

```
听到："老板"      → 老板相关记忆开始激活
听到："女儿"      → 家庭关系继续激活
听到："怎么样"    → 整个记忆共同参与理解 → 形成解释
```

也就是说：**记忆并不是理解之后参与，而是理解本身就是记忆参与的过程。**

这是整个项目思想最大的转折点。

---

## 四、Reading Focus 的诞生

因此，Compression 前必须增加新的模块：**Reading Focus**。

它回答的问题不是"我现在应该想什么？"，而是：

> **为了理解这条新的 Experience，我应该先想起什么？**

Reading Focus 与回答阶段的 Focus 完全不同：

- 回答阶段：属于 **Thinking**。
- 编码阶段：属于 **Perception**。

因此 Narrative Field 将拥有两个 Focus：

- **Reading Focus** —— 负责理解世界。
- **Thinking Focus** —— 负责回答世界。

这是两个独立认知过程。

> 与当前实现对照：现有 `online.py` 的 Focus（`activate` + 图扩展）是无状态单次的 Thinking Focus，服务于回答。Reading Focus 是尚不存在的、服务于编码/感知的新模块。二者的"Focus"同名但属不同认知阶段，不可简单复用——这正是 [`action-encoding-hallucination.md`](./action-encoding-hallucination.md) 中"L2 迭代收敛 ≠ 复用在线 Focus 系统"这条纪律的来源。

---

## 五、Compression 已经不是 Compression

随着 Reading Focus 的出现，Compression 的定义发生了变化。

以前：Compression 是 `Experience → Summary`。

现在：Compression 应该是 `Experience + Narrative → Updated Narrative`。

因此 "Compression" 已经不再准确。更合理的名字应该是：

> **Narrative Assimilation（叙事同化）**

新的经历不是被压缩，而是被整个 Narrative 吸收。这是 Piaget 意义上的 Assimilation。

这也是整个 Narrative Field 与传统 Memory 最大的区别。

---

## 六、Narrative Constraint

Reading Focus 并不能完全消除幻觉。

因此：Assimilation 后不能立即写入 Memory，必须增加 **Narrative Constraint**。

它回答的问题不是"文本对不对？"，也不是"有没有关键词？"，它真正回答的是：

> **这条 Narrative 能不能自然融入当前 Narrative Field？**

这里没有 JSON，没有 Rule Engine，没有事实数据库。只有 **Narrative 对 Narrative 的约束**。

---

## 七、最小叙事修正原则（Principle of Least Revision）

讨论过程中，我们逐渐形成了一条新的核心原则：

> **任何新的 Experience，都应该寻找一个能够解释它，同时对已有 Narrative Field 修改最少的解释。**

例如，已有：

```
老板 / 老板妻子 / 老板女儿 / 老板是父亲 / 玩家单身
```

输入："老板女儿怎么样？"

- **解释一**：玩家询问老板关于女儿近况。无需修改 Narrative，代价极低。
- **解释二**：玩家其实是老板女儿父亲。需要增加"玩家结婚 / 玩家有孩子 / 老板不是父亲 / ……"，整个 Narrative 大量重构，代价极高。

因此应当拒绝解释二。这就是 Principle of Least Revision。

---

## 八、它真正的本质是什么？

后来我们进一步意识到：Least Revision 不只是经验法则，它实际上具有**信息论意义**。

当前 Narrative Field 可以理解为：整个 NPC 对世界的**先验分布**。

新的 Experience 应该寻找：能够让当前先验分布**改变最小**的解释。

因此真正优化的不是 Experience，而是 Narrative 整体。Narrative 不断更新，但每次更新都尽可能保持整体连续性。

---

## 九、真正的收敛是什么？

最开始我们认为：收敛 = Reading Focus 激活图不再变化。

后来发现这是错误的——它只能说明记忆没有变化，不能说明理解正确。

后来又提出：统计高强度 Belief 的矛盾数量。这个方案更进一步，但仍然存在问题。

如果未来真的发生了重大事件——例如 NPC 一直相信"John 是好人"，后来"John 杀人"。如果系统为了减少矛盾而拒绝新的 Experience，那么它就会形成**确认偏误（Confirmation Bias）**。

因此：真正应该最小化的不是矛盾数量，而是

> **整体叙事修正成本（Global Narrative Revision Cost）**

Belief 只是 Narrative 的一部分。Revision Cost 应综合考虑：

- Experience
- Belief
- Goal
- Graph
- Entity
- Relationship

新的 Experience 有可能改变 Belief。**Belief 不能永远压倒 Experience**，否则系统将失去学习能力。

> 这正是 [`action-encoding-hallucination.md`](./action-encoding-hallucination.md) 中标注为"L2 未解决"的收敛判据的答案：L2 的判据不是激活图稳定、也不是 Belief 矛盾计数，而是 Global Narrative Revision Cost——而 Revision Cost 的度量依赖 L3（Narrative Constraint Engine）。

---

## 十、compress_and_store 的真正定位

过去：`compress_and_store` 只是存储。

现在：它其实是整个认知系统最重要的一步。它不是 Storage，而是 **Perception**。

Narrative Field 最大的创新点，很可能不是 Memory，而是 Perception。

真正的流程应变为：

```
Experience → Reading Focus → Narrative Assimilation → Narrative Constraint → Store → Reasoning
```

也就是说：Memory 不再只是保存过去，Memory 开始参与理解现在。

> 与当前实现对照：v8 已把 `compress_and_store` 重写为 `OfflineLoop.perceive`（Encoding Loop，`backend/narrative_field_8/offline.py`）——压缩现在注入持久场、迭代解释、预测误差收敛，上述五步流程的 L1+L2 已落地。L3（Narrative Constraint Engine）仍未实现。详见 `docs/settled/v8-migration.md`。

---

## 十一、Narrative Field 的真正目标

至此，我们重新定义了整个项目。

Narrative Field 不再是一个长期记忆系统，不是一个知识图谱，更不是一个 Agent Memory。

它真正要模拟的是：

> **一个持续自组织、自解释、自修正的叙事认知系统。**

NPC 并不是保存故事，NPC 是利用已有故事理解新的故事。

Narrative 不是历史，**Narrative 就是认知本身**。

---

## 十二、未来方向

未来整个项目的发展方向已经逐渐清晰：

1. **第一阶段**：构建 Narrative Memory。
2. **第二阶段**：构建 Narrative Cognition。
3. **第三阶段**：让 Narrative 自组织形成稳定人格。
4. **第四阶段**：让 Personality、Belief、Goal、Emotion 全部由 Narrative 自然涌现。

最终：NPC 的行为将不再来自 Prompt、规则、数据库，而来自整个 Narrative Field 在长期演化过程中形成的**一致性压力**。

当 Narrative 足够丰富时，幻觉将不需要依赖规则去禁止——因为整个 Narrative 已经拥有了抵抗幻觉的能力。

---

## 结语

这次讨论最大的收获，并不是找到了一种新的算法，而是 Narrative Field 的定位发生了变化。

过去，我们一直认为：

> **文本即记忆（Text is Memory）。**

现在，我们认为这句话还可以继续向前一步：

> **记忆参与感知（Memory participates in Perception）。**

甚至最终可以进一步概括为：

> **叙事即认知（Narrative is Cognition）。**

这不是一句口号，而是整个 Narrative Field 后续所有架构设计都应遵循的第一原则。
