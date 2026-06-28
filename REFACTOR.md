# Narrative Field v4.0 重构设计

> 基于 archive/ANALYSIS.md 的事实清单。目标：把"采集了不用"的字段接通，
> 修复抽象度二值坍塌，引入动态注意力与 Belief 数值层，
> 保持已跑通的冲突检测链不变。

---

## 设计原则

1. **通电优先于加盖**：先让已采集字段（importance/emotional_weight/last_activated/relevance）参与决策，再加新层。
2. **结构派生优先于 LLM 主观**：abstraction_score / emotional_weight / importance 全部由图结构或行为推算；只有 `confidence`（LLM 对自己画的边的不确定度）保留 LLM 赋值。
3. **不破坏已验证成果**：冲突检测 → inner_conflict 注入链保持原样。
4. **可观测**：所有截断、跳过、降级都要 log，杜绝静默丢弃。

---

## 一、动态注意力（Focus Engine）

### 现状
`activate()` 排序 `sorted(key=abstraction_score)`，忽略 relevance/importance/emotional_weight/last_activated。

### 改动
引入注意力分函数：

```
attention = relevance                                   # 语义相似度（主项）
          * (1 + 0.5 * importance)                      # 重要性加权
          * (1 + 0.8 * abs(emotional_weight))           # 情感强度加权（创伤/暖意都更易想起）
          * (1 + recency_bonus)                         # 刚想起过的更易再想起（rehearsal）
```

其中 `recency_bonus = decay_factor ** hours_since_last_activated`，越近激活 bonus 越高。

`activate()` 召回后按 `attention` 降序，而非 abstraction_score。
abstraction_score 仍保留，但只作为"呈现给 LLM 时的排序辅助"（让高层信念排在上下文靠前），不影响召回优先级。

### 效果
创伤记忆（emotional_weight=-0.95）自动比平淡记忆更易浮上心头——记忆本身驱动情绪，而非 system prompt 硬塞。

---

## 二、Belief 数值层

### 现状
"我信任玩家"只有拓扑结构，无数值强度。立场能否改变无法表达。

### 改动
对 `pattern` / `seed`（高层信念类）碎片增加 `strength` 标量（0~1，默认 0.5）。
存入 ChromaDB metadata。

**事件驱动调整**（在 sleep / perceive 时）：
- 新增一条 supports 指向某信念 → strength += delta（按事件 emotional_weight 方向）
- 新增一条 contradicts 指向某信念 → strength -= delta
- strength 钳制在 [0, 1]

**冲突时行为决策**：
- 信念 strength > 0.6 → 倾向信任（端酒）
- strength < 0.4 → 倾向警惕（握刀）
- 0.4~0.6 → 纠结区（inner_conflict 强制非空）

### 效果
NPC 能真正"变立场"：连续善意事件把 trust 顶到 0.8，一次背叛砸到 0.4，行为随之翻转。
绕开了坏掉的抽象度——strength 完全由事件计数驱动，不依赖拓扑层高。

---

## 三、抽象度合成（修复 P0 二值坍塌）

### 现状
v3.1 `score = level / max_level`，max_level=1 时塌成 0/1 二值。

### 改动
abstraction_score 由三项合成：

```
depth_term   = 拓扑层高归一化（保留，但作为一项而非全部）
evidence     = log(1 + generalizes入度 + supports入度) / 归一化   # 证据规模
span         = 被归纳的概念跨度（出向 generalizes 覆盖的不同子树数）

abstraction_score = 0.4*depth_term + 0.4*evidence + 0.2*span
```

关键修正：**supports 也贡献抽象度**（解决 supports 抢 generalizes 活的问题）——
原本 supports 零贡献导致 LLM 偷懒画 supports 时抽象度看不见，现在两条路都通。

### 效果
"可靠朋友"即使入边全是 supports，evidence 项也能给分，不再卡在 0.00。
中间档恢复（0.3/0.5/0.7），不再是二值。

---

## 四、supports / generalizes 护栏对称

### 现状
generalizes 有方向/差距校验（难建），supports 零约束（好建）→ LLM 全往 supports 倒。

### 改动
- 降低 generalizes 门槛：去掉"abs 差距<0.05 丢弃"的冷启动死锁规则，
  改为"LLM 给 direction + 代码只纠正非法方向（abs 高→低 时翻转）"。
- supports 与 generalizes 都贡献抽象度（见三），消除"画 supports 没用"的偷懒动机。
- 保留 generalizes 方向校验（低→高），但不再因初始 abs 相等就丢弃。

### 效果
冷启动能建出 generalizes 边；LLM 不再有"零门槛偷懒通道"。

---

## 五、emotional_weight / importance 结构派生（贯彻：LLM 不提供数值）

### 现状
compress 时 LLM 直接给 emotional_weight/importance，违背"结构派生"原则。

### 改动（彻底版）
**核心原则：LLM 仅提供 `confidence`（对自己所画边的不确定度），其余所有数值字段纯结构派生。**

- **compress prompt 不再要求 LLM 输出任何数值**，只输出 `content`。
- **importance = clamp(0.4 + 0.12·入度)**（generalizes/supports/causes 入度之和）。基准 0.4，被多方引用即上调，无注入初值。
- **emotional_weight = tanh(Σ sign·(0.3 + 0.7·目标信念 strength))**，纯由事件-信念边方向决定：
  - `supports`/`generalizes` 出向 → 正向（强化信念 = 暖/感恩）
  - `contradicts` 出向 → 负向（动摇信念 = 痛/背叛）
  - 强度随所牵动信念的当前 strength 涌现
  - 情感是事件与信念碰撞的**涌现结果**，非事件固有属性
- **emotional_weight 与 strength 形成闭环**：先派生 emo（用旧 strength），再用新 emo 更新 strength，多次 sleep 收敛。
- **`seed()` 签名移除 importance/emotional_weight 参数**，只接受 content/abstraction_score/strength。
- demo 注入事件不再带任何数值，全靠 sleep 派生。

### 效果
情感/重要性完全脱离 LLM 与人工注入，随图结构演化涌现。冷启动期 emo=0（事件尚未与信念碰撞），首次 sleep 后涌现。

---

## 六、_last_reorganize 持久化

### 改动
存入 SQLite（新增 meta 表或复用 experiences 表的 kv）。
进程重启后读取，避免退化为全量 limit 60。

---

## 七、截断 log

### 改动
`get_since` / `get_all` 超限返回时，`log()` 打印"请求 N 条，截断至 limit，丢弃 M 条"。

---

## 八、在线矛盾回写

### 现状
`process()` 检测 conflict 只喂 LLM，不回写图。

### 改动
检测到 contradicts 边时，对该边 +0.1 权重（实时复述强化）。
不实时生成 tension 碎片（保留给离线 reorganize，避免在线开销）。

---

## 九、JSON 重试

### 改动
`chat_json` 解析失败时，附带"上次输出格式错误，请只输出纯 JSON"重试 1 次。

---

## 十、Reconsolidation 占位

### 改动
新增 `reconsolidate()` 骨架方法（OfflineLoop）：
- 取 Archive 中 retention 高的原始经历
- 与当前叙事碎片对比，若解释可改写则生成新 tension/contradiction 碎片
- 首版只做骨架 + log，标记 TODO，不强制接入 sleep 主流程

保留扩展点，兑现"原始经历可被重新解释"的设计承诺。

---

## 十一、杂项清理

- 删除 `import math` 死代码（若 DAG 计算不再用）
- demo API key 改为只从环境变量读，移除硬编码 fallback
- `DEEPSEEK_MODEL` 改为 `deepseek-chat`
- `contradicts` 查询去重时同步合并双向边权重（避免稀释）
- 碎片去重：reorganize 生成新碎片前，向量检索近似碎片，相似度>0.92 则跳过

---

## 不做的事（明确边界）

- **不加 Concept Graph**：正确的远期方向，但建在地基修好之后。本版先把现有层接通。
- **不重写已跑通的冲突检测链**。
- **不引入多 Agent**。

---

## 验证标准

1. 重构后能跑通 demo。
2. 抽象度不再是全 0 / 全 1 二值，出现 0.3~0.7 中间档。
3. 创伤记忆（背刺事件）在场景 B 检索中 attention 排名靠前（验证动态注意力生效）。
4. Belief strength 随事件变化：注入善意→升，注入背叛→降。
5. 冲突检测仍触发 `has_conflict: True` + inner_conflict 非空。
