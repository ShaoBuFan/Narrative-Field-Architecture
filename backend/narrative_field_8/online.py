"""在线感知循环（v8）：场驱动感知 → LLM → 响应回场。

本模块逐字迁自 archive/narrative_field_v8.2.py 的 OnlineLoop，算法与默认常量不变
（evolve max_steps=4/decay=0.70/energy_floor=0.20、reactivate spoken 强度 0.30、
snapshot limit=14 等）。相对 v8.2 蓝图唯一的新增是 process_stream()——
v8.2 只有非流式 process()，server.py + React 前端依赖 SSE 流
（context|token|sleeping|done|error），故把 process() 拆成 _prepare() + 流式包装，
prompt 文本、reactivate 强度、返回字段与 v8.2 逐字一致。
"""
from typing import Any, Iterator

from .config import GRAPH_EXPAND_THRESHOLD
from .graph import NarrativeGraph
from .llm import DeepSeekLLM
from .store import NarrativeStore
from .runtime import ActivationRuntime

# ══════════════════════════════════════════════════════════════
# 5. OnlineLoop  ──  在线感知循环
# ══════════════════════════════════════════════════════════════

class OnlineLoop:
    """
    在线循环：单次感知输入 → NPC 响应（Thinking Focus）。

    v7.4 统一：不再有自己的 _graph_expand，与 OfflineLoop.perceive 共用
    ActivationRuntime 同一套场动力学。

    v7.5 持久化：runtime 不再每次 process() 内部新建，而是由
    NarrativeFieldAgent 创建唯一一份，注入构造函数，与 OfflineLoop
    共享同一个实例——场在多轮对话之间保持连续，不再每次调用就清零重来。

    v8.0 目标接入场（模块 docstring "① Goal" 一节）：
      · apply_goal_baseline()：evolve 之前给每个 goal 一份结构强度换算的
        背景激活下限——只在这条路径调用，理由见该方法 docstring。
      · _goal_block 不再单独查 store，直接从 process() 已经算好的
        snapshot 里筛 fragment_type=="goal"，读的是"这一刻在场上的目标"
        而不是"数据库里所有 strength>0.3 的目标"，两者在目标较多、
        场景明显只涉及其中一部分时会给出不同结果。
      · LLM 响应中的 dialogue/inner_conflict 生成后以低强度 reactivate
        回场——说出口的话反过来强化相关记忆的当前激活（模块 docstring
        "额外完成"一节），补上此前只有离线路径才有的 LLM→Runtime 回边。

    处理流程：
      ① tick + begin_cycle：被动衰减残留场，清空本轮记账
      ② 注入场：scene 文本激活相关节点（真实回忆，retention 回血）
      ③ 目标基线：goal 碎片获得结构强度换算的背景激活下限
      ④ 场演化：能量驱动停机，场自身 mood 实时自调制（情感轴×语义轴，
         含 motivates 通道——被激活的信念/事件驱动其指向的目标）
      ⑤ 张力提取：本轮检测到的 contradicts 对，在线强化 +0.1
      ⑥ 组装 Prompt：激活快照 + 信念强度 + 活跃目标 + 叙事张力警告
      ⑦ LLM 生成响应，响应内容低强度回场
    """

    def __init__(self, store: NarrativeStore, graph: NarrativeGraph,
                 llm: DeepSeekLLM, npc_name: str, runtime: ActivationRuntime):
        self.store    = store
        self.graph    = graph
        self.llm      = llm
        self.npc_name = npc_name
        self.runtime  = runtime   # 与 OfflineLoop 共享，跨调用持久

    def _prepare(self, scene: str) -> dict:
        """感知前奏（无 LLM）：tick→inject→goal 基线→evolve→张力→快照→组装 prompt。

        process / process_stream 共用，返回 system/user_prompt 与全部认知前奏字段。
        """
        # ① 被动衰减残留场（代表上次交互到现在流逝的时间），清空本轮记账
        self.runtime.tick()
        self.runtime.begin_cycle()

        # ② 注入场（真实回忆：命中碎片 retention 回血）
        self.runtime.inject(scene, strength=1.0, write_recency=True)

        # ③ 目标基线（v8.0）：只在在线路径启用，理由见 apply_goal_baseline docstring
        self.runtime.apply_goal_baseline()

        # ④ 场演化（能量驱动停机；浅上限 4 步，latency 敏感；
        #    场自身 mood 自调制；motivates 通道让被激活内容驱动其目标）
        n_steps = self.runtime.evolve(max_steps=4, decay=0.70,
                                      modulate=True, energy_floor=0.20)

        # ⑤ 张力提取 + 在线强化（本轮检测到的 contradicts 对）
        tension_pairs = self.runtime.tensions()
        n_reinforced  = 0
        for aid, cid in tension_pairs:
            self.graph.add_edge(aid, cid, "contradicts", weight=0.0, reinforce=0.1)
            n_reinforced += 1

        # ⑥ 激活快照 → Prompt 上下文字符串
        snapshot    = self.runtime.activation_snapshot(limit=14, threshold=GRAPH_EXPAND_THRESHOLD)
        injected    = self.runtime.injected_ids
        tension_ids = self.runtime.tension_node_ids()

        def _abs(f: dict) -> float:
            return f["metadata"].get("abstraction_score", 0.0)

        ctx_lines: list[str] = []
        for f in sorted(snapshot, key=_abs):
            if f["metadata"].get("fragment_type") == "goal":
                label = "◎目标"
            elif f["id"] in tension_ids:
                label = "⚡矛盾"
            elif f["id"] in injected:
                label = "语义"
            else:
                label = "↑图推导"
            ctx_lines.append(
                f"[{label}|abs={_abs(f):.2f}|act={f.get('field_activation',0):.2f}] {f['content']}"
            )
        narrative_ctx = "\n".join(ctx_lines) if ctx_lines else "（暂无相关记忆）"

        context       = self.runtime.mood()
        belief_block  = self._belief_summary_block(snapshot)
        goal_block    = self._goal_block(snapshot)
        tension_block = self._tension_block(tension_pairs)

        system = (
            f"你是 {self.npc_name}，一个认知由叙事碎片构成的 NPC。\n"
            "abs 越低越具体（事件），越高越抽象（信念/世界观）。\n"
            "str 是信念/目标强度（0~1），>0.6 倾向坚持，<0.4 倾向动摇。\n"
            "「↑图推导」是更高层信念，「⚡矛盾」与已有叙事冲突，「◎目标」是当前在场的意图。\n"
            f"{belief_block}{goal_block}{tension_block}\n"
            "以 JSON 回答（attitude/emotion/goal/action/dialogue/inner_conflict）。\n"
            "goal 字段须反映当前活跃目标（如有），不得凭空捏造。\n"
            "所有字段值必须用中文自然语言。"
            "dialogue 是 NPC 真正说出口的话，inner_conflict 是内心独白。"
        )
        user_prompt = f"场景：{scene}\n\n叙事碎片：\n{narrative_ctx}"

        injected_active = sorted(
            (f for f in snapshot if f["id"] in injected),
            key=lambda x: x.get("field_activation", 0), reverse=True
        )

        return {
            "system":               system,
            "user_prompt":          user_prompt,
            "context":              str(context),
            "field_steps":          n_steps,
            "seed_count":           len(injected_active),
            "expanded_count":       len(snapshot) - len(injected_active),
            "has_conflict":         bool(tension_pairs),
            "reinforced_conflicts": n_reinforced,
            "top_activated":        [{"c": f["content"][:30],
                                      "att": round(f.get("field_activation", 0), 3)}
                                     for f in injected_active[:3]],
        }

    def _reactivate_spoken(self, response: dict) -> None:
        """⑦ 响应内容低强度回场（v8.0）：说出口的话/内心冲突反过来强化
        相关记忆的当前激活。强度刻意低于 inject 的真实回忆（0.30 vs 1.0）
        ——这是 LLM 生成内容的自我强化，不应该和外部真实刺激同等权重，
        否则场可能被 LLM 自己的输出越推越极端（正反馈失控）。
        """
        spoken = " ".join(
            str(response.get(k, "")) for k in ("dialogue", "inner_conflict")
        ).strip()
        if spoken and "error" not in response:
            self.runtime.reactivate(spoken, strength=0.30)

    def process(self, scene: str) -> dict:
        """非流式感知（Gradio 与测试沿用）。"""
        p = self._prepare(scene)
        try:
            response = self.llm.chat_json(p["system"], p["user_prompt"], temperature=0.8)
        except Exception as e:
            response = {"error": str(e)}
        self._reactivate_spoken(response)
        return {
            "scene":                scene,
            "context":              p["context"],
            "field_steps":          p["field_steps"],
            "seed_count":           p["seed_count"],
            "expanded_count":       p["expanded_count"],
            "has_conflict":         p["has_conflict"],
            "reinforced_conflicts": p["reinforced_conflicts"],
            "top_activated":        p["top_activated"],
            "response":             response,
        }

    def process_stream(self, scene: str) -> Iterator[tuple[str, Any]]:
        """流式感知生成器：yield (event_name, payload)。

        事件序列（与 v7 server.py / 前端 api.ts 契约一致）：
          ("context", {context, seed_count, expanded_count, has_conflict,
                       reinforced_conflicts, top_activated})  —— 认知前奏
          ("token", "<文本块>")                              —— LLM 流式对白片段
          ("done",  {response, field_steps, ...前奏字段})     —— 解析完成的完整结果
          ("error", {"error": str})                          —— 任一阶段异常
        """
        try:
            p = self._prepare(scene)
        except Exception as e:
            yield ("error", {"error": str(e)})
            return

        prelude = {k: p[k] for k in ("context", "seed_count", "expanded_count",
                                     "has_conflict", "reinforced_conflicts", "top_activated")}
        yield ("context", prelude)

        buf: list[str] = []
        try:
            for delta in self.llm.chat_stream(p["system"], p["user_prompt"], temperature=0.8):
                buf.append(delta)
                yield ("token", delta)
        except Exception as e:
            yield ("error", {"error": str(e)})
            return

        raw = "".join(buf)
        try:
            response = self.llm._parse_json(raw)
        except Exception:
            # JSON 解析失败：把原文兜底为 dialogue，不丢失 LLM 输出
            response = {"dialogue": self.llm._strip_fences(raw) or "（无回应）",
                        "inner_conflict": "", "attitude": "", "emotion": "",
                        "goal": "", "action": ""}

        self._reactivate_spoken(response)
        yield ("done", {"response": response, "field_steps": p["field_steps"], **prelude})

    def _belief_summary_block(self, frags: list[dict]) -> str:
        lines = [
            f"  [{f['content'][:24]}] str={f['metadata'].get('strength', 0.5):.2f}"
            for f in frags
            if f["metadata"].get("fragment_type") in ("seed", "pattern")
        ]
        if not lines:
            return ""
        return "\n当前相关信念强度：\n" + "\n".join(lines) + "\n"

    def _goal_block(self, frags: list[dict]) -> str:
        """
        v8.0：不再单独查 store.get_by_type(["goal"])，直接从调用方传入的
        activation_snapshot 里筛。呈现的是"这一刻在场上的目标"，
        取代旧版"数据库里所有 strength>0.3 的目标"——场景明显只涉及
        部分目标时，两者会给出不同（且新版更贴合当前语境）的结果。
        """
        active = sorted(
            [g for g in frags if g["metadata"].get("fragment_type") == "goal"],
            key=lambda x: x.get("field_activation", 0), reverse=True
        )
        if not active:
            return ""
        lines = "\n".join(
            f"  [{g['content'][:36]}] "
            f"str={g['metadata'].get('strength',0.5):.2f} "
            f"act={g.get('field_activation',0):.2f} "
            f"({'追求' if g['metadata'].get('valence','pursue')=='pursue' else '回避'})"
            for g in active
        )
        return f"\n当前活跃目标（驱动行为策略）：\n{lines}\n"

    def _tension_block(self, tension_pairs: list[tuple[str, str]]) -> str:
        if not tension_pairs:
            return ""
        ids   = {n for pair in tension_pairs for n in pair}
        frags = {f["id"]: f for f in self.store.get_by_ids(list(ids))}
        lines: list[str] = []
        for aid, cid in tension_pairs:
            af, cf = frags.get(aid), frags.get(cid)
            if af and cf:
                lines.append(f"  {af['content'][:40]}  ⚡  {cf['content'][:40]}")
        if not lines:
            return ""
        return (
            "\n⚠️ 叙事张力（contradicts 边，已实时强化）：\n"
            + "  ".join(lines) + "\n"
            + "你的反应必须体现内心撕裂，inner_conflict 不能为空。"
        )
