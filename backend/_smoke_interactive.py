# -*- coding: utf-8 -*-
"""narrative_field_8 交互层烟雾测试：不联网、不依赖 API key（mock LLM）。

v8：sleep 走 perceive（Encoding Loop，prompt 为"叙事同化"）而非 compress_and_store。
"""
import shutil
import sys
import traceback

import narrative_field_8 as nf
from narrative_field_8.generator import generate_npc
from narrative_field_8.interactive import build_ui, chat_turn, _new_session

ok = []


def check(name, cond, extra=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  {extra}" if extra else ""))
    ok.append(cond)


shutil.rmtree("./npc_db", ignore_errors=True)

# ── Test 1：生成器（零 token）──
try:
    npc = generate_npc("老板娘", "测试老板娘", background="酒馆老板娘",
                       db_path="./npc_db/smoke", api_key="dummy-key")
    check("1 生成器 Fragment=9", npc.store.count() == 9, f"got {npc.store.count()}")
    check("1 生成器 Edge=8", npc.graph.edge_count() == 8, f"got {npc.graph.edge_count()}")
    beliefs = [f for f in npc.store.get_all()
               if f["metadata"].get("fragment_type") == "seed"
               and not f["content"].startswith("背景：")]
    apex = [b for b in beliefs if "信任" in b["content"] or "敬重" in b["content"] or "伙伴" in b["content"]]
    primary = [b for b in beliefs if b not in apex]
    if apex and primary:
        check("1 顶点信念 abs > 主信念",
              apex[0]["metadata"].get("abstraction_score", 0) > primary[0]["metadata"].get("abstraction_score", 0),
              f"apex={apex[0]['metadata'].get('abstraction_score',0):.3f} "
              f"primary={primary[0]['metadata'].get('abstraction_score',0):.3f}")
    else:
        check("1 信念分层", False, "未找到顶点/主信念")
except Exception:
    traceback.print_exc(); ok.append(False)

# ── Test 2：perceive mock（无 token）──
try:
    npc.online.llm.chat_json = lambda s, u, temperature=0.8: {
        "attitude": "警惕", "emotion": "矛盾", "goal": "保护女儿",
        "action": "后退", "dialogue": "你来做什么。",
        "inner_conflict": "他救过我又出卖过我"}
    result = npc.perceive("玩家推门走进酒馆")
    check("2 perceive 返回 dialogue",
          "dialogue" in result.get("response", {}),
          f"keys={list(result.get('response', {}).keys())}")
    check("2 has_conflict 是 bool", isinstance(result.get("has_conflict"), bool))
except Exception:
    traceback.print_exc(); ok.append(False)

# ── Test 3：UI 构造（无浏览器）──
try:
    import gradio as gr
    demo = build_ui()
    check("3 build_ui 返回 gr.Blocks", isinstance(demo, gr.Blocks))
except Exception:
    traceback.print_exc(); ok.append(False)

# ── Test 4：自动 sleep 计数（mock perceive + mock sleep）──
try:
    npc2 = generate_npc("商人", "测试商人", db_path="./npc_db/smoke2", api_key="dummy-key")
    npc2.online.llm.chat_json = lambda s, u, temperature=0.8: {
        "attitude": "友好", "emotion": "平静", "goal": "扩展商路",
        "action": "招呼", "dialogue": "老朋友，来了。", "inner_conflict": ""}
    # sleep 的 LLM 分支 mock（v8 perceive 用"叙事同化"）
    def mock_sleep(system, user, temperature=0.3):
        if "叙事同化" in system:
            return {"fragments": [{"content": "玩家今夜来谈生意"}]}
        if "再固化分析器" in system:
            return {"reconsolidated": False}
        if "叙事重组器" in system:
            return {"new_fragments": []}
        return {"edges": [{"idx": 0, "relation": "supports", "confidence": 0.85}]}
    npc2.offline.llm.chat_json = mock_sleep

    session = _new_session()
    session["npc"] = npc2
    session["sleep_every"] = 2
    # 收集两次 chat_turn 的所有 yield
    outputs1 = list(chat_turn("玩家走进店铺", session))
    outputs2 = list(chat_turn("玩家谈起北方商路", session))
    # 最后一次 yield 的 chat（outputs[-1] = (msg, session, chat, *side)）
    final_chat = outputs2[-1][2]
    chat_text = "".join(m.get("content", "") for m in final_chat)
    check("4 自动 sleep 触发（第2轮）", "自动睡眠整合" in chat_text, f"chat_tail={chat_text[-40:]}")
except Exception:
    traceback.print_exc(); ok.append(False)

# ── Test 5：恢复 NPC ──
try:
    npc3 = nf.resume_npc("测试老板娘", db_path="./npc_db/smoke", api_key="dummy-key")
    check("5 恢复 NPC 记忆数一致", npc3.store.count() == 9, f"got {npc3.store.count()}")
    npc3.graph._conn.close()
except Exception:
    traceback.print_exc(); ok.append(False)

shutil.rmtree("./npc_db", ignore_errors=True)

print("\n==== INTERACTIVE SMOKE RESULT ====",
      "ALL PASS" if all(ok) and ok else "HAS FAILURE",
      f"({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) and ok else 1)
