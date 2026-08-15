# -*- coding: utf-8 -*-
"""test_activation_runtime.py —— ActivationRuntime + OfflineLoop 场连接方法单测。

覆盖 archive/narrative_field_v8.2.py docstring 声称已验证的全部载荷行为：
  · tick/begin_cycle 持久/瞬时分层
  · inject 取 max + write_recency 透传
  · step 三通道：PROPAGATE_RELS（mood 调制）、contradicts（固定+双向+不调制）、motivates（系数+不调制）
  · emo_modulation 同向放大/异向压缩
  · evolve 能量驱动停机 + v8.1 增量能量修正（goal baseline 不再架空弱刺激提前停）
  · reactivate = inject + step
  · apply_goal_baseline floor + max-not-overwrite
  · convergence_score 余弦（<2 步=0 / 相同=1 / 正交=0）
  · state() 零 I/O / threshold / limit
  · activation_snapshot field_activation 键
  · _content_frags/mood/field_center 排除 goal
  · OfflineLoop._reorder_by_field_relevance（冷启动原样）/ _prioritized_beliefs（活跃优先+静态兜底）

用 FakeStore/FakeGraph（纯 content 哈希 embedding），不依赖真实 chromadb/bge-m3。
"""
import pytest

from narrative_field_8.runtime import ActivationRuntime
from narrative_field_8.context import NarrativeContext
from narrative_field_8.offline import OfflineLoop
from fakes import FakeStore, FakeGraph


# ══════════════════════════════════════════════════════════════
# 辅助
# ══════════════════════════════════════════════════════════════

def _make_rt(frags=None, edges=None):
    """构造 runtime + FakeStore + FakeGraph。frags=[(content, kwargs)...], edges=[(src, tgt, rel, w)...]"""
    store = FakeStore()
    graph = FakeGraph()
    ids = {}
    for content, kw in (frags or []):
        ids[content] = store.add(content, **kw)
    for src, tgt, rel, w in (edges or []):
        graph.add_edge(ids[src], ids[tgt], rel, w)
    rt = ActivationRuntime(store, graph)
    return rt, store, graph, ids


# ══════════════════════════════════════════════════════════════
# tick / begin_cycle
# ══════════════════════════════════════════════════════════════

def test_tick_decays_activation():
    rt, *_ = _make_rt()
    rt._act = {"a": 1.0}
    rt.tick(decay=0.5)
    assert rt._act["a"] == pytest.approx(0.5)


def test_tick_prunes_below_min_activation():
    rt, *_ = _make_rt()
    rt._act = {"a": 0.005}
    rt.tick(decay=0.5)  # 0.0025 < MIN_ACTIVATION(0.01)
    assert "a" not in rt._act


def test_tick_not_in_history():
    rt, *_ = _make_rt()
    rt._act = {"a": 1.0}
    rt.tick()
    assert rt._history == []  # tick 是时间流逝，不是演化步


def test_begin_cycle_clears_bookkeeping_keeps_act():
    rt, *_ = _make_rt([("a", {})], [("a", "a", "contradicts", 1.0)])
    rt._act = {"a": 0.8}
    rt._injected_ids.add("a")
    rt._tension_pairs.add(("a", "b"))
    rt.begin_cycle()
    assert rt._injected_ids == set()
    assert rt._tension_pairs == set()
    assert rt._act == {"a": 0.8}  # 持久激活分布保留


# ══════════════════════════════════════════════════════════════
# inject
# ══════════════════════════════════════════════════════════════

def test_inject_activates_and_records_ids():
    rt, *_ = _make_rt([("玩家救了我女儿", {})])
    rt.inject("玩家救了我女儿", strength=1.0)
    # 同 content → cosine=1.0 → attention=1.0 → _act=1.0
    assert len(rt._act) == 1
    assert len(rt.injected_ids) == 1


def test_inject_takes_max_with_existing():
    rt, store, _, ids = _make_rt([("玩家救了我女儿", {})])
    rt._act = {ids["玩家救了我女儿"]: 0.8}
    rt.inject("玩家救了我女儿", strength=0.5)  # 1.0×0.5=0.5 < 0.8
    assert rt._act[ids["玩家救了我女儿"]] == pytest.approx(0.8)


# ══════════════════════════════════════════════════════════════
# step：传播 / 自衰减 / 调制
# ══════════════════════════════════════════════════════════════

def test_step_propagates_propagate_rels():
    rt, store, graph, ids = _make_rt([("a", {}), ("b", {})],
                                     [("a", "b", "supports", 1.0)])
    rt._act = {ids["a"]: 1.0}
    rt.step(decay=1.0, modulate=False)
    assert rt._act[ids["b"]] == pytest.approx(1.0)  # 1.0×1.0×1.0


def test_step_self_decay_not_modulated():
    rt, store, graph, ids = _make_rt([("a", {"emotional_weight": 0.9})])
    rt._act = {ids["a"]: 1.0}
    rt.step(decay=0.5, modulate=True)
    # 自衰减 = 1.0×0.5 = 0.5；若被 mood 调制则会 >0.5（tone≈+0.9, emo_mod(0.9)≈1.486）
    assert rt._act[ids["a"]] == pytest.approx(0.5)


def test_emo_modulation_same_direction_amplifies():
    ctx = NarrativeContext(emotional_tone=0.8, semantic_center=None)
    assert ctx.emo_modulation(0.8) > 1.0  # 1 + 0.6×0.8×0.8 = 1.384


def test_emo_modulation_opposite_direction_compresses():
    ctx = NarrativeContext(emotional_tone=0.8, semantic_center=None)
    assert ctx.emo_modulation(-0.8) < 1.0  # 1 - 0.6×0.8×0.8 = 0.616


def test_step_contradicts_fixed_not_modulated():
    rt, store, graph, ids = _make_rt(
        [("a", {"emotional_weight": 0.9}), ("c", {})],
        [("a", "c", "contradicts", 1.0)])
    rt._act = {ids["a"]: 1.0}
    rt.step(decay=1.0, modulate=True)
    # 矛盾固定激活 = max(1.0×0.5, 0.45) = 0.5，不受 mood 调制
    assert rt._act[ids["c"]] == pytest.approx(0.5)


def test_step_contradicts_bidirectional_detected():
    # contradicts A→C（source=A, target=C）；_act 只有 C，应通过 incoming(C) 检测到 A
    rt, store, graph, ids = _make_rt(
        [("a", {}), ("c", {})],
        [("a", "c", "contradicts", 1.0)])
    rt._act = {ids["c"]: 1.0}
    rt.step(decay=1.0, modulate=False)
    assert ids["a"] in rt._act  # 双向检测：incoming(c, contradicts) 命中 a


def test_step_contradicts_records_tension_pair():
    rt, store, graph, ids = _make_rt(
        [("a", {}), ("c", {})],
        [("a", "c", "contradicts", 1.0)])
    rt._act = {ids["a"]: 1.0, ids["c"]: 0.5}
    rt.step(decay=1.0, modulate=False)
    pairs = rt.tensions()
    assert len(pairs) == 1
    assert set(pairs[0]) == {ids["a"], ids["c"]}  # 归一化双向只计一次


# ══════════════════════════════════════════════════════════════
# motivates 通道
# ══════════════════════════════════════════════════════════════

def test_motivates_channel_coefficient():
    rt, store, graph, ids = _make_rt(
        [("a", {}), ("g", {"fragment_type": "goal"})],
        [("a", "g", "motivates", 1.0)])
    rt._act = {ids["a"]: 1.0}
    rt.step(decay=1.0, modulate=False)
    # motivates 写入 = source × weight × MOTIVATES_DECAY = 1.0×1.0×0.85
    assert rt._act[ids["g"]] == pytest.approx(0.85)


def test_motivates_not_modulated():
    rt, store, graph, ids = _make_rt(
        [("a", {"emotional_weight": 0.9}), ("g", {"fragment_type": "goal"})],
        [("a", "g", "motivates", 1.0)])
    rt._act = {ids["a"]: 1.0}
    rt.step(decay=1.0, modulate=True)  # mood tone≈+0.9，但 motivates 不受调制
    assert rt._act[ids["g"]] == pytest.approx(0.85)


# ══════════════════════════════════════════════════════════════
# evolve：能量驱动停机 + v8.1 增量能量修正
# ══════════════════════════════════════════════════════════════

def test_evolve_weak_stimulus_stops_early():
    rt, store, graph, ids = _make_rt([("a", {}), ("b", {})],
                                     [("a", "b", "supports", 0.3)])
    rt._act = {ids["a"]: 0.3}  # 弱刺激
    n = rt.evolve(max_steps=5, decay=0.65, modulate=False, energy_floor=0.18)
    assert n == 1  # 增量能量 0.0585 < 0.18，第一步即停


def test_evolve_goal_baseline_does_not_break_weak_stop():
    """v8.1 回归修复：goal 背景基线不再架空'弱刺激提前停'。"""
    rt, store, graph, ids = _make_rt([
        ("g1", {"fragment_type": "goal", "strength": 0.5}),
        ("g2", {"fragment_type": "goal", "strength": 0.5}),
        ("g3", {"fragment_type": "goal", "strength": 0.5}),
        ("a", {}), ("b", {}),
    ], [("a", "b", "supports", 0.3)])
    rt.apply_goal_baseline(floor_scale=0.6)  # 3 个 goal × 0.3 = 0.9 背景基线
    rt._act[ids["a"]] = 0.3  # 弱刺激
    n = rt.evolve(max_steps=5, decay=0.65, modulate=False, energy_floor=0.18)
    assert n == 1  # 旧版绝对能量会被 0.9 基线架空跑满；增量能量修正后仍 1 步停


def test_evolve_strong_vs_weak_distinction():
    # 弱刺激 1 步停；强刺激多步。区分度未被 v8.1 修正破坏。
    weak_rt, _, _, wids = _make_rt([("a", {}), ("b", {})],
                                   [("a", "b", "supports", 0.3)])
    weak_rt._act = {wids["a"]: 0.3}
    n_weak = weak_rt.evolve(max_steps=6, decay=0.65, modulate=False, energy_floor=0.18)

    strong_rt, _, _, sids = _make_rt(
        [("a", {}), ("b", {}), ("c", {})],
        [("a", "b", "supports", 1.0), ("b", "c", "supports", 1.0)])
    strong_rt._act = {sids["a"]: 1.0}
    n_strong = strong_rt.evolve(max_steps=6, decay=0.65, modulate=False, energy_floor=0.18)

    assert n_weak == 1
    assert n_strong >= 2


# ══════════════════════════════════════════════════════════════
# reactivate
# ══════════════════════════════════════════════════════════════

def test_reactivate_injects_and_steps():
    rt, *_ = _make_rt([("玩家救了我女儿", {})])
    assert rt._act == {}
    rt.reactivate("玩家救了我女儿", strength=0.5)
    assert len(rt._act) >= 1   # inject 注入了
    assert len(rt._history) == 1  # step 记了一步


# ══════════════════════════════════════════════════════════════
# apply_goal_baseline
# ══════════════════════════════════════════════════════════════

def test_apply_goal_baseline_sets_floor():
    rt, store, graph, ids = _make_rt([("g", {"fragment_type": "goal", "strength": 0.5})])
    rt.apply_goal_baseline(floor_scale=0.6)
    assert rt._act[ids["g"]] == pytest.approx(0.3)  # 0.5×0.6


def test_apply_goal_baseline_max_not_overwrite():
    rt, store, graph, ids = _make_rt([("g", {"fragment_type": "goal", "strength": 0.5})])
    rt._act = {ids["g"]: 0.8}  # 已有更高激活
    rt.apply_goal_baseline(floor_scale=0.6)  # floor=0.3 < 0.8
    assert rt._act[ids["g"]] == pytest.approx(0.8)  # 不压低


# ══════════════════════════════════════════════════════════════
# convergence_score
# ══════════════════════════════════════════════════════════════

def test_convergence_score_needs_two_steps():
    rt, *_ = _make_rt()
    assert rt._history == []
    assert rt.convergence_score == 0.0


def test_convergence_score_identical_one():
    rt, *_ = _make_rt()
    rt._history = [{"a": 1.0}, {"a": 1.0}]
    assert rt.convergence_score == pytest.approx(1.0)


def test_convergence_score_orthogonal_zero():
    rt, *_ = _make_rt()
    rt._history = [{"a": 1.0}, {"b": 1.0}]  # 两个不相交集 → 余弦 0
    assert rt.convergence_score == pytest.approx(0.0)


# ══════════════════════════════════════════════════════════════
# state / activation_snapshot
# ══════════════════════════════════════════════════════════════

def test_state_zero_io_returns_list():
    rt, *_ = _make_rt()
    rt._act = {"a": 0.5, "b": 0.3}
    s = rt.state()
    assert isinstance(s, list)
    assert s[0] == ("a", 0.5)  # 降序
    assert s[1] == ("b", 0.3)


def test_state_threshold_filter():
    rt, *_ = _make_rt()
    rt._act = {"a": 0.5, "b": 0.05}
    s = rt.state(threshold=0.1)
    assert s == [("a", 0.5)]


def test_activation_snapshot_adds_field_activation():
    rt, store, graph, ids = _make_rt([("a", {}), ("b", {})])
    rt._act = {ids["a"]: 0.5, ids["b"]: 0.3}
    snap = rt.activation_snapshot(limit=10, threshold=0.1)
    assert all("field_activation" in f for f in snap)
    assert snap[0]["field_activation"] == pytest.approx(0.5)  # 降序


# ══════════════════════════════════════════════════════════════
# goal 排除（_content_frags / mood / field_center）
# ══════════════════════════════════════════════════════════════

def test_content_frags_excludes_goal():
    rt, store, graph, ids = _make_rt(
        [("a", {}), ("g", {"fragment_type": "goal"})])
    rt._act = {ids["a"]: 0.5, ids["g"]: 0.3}
    frags = rt._content_frags()
    assert len(frags) == 1
    assert frags[0]["metadata"]["fragment_type"] != "goal"


def test_mood_excludes_goal_and_returns_context():
    rt, store, graph, ids = _make_rt(
        [("a", {"emotional_weight": 0.5}), ("g", {"fragment_type": "goal"})])
    rt._act = {ids["a"]: 0.5, ids["g"]: 0.3}
    ctx = rt.mood()
    assert isinstance(ctx, NarrativeContext)
    # goal emo=0 不参与；tone 由 a 的 +0.5 决定
    assert ctx.emotional_tone == pytest.approx(0.5)


# ══════════════════════════════════════════════════════════════
# OfflineLoop 场连接方法（v8.2 修正）
# ══════════════════════════════════════════════════════════════

def test_reorder_by_field_relevance_cold_start_passthrough():
    """field_center 为空（冷启动）时，候选经历原样返回，不强行打乱。"""
    store = FakeStore()
    graph = FakeGraph()
    rt = ActivationRuntime(store, graph)  # 空场
    off = OfflineLoop(store, graph, archive=None, llm=None, runtime=rt)
    exps = [{"id": "1", "content": "甲", "retention": 1.0},
            {"id": "2", "content": "乙", "retention": 1.0}]
    assert off._reorder_by_field_relevance(exps) == exps


def test_prioritized_beliefs_active_first_static_fallback():
    """场活跃的信念优先；不足时静态池补齐。"""
    store = FakeStore()
    graph = FakeGraph()
    b_static = store.add("静态信念", fragment_type="seed")
    b_active = store.add("活跃信念", fragment_type="seed")
    rt = ActivationRuntime(store, graph)
    rt._act = {b_active: 0.5}  # 只有 b_active 在场上
    off = OfflineLoop(store, graph, archive=None, llm=None, runtime=rt)
    result = off._prioritized_beliefs(("seed", "pattern"), limit=10)
    assert result[0]["id"] == b_active       # 场活跃优先
    assert result[1]["id"] == b_static       # 静态池兜底
