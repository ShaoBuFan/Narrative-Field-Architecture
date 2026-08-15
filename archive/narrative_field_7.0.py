"""Narrative Field 7.0 —— 启动入口（实现见 narrative_field_7 包）。"""
import json
import os
import shutil

from narrative_field_7 import NarrativeFieldAgent

if __name__ == "__main__":

    # API key 解析见 DeepSeekLLM：环境变量 DEEPSEEK_API_KEY/OPENAI_API_KEY 或 settings.json
    shutil.rmtree("./demo_ng_db", ignore_errors=True)
    npc = NarrativeFieldAgent("老板娘", db_path="./demo_ng_db")

    def show(r: dict):
        print(f"  context={r.get('context','')} "
              f" conflict={r['has_conflict']} reinforced={r['reinforced_conflicts']}")
        print(f"  top: {r['top_activated']}")
        print(json.dumps(r["response"], ensure_ascii=False, indent=2))

    # ═══ 阶段 1：信任建立 ═══
    print("═══ 阶段1 信任建立 ═══")
    f1      = npc.seed("玩家在暴风雪中救了我女儿", strength=0.5)
    f2      = npc.seed("玩家借给我100金币渡过难关", strength=0.5)
    f3      = npc.seed("玩家帮我赶走了骚扰我的醉汉", strength=0.5)
    f_belief = npc.seed("玩家总是在我最困难时出现", strength=0.5)
    f_trust  = npc.seed("我信任这个玩家", strength=0.5)
    npc.seed_edge(f1,      f_belief, "supports",   0.90)
    npc.seed_edge(f2,      f_belief, "supports",   0.85)
    npc.seed_edge(f3,      f_belief, "supports",   0.80)
    npc.seed_edge(f_belief, f_trust, "generalizes", 0.90)
    npc.seed_edge(f1,      f_trust, "generalizes",  0.80)

    # 目标初始化
    g_protect = npc.seed_goal("保护女儿不再受到伤害",       valence="pursue", strength=0.55)
    g_dignity = npc.seed_goal("守护酒馆和自身尊严",         valence="pursue", strength=0.50)
    g_guard   = npc.seed_goal("不再轻信任何人的表面好意",   valence="avoid",  strength=0.25)
    npc.seed_edge(f1,      g_protect, "motivates", 0.90)
    npc.seed_edge(f_trust, g_protect, "motivates", 0.70)
    npc.seed_edge(f3,      g_dignity, "motivates", 0.80)
    npc.seed_edge(f_belief, g_dignity, "motivates", 0.70)

    print("\n── 感知：玩家走进酒馆 ──")
    show(npc.perceive("玩家走进酒馆，微笑着向我打招呼"))
    npc.sleep()

    # ═══ 阶段 2：小摩擦 ═══
    print("\n═══ 阶段2 小摩擦 ═══")
    npc.store.add("玩家喝醉后对我大声呵斥")
    npc.store.add("玩家忘记归还借我的钱，装作没这回事")
    npc.sleep()
    print("\n── 感知：玩家又来喝酒 ──")
    show(npc.perceive("玩家大咧咧走进酒馆，拍着桌子要酒"))

    # ═══ 阶段 3：修复 ═══
    print("\n═══ 阶段3 修复 ═══")
    npc.store.add("玩家第二天专程来道歉，还多还了利息")
    npc.store.add("玩家帮我修好了漏雨的屋顶")
    npc.sleep()
    print("\n── 感知：玩家温和地来帮忙 ──")
    show(npc.perceive("玩家提着工具箱走进酒馆，说要帮我修屋顶"))

    # ═══ 阶段 4：重大背叛 ═══
    print("\n═══ 阶段4 重大背叛 ═══")
    b1 = npc.store.add("玩家出卖了我女儿的藏身之处给仇家")
    b2 = npc.store.add("玩家拒绝还钱并威胁举报我私藏违禁品")
    b3 = npc.store.add("玩家当众羞辱我，说我是个不值钱的女人")
    npc.seed_edge(b1, f_trust,  "contradicts", 0.95)
    npc.seed_edge(b2, f_trust,  "contradicts", 0.90)
    npc.seed_edge(b3, f_trust,  "contradicts", 0.85)
    npc.seed_edge(b1, f_belief, "contradicts", 0.90)
    npc.seed_edge(b1, g_protect, "motivates",  0.95)
    npc.seed_edge(b1, g_guard,   "motivates",  0.90)
    npc.seed_edge(b2, g_guard,   "motivates",  0.85)
    npc.seed_edge(b3, g_dignity, "motivates",  0.80)
    npc.sleep()
    print("\n── 感知：背叛后玩家竟又出现 ──")
    show(npc.perceive("玩家推开酒馆大门，像往常一样走向吧台"))

    # ═══ 阶段 5：部分弥补 ═══
    print("\n═══ 阶段5 部分弥补 ═══")
    npc.store.add("玩家偷偷帮我女儿逃出了仇家追杀")
    npc.store.add("玩家托人送来一袋金币和一封没有署名的信")
    npc.seed_edge(npc.store.add("玩家又救了我女儿一次"), f_trust, "supports", 0.9)
    npc.sleep()
    print("\n── 感知：得知玩家暗中救人 ──")
    show(npc.perceive("我听说女儿是被一个蒙面人救走的，那身影很像他"))

    # ═══ 阶段 6：最终对峙 ═══
    print("\n═══ 阶段6 最终对峙 ═══")
    npc.sleep()
    print("\n── 感知：玩家要求了断 ──")
    show(npc.perceive("玩家径直走到我面前，低声说：我们之间的事，今天得说清楚"))

    npc.dump()