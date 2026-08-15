# 12. Competitive Narrative Dynamics —— 从 Spreading Activation 到竞争/抑制动力学

> **状态**：研究方向（未实现，不动现有代码）。
> **起因**：linda 会话暴露"信念强度不追踪叙事崩塌"（详见 [`../open-problems/belief-strength-tension-gap.md`](../open-problems/belief-strength-tension-gap.md)）。深入分析后认定：这不是 `_update_belief_strengths()` 的函数级 bug，而是 v8.2 的动力学瓶颈——场只有兴奋（Spreading Activation），没有抑制（Inhibition）。
> **定位**：v8.2 的下一阶段不再是改进记忆编码，而是为 Narrative Field 引入竞争动力学，让信念修正从场演化中自然涌现，而非手工更新规则。
> **配套实证**：[`../discussion/linda-session-report.md`](../discussion/linda-session-report.md)。

---

## 0. 背景

v8.2 已完成架构落地：单文件蓝图拆为 `backend/narrative_field_8/` 包，31 项 pytest + 3 个 smoke 全绿，真实多轮 NPC 交互验证通过。项目不再验证架构，开始验证**认知动力学**。

在一次 32 轮的 linda 会话中，玩家逐步揭示自己是 NPC 的"作者/书写者"，最终承认是操纵 linda 生活的残酷造物主。这产生了大量 contradiction/tension 碎片。**叙事上，linda 的信任应崩塌；但数值上没有**——`我信任这个玩家` 的 strength 反而从 0.5 升到 0.78，成为全场最强信念。avoid 目标崩塌、pursue 目标坚守。叙事意义与数值动力学完全背离。

表层问题（strength 公式漏了 tension）已记入 open-problems #3。本文是更深一层的定性：**这是 v8.2 的理论瓶颈，不是补丁能解决的**。

---

## 1. 问题陈述（原文）

> 以下为提交给 Claude Code 的问题报告原文，作为本问题的权威陈述。

**Narrative Field v8.2 Open Problem Report**

**Subject**: Belief Dynamics Failure under Contradictory Narrative

**Status**: Highest Priority Research Problem

### 1. Current Status

Narrative Field v8.2 has now completed its architectural transition. The original monolithic implementation has been split into modular packages while preserving the runtime behavior. Current status:

- Runtime architecture stable.
- ActivationRuntime functioning.
- Online / Offline loops unified.
- 31 pytest cases all passing.
- Smoke tests passing.
- Runtime verified through real multi-turn NPC interaction.

The project is no longer validating architecture. It is now validating cognitive dynamics.

### 2. Real Experiment

A 32-turn conversation was conducted with NPC "Linda". The player gradually revealed: "I am not an ordinary player." Eventually: "I am your author." and finally admitted being a cruel creator manipulating Linda's life. This produced a large number of contradiction/tension fragments. Narratively: Linda's trust should collapse. However… It did not.

### 3. Observed Behavior

Long-term belief: "I trust this player."

Initial strength: 0.50

Conversation produced:

- multiple contradiction fragments
- six high-strength tension fragments
- contradiction weights saturated near maximum (≈3.0)

Expected result: Trust should decrease significantly.

Actual result: 0.50 → 0.78. Trust became the strongest belief in the system.

Simultaneously: avoid goals weakened while pursue goals remained dominant. The narrative meaning and numerical dynamics diverged completely.

### 4. Immediate Cause

Current implementation of `_update_belief_strengths()` updates beliefs primarily from event emotional weights. However, tension / contradiction fragments:

- are not treated as belief evidence
- often carry emotional_weight = 0
- are excluded from event_by_id
- therefore produce almost no negative influence

Result: Contradictions exist narratively but do not exist dynamically.

### 5. This is NOT merely a bug

This issue reveals something much deeper. Current belief dynamics are essentially: Experience → Emotion → Belief. Contradiction has almost no role. The runtime currently contains Excitation but lacks Inhibition. This is a dynamics problem rather than an implementation bug.

### 6. Root Cause

Narrative Field currently implements Spreading Activation. Activation continuously propagates through related narratives. However, there is almost no mechanism for competitive suppression. As a result, new narratives become active, but old incompatible narratives are never pushed down. The field only grows. It rarely reorganizes.

### 7. Expected Cognitive Behavior

Human cognition behaves differently. Suppose the current belief is: "I trust this player." Then the player repeatedly demonstrates: deception, manipulation, cruelty, contradiction. The system should naturally evolve toward: I trust this player → less activated → less supported → less stable → eventually replaced. This should emerge from field dynamics, rather than explicit rules.

### 8. Principle

The runtime should not simply accumulate activation. It should continuously redistribute activation. Activation is a limited resource. When one narrative becomes dominant, competing narratives should naturally lose influence. Therefore, Narrative Field should evolve from Spreading Activation toward Competitive Narrative Dynamics.

### 9. Current Candidate Fixes

Several local fixes have already been considered.

**Option 1**: Treat contradiction/tension as virtual negative emotion. Pros: Simple. Cons: Treats contradiction as emotion. Probably only a patch.

**Option 2**: Multiply belief strength by contradiction density. Example: `strength *= exp(-λ·Σcontradiction_weight)`. Pros: Simple. Produces decay. Cons: Still external to field dynamics.

**Option 3**: Flip contradict edge polarity. Pros: Fixes one pathway. Cons: Graph-level solution. Does not solve tension mediation.

### 10. Architectural Concern

All three solutions above modify the belief update formula. However, they do not change the runtime dynamics. The runtime still lacks competitive activation.

### 11. Desired Direction

Instead of asking "How should contradiction reduce belief?" we should ask "How should incompatible narratives compete inside the Narrative Field?" Belief should become an emergent property of the current activation distribution, rather than a directly accumulated score.

### 12. Suggested Research Direction

Investigate introducing Competitive Narrative Dynamics. Possible mechanisms include:

- activation inhibition
- resource competition
- mutually exclusive narrative stabilization
- winner-take-most activation
- activation redistribution instead of activation accumulation

The objective is not merely lowering belief values. The objective is allowing incompatible narratives to naturally suppress one another through runtime dynamics.

### 13. Success Criterion

After implementation, the Linda experiment should produce approximately:

Player reveals being cruel author → Contradiction fragments activated → Trust narrative loses activation → Belief strength decreases → Avoid goals become dominant → Narrative, activation, and numerical belief remain consistent.

### Final Goal

This issue should not be treated as a bug in `_update_belief_strengths()`. It should be treated as evidence that Narrative Field v8.2 has reached the next theoretical bottleneck. The next stage is no longer improving memory encoding. The next stage is developing a competitive dynamics model for the Narrative Field. Only then can belief revision emerge naturally from field evolution rather than handcrafted update rules.

---

## 2. 三个理论问题（动手前必须先回答）

> 提交给 Claude Code 的补充指令：请不要急于修改 `_update_belief_strengths()`。首先回答以下三个理论问题，只有这三个问题回答清楚之后，再决定如何修改代码。

1. **Belief Strength 是什么？** 它是长期属性，还是当前叙事场稳定后的观测值？
2. **Contradiction 应该改变 Belief，还是应该先改变 Activation，再由 Activation 改变 Belief？**
3. **Narrative Field 是否需要引入"竞争/抑制（Competition/Inhibition）"动力学，而不是继续采用单纯的 Spreading Activation？**

---

## 3. 理论回应

### 3.1 让诊断更锐利的一个事实

v8.2 不只是"缺抑制"——它**把矛盾做成了另一种兴奋**。`ActivationRuntime.step()` 里 contradicts 边的处理是给矛盾对端一个固定激活 0.45（`tension_hits`）写进场。也就是说，A 与 B 矛盾、A 被激活时，B 不是被压低，而是被**点亮**。整个场没有任何一条边是"让某节点失去激活"的（除均匀衰减）。所以 linda 的信任没崩，不是"抑制太弱"，是**根本不存在抑制通道**——矛盾越多，场越亮，两边都亮。报告的 "Excitation without Inhibition" 是字面准确的。

### 3.2 Q1：Belief Strength 是什么？

> 修正记录：本节最初提出"拆 commitment（trait 慢）/ activation（state 快）两个变量"。这一拆分其实重新引入了"分类型数据"——一个慢变量、一个快变量各管一摊——正是项目开篇反对的东西（`docs/design/01`：结构涌现替代数值赋值）。经反驳后修正如下。

"信念强度"**根本不该是一个独立的 trait 数值，它应该是场组织的一个读数**。认知里信念大多时候慢漂移，但偶尔会**相变**——怀疑越过阈值，场快速重组，一大片记忆被同时重解释（reconsolidation cascade）。"慢"和"快"不是两种变量，是**同一个场的两种 regime**：弱输入下惯性稳定，强且一致的矛盾下级联崩塌。分界由动力学自己产生，不由人预先指定。

这意味着 linda 的 case 要重新定性：**不是"该慢崩却没崩"，是"该相变却没相变"**。信任本该在玩家自承作者那一刻级联崩塌；但因为场无线性、无抑制，矛盾只是堆叠成更多兴奋，相变条件永远没触发。`strength=0.78` 不是"慢变量没跟上"，是"相变根本没发生"。

由此带出一个**不绕开的硬问题**：若 belief = 场读数，而 `ActivationRuntime` 是内存的、重启即清空，那"慢状态"怎么跨重启持久？v8.2 现在用 Chroma 的 `strength` 数值持久化 trait——取消它就得换一种持久化场慢状态的方式（如 sleep 时快照场的激活分布/低秩摘要，resume 时重建）。这是真设计问题，留到 §4 路径第 3 步处理。

**回答**：belief 是场读数，不是变量。慢/快是涌现 regime，由非线性动力学决定。代价是比"两个变量"野心大得多，但符合项目自身命题。

### 3.3 Q2：矛盾先改 Belief，还是先改 Activation？

**先改 Activation。** 这是当前设计的根本方向错误。

现在 reorganize ⑦ 试图 `contradiction → belief_strength` 直接改 trait、绕过场。这条路必然靠 emo 中转，而 tension 的 emo=0，所以断了。更糟的是：trait strength 错了（0.78）会**反馈进场**——reorganize ⑥ `_derive_emotional_weights` 用信念 strength 算事件 emo（`mag = 0.3 + 0.7·strength`），reorganize ⑧ `_update_goal_strengths` 用信念 strength 算目标 strength。所以一条叙事上已崩的信念，因为 trait 没更新，依然把关联事件的 emo 顶高、把 pursue 目标撑住，**主动抵抗**叙事崩塌。这不是"narrative 和 numeric 被动分歧"，是"错误的 trait 在主动撑住本该崩的信念"。

**正确方向**（结合 Q1 修正）：`contradiction → 抑制 activation（state）→ 场重组 → belief（场读数）随之改变`。矛盾首先应是场动力学事件：A 与 B 矛盾、A 被激活时，B 的激活应被**抽走**（lateral inhibition）而非被点亮。当抑制足够强、越过阈值，场级联重组，trust 叙事在场上失势——belief 作为场读数自然下降。这条路上没有"慢积分"中转，belief 直接读场，因此既能慢漂移（弱输入）也能瞬崩（强矛盾级联）。

### 3.4 Q3：是否需要竞争/抑制动力学？

**需要，且必须是非线性的。** 单纯 spreading activation + 均匀衰减的场没有形状——只增长、均匀淡出，无法"在竞争解释中选边"。抑制/竞争是给场赋予结构的东西（recurrent competitive nets、predictive coding 的误差信号都是这范式）。但**光加线性抑制还不够**——线性抑制只能平滑漂移，做不出相变。必须带非线性（阈值 / winner-take-most），场才能既稳定（弱噪声不翻）又能瞬崩（强一致矛盾级联）。这强化了 "Competitive Narrative Dynamics" 的方向：不是"加点抑制"，是"加非线性让场能相变"。

要回答三个子问题，否则会从"没抑制"摆到"抑制过度"：

1. **谁抑制谁**：只在 `contradicts` 对之间抑制（A 激活时抽走 B 的激活），还是在竞争同一"叙事槽位"的所有信念间竞争？前者最小、最安全、纯结构派生（复用现有 contradicts 边）；后者更强但需定义"槽位"（LLM 概念，破坏纪律）。**倾向先只做前者。**
2. **怎么界**：抑制必须有下界和饱和，否则一条强叙事会把所有对立面清零（灾难性遗忘）或震荡。最简形式：`B_act -= λ · A_act · edge_weight`，clip 到 0，λ 有上限。叠加阈值：B 的激活跌破某阈值才算"失势"，避免微弱波动触发级联。
3. **怎么不破坏 v8 纪律**：抑制系数与阈值必须结构派生（从边权/激活算），不能 LLM 给。沿 contradicts 边的 lateral inhibition 天然满足。

### 3.5 guard：稳定性来自阈值非线性，不是迟滞

> 修正记录：本节最初提"慢积分 = 迟滞"，会**阻止** linda 式瞬崩——而瞬崩是真实认知现象（"不信任就是一瞬间的事"）。修正如下。

稳定性不该靠"慢积分阻止快速变化"来保证——那会同时挡掉真实的相变。正确来源是**阈值非线性**：阈值以下，场惯性稳定（弱噪声、单次冲突不触发 flip-flop）；阈值以上，级联崩塌（强且一致的矛盾瞬间重组）。这同时给稳定性（日常不 flip-flop）和允许瞬崩（大事件冲击三观时能相变）。

一旦怀疑的念头越过阈值被激活，reconsolidation 会快速把许多相关记忆在新的叙事框架下重解释——这是"很多事情都会被重解释"，正是相变后的级联效应，不是慢积分。

---

## 4. 综合研究路径

以下路径下，`_update_belief_strengths` 的修改是第 3 步、且是 Q1/Q2 答案的**结果**，不是起点——符合"先回答理论再动代码"的要求。

1. **场的非线性设计（Q1/Q3 前提）**：为 `ActivationRuntime.step()` 引入阈值 / winner-take-most 非线性，使场有两个涌现 regime——弱输入下惯性漂移、强矛盾下级联重组。**这是前置条件**：没有非线性，后续 inhibition 只能平滑漂移，做不出相变，linda 式瞬崩永远无法实现。
2. **lateral inhibition（Q2/Q3）**：在 contradicts 通道，A 激活 + A—B contradicts 时抽走 B 的激活（替代或补充现在的 `tension_hits` 固定 0.45）。配合第 1 步的阈值，构成"抑制 + 阈值 = 级联"的最小机制。场层修改，不动 reorganize 公式，纯结构派生（复用现有 contradicts 边）。
3. **belief 作为场读数 + 持久化方案（Q1 结果）**：定义"belief strength"读什么——当前激活值？激活 + 支撑网络的稳定性？跨 N 轮的不变性？（具体读法需进一步研究，见 §3.2 末。）同时解决持久化：若取消 Chroma 的 `strength` 数值，需在 sleep 时快照场的慢状态（激活分布/低秩摘要），resume 时重建，使 belief 跨重启可读。
4. **用 linda 实验复现（成功判据）**：信任应在玩家自承作者那一轮**级联崩塌**（不是慢趋势），avoid 目标随之转强；同时弱噪声/单次冲突不触发误崩（阈值稳定性）。

每一步都需保证：不破坏"事件-信念 emo 闭环"、不引入 LLM 数值、可解释、可追溯、有界（不灾难性遗忘、不震荡）。

---

## 5. 成功判据与 guard

**判据**（来自报告 §13，结合 Q1 修正）：

```
玩家揭示是残酷作者（强一致矛盾）
  → contradiction 碎片激活，lateral inhibition 触发
  → 越过阈值，场级联重组
  → trust 叙事在场上去势（瞬崩，非慢趋势）
  → belief（场读数）随之下降
  → avoid 目标转强
  → 叙事、激活、信念三者一致
同时：弱噪声/单次冲突不触发误崩（阈值以下惯性）
```

**guard**：

- **稳定性来自阈值非线性，不是慢积分**——允许大事件瞬间冲击三观，但弱噪声不 flip-flop。
- 抑制必须有界，避免灾难性遗忘（一条强叙事清零所有对立面）或震荡。
- 抑制系数与阈值必须结构派生，不破坏 v8 "LLM 不提供数值"纪律。
- belief 跨重启可读（持久化方案，§4 第 3 步）。

---

## 6. 与现有文档的关系

- [`../open-problems/belief-strength-tension-gap.md`](../open-problems/belief-strength-tension-gap.md)：表层问题（函数级诊断 + 三条局部缓解候选）。本文是其理论深化——局部缓解（Option 1/2/3）之所以是补丁，正因为它们改公式不改动力学。
- [`../discussion/linda-session-report.md`](../discussion/linda-session-report.md)：暴露本问题的会话完整分析（§3.3 信念强度反直觉、§5.1 strength 脱节）。
- [`../open-problems/encoding-hallucination.md`](../open-problems/encoding-hallucination.md) / [`../open-problems/short-term-conversation-memory.md`](../open-problems/short-term-conversation-memory.md)：v8 的另外两个开放问题（记错 / 记不住），与本文（数值跟不上叙事）正交。
- [`11-from-narrative-memory-to-narrative-cognition.md`](11-from-narrative-memory-to-narrative-cognition.md)：本文是其方向的延续——从"记忆→认知"推进到"认知→竞争动力学"。

---

**本文是未实现的研究方向陈述，不改动任何现有代码。** 落地需先就 Q1/Q2/Q3 达成结论，再按 §4 路径推进，每步配测试与 linda 复现验证。
