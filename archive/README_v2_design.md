# Narrative Field Architecture

## 一种基于叙事场（Narrative Field）的认知体架构

**Version 2.0**

---

# 摘要

现有 AI Agent 与游戏 NPC 系统通常采用以下形式之一：

* 状态机（FSM）
* 行为树（Behavior Tree）
* GOAP
* 关系值系统
* Memory + Persona 双层架构
* RAG 记忆系统

这些系统普遍存在一个共同特征：

> 将人格、关系、记忆、目标视为不同类型的数据结构。

本文提出另一种认知模型：

> 人格、关系、价值观、世界观并非独立结构，而是同一种认知对象在不同抽象层级上的表现形式。

因此：

```text
Memory ≠ 一种数据
Persona ≠ 一种数据
Belief ≠ 一种数据
```

而是：

```text
Memory
Persona
Belief
Relationship
Worldview
```

全部统一为：

```text
Narrative Fragment
（叙事碎片）
```

NPC 的认知系统不再维护多个模块，而是维护一个不断演化的：

```text
Narrative Field
（叙事场）
```

认知、人格、关系与行为均从该叙事场中动态涌现。

---

# 1. 理论基础

---

## 1.1 传统认知架构的问题

传统 Agent 设计：

```text
Memory
+
Relationship
+
Goal
+
Persona
+
Emotion
```

属于人为拆分。

例如：

```text
trust = 85
```

表示：

```text
我信任玩家
```

然而对于人类而言：

```text
我信任玩家
```

并不是一个数值。

而是大量经历长期积累后的结果。

例如：

```text
玩家救过我儿子

玩家借给我钱

玩家曾帮助过我
```

这些经历共同构成：

```text
我信任玩家
```

因此：

```text
Relationship
```

本质上来源于：

```text
Memory
```

---

同理：

```text
我是个谨慎的人
```

也不是独立数据。

而是大量经历长期沉淀后的认知模式。

因此：

```text
Persona
```

同样来源于：

```text
Memory
```

---

# 1.2 核心假设

本架构建立于以下认知假设：

---

### 假设一

人脑不保存事实。

人脑保存：

```text
Narrative
（叙事）
```

而非：

```text
Raw Data
（原始数据）
```

---

例如：

原始事实：

```text
2026年6月23日

玩家借给我100金币
```

长期记忆：

```text
有一次我因经济困难陷入低谷。

玩家借给我100金币帮助我。
```

---

### 假设二

人格是高层叙事。

不是独立模块。

例如：

```text
我信任玩家
```

属于高抽象叙事。

---

而：

```text
玩家借给我100金币
```

属于低抽象叙事。

---

两者本质相同。

仅抽象层级不同。

---

### 假设三

认知是连续谱。

不存在：

```text
记忆区
人格区
价值观区
```

这样的严格边界。

存在的是：

```text
具体经历

↓

事件记忆

↓

关系认知

↓

人格认知

↓

世界观
```

构成的连续抽象谱系。

---

# 2. Narrative Field

---

## 2.1 定义

Narrative Field 定义为：

> 认知体内部全部叙事碎片构成的动态认知空间。

记为：

```text
NF = {Fragment1 ... FragmentN}
```

---

每个 Fragment 表示：

```text
一次经历
一个关系
一种认知
一个信念
一个价值观
```

中的任意一种。

---

## 2.2 Fragment统一表示

统一结构：

```typescript
interface NarrativeFragment {

    id: string

    content: string

    abstractionLevel: number

    importance: number

    emotionalWeight: number

    confidence: number

    createdAt: number

    lastActivated: number

}
```

---

### content

叙事内容：

```text
玩家借给我100金币
```

或：

```text
玩家值得信任
```

或：

```text
善意应该得到回报
```

---

### abstractionLevel

抽象层级：

```text
0 = 具体事件

1 = 事件总结

2 = 关系认知

3 = 人格认知

4 = 世界观
```

---

示例：

```text
玩家借给我100金币
```

Level 0

---

```text
玩家曾帮助过我
```

Level 1

---

```text
我信任玩家
```

Level 2

---

```text
人与人应该互相帮助
```

Level 4

---

# 3. 双循环认知模型

系统由：

```text
Online Loop
Offline Loop
```

组成。

---

# 3.1 Online Loop

即：

```text
实时认知
```

---

流程：

```text
Scene

↓

Scene Interpretation

↓

Narrative Activation

↓

Reasoning

↓

Action
```

---

## Scene Interpretation

输入：

```text
玩家进入酒馆
```

---

提取概念：

```text
玩家
酒馆
交易
```

---

## Narrative Activation

通过概念检索：

```text
Narrative Field
```

---

激活：

```text
玩家救过我儿子

玩家借给我100金币

玩家经常来酒馆
```

---

## Reasoning

输入：

```text
当前场景

+

激活叙事
```

---

由 LLM 推导：

```text
态度
情绪
目标
行动
```

---

行为并非存储状态。

而是动态涌现结果。

---

# 3.2 Offline Loop

即：

```text
反思
睡眠
沉淀
```

阶段。

---

流程：

```text
Experience

↓

Compression

↓

Narrative Generation

↓

Narrative Reorganization
```

---

## Experience

记录当天完整经历。

例如：

```text
玩家来到酒馆

借给我100金币
```

---

## Compression

删除：

```text
天气

环境

对话细节

无关描述
```

---

保留：

```text
人物

背景

因果

结果
```

---

生成：

```text
有一次我陷入经济困难。

玩家借给我100金币帮助我。
```

---

写入：

```text
Narrative Field
```

---

## Narrative Reorganization

系统扫描：

```text
近期叙事
+
已有叙事
```

寻找：

```text
重复模式

共同主题

因果结构
```

---

例如：

```text
玩家救过我儿子

玩家借给我100金币

玩家帮助过我
```

---

生成：

```text
我信任玩家
```

---

继续沉淀：

```text
善意值得回报
```

---

最终形成更高抽象层叙事。

---

# 4. 人格的重新定义

传统定义：

```text
Persona
```

是独立模块。

---

本架构定义：

```text
Persona
=
Narrative Field 中
长期稳定且高激活权重的高层叙事集合
```

即：

```text
Persona
=
Stable High-Level Narratives
```

---

因此：

人格不是存储对象。

人格是涌现现象。

---

# 5. 关系的重新定义

传统：

```text
Relationship
```

使用：

```text
Trust
Favorability
Affinity
```

等数值表示。

---

本架构定义：

```text
Relationship
=
关于另一实体的叙事簇
```

例如：

```text
玩家救过我儿子

玩家借给我100金币

玩家帮助过我
```

形成：

```text
玩家值得信任
```

---

关系同样是叙事涌现结果。

---

# 6. 最终结论

本架构提出：

> NPC 不应被建模为一个拥有记忆、人格、关系、目标的状态机。

而应被建模为：

> 一个持续重写自身叙事结构的认知体。

其核心组成仅为：

```text
Narrative Field
```

所有认知对象：

```text
Memory
Relationship
Belief
Persona
Worldview
```

均为 Narrative Field 内不同抽象层级叙事碎片的表现形式。

行为并非预定义规则的执行结果。

而是：

```text
Current Scene
+
Activated Narratives
```

共同作用下的即时认知涌现。

因此，NPC 的成长不再表现为状态变化，而表现为：

> 叙事结构的持续演化与重构。
