# 行动文档:编码幻觉治理(L1→L2→L3 路径)+ 文档分类

> 本文件为行动文档(留存参考),代码暂不改动。落地时机与节奏由后续决定。
>
> 性质:思考沉淀类文档,描述方向与构想,**不保证与当前代码一致**。与 `docs/design/01-09` 描述性文档(与源码 1:1 核对)区分。
>
> ⚠️ **v8 更新（2026-07-03）**：L1（grounding-port）+ L2（迭代收敛）已由 v8 的 Encoding Loop 实现（`backend/narrative_field_8/offline.py` `perceive`），见 [`../settled/v8-migration.md`](../settled/v8-migration.md)。下文 v7 路径（`narrative_field_7`/`_smoke7`）与 L1/L2 推进计划为**历史记录**，仅 L3（Narrative Constraint Engine）仍待做。

## 1. 背景与问题

[`10-encoding-hallucination-and-narrative-convergence.md`](./10-encoding-hallucination-and-narrative-convergence.md) 提出编码幻觉(Encoding Hallucination):当前 `compress_and_store()`(`backend/narrative_field_7/offline.py:57-93`)在压缩 Experience→Fragment 时,LLM 只看 raw 经历、无任何叙事场参与,会把"老板女儿怎么样"错编成"我是老板女儿的父亲"并写入长期记忆,污染后续所有 Belief/Goal/Planning。这比回答阶段的幻觉更严重——错误一旦入库即成为认知基础。

文档给出的解法是分层的:
1. 让 Narrative Field 参与编码(Focus 激活 → 拼上下文 → LLM 压缩);
2. 编码是迭代收敛过程,而非一次生成;
3. 最小修订原则——选对已有 Narrative 修改最少的解释,系统由此形成一致性压力(Consistency Pressure)。

**决策**:L1→L2→L3 是路径,不是选择,逐步推进,当前先做 L1。

**核心约束(项目纪律)**:LLM 不提供任何数值。收敛判据、修改成本全部由图结构派生;LLM 只产候选解释/内容 + confidence。

## 2. 现状(已逐行探查确认)

- `compress_and_store()`(offline.py:57-93):仅 `chat_json(system, raw)`,无上下文 / 无 `grounded_in` / 无 confidence,fallback 逐条原文存入。**幻觉根源。**
- `reconsolidate()`(offline.py:539-667)已是完美模板:三段上下文(原始记忆 + `activate` 近邻 + `get_by_type` 信念) + Confabulation Guard(`grounded_in` 引用验证,offline.py:630-635) + confidence floor(0.75)。
- 可复用工具(均 LLM 解耦,`write_recency=False` 纯读):
  - `store.activate`(store.py:186) — 注意力检索
  - `store.build_context`(store.py:141) — 情感基调 + 语义中心
  - `store.find_similar`(store.py:174) — 去重
  - `store.get_by_type`(store.py:258) — 拉信念/矛盾
  - `store.get_embeddings_batch`(store.py:133)
  - `NarrativeContext.emo_modulation/sem_alignment`(context.py:34-46)
  - `OnlineLoop._graph_expand`(online.py:156) — 注意其 reinforce 副作用(line 237-238)
- `DeepSeekLLM` 仅单轮;照搬 reconsolidate「单轮塞上下文」模式即可,无需扩展多轮。
- 冷启动:`store.activate` 空库返回 `[]`(store.py:196),编码须退化 fallback。

## 3. 路径总览

```
L1 grounding 移植   →   L2 迭代收敛   →   L3 最小修订 / Narrative Constraint Engine
(当前实现)              (下一步)            (最终形态)
```

---

## 4. 第一步:L1 — Grounding 移植

### 4.1 改动文件

**`backend/narrative_field_7/offline.py`** — 重写 `compress_and_store()` 主体,新增私有 grounding 辅助:
- 压缩前:`activate(buffer_text, top_k=CONFIG.encoding.activate_top_k, write_recency=False)` 拉叙事近邻;`get_by_type(["seed","pattern","contradiction","tension"], limit)` 拉信念框架(照搬 reconsolidate offline.py:565-566)。
- prompt 三段化:原始经历 + 叙事近邻(标注 `[id[:8]|type|abs=…] content`) + 信念框架。照搬 reconsolidate prompt 结构(offline.py:610-616)。
- 要求 LLM 返回 `{"fragments":[{"content","grounded_in":[...],"confidence":...}]}`。
- Confabulation Guard:`grounded_in` 引用须指向已知原始经历片段或现有碎片 id 前缀,无有效引用的候选丢弃(照搬 offline.py:630-635)。
- confidence floor:低于门槛的候选丢弃,走 fallback(原文存入)。
- 保留现有 `find_similar` 去重(offline.py:80)与异常 fallback(offline.py:86-90)。
- 冷启动(activate 返回 `[]`):退化为无上下文压缩,行为不破坏。

**`backend/narrative_field_7/config.py`** + **`backend/settings.example.json`** — 新增 `encoding` 配置组(dataclass + JSON 1:1,照搬 config.py:144-162 模式):
- `activate_top_k`(默认 6)
- `confidence_floor`(默认 0.75,复用 archive 语义)
- `belief_context_limit`(默认 10)

**`__init__.py`** — 如有新导出常量则补;否则不动。

### 4.2 不改动

- `extract_edges` / `reorganize` / `reconsolidate` / `decay` / `sleep` 编排顺序不变。
- `OnlineLoop` 不动(L1 不需要 `_graph_expand`;近邻用 `activate` 即可)。

### 4.3 复用清单(避免新造)

| 机制 | 复用来源 |
|---|---|
| 三段 grounding 模式 | reconsolidate(offline.py:610-616) |
| Confabulation Guard | reconsolidate(offline.py:630-635) |
| `activate(write_recency=False)` | offline.py 已三处复用 |
| `find_similar` 去重 | offline.py:80 |
| 配置 dataclass 模式 | config.py:144-162 |

---

## 5. 后续路径(本次不实现,仅记录方向)

### 5.1 L2 — 迭代焦点联想(文档第七节)— 设计未完成

> ⚠️ **此层设计尚未成立。** 早期占位版只写了"多轮 Focus→修正→再激活,判据用 embedding 重合度",经复核不成立,本节为诚实的缺口记录,而非可执行方案。

**与现有焦点系统的量级差异(不可复用)**

现有焦点(`online._prepare`)本质是**一次检索 + 一次生成**:query 固定(玩家输入文本)→ `activate(query)` → `build_context` → `_graph_expand` → 拼 prompt → LLM。无状态、无迭代、目标是"想起相关记忆"。

迭代焦点联想是**有状态的假设-验证搜索**,根本不是同一机制:

| 维度 | 现有 focus | L2 迭代联想 |
|---|---|---|
| query | 固定文本 | 演化的"当前理解假设" |
| 检索 | 一次文本检索 | 假设驱动 + 需激活新侧面(负反馈/排除已考虑) |
| 状态 | 无 | 跨轮工作记忆(当前假设 + 已考虑侧面) |
| LLM 角色 | 一次性压缩器 | 跨轮修正者 |
| 终止 | 无 | 多维结构判据 |

`store.activate` 接收 query 字符串,而迭代每轮的 query 是"假设"不是文本;且迭代要求"激活新侧面"而非重复激活同一群——现有 activate 没有"排除已考虑"的语义。**故 activate 不能直接复用到 L2。**

**未解决的硬骨头(均为真问题)**

1. **每轮 Focus 的 query 是什么?** 第一轮是 Experience 原文。第二轮以后?用 LLM 上一轮的"初步理解"作 query?但"初步理解"的形态(候选 fragments?重写经历?假设?)根本未定义。
2. **状态谁承载?** `DeepSeekLLM` 无状态单轮。跨轮"当前假设"须由代码侧维护并每轮塞进 prompt(上下文膨胀),或给 LLM 加状态。未处理。
3. **收敛判据到底是什么?** 文档第八节明确:判据来自整个 Narrative Field,不是单一标量。早期占位用"embedding 重合度超阈值"——这正是文档批评的"激活图不变=收敛"的变体。真正应做的是多维结构信号(假设与现有信念的矛盾数、所需修订量、每个 claim 是否 grounded),但这恰是 L3 的成本函数。**→ 说明 L2 的收敛判据依赖 L3 的成本度量,L2/L3 当独立两层是错的,层次关系未理清。**
4. **"激活新侧面"怎么做?** 需要某种已激活集合的负反馈或假设驱动定向检索。现有 activate 无此语义。

**当前走法**:L2 先搁置,先落地 L1(grounding 移植,确定可做)并跑出基线。迭代收敛的判据很可能无法纯纸面设计对——需基于 L1 的真实错误模式观察"压缩在哪些场景仍出错",那些错误模式会直接提示 L2 该收敛什么。认知收敛的标量应从实际迭代行为中测量,而非空想。

### 5.2 L3 — 最小修订原则 / Narrative Constraint Engine(文档第九、十一节)

对一条 Experience,让 LLM 生成 K 个候选解释(每个 = 一组候选 fragments + 预期边)。代码对每个候选计算**结构修改成本**(全部结构派生):

```
cost = w1·新增碎片数 + w2·翻转信念极性数 + w3·新增边数
     + w4·(1 − 与 semantic_center 的对齐) + w5·与现有信念的矛盾数
```

选 cost 最小的候选写入;未入选候选可丢弃或作为 `tension` 软存(供 reconsolidation)。此即 Narrative Constraint Engine 雏形——检查"新叙事能否自然融入",关注整体一致性而非字符串匹配。成本权重进 `encoding` 配置组。

> **关键洞察**:「修改成本」可结构派生,是文档哲学(一致性压力)与项目纪律(LLM 不提供数值)的自然交汇点——LLM 产候选,代码算成本择优。

---

## 6. 文档分类

> 本节原为"构想 vs 描述性"二分提案(移入 `docs/essays/`)。**已落地为更细的五类划分**,本文件与第 10 篇现位于 `docs/thinking/`。五类总览见 [`../README.md`](../README.md):

- `docs/design/` —— 传统设计文档(描述性,与源码 1:1 核对,标默认值)。
- `docs/thinking/` —— 思考沉淀,描述方向与构想,可能尚未实现,不保证与当前代码一致(本文件所在)。
- `docs/settled/` —— 已落定的事实清单与重构决策。
- `docs/discussion/` —— 设计评审与讨论记录。
- `docs/open-problems/` —— 未解决的关键问题(编码幻觉见此处)。

性质边界:`design/` 描述性(与源码一致);`thinking/` 是构想(可能与源码不一致),勿混。

---

## 7. 验证(落地时执行)

1. `python backend/_smoke7.py` — 认知引擎纯逻辑回归,L1 改造后必须仍通过。
2. 编码幻觉用例:构造"老板女儿"场景,seed 相关信念后 perceive+sleep,验证压缩结果不再凭空生成"我是父亲";检查 `grounded_in` 验证生效(故意喂无依据经历,确认候选被丢弃走 fallback)。
3. 冷启动:空 NPC 首次 perceive+sleep 不报错、能正常压缩(退化路径)。
4. 配置回退:删除 `settings.json` 的 `encoding` 段,确认 dataclass 默认值生效。
5. 文档:`docs/thinking/` 链接在 README 与 CLAUDE.md 中可达。

---

## 8. 工作日记

### 2026-06-28 — L2 设计复核:承认占位不成立,改走 L1 先行

**事件**:复核 L2(迭代焦点联想)设计时发现,初版只写了"多轮 Focus→修正→再激活,判据用 embedding 重合度",这是空洞占位,经不起追问。

**核心反思**:
- 迭代焦点联想与现有焦点系统**不是一个量级**,不可复用。现有 focus 是无状态一次检索+一次生成;L2 是有状态假设-验证搜索。`store.activate` 接收固定 query 文本,而 L2 每轮 query 是演化的"假设",且需"激活新侧面"语义——activate 两样都没有。
- 早期占位的"embedding 重合度超阈值"收敛判据,正是文档第八节批评的"激活图不变=收敛"的变体——自查打脸。
- 真正的硬骨头:每轮 query 形态未定义、跨轮状态承载(DeepSeekLLM 无状态)、收敛判据(多维结构信号)、激活新侧面机制——五样互相耦合且都缺。
- **层次关系纠错**:L2 的收敛判据依赖 L3 的成本度量,把 L2/L3 当独立两层是错的。

**决定**:L2 暂搁置。先落地 L1(grounding 移植,确定可做)跑出基线,从 L1 的真实错误模式观察 L2 该收敛什么,而非空想判据。认知收敛标量应从实际迭代行为测量。

**教训**:
- 别用"看起来完整的占位"冒充设计。识别到"我没真正解决"时,诚实记缺口比糊一段流程图更有价值。
- 复用前先验证量级匹配。"现有 focus 加个循环"这种直觉,往往掩盖了机制的根本差异。
- 分层路径里相邻层的依赖关系要显式标注(L2 依赖 L3 的成本度量),否则层次划分会失真。
