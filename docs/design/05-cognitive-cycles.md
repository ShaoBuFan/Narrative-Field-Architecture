# 05 · 认知循环

> 本篇详述两个处理循环的完整流程：在线感知（perceive）与离线整合（sleep），含每一步的输入输出与 LLM 调用边界。
>
> ⚠️ 本文描述 v7；v8 把 `compress_and_store` 重写为 Encoding Loop perceive、reconsolidate 接入场，见 [`../settled/v8-migration.md`](../settled/v8-migration.md)。

## 1. 在线循环 `perceive(scene)`

单次感知输入 → NPC 响应。一次 LLM 调用（非流式 `chat_json` 或流式 `chat_stream`）。

### 1.1 五阶段流程

```
perceive(scene)
  │
  ├─ ① 语义激活   store.activate(scene, top_k=6)
  │     embed(scene) → Chroma 检索 → 注意力重排 → 种子碎片
  │     命中碎片 retention +0.15（复述回血）
  │
  ├─ ② 叙事上下文 store.build_context(seed)
  │     emotional_tone = Σ(emo·att)/Σ(att)
  │     semantic_center = normalize(Σ(emb·att))
  │     → NarrativeContext
  │
  ├─ ③ 图扩展     _graph_expand(seed, seed_ids, context)
  │     BFS 2 跳 + 双轴调制 + 矛盾检测 + 实时强化(+0.3)
  │     → extra 碎片 + conflict_pairs + n_reinforced
  │
  ├─ ④ 组装 Prompt
  │     上下文碎片（按 abs 排序，标注 语义/↑图推导/⚡矛盾）
  │     + 信念强度摘要 + 活跃目标 + 叙事张力警告
  │     → system + user_prompt
  │
  └─ ⑤ LLM 生成
        非流式: chat_json(system, user_prompt, temp=0.8) → response dict
        流式:   chat_stream(...) → yield context→token→done
```

### 1.2 `_prepare` 拆分

为支持 SSE 流式，`process` 被拆为：

- **`_prepare(scene) → dict`**：执行 ①-④，返回 `{system, user_prompt, context, seed_count, ...}`。**无 LLM**。
- **`process(scene) → dict`**：`_prepare` + `chat_json`。Gradio 与非流式测试沿用。
- **`process_stream(scene) → generator`**：`_prepare` + `chat_stream`，yield 事件序列。

### 1.3 流式事件序列 `process_stream`

```
yield ("context", {context, seed_count, expanded_count,
                   has_conflict, reinforced_conflicts, top_activated})  # 认知前奏，立即可送前端
yield ("token", "<文本块>")                                            # LLM 流式对白片段 ×N
... 累积全文 ...
yield ("done",  {response, ...前奏字段})                               # 解析完成的完整结果
# 异常时:
yield ("error", {"error": str})
```

**JSON 解析兜底**：流式累积全文后 `_parse_json`，若失败则把原文兜底为 `dialogue`（不丢失 LLM 输出），不重试。

### 1.4 perceive 的副作用

- 场景记入 `ExperienceArchive`（`offline.log(f"场景：{scene}")`）——为 sleep 压缩备料
- 命中碎片 retention 回血 + last_activated 更新
- contradicts 边实时强化 +0.3

## 2. 离线循环 `sleep(days=1.0)`

睡眠时整合记忆，重建叙事图。多次 LLM 调用。

```
sleep(days)
  │
  ├─ 压缩       compress_and_store()
  │             buffer 原始经历 → LLM 语义压缩 → neutral 碎片（去重）
  │
  ├─ 边提取     extract_edges(new_frags)
  │             新碎片找近邻 → LLM 判关系建边（confidence≥0.80）
  │
  ├─ 重组       reorganize()  ── 8 步，见下
  │
  ├─ 再固化     reconsolidate()
  │             原始记忆在当前框架下重新解读 → tension 碎片
  │
  └─ 衰减       decay(days)
                边 0.98^days / 碎片 0.97^days / 经历 0.95^days
```

### 2.1 压缩 `compress_and_store`

```
raw = "\n".join(buffer)
LLM("叙事压缩器，删天气/装饰/无关细节，保留人物/因果/情感节点",
    raw) → {fragments: [{content}]}
for f in fragments:
    if find_similar(content): 跳过（去重）
    add(content, type="neutral")      # 数值用占位，reorganize 覆写
异常 fallback: 逐条原始存入（确保经历不丢失）
buffer.clear()
```

### 2.2 边提取 `extract_edges`

见 [算法篇 §8](04-algorithms.md#8-边提取与方向纠正)。新碎片找 context_k 个语义近邻，LLM 判关系，confidence≥0.80 建边，generalizes 方向代码纠正。

### 2.3 重组 `reorganize` —— 8 步

**增量**：从 `_last_reorganize`（meta 表）起处理新碎片及其语义近邻（焦点集合），不全量扫描。

```
① 焦点集合   new_frags = get_since(_last_reorganize)
             + 各自的语义近邻 → focal_ids

② 批量边提取 focal 内每 6 条一批，LLM 判两两关系建边

③ Pattern 生成 见算法篇 §9
             从 neutral/seed 归纳 → pattern/contradiction/tension 新节点
             + extract_edges 给新节点建边

④ 抽象度合成 compute_all_abstraction_scores → 回写 abstraction_score
             （goal 跳过，保持固定 0.4）

⑤ 重要度派生 clamp(0.4 + 0.12·in_degree) → 回写 importance

⑥ 情感派生   _derive_emotional_weights → 回写 emotional_weight
             （事件-信念边方向碰撞）

⑦ 信念强度   _update_belief_strengths
             直接命中 + 链式传导（沿 generalizes 衰减 50%/跳）

⑧ 目标强度   _update_goal_strengths
             重新拉取信念强度（⑦刚更新）→ motivates 边派生

set_meta(_last_reorganize, now)        # 持久化，重启不全量扫描
```

**④-⑧ 全是纯结构派生，无 LLM**（架构纪律）。只有 ②③ 烧 token。

### 2.4 再固化 `reconsolidate`

见 [算法篇 §10](04-algorithms.md#10-记忆再固化reconsolidation)。reorganize 之后、decay 之前。带 confabulation guard。

### 2.5 衰减 `decay`

三层分层衰减 + 软删除（见 [数据结构篇 §4.1](03-data-structures.md#41-三层衰减分层)）。

## 3. 自动 sleep 机制

由服务层（`server.py`）在 perceive/stream 内部处理：

```
perceive/stream 的 done 前:
  round_count += 1
  if round_count >= sleep_every:        # 默认 5，settings.json → interaction.auto_sleep_every
      yield ("sleeping", {})            # 通知前端
      npc.sleep(days=1.0)
      round_count = 0
      done 含 slept=True + 新 counts
```

前端无需管 round_count，sleep 事件触发"整合中"提示，done 事件刷新图谱。

## 4. 两个循环的协作

```
对话期（在线）                 睡眠期（离线）
─────────────                 ─────────────
perceive × N                   sleep
  │ 场景入 archive               │ archive 原始经历 → 压缩成碎片
  │ contradicts 边 +0.3 强化      │ 新碎片建边 + 归纳高层信念
  │ 命中碎片 retention 回血       │ 全图数值重算（④-⑧）
  │                              │ 原始记忆重新解读（再固化）
  │                              │ 三层衰减 + 软删除
  ▼                              ▼
记忆不立即整合，                记忆整合、信念演化、
仅实时强化矛盾                  遗忘淡出、意义重构
```

**设计意图**：在线循环轻（1 次 LLM，实时响应），离线循环重（多次 LLM，深度整合）。两者解耦——对话不卡，整合不中断。N 轮对话攒够素材后 sleep 一次性消化。

## 5. LLM 调用边界（纪律体现）

| 阶段 | LLM 做什么 | LLM 不做什么 |
|---|---|---|
| 压缩 | 提供压缩后的碎片文本 | 不给数值 |
| 边提取 | 判关系类型 + direction + confidence | 不给 weight（用 confidence） |
| Pattern 生成 | 提供归纳文本 + 类型 + confidence | 不给 strength（默认 0.5，后续派生） |
| 再固化 | 提供 reinterpreted 文本 + grounded_in + confidence | 不给数值 |
| perceive | 提供 response（attitude/emotion/.../dialogue） | 不给 importance/emo/strength |

**唯一 LLM 提供的数值**：`confidence`（边判断/归纳/再固化的自评），用作边权重和过滤门槛。其余全结构派生。

---

上一篇：[04 · 核心算法](04-algorithms.md) ｜ 下一篇：[06 · API 参考](06-api-reference.md)
