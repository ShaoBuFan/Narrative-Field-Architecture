# 信念强度不追踪经由 tension 中转的背叛（Belief Strength Ignores Tension-Mediated Contradiction）

> 表层问题（函数级诊断 + 三条局部缓解候选，均标为补丁）。理论深化见 [`../thinking/12-competitive-narrative-dynamics.md`](../thinking/12-competitive-narrative-dynamics.md)。

**问题**：`_update_belief_strengths`（`backend/narrative_field_8/offline.py:553`，reorganize ⑦ 步）计算信念 strength 时，只统计 **neutral 事件**的 emotional_weight（通过 `event_by_id` 过滤），且对 supports/contradicts/generalizes 三种入边一视同仁（不按边类型翻转符号）。后果：当一条信念的"被否定"几乎全部经由 **tension/contradiction 碎片**承载时（这些碎片 `emotional_weight` 恒为 0、且不在 `event_by_id` 里），矛盾入边对 strength **零贡献**——信念 strength 不会因这些矛盾而下降，反而可能被早期正 emo neutral 事件的 supports 链喂高。叙事上的"信任崩塌"无法反映到结构派生的数值层。

**证据（linda 会话，2026-07-03）**：信念 `我信任这个玩家`（`7ac41d0b`）在玩家自承是 cruel author、否定艾拉存在后，strength 反而从种子 0.5 **升至 0.78**（全场最高信念强度），同时被 **6 条 contradicts 入边**包围（均触顶权重 3.0）。这 6 条 contradicts 的源**全部是 tension 碎片**（`a19f84e1`/`d7b5aba9`/`b4ae35be`/`a3980647`/`b517cfc5`/`e29bc3f1`），无一 neutral 事件——故对 strength 零贡献。同会话还观察到 avoid 目标（由 tension 驱动）全面崩塌到 0.18、pursue 目标坚守 0.52–0.54——同一根因的连带效应（tension strength 不起 → avoid 目标饿死）。

**根因（代码层面，已核对 `offline.py:555-575`）**：

```python
event_by_id = {f["id"]: f for f in all_frags
               if f["metadata"].get("fragment_type") == "neutral"}   # ← 只含 neutral
...
for e in (incoming(bid, "supports") + incoming(bid, "contradicts") + incoming(bid, "generalizes")):
    ev = event_by_id.get(e["fragment_id"])   # ← tension/contradiction 源被过滤掉
    if ev:
        emo = emo_map.get(ev["id"], ...)
        linked_emos.append(emo)              # ← 不区分边类型，contradicts 不翻转符号
direct_target[bid] = _clamp(0.5 + 0.15 * sum(linked_emos))
```

两个叠加效应：
1. **tension/contradiction 碎片不进 `event_by_id`**（仅 neutral 进）→ 它们的 contradicts 入边对 strength 零贡献。本次"背叛"几乎全由 tension 承载，所以 trust 的 strength 完全没受影响。
2. **contradicts 入边不翻转 emo 符号** → 即便有 neutral 事件 contradicts 一条信念，正 emo 事件反而会强化它（语义上反直觉；本次未触发此分支，但同根）。

**已知约束（设计纪律，不可破坏）**：
- 数值必须结构派生——不能让 LLM 直接判"这条信念该降多少"。
- tension/contradiction 碎片的 `emotional_weight` 设计上恒为 0（情感是 neutral 事件与信念碰撞的涌现，高层信念本身不带情感）——不能简单给 tension 赋非零 emo。
- 不能破坏"信念 strength 由关联事件 emo 净值驱动"的核心公式形态（否则破坏可解释性 + 链式传导）。

**缓解路径（构想，未实现）**：
- **A（thinking/12 Option 1）. 让 contradicts 入边的 tension/contradiction 信念贡献"虚拟负 emo"**：在 `_update_belief_strengths` 里对 `incoming(bid, "contradicts")` 单独处理——若源是 tension/contradiction 信念，按其自身 strength 折算一个负贡献（如 `−(0.3 + 0.7·src_strength)`，复用 `emo_magnitude` 公式）。语义：一条被强 tension 否定的信念，strength 应被拉低。最贴近现有公式形态、可解释性最好。
- **B（thinking/12 Option 2）. 矛盾密度衰减**：信念 strength 按 contradicts 入边的累计权重做乘性衰减（如 `strength *= exp(−λ·Σ contradicts_weight)`），独立于 emo 通道。简单但引入新超参 λ。
- **C（thinking/12 Option 3）. 修正 contradicts 符号**：让 contradicts 入边的 emo 按符号翻转（修子问题 2），但解决不了 tension 中转（tension emo=0，翻转仍为 0）——需与 A/B 配合。

> 注：A/B/C 均为函数级补丁；[`../thinking/12-competitive-narrative-dynamics.md`](../thinking/12-competitive-narrative-dynamics.md) 认为 v8.2 真正瓶颈是"有激励无抑制"，主张以竞争叙事动力学（抑制机制）为深层方向。

**状态（2026-07-03）**：仅在 linda 会话观察到，未在其它场景复现验证。用户决定先记录，不实现。后续若实现，建议先用 A 小范围试。

**详见**：
- 代码：`backend/narrative_field_8/offline.py` `_update_belief_strengths`（reorganize ⑦ 步，`:553-575`）、`_derive_emotional_weights`（⑥ 步，tension 不参与 emo 派生）。
- 完整会话分析：[`../discussion/linda-session-report.md`](../discussion/linda-session-report.md) §3.3、§3.4、§5.1。
- 理论深化（竞争动力学 / 抑制机制）：[`../thinking/12-competitive-narrative-dynamics.md`](../thinking/12-competitive-narrative-dynamics.md)。
- 相关：[`encoding-hallucination.md`](encoding-hallucination.md)（编码幻觉）、[`short-term-conversation-memory.md`](short-term-conversation-memory.md)（短期记忆缺失）——三者是 v8 当前主要开放问题。
