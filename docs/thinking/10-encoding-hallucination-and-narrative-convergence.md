# Narrative Field：关于编码幻觉、叙事场约束与认知收敛的思考

## 背景

Narrative Field 的核心哲学一直都是：

> **Text is Memory.（文本即记忆）**

NPC 并不存在一套隐藏的 JSON 世界状态。

NPC 所拥有的一切知识、经历、认知、信念、目标，都以 Narrative Fragment 的形式存在，并共同组成 Narrative Field（叙事场）。

因此，我们希望模拟的不是数据库，而是真正的认知。

---

## 一、问题的产生：Encoding Hallucination

当前项目最大的现实问题并不是回答阶段的幻觉，而是**编码阶段的幻觉**。

例如：

玩家输入：

> 老板女儿怎么样？

LLM 在压缩 Experience 时，可能直接生成：

> 我是老板女儿的父亲。

这个信息完全不存在于原始经历中，却被写入长期记忆。

一旦进入 Narrative Field，后续所有 Belief、Goal、Planning 都会建立在错误基础之上。

因此，这是一种比普通回答幻觉更加严重的问题。

我们称其为：

> **Encoding Hallucination（编码幻觉）**

它发生于：

```
Experience → Narrative Fragment
```

而不是：

```
Narrative → Language
```

---

## 二、为什么会产生这种幻觉？

根本原因不是 Prompt。

也不是 Fragment。

而是：

> **LLM 在孤立地理解一句话。**

当前流程：

```
Experience
    ↓
  LLM
    ↓
Narrative Fragment
```

LLM 在没有任何上下文参与的情况下，只能依赖自己的统计知识。

例如：

```
老板女儿
    ↓
  父亲
    ↓
 我是父亲
```

这是互联网语料中的高概率模式。

但是：

Narrative Field 希望模拟的是认知。

认知从来不是孤立完成的。

---

## 三、人类如何理解一句话？

人脑并不是：

```
听完整句话
    ↓
开始理解
```

真正发生的是：

```
听到："老板"
    ↓
老板相关记忆立即激活
    ↓
继续听："女儿"
    ↓
家庭关系进一步激活
    ↓
继续听："怎么样"
    ↓
已有认知共同参与理解
    ↓
形成最终解释
```

也就是说：

> 理解不是发生在记忆之后。
> 理解本身就是记忆参与的过程。

因此：

Experience 的编码，不应脱离 Narrative Field。

---

## 四、新的编码流程

传统流程：

```
Experience
    ↓
  LLM
    ↓
Fragment
```

新的流程应为：

```
Experience
    ↓
Focus（激活相关叙事）
    ↓
Experience + Narrative Field
    ↓
  LLM
    ↓
Narrative Fragment
```

也就是说：

Narrative Field 不只是回答时使用。

它也应该参与记忆形成。

新的 Experience 必须在已有 Narrative 中获得理解。

而不是单独解释。

---

## 五、为什么这能够降低幻觉？

因为：

Transformer 本质是条件概率模型。

它计算的是：

```
P(Next Token | Context)
```

Narrative 越丰富。

Context 越完整。

概率空间越小。

幻觉自然越少。

例如：

如果当前已经拥有：

- 老板
- 老板妻子
- 老板女儿
- 老板是父亲
- 玩家是员工
- 玩家单身
- ……

那么：

> "老板女儿怎么样"

更容易被理解为：

> 玩家询问老板关于女儿的情况。

而不是：

> 玩家就是父亲。

不是规则限制了 LLM。

而是整个叙事场共同约束了它。

---

## 六、仅增加记忆是否足够？

不能。

更丰富的 Narrative 能降低幻觉。

但不能彻底消除。

因为：

如果当前 Narrative 本身无法解释 Experience。

LLM 仍然会倾向于补全。

因此：

> **Narrative 必须能够进行自我修正。**

---

## 七、从一次编码到迭代理解

一次编码：

```
Experience
    ↓
Narrative
    ↓
Store
```

并不像真正认知。

更合理的过程应该是：

```
Experience
    ↓
第一次 Focus
    ↓
LLM 初步理解
    ↓
再次激活 Narrative
    ↓
LLM 修正理解
    ↓
再次激活
    ↓
……
    ↓
最终写入长期记忆
```

也就是说：

> 理解本身应该是一个收敛过程。
> 而不是一次生成。

---

## 八、什么叫收敛？

这是整个讨论中最重要的问题。

最开始，我们认为：

> 收敛 = 激活图不再变化。

后来发现：

这只能说明记忆没有变化。

不能说明理解正确。

于是进一步思考。

真正收敛的依据，不应该来自：

LLM 自己说："我理解了。"

而应该来自：

> 整个 Narrative Field。

---

## 九、Narrative Principle of Least Revision

最终得到一个新的原则：

> **任何新的 Experience，都应该寻找一个能够解释它，同时对已有 Narrative Field 修改最少的解释。**

也就是说：

新的经历进入以后。

系统会尝试多种解释。

每一种解释。

都会影响整个 Narrative。

系统最终选择：

那个需要修改最少已有叙事的解释。

例如：

已有：

- 老板
- 老板妻子
- 老板女儿
- 老板是父亲
- 玩家单身

输入：

> 老板女儿怎么样？

**解释一：**

> 玩家询问老板关于女儿的情况。

需要修改：

```
0
```

**解释二：**

> 玩家其实是老板女儿父亲。

需要新增：

- 玩家结婚
- 玩家有女儿
- 老板不是父亲
- 等等大量 Narrative

因此：

解释成本极高。

系统自然拒绝。

---

## 十、为什么这比规则更重要？

这里没有：

- JSON 世界
- 字符串匹配
- 人工规则

只有：

> Narrative 对 Narrative 的约束。

也就是说：

Narrative 自己限制自己。

整个系统逐渐形成：

> **一致性压力（Consistency Pressure）**

新的 Narrative 如果无法融入已有 Narrative。

就会因为代价过高而被放弃。

---

## 十一、未来可能的新模块

### Narrative Constraint Engine

它不是检查：

文本是否匹配。

而是检查：

> 新的 Narrative 是否能够自然融入当前 Narrative Field。

它关注的是：

整体一致性。

而不是：

字符串一致性。

---

## 十二、项目哲学的新认识

这次讨论最大的收获，并不是找到了一种新的算法。

而是进一步明确了 Narrative Field 的本质。

Narrative Field 从来不是：

> Memory Database。

而更接近：

> 一个持续自组织、自解释、自修正的 **Narrative Dynamical System（叙事动力系统）**。

记忆不是静态存储。

而是不断通过已有 Narrative 去解释新的 Experience。

新的 Experience 又不断改变 Narrative。

整个认知系统就在这种循环中逐渐收敛。

因此：

真正限制幻觉的，不应是外部规则。

而应是：

> Narrative 自身所形成的一致性压力。

这也是 Narrative Field 与传统 Agent Memory 最大的区别。

最终目标不是构建一个"不会犯错"的 NPC。

而是构建一个能够依靠自身 Narrative，不断修正自己认知的生命系统。

---

> **后续推进**：本篇停留在"编码幻觉问题 + L1→L2→L3 缓解路径"。其哲学层面的进一步推进见 [`11-from-narrative-memory-to-narrative-cognition.md`](./11-from-narrative-memory-to-narrative-cognition.md)——把问题从 Memory 重新定位为 Perception，给出 Reading Focus / Thinking Focus 的划分、Compression → Narrative Assimilation 的重命名、Least Revision 的信息论基础，并以 **Global Narrative Revision Cost** 给出本篇第九节"什么叫收敛"未竟的答案。
