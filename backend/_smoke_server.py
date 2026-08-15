# -*- coding: utf-8 -*-
"""FastAPI 后端烟雾测试：TestClient + mock LLM，不联网不烧 token。

v8：sleep 走 perceive（Encoding Loop，prompt 为"叙事同化"）而非 compress_and_store。
"""
import shutil, sys, traceback
from fastapi.testclient import TestClient
import narrative_field_8 as nf
from narrative_field_8.server import app, _NPCS

client = TestClient(app)
ok = []
def check(name, cond, extra=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  {extra}" if extra else "")); ok.append(cond)

shutil.rmtree("./npc_db", ignore_errors=True)

try:
    r = client.get("/api/templates")
    tpls = r.json()
    check("1 GET /api/templates", r.status_code == 200 and len(tpls) == 3,
          f"got {len(tpls)}")
except Exception:
    traceback.print_exc(); ok.append(False)

# 创建 NPC（dummy key + mock 不触发，因 generate_npc 零 token 派生）
try:
    r = client.post("/api/npc", json={"mode": "new", "template": "老板娘",
                                      "name": "服测NPC", "background": "酒馆老板",
                                      "memories": ["玩家救了我女儿"]})
    d = r.json()
    # 1 条记忆：1背景 + 2信念 + 1记忆 + 3目标 = 7 碎片；6 边
    check("2 POST /api/npc 新建", r.status_code == 200 and d.get("fragment") == 7,
          f"fragment={d.get('fragment')} edge={d.get('edge')}")
except Exception:
    traceback.print_exc(); ok.append(False)

# mock LLM 流式（perceive/stream 内部用 chat_stream + _parse_json）
try:
    entry = _NPCS["服测NPC"]
    # chat_stream 逐字 yield 一段 JSON
    full = '{"attitude":"警惕","emotion":"矛盾","goal":"保护女儿","action":"后退","dialogue":"你来做什么。","inner_conflict":"他救过我又出卖过我"}'
    entry.npc.online.llm.chat_stream = lambda s, u, temperature=0.8: iter([full[:30], full[30:]])
    # sleep 的 LLM 分支也 mock（v8 perceive 用"叙事同化"）
    def mock_sleep(s, u, temperature=0.3):
        if "叙事同化" in s: return {"fragments": [{"content": "玩家今夜又来"}]}
        if "再固化分析器" in s: return {"reconsolidated": False}
        if "叙事重组器" in s: return {"new_fragments": []}
        return {"edges": [{"idx": 0, "relation": "supports", "confidence": 0.85}]}
    entry.npc.offline.llm.chat_json = mock_sleep

    with client.stream("GET", "/api/npc/服测NPC/perceive/stream",
                       params={"scene": "玩家推门走进酒馆"}) as resp:
        assert resp.status_code == 200
        events = []
        buf = ""
        for chunk in resp.iter_text():
            buf += chunk
            while "\n\n" in buf:
                msg, buf = buf.split("\n\n", 1)
                ev = {}
                for ln in msg.split("\n"):
                    if ln.startswith("event: "): ev["event"] = ln[7:]
                    elif ln.startswith("data: "): ev["data"] = ev.get("data","") + ln[6:]
                events.append(ev)
    ev_names = [e.get("event") for e in events]
    check("3 SSE 含 context", "context" in ev_names, str(ev_names))
    check("3 SSE 含 token", "token" in ev_names)
    check("3 SSE 含 done", "done" in ev_names)
    done_ev = next((e for e in events if e.get("event") == "done"), None)
    if done_ev:
        import json
        ddata = json.loads(done_ev["data"])
        check("3 done 含 dialogue", "dialogue" in ddata.get("response", {}))
        check("3 done 含 fragment/edge", "fragment" in ddata and "edge" in ddata)
except Exception:
    traceback.print_exc(); ok.append(False)

# graph 端点
try:
    r = client.get("/api/npc/服测NPC/graph")
    g = r.json()
    check("4 GET /graph", r.status_code == 200 and len(g["nodes"]) == 7,
          f"nodes={len(g['nodes'])}")
except Exception:
    traceback.print_exc(); ok.append(False)

# 自动 sleep：sleep_every 默认 5，临时改 2，连发 2 次 perceive stream
try:
    nf.CONFIG.interaction.auto_sleep_every = 2  # 测试用
    entry.round_count = 0
    evs2 = []
    with client.stream("GET", "/api/npc/服测NPC/perceive/stream",
                       params={"scene": "第二条"}) as resp:
        for chunk in resp.iter_text():
            evs2.append(chunk)
    with client.stream("GET", "/api/npc/服测NPC/perceive/stream",
                       params={"scene": "第三条"}) as resp:
        for chunk in resp.iter_text():
            evs2.append(chunk)
    joined = "".join(evs2)
    check("5 自动 sleep 触发(第2轮)", "sleeping" in joined, "含sleeping事件")
    nf.CONFIG.interaction.auto_sleep_every = 5  # 还原
except Exception:
    traceback.print_exc(); ok.append(False)

# dump / beliefs / sleep 端点
try:
    check("6 GET /dump", client.get("/api/npc/服测NPC/dump").status_code == 200)
    check("6 GET /beliefs", client.get("/api/npc/服测NPC/beliefs").status_code == 200)
    check("6 POST /sleep", client.post("/api/npc/服测NPC/sleep").status_code == 200)
    check("6 GET /status", client.get("/api/npc/服测NPC").status_code == 200)
    check("6 DELETE", client.delete("/api/npc/服测NPC").status_code == 200)
except Exception:
    traceback.print_exc(); ok.append(False)

# ── 存档端点 ──
try:
    # 创建一个 NPC 供存档测试
    client.post("/api/npc", json={"mode":"new","template":"老板娘","name":"存档测",
                                  "background":"测试背景","memories":["玩家救了我女儿"]})
    # 7 GET /api/saves 列出
    r = client.get("/api/saves")
    saves = r.json()
    card = next((c for c in saves if c["name"] == "存档测"), None)
    check("7 GET /saves 列出角色卡", r.status_code == 200 and card is not None,
          f"cards={len(saves)}")
    check("7 profile.json 持久化（template/background）",
          card and card.get("template") == "老板娘" and card.get("background") == "测试背景",
          f"tpl={card.get('template') if card else None}")
    check("7 计数读取（fragment>0）", card and card.get("fragment", -1) > 0,
          f"fragment={card.get('fragment') if card else None}")

    # 8 导出 zip
    r = client.get("/api/saves/存档测/export")
    check("8 GET /export", r.status_code == 200 and r.headers.get("content-type") == "application/zip")
    zip_bytes = r.content

    # 9 删除
    r = client.delete("/api/saves/存档测")
    check("9 DELETE /saves", r.status_code == 200)
    saves2 = client.get("/api/saves").json()
    check("9 删除后不在列表", not any(c["name"] == "存档测" for c in saves2))

    # 10 导入 zip
    import io as _io
    r = client.post("/api/saves/import",
                    files={"file": ("存档测.zip", _io.BytesIO(zip_bytes), "application/zip")})
    check("10 POST /import", r.status_code == 200 and r.json().get("name") == "存档测",
          f"status={r.status_code}")
    saves3 = client.get("/api/saves").json()
    card3 = next((c for c in saves3 if c["name"] == "存档测"), None)
    check("10 导入后重新列出", card3 is not None and card3.get("fragment", -1) > 0,
          f"fragment={card3.get('fragment') if card3 else None}")
    # 清理导入的
    client.delete("/api/saves/存档测")
except Exception:
    traceback.print_exc(); ok.append(False)

shutil.rmtree("./npc_db", ignore_errors=True)
print("\n==== SERVER SMOKE ====", "ALL PASS" if all(ok) and ok else "HAS FAILURE",
      f"({sum(ok)}/{len(ok)})")
sys.exit(0 if all(ok) and ok else 1)
