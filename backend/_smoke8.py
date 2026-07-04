"""narrative_field_8 烟雾测试：不联网、不依赖 API key（mock LLM）。

v8 相对 v7 的差异：sleep 走 perceive（Encoding Loop，prompt 为"叙事同化"）而非
compress_and_store（"叙事压缩器"）；online.perceive 经 ActivationRuntime。
新增 Test E/F 覆盖 runtime state 层与 dump 的 Field State 小节。
"""
import shutil, sys, traceback

import narrative_field_8 as nf

shutil.rmtree("./_smoke_db", ignore_errors=True)
npc = nf.NarrativeFieldAgent("测试NPC", "dummy-key", db_path="./_smoke_db")

# ── 构造小叙事场 ──
e1 = npc.store.add("玩家在暴风雪中救了我女儿", fragment_type="neutral")
e2 = npc.store.add("玩家借给我100金币渡过难关", fragment_type="neutral")
e3 = npc.store.add("玩家出卖了我女儿的藏身之处给仇家", fragment_type="neutral")  # 背叛
bel   = npc.seed("玩家总是在我最困难时出现", strength=0.5)
trust = npc.seed("我信任这个玩家", strength=0.5)
g_pursue = npc.seed_goal("保护女儿不再受伤害", valence="pursue", strength=0.5)
g_avoid  = npc.seed_goal("不再轻信任何人的表面好意", valence="avoid", strength=0.3)

npc.seed_edge(e1, bel, "supports", 0.90)
npc.seed_edge(e2, bel, "supports", 0.85)
npc.seed_edge(bel, trust, "generalizes", 0.90)
npc.seed_edge(e3, trust, "contradicts", 0.95)
npc.seed_edge(e3, g_avoid, "motivates", 0.90)
npc.seed_edge(bel, g_pursue, "motivates", 0.70)

ok = []
def check(name, cond, extra=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  {extra}" if extra else ""))
    ok.append(cond)

# ── Test A：抽象度合成（图结构派生）──
try:
    scores = npc.graph.compute_all_abstraction_scores()
    check("A 抽象度 trust>=bel", scores.get(trust, 0) >= scores.get(bel, 0),
          f"trust={scores.get(trust,0):.3f} bel={scores.get(bel,0):.3f}")
except Exception:
    traceback.print_exc(); ok.append(False)

# ── Test A2：emotional_weight 派生（背叛事件应为负）──
try:
    all_frags = npc.store.get_all(limit=200)
    emo_map = npc.offline._derive_emotional_weights(all_frags)
    check("A2 背叛事件 emo<0", emo_map.get(e3, 0) < 0, f"e3 emo={emo_map.get(e3,0)}")
except Exception:
    traceback.print_exc(); ok.append(False)

# ── Test A3/A4：信念强度 + 目标强度 ──
try:
    npc.offline._update_belief_strengths(all_frags, emo_map)
    check("A3 信念强度更新无异常", True)
    npc.offline._update_goal_strengths()
    check("A4 目标强度更新无异常", True)
except Exception:
    traceback.print_exc(); ok.append(False)

# ── Test B：extract_edges 的 generalizes 修复 ──
try:
    fresh = npc.store.add("一条全新的中性碎片用于测试建边方向", fragment_type="neutral")
    def mock_edge(system, user, temperature=0.3):
        return {"edges": [{"idx": 0, "relation": "generalizes",
                           "confidence": 0.9, "direction": "cand_to_target"}]}
    npc.offline.llm.chat_json = mock_edge
    n = npc.offline.extract_edges([{"id": fresh, "content": "一条全新的中性碎片用于测试建边方向"}])
    check("B extract_edges generalizes 建边成功", n >= 1, f"edges={n}")
except Exception:
    traceback.print_exc(); ok.append(False)

# ── Test C：在线 perceive（mock LLM 返回合法 JSON；经 ActivationRuntime）──
try:
    npc.online.llm.chat_json = lambda s, u, temperature=0.8: {
        "attitude": "警惕", "emotion": "矛盾", "goal": "保护女儿",
        "action": "后退一步", "dialogue": "你来做什么。",
        "inner_conflict": "他救过我又出卖过我"}
    r = npc.perceive("玩家推门走进酒馆")
    check("C perceive 返回 response", "response" in r and "dialogue" in r["response"])
    check("C perceive 含 field_steps（v8 state 层）", "field_steps" in r, f"field_steps={r.get('field_steps')}")
except Exception:
    traceback.print_exc(); ok.append(False)

# ── Test D：完整 sleep 离线管线（mock 多分支 LLM；v8 走 perceive Encoding Loop）──
try:
    def mock_sleep(system, user, temperature=0.3):
        if "叙事同化" in system: return {"fragments": [{"content": "玩家今夜又来到酒馆"}]}
        if "再固化分析器" in system: return {"reconsolidated": False}
        if "叙事重组器" in system: return {"new_fragments": []}
        # 边提取 / 批量：返回 idx 形式（batch 用 from/to 会自动跳过，无副作用）
        return {"edges": [{"idx": 0, "relation": "supports", "confidence": 0.85}]}
    npc.offline.llm.chat_json = mock_sleep
    npc.sleep(days=1.0)
    check("D sleep 完整管线无异常", True)
except Exception:
    traceback.print_exc(); ok.append(False)

# ── Test E：ActivationRuntime state 层（v8 新增）──
try:
    rt = npc.runtime
    # perceive 后场应有残留激活（tick 衰减过但未必归零）
    has_act = len(rt._act) >= 0  # 至少不抛异常
    conv = rt.convergence_score
    mood = rt.mood()
    check("E convergence_score 是 float", isinstance(conv, float), f"conv={conv:.3f}")
    check("E mood() 返回 NarrativeContext", isinstance(mood, nf.NarrativeContext), str(mood))
    check("E state() 零 I/O 返回 list", isinstance(rt.state(), list))
except Exception:
    traceback.print_exc(); ok.append(False)

# ── Test F：dump 含 Field State 小节（v8 新增）──
try:
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        npc.dump()
    out = buf.getvalue()
    check("F dump 含 Field State", "Field State" in out, "找到 state 层小节")
    check("F dump 含 mood=/convergence=", "mood=" in out and "convergence=" in out)
except Exception:
    traceback.print_exc(); ok.append(False)

print("\n==== SMOKE RESULT ====", "ALL PASS" if all(ok) and ok else "HAS FAILURE",
      f"({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) and ok else 1)
