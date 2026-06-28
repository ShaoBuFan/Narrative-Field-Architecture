"""
认知图谱可视化：Obsidian 风格的力导向节点图，实时反映 NPC 认知结构。

实现要点（绕过 gradio 6.x 的 innerHTML 不执行 <script> 限制）
  · gr.Blocks(js=...) 在父页面执行加载器：动态 <script src> 加载 vis-network
    （由 gr.set_static_paths 作为静态文件服务），建持久 vis.Network 实例，
    用 MutationObserver 监听 #cogdata 变化做增量更新。
  · 容器 gr.HTML：可见的挂载 div（#coggraph-c）。
  · 数据 gr.HTML：隐藏 <div id="cogdata"> 装 JSON，每轮对话后刷新。
  全程在父页面同源运行，无 iframe 跨域问题。

节点 = 碎片（按 fragment_type 着色，按 importance 定大小，goal 用菱形）
边   = 关系（按 relation 着色，contradicts 虚线，generalizes/motivates/causes/supports 带箭头）
"""

import html
import json

from .agent import NarrativeFieldAgent

# ══════════════════════════════════════════════════════════════
# 样式
# ══════════════════════════════════════════════════════════════

NODE_COLORS: dict[str, str] = {
    "seed":          "#4a90d9",   # 蓝 —— 种子信念
    "pattern":       "#9b59b6",   # 紫 —— 归纳信念
    "contradiction": "#e74c3c",   # 红 —— 矛盾
    "tension":       "#e67e22",   # 橙 —— 张力
    "goal":          "#27ae60",   # 绿 —— 目标
    "neutral":       "#95a5a6",   # 灰 —— 中性事件
}

EDGE_COLORS: dict[str, str] = {
    "supports":     "#2ecc71",
    "causes":       "#3498db",
    "contradicts":  "#e74c3c",
    "generalizes":  "#7f8c8d",
    "motivates":    "#9b59b6",
}

_TYPE_LABEL = {
    "seed": "◇种子", "pattern": "◆归纳", "contradiction": "⚡矛盾",
    "tension": "〰张力", "goal": "◎目标", "neutral": "·事件",
}


# ══════════════════════════════════════════════════════════════
# 图谱数据
# ══════════════════════════════════════════════════════════════

def _tooltip(f: dict) -> str:
    m = f["metadata"]
    ft = m.get("fragment_type", "neutral")
    lines = [f"<b>{_TYPE_LABEL.get(ft, ft)}</b> &nbsp; {f['content']}"]
    stats = (f"abs={m.get('abstraction_score', 0):.2f} "
             f"imp={m.get('importance', 0):.2f} "
             f"emo={m.get('emotional_weight', 0):+.2f}")
    if ft in ("seed", "pattern", "goal"):
        stats += f" str={m.get('strength', 0):.2f}"
    if ft == "goal":
        stats += f" ({m.get('valence', 'pursue')})"
    lines.append(stats)
    return "<br>".join(lines)


def build_graph_data(npc: NarrativeFieldAgent) -> dict:
    """从 store + graph 构建图谱 JSON：{nodes, edges}。排除已归档（遗忘）碎片。"""
    frags = npc.store.get_all(active_only=True)
    node_ids = {f["id"] for f in frags}

    nodes = []
    for f in frags:
        m = f["metadata"]
        ft = m.get("fragment_type", "neutral")
        content = f["content"]
        imp = max(0.0, min(1.0, float(m.get("importance", 0.5))))
        nodes.append({
            "id": f["id"],
            "label": content[:10] + ("…" if len(content) > 10 else ""),
            "title": _tooltip(f),
            "shape": "diamond" if ft == "goal" else "dot",
            "color": NODE_COLORS.get(ft, "#95a5a6"),
            "value": 6 + 20 * imp,           # 大小由重要度驱动
            "borderWidth": 2,
        })

    edges = []
    for e in npc.graph.all_edges():
        src, tgt, rel, w = e["src"], e["tgt"], e["rel"], e["w"]
        if src not in node_ids or tgt not in node_ids:
            continue  # 跳过指向已归档碎片的边
        edges.append({
            "id": f"{src}|{tgt}|{rel}",
            "from": src,
            "to": tgt,
            "color": {"color": EDGE_COLORS.get(rel, "#bdc3c7"), "opacity": 0.85},
            "width": 1.0 + 2.5 * min(1.0, w / 3.0),
            "arrows": "to" if rel in ("generalizes", "motivates", "causes", "supports") else "",
            "dashes": rel == "contradicts",
            "title": f"{rel}  w={w:.2f}",
        })

    return {"nodes": nodes, "edges": edges}


# ══════════════════════════════════════════════════════════════
# 父页面加载器与容器（vis 库由 gr.set_static_paths 作为静态文件服务）
# ══════════════════════════════════════════════════════════════

# vis-network 静态文件路径（由 gr.set_static_paths 服务，浏览器经 /file= 访问）
VIS_STATIC_REL = "backend/narrative_field_7/static/vis-network.min.js"

# 容器 HTML：可见挂载点 + 图例。不含 <script>（gradio innerHTML 不执行），
# 脚本由 gr.Blocks(js=LOADER_JS) 在父页面加载时注入。
GRAPH_CONTAINER_HTML = (
    '<div id="coggraph-c" '
    'style="width:100%;height:580px;border:1px solid #ddd;border-radius:8px;'
    'background:#fafafa"></div>'
    '<div style="font-size:11px;color:#888;margin-top:4px">'
    '◇种子 ◆归纳 ⚡矛盾 〰张力 ◎目标 ·事件 &nbsp;|&nbsp; '
    '拖拽/滚轮缩放，悬停查看详情</div>'
)

# 父页面加载器：在父页面（同源）加载 vis 库、建持久 Network、监听 #cogdata 变化。
# 通过 gr.Blocks(js=...) 注入，由 gradio 在页面加载时执行。
LOADER_JS = """
() => {
  const VIS_URL = "/gradio_api/file=backend/narrative_field_7/static/vis-network.min.js";
  function initVis() {
    if (window.__coggraph_init) return;
    window.__coggraph_init = true;
    const nodes = new vis.DataSet([]);
    const edges = new vis.DataSet([]);
    const options = {
      physics: {enabled: true, solver: "barnesHut",
        barnesHut: {gravitationalConstant: -8000, springLength: 110, springConstant: 0.04},
        stabilization: {iterations: 160, fit: true}, timestep: 0.5},
      nodes: {font: {size: 12, face: "sans-serif", color: "#333"}, scaling: {min: 8, max: 30}},
      edges: {smooth: {type: "continuous"}, color: {inherit: false}, font: {size: 9, color: "#888"}},
      interaction: {hover: true, tooltipDelay: 120, zoomView: true, dragView: true}
    };
    const mount = document.getElementById("coggraph-c");
    if (!mount) return;
    window.__coggraph_net = new vis.Network(mount, {nodes: nodes, edges: edges}, options);
    window.__coggraph_nodes = nodes;
    window.__coggraph_edges = edges;
    // 加载成功标记（便于确认 vis 已就绪）
    if (!document.getElementById("coggraph-ready")) {
      const tag = document.createElement("div");
      tag.id = "coggraph-ready";
      tag.style.cssText = "font-size:11px;color:#27ae60;padding:2px 0";
      tag.textContent = "✓ 认知图谱就绪";
      mount.parentNode.insertBefore(tag, mount.nextSibling);
    }
    // MutationObserver 监听 #cogdata 内容变化，增量更新
    function applyData() {
      const el = document.getElementById("cogdata");
      if (!el) return;
      const t = el.textContent;
      if (!t || t === window.__coggraph_last) return;
      window.__coggraph_last = t;
      try {
        const d = JSON.parse(t);
        const nn = new Set(d.nodes.map(n => n.id));
        const ee = new Set(d.edges.map(e => e.id));
        nodes.get().forEach(n => { if (!nn.has(n.id)) nodes.remove(n.id); });
        edges.get().forEach(e => { if (!ee.has(e.id)) edges.remove(e.id); });
        nodes.update(d.nodes); edges.update(d.edges);
      } catch (e) {}
    }
    window.__coggraph_apply = applyData;
    applyData();
    const obs = new MutationObserver(() => applyData());
    const target = document.getElementById("cogdata");
    if (target) obs.observe(target, {childList: true, characterData: true, subtree: true});
    // 兜底轮询（MutationObserver 偶有遗漏）
    setInterval(applyData, 600);
  }
  function loadVis() {
    if (window.vis) { initVis(); return; }
    const s = document.createElement("script");
    s.src = VIS_URL;
    s.onload = initVis;
    s.onerror = () => { const m = document.getElementById("coggraph-c");
      if (m) m.innerHTML = '<p style="color:red;padding:12px">vis-network 库加载失败：' + VIS_URL + '</p>'; };
    document.head.appendChild(s);
  }
  // DOM 可能尚未就绪，延迟到下一帧
  setTimeout(loadVis, 50);
  // gradio 异步渲染容器，重试几次
  let tries = 0;
  const wait = setInterval(() => {
    if (document.getElementById("coggraph-c") && window.vis) { initVis(); clearInterval(wait); }
    else if (++tries > 40) clearInterval(wait);
  }, 200);
}
"""


def graph_data_html(data: dict) -> str:
    """数据载体：隐藏 div 装 JSON，供父页面监听读取。每轮对话后更新。"""
    payload = html.escape(json.dumps(data, ensure_ascii=False), quote=True)
    return '<div id="cogdata" style="display:none">' + payload + '</div>'


def empty_graph_data() -> dict:
    return {"nodes": [], "edges": []}
