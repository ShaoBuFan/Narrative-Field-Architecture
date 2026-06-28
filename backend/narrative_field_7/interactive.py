"""
Gradio 交互界面：模板生成/恢复 NPC + 聊天驱动感知 + 按轮数自动睡眠整合 + 认知图谱。

布局
────
左列：创建/恢复面板（模式 / 模板 / 名字 / 背景 / 记忆 / 目标 / db_path / 创建按钮 / 状态）
右列 Tabs：
  · 对话    —— Chatbot + 输入框 + 认知状态侧栏（情感基调 / 冲突 / 激活记忆 / 信念强度）
  · 认知图谱 —— Obsidian 风格力导向节点图（节点=碎片，边=关系），每轮实时刷新

会话状态用 gr.State 持普通 dict，agent 本地按引用持有（仅支持 share=False 本地运行）。
回调串行化（queue default_concurrency_limit=1）保护 SQLite 单线程写入。
"""

import contextlib
import io
import warnings

# 过滤 gradio/starlette 版本兼容告警（HTTP_422 改名），无功能影响
warnings.filterwarnings("ignore", category=DeprecationWarning, module="starlette.*")
warnings.filterwarnings("ignore", message=".*HTTP_422_UNPROCESSABLE_ENTITY.*")

import gradio as gr

from .config import CONFIG
from .generator import TEMPLATES, generate_npc, resume_npc, _parse_goals
from .utils import _safe_chroma_name
from .agent import NarrativeFieldAgent
from . import coggraph


# ══════════════════════════════════════════════════════════════
# 会话状态
# ══════════════════════════════════════════════════════════════

def _new_session() -> dict:
    return {
        "npc": None,
        "round_count": 0,
        "npc_name": "",
        "sleep_every": CONFIG.interaction.auto_sleep_every,
        "_chat": [],
        "_side": ["", "", "", ""],
    }


def _close_npc(npc: NarrativeFieldAgent | None) -> None:
    """关闭旧 NPC 的 SQLite 连接，防文件句柄泄漏。"""
    if npc is None:
        return
    try:
        npc.graph._conn.close()
    except Exception:
        pass


def _graph_for(npc: NarrativeFieldAgent | None) -> str:
    """当前图谱数据 HTML（无 NPC 时返回空图）。无 LLM，每次 yield 廉价重算。"""
    if npc is None:
        return coggraph.graph_data_html(coggraph.empty_graph_data())
    return coggraph.graph_data_html(coggraph.build_graph_data(npc))


# ══════════════════════════════════════════════════════════════
# 侧栏渲染
# ══════════════════════════════════════════════════════════════

def _render_sidepanel(npc: NarrativeFieldAgent, result: dict) -> list[str]:
    """把 perceive 返回 + store 读取映射成侧栏 4 段 Markdown。无 LLM。"""
    resp = result.get("response", {})
    resp = resp if isinstance(resp, dict) else {}

    # 情感基调
    tone = result.get("context", "")
    emo = resp.get("emotion", "")
    tone_md = f"**情感基调**：{tone}" + (f"\n情绪：{emo}" if emo else "")

    # 冲突芯片
    if result.get("has_conflict"):
        conflict_md = f"⚡ **叙事冲突**（强化 {result.get('reinforced_conflicts', 0)} 处）"
    else:
        conflict_md = "无冲突"

    # 激活记忆
    tops = result.get("top_activated", [])
    if tops:
        act_lines = "\n".join(f"- {t['c']} _(att {t['att']})_" for t in tops)
    else:
        act_lines = "（无）"
    activated_md = f"**激活记忆**：\n{act_lines}"

    # 信念强度（额外读 store，无 LLM）
    beliefs = npc.store.get_by_type(["seed", "pattern"], limit=20)
    if beliefs:
        blines = "\n".join(
            f"- {b['content'][:24]} str={b['metadata'].get('strength', 0.5):.2f}"
            for b in beliefs)
    else:
        blines = "（无）"
    beliefs_md = f"**信念强度**：\n{blines}"

    return [tone_md, conflict_md, activated_md, beliefs_md]


# ══════════════════════════════════════════════════════════════
# 回调
# ══════════════════════════════════════════════════════════════

def create_or_resume(mode, template, name, background, memories_txt,
                     goals_txt, db_path, session):
    """创建或恢复 NPC。generator：先 yield '加载中' 避免 UI 冻结（模型加载约 10-30s）。"""
    if not name or not name.strip():
        yield session, "_请填写 NPC 名字_", [], "", "", "", "", _graph_for(None)
        return

    yield (session, f"_正在加载模型与{'创建' if mode == '新建 NPC' else '恢复'}…"
           f"（首次约 10-30s）_", [], "", "", "", "", _graph_for(None))

    try:
        if mode == "新建 NPC":
            mems = [ln for ln in (memories_txt or "").splitlines() if ln.strip()] or None
            goals = _parse_goals(goals_txt)
            npc = generate_npc(template, name.strip(), background.strip(),
                               memories=mems, goals=goals,
                               db_path=db_path.strip() or None)
            tpl_label = template
        else:  # 恢复
            path = db_path.strip() or None
            npc = resume_npc(name.strip(), db_path=path)
            tpl_label = "（恢复，模板未知）"
            if npc.store.count() == 0:
                yield (session, f"_⚠️ 未找到名字「{name.strip()}」的记忆，"
                       f"可能是新 NPC。请确认名字与创建时完全一致。_",
                       [], "", "", "", "", _graph_for(npc))
                return

        # 替换前关闭旧 NPC
        _close_npc(session.get("npc"))
        new_session = _new_session()
        new_session["npc"] = npc
        new_session["npc_name"] = npc.npc_name
        new_session["sleep_every"] = CONFIG.interaction.auto_sleep_every

        greet = (f"已{'创建' if mode == '新建 NPC' else '恢复'} NPC **{npc.npc_name}**"
                 f"（{tpl_label}）。Fragment={npc.store.count()} "
                 f"Edge={npc.graph.edge_count()}。输入玩家行动开始对话。")
        yield new_session, greet, [], "", "", "", "", _graph_for(npc)
    except Exception as e:
        yield session, f"_创建失败：{e}_", [], "", "", "", "", _graph_for(None)


def chat_turn(text, session):
    """一轮对话：命令处理 / perceive / 侧栏更新 / 图谱刷新 / 自动 sleep。generator。"""
    npc = session.get("npc")
    chat = session.get("_chat", [])
    side = session.get("_side", ["", "", "", ""])

    if npc is None:
        yield text, session, [], "", "", "", "", _graph_for(None)
        return

    user_input = (text or "").strip()
    if not user_input:
        yield "", session, chat, *side, _graph_for(npc)
        return

    # ── 命令 ──
    if user_input == "/sleep":
        chat = chat + [{"role": "user", "content": "/sleep"}]
        chat = chat + [{"role": "assistant", "content": "_（NPC 进入睡眠整合…）_"}]
        yield "", session, chat, *side, _graph_for(npc)
        npc.sleep(days=1.0)
        session["round_count"] = 0
        chat = chat + [{"role": "assistant",
                        "content": f"_已手动睡眠整合。Fragment={npc.store.count()} "
                                   f"Edge={npc.graph.edge_count()}_"}]
        session["_chat"] = chat
        yield "", session, chat, *side, _graph_for(npc)
        return

    if user_input == "/dump":
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            npc.dump()
        chat = chat + [{"role": "user", "content": "/dump"}]
        chat = chat + [{"role": "assistant", "content": f"```\n{buf.getvalue()}\n```"}]
        session["_chat"] = chat
        yield "", session, chat, *side, _graph_for(npc)
        return

    # ── 正常 perceive ──
    chat = chat + [{"role": "user", "content": user_input}]
    yield "", session, chat, *side, _graph_for(npc)  # 即时回显用户输入

    result = npc.perceive(user_input)
    resp = result.get("response", {})
    resp = resp if isinstance(resp, dict) else {}

    if "error" in resp:
        assistant_msg = f"_⚠️ LLM 错误：{resp['error']}_"
    else:
        dialogue = resp.get("dialogue", "")
        inner = resp.get("inner_conflict", "")
        assistant_msg = f"**{npc.npc_name}**：{dialogue}"
        if inner:
            assistant_msg += (f"\n\n<span style='color:#888;font-size:0.9em'>"
                              f"💭 内心独白：{inner}</span>")
    chat = chat + [{"role": "assistant", "content": assistant_msg}]
    side = _render_sidepanel(npc, result)

    # 轮次 → 自动睡眠
    session["round_count"] = session.get("round_count", 0) + 1
    if session["round_count"] >= session["sleep_every"]:
        chat = chat + [{"role": "assistant",
                        "content": f"_（第 {session['round_count']} 轮，自动睡眠整合中…）_"}]
        yield "", session, chat, *side, _graph_for(npc)
        npc.sleep(days=1.0)
        session["round_count"] = 0
        chat[-1] = {"role": "assistant",
                    "content": f"_已自动睡眠整合（每 {session['sleep_every']} 轮触发一次）。"
                               f"Fragment={npc.store.count()} Edge={npc.graph.edge_count()}_"}

    session["_chat"] = chat
    session["_side"] = side
    yield "", session, chat, *side, _graph_for(npc)


# ══════════════════════════════════════════════════════════════
# UI 构建
# ══════════════════════════════════════════════════════════════

def build_ui() -> gr.Blocks:
    # vis-network 作为静态文件由 gradio 服务（浏览器经 /file= 加载）
    gr.set_static_paths(paths=["backend/narrative_field_7/static"])
    with gr.Blocks(title="AiNPC 叙事场", js=coggraph.LOADER_JS) as demo:
        gr.Markdown("# AiNPC — 叙事场交互\n"
                    "模板生成 NPC，聊天驱动感知，按轮次自动睡眠整合。"
                    "命令：`/sleep` 手动整合，`/dump` 查看叙事场全貌。")
        session = gr.State(_new_session())

        with gr.Row():
            # ── 左：创建/恢复面板 ──
            with gr.Column(scale=1):
                mode = gr.Radio(["新建 NPC", "恢复已有 NPC"], value="新建 NPC", label="模式")
                template = gr.Dropdown(list(TEMPLATES.keys()),
                                       value=CONFIG.interaction.default_template,
                                       label="角色模板")
                name = gr.Textbox(label="NPC 名字（恢复时必须与原创建完全一致）")
                background = gr.Textbox(label="背景（一句话，可选）", lines=2)
                memories = gr.Textbox(label="初始记忆（每行一条，2-3 条；留空用模板默认）",
                                      lines=4,
                                      placeholder="玩家在暴风雪中救了我女儿\n玩家借给我100金币渡过难关")
                goals = gr.Textbox(label="目标（每行：内容|pursue或avoid；留空用模板默认）",
                                   lines=3,
                                   placeholder="保护女儿不再受到伤害|pursue\n不再轻信任何人的表面好意|avoid")
                db_path = gr.Textbox(label="数据目录（留空=默认 npc_db/名字）")
                create_btn = gr.Button("创建 / 恢复", variant="primary")
                status = gr.Markdown("_尚未创建 NPC_")

            # ── 右：对话 / 图谱 Tabs ──
            with gr.Column(scale=2):
                with gr.Tabs():
                    with gr.Tab("对话"):
                        chatbot = gr.Chatbot(label="对话", height=440)
                        with gr.Row():
                            msg = gr.Textbox(label="玩家行动/台词",
                                             scale=4,
                                             placeholder="玩家推门走进酒馆，微笑着打招呼")
                            send = gr.Button("发送", scale=1, variant="primary")
                        with gr.Accordion("NPC 认知状态", open=True):
                            with gr.Row():
                                tone_md = gr.Markdown("")
                                conflict_md = gr.Markdown("")
                            activated_md = gr.Markdown("")
                            beliefs_md = gr.Markdown("")

                    with gr.Tab("认知图谱"):
                        # 容器：vis 挂载点（脚本由 Blocks(js=) 在父页面注入）
                        gr.HTML(coggraph.GRAPH_CONTAINER_HTML)
                        # 数据载体：隐藏 div，每轮更新，父页面监听读取
                        graph_data = gr.HTML(_graph_for(None))

        side_outputs = [tone_md, conflict_md, activated_md, beliefs_md]
        create_outputs = [session, status, chatbot, *side_outputs, graph_data]
        chat_outputs = [msg, session, chatbot, *side_outputs, graph_data]

        create_btn.click(
            create_or_resume,
            [mode, template, name, background, memories, goals, db_path, session],
            create_outputs,
        )
        send.click(chat_turn, [msg, session], chat_outputs)
        msg.submit(chat_turn, [msg, session], chat_outputs)
    return demo


def launch(server_name: str = "127.0.0.1", share: bool = False,
           inbrowser: bool = True) -> None:
    """启动 Gradio 界面。默认本地（share=False，agent 不可序列化）。"""
    demo = build_ui()
    demo.queue(default_concurrency_limit=1)  # 串行化回调，保护 SQLite
    demo.launch(server_name=server_name, share=share, inbrowser=inbrowser)


if __name__ == "__main__":
    launch()
