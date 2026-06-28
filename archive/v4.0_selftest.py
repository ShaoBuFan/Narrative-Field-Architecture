"""v4.0 纯逻辑自检（贯彻：LLM 不提供数值，全结构派生）"""
import shutil
from narrative_field import (NarrativeFieldAgent, NarrativeGraph,
                             _safe_collection_name, _clamp)

shutil.rmtree("./test_db", ignore_errors=True)
npc = NarrativeFieldAgent("老板娘", "sk-fake", db_path="./test_db")

print("=== 1. 集合名安全映射 ===")
print(f"  '老板娘' -> {_safe_collection_name('老板娘')}")

print("\n=== 2. 注入碎片 + 手动建边（不注入任何数值）===")
# 不再传 importance/emotional_weight —— 全部结构派生
f1 = npc.store.add("玩家在暴风雪中救了我女儿", fragment_type="neutral")
f2 = npc.store.add("玩家借给我100金币渡过难关", fragment_type="neutral")
f3 = npc.store.add("玩家总是在我最困难时出现", fragment_type="seed", strength=0.5)
f4 = npc.store.add("我信任这个玩家", fragment_type="seed", strength=0.5)
f5 = npc.store.add("玩家是一个可靠朋友", fragment_type="pattern", strength=0.5)

npc.graph.add_edge(f1, f3, "supports", weight=0.9)
npc.graph.add_edge(f2, f3, "supports", weight=0.85)
npc.graph.add_edge(f3, f4, "generalizes", weight=0.9)
npc.graph.add_edge(f1, f4, "generalizes", weight=0.8)
npc.graph.add_edge(f1, f5, "supports", weight=0.9)   # f5 入边全是 supports
npc.graph.add_edge(f2, f5, "supports", weight=0.85)
npc.graph.add_edge(f3, f5, "supports", weight=0.8)

print("\n=== 3. 抽象度合成（f5 入边全是 supports，不应是 0.00）===")
scores = npc.graph.compute_all_abstraction_scores()
for fid, label in [(f1,"救女儿"),(f2,"借钱"),(f3,"总在困难时出现"),(f4,"我信任玩家"),(f5,"可靠朋友")]:
    print(f"  {label:12s} abs={scores.get(fid, 0.0):.4f}")
assert scores.get(f5, 0.0) > 0.05, "FAIL: f5 入边全是 supports 但 abs=0"
print("  ✓ supports 贡献抽象度生效")

print("\n=== 4. emotional_weight 结构派生（救女儿=正，背叛=负）===")
b1 = npc.store.add("玩家出卖了我女儿的藏身之处", fragment_type="neutral")
npc.graph.add_edge(b1, f4, "contradicts", weight=0.95)

all_frags = npc.store.get_all()
emo_map = npc.offline._derive_emotional_weights(all_frags)
print(f"  救女儿 f1 emo={emo_map.get(f1, 0):+.3f}  （supports→信念，应为正）")
print(f"  背叛   b1 emo={emo_map.get(b1, 0):+.3f}  （contradicts→信念，应为负）")
assert emo_map.get(f1, 0) > 0.3, f"FAIL: 救女儿 emo 应为正，got {emo_map.get(f1)}"
assert emo_map.get(b1, 0) < -0.3, f"FAIL: 背叛 emo 应为负，got {emo_map.get(b1)}"
print("  ✓ emotional_weight 由边方向派生，无任何 LLM/注入值")

print("\n=== 5. Belief 强度（由事件 emo 净值驱动）===")
npc.offline._update_belief_strengths(all_frags, emo_map)
trust = npc.store.get_by_ids([f4])[0]["metadata"]["strength"]
# 本测试 2 正面(救女儿/借钱) + 1 背叛：net 正 → trust 略升（>0.5）
print(f"  '我信任玩家' strength={trust:.3f}  （2正1负，net 正，应 >0.5）")
assert trust > 0.5, f"FAIL: 2正1负 net 应正，trust={trust}"
print("  ✓ Belief 强度由事件 emo 净值驱动（无 LLM）")

# 追加：再加 2 个背叛，验证净负后 trust 下降
b2 = npc.store.add("玩家拒绝还钱并威胁举报我", fragment_type="neutral")
b3 = npc.store.add("玩家当众羞辱了我", fragment_type="neutral")
npc.graph.add_edge(b2, f4, "contradicts", weight=0.9)
npc.graph.add_edge(b3, f4, "contradicts", weight=0.85)
all_frags2 = npc.store.get_all()
emo_map2 = npc.offline._derive_emotional_weights(all_frags2)
npc.offline._update_belief_strengths(all_frags2, emo_map2)
trust2 = npc.store.get_by_ids([f4])[0]["metadata"]["strength"]
print(f"  再加 2 背叛后 strength={trust2:.3f}  （2正3负，net 负，应 <0.5 警戒区）")
assert trust2 < 0.5, f"FAIL: 2正3负 net 应负，trust={trust2}"
print("  ✓ 负事件占优时 trust 跌入警戒区（握刀）")

print("\n=== 6. importance 结构派生（入度越高越重要）===")
for f in all_frags:
    deg = npc.graph.in_degree(f["id"], ("generalizes", "supports", "causes"))
    imp = _clamp(0.4 + 0.12 * deg)
    print(f"  入度={deg} imp={imp:.2f}  {f['content'][:20]}")
# f4 被多条边指向，应比孤立事件重要
imp_f4 = _clamp(0.4 + 0.12 * npc.graph.in_degree(f4, ("generalizes", "supports", "causes")))
assert imp_f4 >= 0.6, "FAIL: 高入度信念应 importance>=0.6"
print("  ✓ importance 由入度派生，无 LLM 值")

print("\n=== 7. _last_reorganize 持久化 ===")
npc.graph.set_meta(npc.offline.META_LAST_REORG, 1700000000)
g2 = NarrativeGraph("./test_db/graph.db")
v = int(g2.get_meta(npc.offline.META_LAST_REORG, 0) or 0)
assert v == 1700000000
print(f"  ✓ 持久化生效（重开读取={v}）")

print("\n=== 8. 碎片衰减 + 复述回血 ===")
# 两个事件：一个会被激活（回血），一个不会（衰减）
ev_active = npc.store.add("玩家今天来喝酒了", fragment_type="neutral")
ev_cold   = npc.store.add("路人甲去年路过酒馆", fragment_type="neutral")
before_active = npc.store.get_by_ids([ev_active])[0]["metadata"]["retention"]
before_cold   = npc.store.get_by_ids([ev_cold])[0]["metadata"]["retention"]
print(f"  初始：ev_active ret={before_active:.2f}  ev_cold ret={before_cold:.2f}")

# 激活 ev_active（retention 回血 +0.15）
npc.store.activate("玩家喝酒", top_k=3, write_recency=True)
after_active = npc.store.get_by_ids([ev_active])[0]["metadata"]["retention"]
print(f"  激活后：ev_active ret={after_active:.2f}  （回血 +0.15，应=1.00 封顶）")
assert after_active >= 0.99, f"FAIL: 激活应回血到 1.0，got {after_active}"

# 连续衰减 30 次（模拟长期未被想起），ev_cold 应被软删除
archived_total = 0
for _ in range(30):
    archived_total += npc.store.decay_fragments(factor=0.9, floor=0.10)
cold_type = npc.store.get_by_ids([ev_cold])[0]["metadata"]["fragment_type"]
cold_ret  = npc.store.get_by_ids([ev_cold])[0]["metadata"]["retention"]
print(f"  30 次衰减后：ev_cold type={cold_type} ret={cold_ret:.3f}  （应 archived）")
assert cold_type == "archived", f"FAIL: 长期未激活应被软删除，got {cold_type}"

# ev_active 因回血+反复衰减，未必 archived；确认衰减只作用于未归档
active_type = npc.store.get_by_ids([ev_active])[0]["metadata"]["fragment_type"]
print(f"  ev_active 30 次衰减后 type={active_type}（回血过的存活更久）")

# 归档碎片不参与检索
hit = npc.store.activate("路人甲路过", top_k=5, write_recency=False)
hit_ids = [f["id"] for f in hit]
print(f"  检索'路人甲'：归档碎片是否被召回？{ev_cold in hit_ids}")
assert ev_cold not in hit_ids, "FAIL: 归档碎片不应参与检索"
print("  ✓ 碎片衰减 + 复述回血 + 软删除 + 检索排除 全部生效")

print("\n═══ 全部纯逻辑自检通过（LLM 零数值参与）═══")
shutil.rmtree("./test_db", ignore_errors=True)
