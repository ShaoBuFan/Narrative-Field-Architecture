# 04 · 核心算法

> 本篇详述系统的全部核心算法，含公式、伪代码、设计动机。所有公式均从源码逐行核对。
>
> ⚠️ 本文描述 v7；v8 新增的核心算法 `ActivationRuntime`（tick/begin_cycle/step 三通道传播/evolve 能量停机/convergence_score）未收入，见 [`../settled/v8-migration.md`](../settled/v8-migration.md) 与 `backend/narrative_field_8/runtime.py`。

## 1. 动态注意力（Focus Engine）

`NarrativeStore.activate(query, top_k)` —— 从向量库检索 + 注意力重排。

### 1.1 检索阶段

```
emb = encode(query)                          # bge-m3 归一化
fetch_k = min(top_k × 3, store.count())      # 多拉 3 倍补偿归档碎片缺口
candidates = chroma.query(emb, n_results=fetch_k)
过滤 fragment_type == "archived"
对命中碎片：last_activated = now, retention += 0.15（回血，封顶 1.0）
```

### 1.2 注意力公式

```
attention = relevance
          × (1 + importance_coef · importance)         # 重要度加权
          × (1 + emotion_coef · |emotional_weight|)    # 情感加权（创伤/温暖优先）
          × (1 + recency_decay_per_hour ^ hours)       # 复述近因
          × max(retention, min_retention)              # 留存率
```

默认系数（`settings.json → attention`）：`importance_coef=0.5`, `emotion_coef=0.8`, `min_retention=0.05`，`recency_decay_per_hour=0.90`。

- `relevance = 1 - cosine_distance`（Chroma cosine）
- `hours = (now - last_activated) / 3600`，`0.9^hours` 约 10 小时归零
- `|emotional_weight|` 让高情感碎片（创伤/温暖）优先浮出——**memory drives emotion**

按 attention 降序返回 top_k。

## 2. 上下文调制扩散激活（Context-Modulated Spreading Activation）

`OnlineLoop._graph_expand(seed, seed_ids, context)` —— 从种子碎片沿边扩散，双轴调制。

### 2.1 叙事上下文构建 `NarrativeContext`

```
emotional_tone  = Σ(emo_i × attention_i) / Σ(attention_i)     # 加权情感基调 [-1,1]
semantic_center = normalize(Σ(embedding_i × attention_i))     # 加权语义中心向量
```

### 2.2 三阶段扩散

**阶段一：无阈值 BFS（2 跳）**

```
frontier = [(seed_id, 1.0) for seed in seeds]
for hop in range(2):                          # graph_expand.hops
    for (fid, incoming) in frontier:
        for edge in outgoing(fid):
            if rel == "contradicts":
                conflict_pairs.append((fid, nid))     # 矛盾对，不参与调制
                candidates.setdefault(nid, 0.5)
            elif rel in (generalizes, supports, causes):
                raw = incoming × edge.weight
                candidates[nid] = max(candidates.get(nid, 0), raw)
                next_frontier.append((nid, raw))
```

不提前过滤——"情感权重高但边权低的节点不应被提前丢弃"。

**阶段二：批量上下文调制打分**

```
for candidate in candidates:
    if candidate in conflict_nids:
        activation_score = 0.5               # 矛盾节点固定 0.5，不受调制
    else:
        emo_mod = emo_modulation(target_emo)  # 情感轴
        sem_mod = sem_alignment(target_emb)   # 语义轴
        final = raw × emo_mod × sem_mod
        if final >= 0.30:                     # graph_expand.threshold
            activation_score = final
```

**双轴调制公式**：

```
emo_modulation = clamp(1 + emo_coef · tone · target_emo, emo_lo, emo_hi)
                 # 默认 1 + 0.6·tone·emo，clamp [0.4, 1.6]
                 # 同极性放大，异极性压缩（mood-congruent）

sem_alignment  = clamp(1 + sem_coef · cosine(center, target_emb), sem_lo, sem_hi)
                 # 默认 1 + 0.4·cos，clamp [0.6, 1.4]
                 # 语义近的放大
```

**矛盾轴豁免**：`contradicts` 边固定 0.5 进入，不受任何调制——矛盾是客观图结构，不应被情绪屏蔽。

**阶段三：实时矛盾强化**

```
for (aid, cid) in conflict_pairs:
    graph.add_edge(aid, cid, "contradicts", weight=0.0, reinforce=0.1)
    # 触发去重叠加：weight += 0.2 + 0.1 = 0.3（封顶 3.0）
```

每次 perceive 检测到矛盾就 +0.3——**反复提起的矛盾越来越强**。

## 3. 抽象度合成（Abstraction Score）

`NarrativeGraph.compute_all_abstraction_scores()` —— 纯图拓扑，无 LLM。

### 3.1 三维合成公式

```
abstraction_score = depth_weight · depth_term
                  + evidence_weight · evidence_term
                  + span_weight · span_term
```

默认权重（`settings.json → abstraction`）：`0.4 / 0.4 / 0.2`。

### 3.2 三维计算

**depth（层高）**：沿 `generalizes` 的拓扑深度，迭代收敛（处理环）。

```python
# parents[target] = [指向 target 的更具体节点]
level = {n: 0 for n in all_nodes}
for _ in range(len(all_nodes) + 1):          # 迭代至多 V+1 次
    changed = False
    for node, ps in parents.items():
        new_lvl = max(level[p] for p in ps) + 1
        if level[node] != new_lvl:
            level[node] = new_lvl; changed = True
    if not changed: break                     # 收敛
depth_term = level[n] / max_lvl               # 归一化 [0,1]
```

**evidence（证据规模）**：`log(1 + 入度)`，入度计 `generalizes + supports`。

```
evidence[n] = in_degree(n, ("generalizes", "supports"))
evidence_term = log1p(evidence[n]) / log1p(max_ev)     # 归一化
```

**supports 也贡献证据**——修复 v3.1 的"全画 supports 时抽象度为 0"的二值坍塌。

**span（概念跨度）**：沿 `generalizes` 向下可达的叶节点数。

```python
# parents 反向遍历（抽象→具体）
def _leaf_descendants(root, parents):
    visited, stack, leaves = {root}, [root], 0
    while stack:
        cur = stack.pop()
        more_specific = parents.get(cur, [])
        if not more_specific:
            if cur != root: leaves += 1     # 叶节点（无更具体指向）
            continue
        for s in more_specific:
            if s not in visited:
                visited.add(s); stack.append(s)
    return leaves
span_term = span[n] / max_span               # 归一化
```

### 3.3 Goal 豁免

Goal 节点通过 `motivates` 边出现在图中，但 `compute_all_abstraction_scores` **排除 motivates 边**（`WHERE relation != 'motivates'`），且调用方跳过 goal 类型——避免 Goal 被错误纳入并得 score=0 覆盖其固定值 0.4。

## 4. 重要度派生

reorganize ⑤，纯结构：

```
importance = clamp(0.4 + 0.12 · in_degree(fragment, (generalizes, supports, causes)))
```

默认 `importance.base=0.4`, `per_degree=0.12`。入度越高越重要。

## 5. 情感权重派生

`OfflineLoop._derive_emotional_weights` reorganize ⑥，纯图结构。

### 5.1 核心思想

> 事件的情感不是事件自带的，是**事件与它指向的信念碰撞**的涌现。

### 5.2 极性判定

```
_polarity(belief):
    if type == goal:  return "pos" if valence == "pursue" else "neg"
    return "pos" if type in (seed, pattern) else "neg"   # contradiction/tension = neg
```

### 5.3 碰撞计算

对每个 neutral 事件 `ev`：

```
pos, neg = 0, 0
# supports / generalizes 出向：支撑方向，极性由目标信念决定
for b in (outgoing(ev, supports) + outgoing(ev, generalizes)):
    mag = 0.3 + 0.7 · b.strength            # emo_magnitude.base + strength_coef·str
    if _polarity(b) == "pos": pos += mag
    else: neg += mag

# contradicts 出向：反对方向，极性翻转
for b in outgoing(ev, contradicts):
    mag = 0.3 + 0.7 · b.strength
    if _polarity(b) == "pos": neg += mag    # 反对正面信念 → 负向（背叛）
    else: pos += mag                        # 反对负面信念 → 正向（解脱）

emotional_weight = tanh(pos - neg)          # 压缩到 [-1, 1]
```

**极性翻转**是关键：同一事件 contradicts 正面信念 → 负向情感；contradicts 负面信念 → 正向情感。情感着色完全由事件-信念的碰撞方向决定。

## 6. 信念强度更新（含链式传导）

`OfflineLoop._update_belief_strengths` reorganize ⑦。

### 6.1 直接命中

```
for belief in (seed, pattern, contradiction, tension):
    linked_emos = [event.emo for event in (incoming(belief, supports)
                                           + incoming(belief, contradicts)
                                           + incoming(belief, generalizes))]
    if linked_emos:
        direct_target[belief] = clamp(0.5 + 0.15 · sum(linked_emos))
```

默认 `belief_strength.base=0.5`, `per_emo=0.15`。信念强度由关联事件的情感净值驱动。

### 6.2 链式传导

直接命中信念的 Δ 沿 `generalizes` 链衰减传导给相邻信念：

```
for belief, tgt in direct_target:
    delta = tgt - old_strength[belief]
    if |delta| < 1e-4: continue
    neighbors = traverse_up(belief, depth=2) ∪ incoming_generalizes(belief, depth=2)
    for nb in neighbors:
        if nb 已直接命中: continue              # 直接命中的用直接值
        contributed = old_strength[nb] + delta · 0.5    # chain_decay=0.5 每跳
        if delta < 0:
            final[nb] = min(final[nb], contributed)     # 负向只让邻居更低
        else:
            final[nb] = max(final[nb], contributed)     # 正向只让邻居更高
```

**同向叠加**：传导只朝 Δ 方向偏移，不会反向拉高（负 Δ 不会让邻居变高）。`chain_depth=2`，`chain_decay=0.5`。

### 6.3 emo_map 优先

`emo_map`（步骤 ⑥ 刚派生）优先于快照 `emotional_weight`——因为快照在 ⑥ 之后已过期。

## 7. 目标强度派生

`OfflineLoop._update_goal_strengths` reorganize ⑧。

```
for goal in goals:
    motivators = incoming(goal, motivates)
    weighted = []
    for edge in motivators:
        b = belief[edge.source]              # 重新拉取最新信念强度（⑦刚更新）
        b_str = b.strength
        if goal.valence == "pursue":
            sign = 1.0 if b.type in (seed, pattern) else -0.5    # opposing_sign
        else:  # avoid
            sign = 1.0 if b.type in (contradiction, tension) else -0.5
        weighted.append(sign · b_str · edge.weight)
    goal.strength = clamp(0.3 + 0.5 · sum(weighted) / n)
```

默认 `goal_strength.base=0.3`, `scale=0.5`, `opposing_sign=-0.5`。

- pursue 目标：正面信念驱动变强，负面信念削弱
- avoid 目标：负面信念驱动变强，正面信念削弱
- **重新拉取信念强度**（不用 reorganize 开始的快照，因 ⑦ 刚更新过 Chroma）

## 8. 边提取与方向纠正

`OfflineLoop.extract_edges(new_frags, context_k)` —— 新碎片找近邻，LLM 判关系建边。

### 8.1 流程

```
for nf in new_frags:
    candidates = activate(nf.content, top_k=context_k+1, write_recency=False)
    candidates = [c for c in candidates if c.id != nf.id][:context_k]
    LLM 判断 nf 与每个 candidate 的关系 → {idx, relation, confidence, direction?}
    for edge in llm_edges:
        if confidence < 0.80: continue        # edges.confidence_threshold
        if relation == "none": continue
        if relation == "generalizes":
            # LLM 给 direction，代码只纠正非法方向
            if direction == "cand_to_target": src, tgt = cand, nf
            else: src, tgt = nf, cand
            if src.abstraction > tgt.abstraction + 0.05:   # 高→低非法，翻转
                src, tgt = tgt, src
        else:
            src, tgt = cand, nf
        graph.add_edge(src, tgt, relation, weight=confidence)
```

### 8.2 冷启动死锁修复

v3.1 问题：所有新碎片 abs=0，LLM 判 generalizes 时因"abs 相近"不建边 → 抽象度合成无 generalizes 边 → 永远算不出层高 → 死锁。

修复：**abs 相近时仍可建 generalizes**，由 LLM 的 `direction` 决定方向，代码只纠正"高→低"的非法方向（翻转），不丢弃。这让冷启动能建立第一批 generalizes 边。

## 9. Pattern 生成（高层信念诞生）

reorganize ③，只从 `neutral`/`seed` 归纳，防止高层信念无限膨胀。

```
source_frags = [f for f in focal if type in (neutral, seed)]
ref_frags = get_by_type([pattern, contradiction, tension])   # 仅用于矛盾检测
LLM 生成:
  pattern       ≥3 条来源共同支撑 → 归纳为新信念
  contradiction 来源与已有高层信念明确冲突 → 反驳叙事
  tension       证据指向不明的矛盾张力
  ⚠️ 绝不从已有高层信念继续归纳     # 防 pattern→pattern 递归
  ⚠️ 无足够证据则空数组
for f in new_fragments:
    if find_similar(f.content): continue    # 去重
    add(content=f.content, abstraction_score=0.5, type=f.type, strength=0.5)
extract_edges(generated_frags)              # 给新节点建边
```

**模式冻结**：只有 neutral/seed 可作归纳源，高层信念只作矛盾参考。防止 pattern→pattern 无限递归膨胀。

## 10. 记忆再固化（Reconsolidation）

`OfflineLoop.reconsolidate` —— 原始记忆在当前叙事框架下重新解读。

### 10.1 原理

记忆被激活时进入不稳定状态。若当前叙事的矛盾/张力信念与原始记忆的隐含解读冲突，该记忆可被**重新赋义**——事实未变，但情感着色、归因模式、意义解读改变。

```
原始记忆："玩家在暴风雪中救了我女儿"（感激）
当前叙事：玩家出卖了女儿的藏身之处（信任崩溃）
再固化结果："当年救女儿，不知道是不是也有算计"（感激→疑惑）
```

### 10.2 流程

```
fresh = archive.get_fresh(min_retention=0.5)         # 高 retention 原始经历
beliefs = get_by_type([contradiction, tension]) + get_by_type([seed, pattern])
for exp in fresh[:4]:                                # 每次 sleep 最多 4 条
    neighbors = activate(exp.content, top_k=3)       # 原始记忆的叙事近邻
    LLM 判断是否触发再解读 → {reconsolidated, reinterpreted, grounded_in, confidence, emotional_shift}
    if not reconsolidated: continue
    if confidence < 0.75: continue                   # reconsolidate_confidence_floor

    # Confabulation Guard
    valid_grounds = [g for g in grounded_in if g[:8] in known_prefixes]
    if not valid_grounds: 丢弃                         # 防凭空编造

    new_frag = add(reinterpreted, abstraction_score=0.25, type="tension")
    # 与触发近邻建边：高层信念→再固化结果 contradicts（旧解读被推翻）
    #                  事件→再固化结果 supports（是对该事件的重新解读）
```

### 10.3 时机

reorganize 之后（信念 strength 已最新）、decay 之前（触发再固化的高层信念不应同轮被软删除）。

## 11. 衰减与软删除

`OfflineLoop.decay(days)` —— 三层分层衰减。

```
graph.decay_edges(0.98^days)        # 边权衰减，weight<0.10 删除
archive.decay(0.95^days)            # 原始经历 retention 衰减，<0.05 硬删
store.decay_fragments(0.97^days)    # 碎片 retention 衰减，<0.10 软删除(→archived)
```

碎片软删除：`fragment_type → "archived"`，移出 `activate`/`get_all(active_only)`/reorganize 检索，但**数据保留**（拓扑不破坏，供再固化）。

激活回血闭环：被 activate 命中 → retention +0.15 → 常回忆的留存，被遗忘的淡出。

---

上一篇：[03 · 数据结构](03-data-structures.md) ｜ 下一篇：[05 · 认知循环](05-cognitive-cycles.md)
