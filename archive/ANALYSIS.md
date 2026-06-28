# Narrative Field 架构分析总结（v3.0 / v3.1）

> 本文档汇总对 v3.0（ainpc.py）与 v3.1（narrative_graph.py）的多轮代码与运行结果分析，
> 作为 v4.0 重构的事实依据。结论来自逐行读码 + 实际运行输出核对，非设计文档转述。

---

## 一、已验证可用的部分（重构时必须保留）

1. **冲突检测 → inner_conflict 注入链**：`contradicts` 边被在线检索发现后，
   `tension_block` 注入 system prompt，强制 LLM 输出内心撕裂。运行实证有效
   （老板娘"端酒还是握刀"）。这是整个系统最值钱的成果。
2. **ExperienceArchive 保留原始经历**：压缩不删除原文，仅衰减。Memory Reconsolidation
   的**存储前提**已具备（但再固化机制未实现，见下）。
3. **边加权而非重复**：同方向同类型边重复建立 +0.2（cap 3.0），模拟"反复经历→信念固化"。
4. **Pattern 冻结（v3.1）**：只从 neutral/seed 归纳，已有高层信念仅做矛盾参考，
   切断 pattern→pattern 递归膨胀。方向正确，执行干净。
5. **四层存储职责分离**：Archive / Graph / Store / 双 Loop，分层清晰。
6. **在线/离线分离**：实时只读检索，重计算留到 sleep。

---

## 二、核心问题清单（按严重度）

### P0 — abstraction_score 输出垃圾数据
**现象**：运行结果是"一个节点 1.00 + 九个节点 0.00"的二值废数据。
**双重根因**：
- (a) **归纳线没连上**：LLM 用 `supports`（零约束、零门槛）画证据线，而抽象度只认
  `generalizes`（有方向/差距校验、有门槛）。语义混淆 + 护栏不对称，导致该归纳处全用 supports。
- (b) **归一化塌成二值**：`score = level / max_level`，max_level=1 时第 0 层全压成 0.00，
  中间档信息量归零。
**NOTE1 的正确指引**：抽象度 = 图深度 + 概念跨度 + 证据规模，**不是纯入度，也不是纯层数**。
v3.0 踩"纯入度"坑，v3.1 踩"纯层数"坑，二者都被 NOTE1 提前预判。

### P1 — 采集了不用（贯穿全局的"记账不用账"模式）
| 字段 | 采集 | 实际用途 |
|---|---|---|
| `importance` | ✓ | ✗ 不参与检索排序 |
| `emotional_weight` | ✓ | ✗ 不参与检索排序 |
| `confidence` | ✓ | ✗ 不影响任何决策 |
| `last_activated` | ✓（每次检索都更新）| ✗ 全代码从不读取 |
| `relevance` | ✓（向量相似度）| ✗ 排序只用 abstraction_score |

`activate()` 排序行 `sorted(..., key=abstraction_score)` 把上述全部忽略。
创伤（emotional_weight=-0.95）与平淡事件召回待遇相同——老板娘的纠结全靠
system prompt 硬塞，而非记忆本身驱动。**这是"AI NPC 没真活过来"的根子。**

### P1 — 缺动态注意力（Focus Engine）
`last_activated` 是注意力的天然载体（"刚想起的更易再想起" rehearsal），
但只写不读。注意力函数是空的。

### P1 — 缺 Belief 数值层
NOTE1 指出抽象度该合成，但更深的问题是：**"立场能否改变"需要可增减的数值强度**，
而非拓扑结构。Belief strength（事件 ±调整）能绕开坏掉的抽象度，直接驱动"端酒 vs 握刀"。
这是和动态注意力并列的下一步。

### P2 — emotional_weight / importance 不该由 LLM 赋值
架构为"避免 LLM 主观打分"用图结构算抽象度，转身又让 LLM 在 compress 时拍
importance/emotional_weight。幻觉从抽象度搬家到情感度，自相矛盾。
- `emotional_weight`：应结构派生（被 contradicts 连几次=创伤强度、是否牵动高层信念等）
- `importance`：应结构派生（被多少边引用、是否牵动高层信念）
- `confidence`：**保留 LLM 赋值**——这是 LLM 对自己刚画的边的不确定度，本就是 LLM 判断

### P2 — supports 无护栏 / generalizes 有护栏（不对称）
- `generalizes`：方向被代码死盯（abs 低→高，错了纠正，差距<0.05 丢弃）→ 可靠但难建
- `supports`：含义纯靠 prompt 口头定义，代码零约束 → 好建但不可靠
LLM 自然往没门槛的 supports 倒，抢了 generalizes 的活。

### P2 — 冷启动死锁
方向校验 `abs(src-tgt) < 0.05 → continue`。但冷启动所有碎片 abs=0，
第一轮 extract_edges 的 generalizes 全被跳过，只能建 supports/causes/contradicts。
唯一破局是 reorganize 硬编码新碎片 abs=0.5 的魔数。设计脆弱。

### P2 — Memory Reconsolidation 未实现
`ExperienceArchive.get_all()` 注释写"Reconsolidation 使用"，但全代码无任何调用。
"保留原始数据"≠"实现再固化"。再固化的核是"回忆时记忆可改写、被重新解释"。

### P3 — _last_reorganize 不持久化
进程重启重置为 0，`get_since(0)` 退化为全量 limit 60。超 60 碎片，
早期碎片永远进不了 focal 集合，边永不更新——比 v3.0 全量重扫更隐蔽。

### P3 — 静默截断
`get_since(limit=60)`、`get_all(limit=200)` 截断无 `log()`，超限静默丢弃。

### P3 — 在线矛盾不实时固化
`process()` 检测到 conflict 只喂 LLM，不回写图（不加强 contradicts 边、不生成 tension）。
当下纠结"阅后即焚"。

### P3 — JSON 解析无重试
`chat_json` 单次 `json.loads`，batch 失败 `except: print` 跳过整批。
一次 LLM 格式抖动 = 一批碎片关系静默丢失。

### P3 — 碎片无去重
reorganize 可能生成与现存 pattern 语义重复的新碎片，无限增长。

### P4 — 杂项
- `import math` 死代码（v3.1 改 DAG 后不再用）
- demo 里 API key 硬编码源码（泄露风险）
- `DEEPSEEK_MODEL="deepseek-v4-pro"` 官方不存在（应为 deepseek-chat / deepseek-reasoner）
- `contradicts` 存有向但查无向，双向建会得到两条独立边稀释权重

---

## 三、运行结果实证（v3.1）

```
最终图状态：
  ◇ [0c0f3484 abs=0.00] 玩家在暴风雪中救了我女儿
  ◆ [f7a321b7 abs=0.00] 玩家是可靠朋友        ← 入边全是 supports，无 generalizes
  ⚡ [7155b138 abs=0.00] 玩家行为反复无常       ← 实为矛盾综述，误标 contradiction
  ◇ [bd20aa52 abs=1.00] 我信任这个玩家  ←4源    ← 唯一爬到第1层的节点
```

证据：抽象层塌成二值；supports 抢 generalizes 的活；causes 边混淆信念形成关系；
contradiction 类型误用。

---

## 四、重构方向（v4.0 优先级）

1. **动态注意力**：`activate` 排序接入 relevance × (1+importance) × (1+|emotional_weight|) × recency。
   接通"采集不用"的字段，让创伤优先浮出。最小改动、立竿见影。
2. **Belief 数值层**：高层信念加 `strength` 标量，事件按 emotional_weight 方向 ±调整，
   冲突时 strength 差值决定行为。绕开坏掉的抽象度。
3. **抽象度合成**：abstraction_score = f(拓扑层高, 入度证据规模, 概念跨度)，替代纯层数/纯入度。
   修复 P0 二值坍塌。
4. **supports / generalizes 护栏对称**：要么 supports 也贡献抽象度，要么合并语义重叠关系；
   给 supports 设约束或降低 generalizes 门槛。
5. **emotional_weight / importance 结构派生**：从图结构与行为推算，不让 LLM 主观给。
6. **冷启动修复**：方向校验改为"LLM 给 direction + 代码只纠正非法方向"，去掉对初始 abs 的依赖。
7. **_last_reorganize 持久化**：存入 SQLite，避免重启退化为全量。
8. **截断 log**：超限 `log()` 丢弃数量。
9. **在线矛盾回写**：`process()` 检测冲突时加强 contradicts 边 / 生成 tension 碎片。
10. **JSON 重试**：解析失败 1 次重试。
11. **Reconsolidation 占位**：留出再固化接口（回忆→可改写→重新解释），即便首版只做骨架。

**原则**：不碰已跑通的冲突检测链；优先"通电"（接通已采集字段）而非"加盖"（加 Concept Graph 等新层）。
Concept Graph 是正确的远期方向，但建在地基修好之后。
