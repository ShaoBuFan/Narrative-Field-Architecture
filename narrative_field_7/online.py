"""在线感知循环：激活 → 上下文 → 图扩展 → 矛盾检测 → LLM 响应。"""
from typing import Any, Iterator

import numpy as np
from .config import CONFIG, GRAPH_EXPAND_THRESHOLD
from .context import NarrativeContext
from .graph import NarrativeGraph
from .llm import DeepSeekLLM
from .store import NarrativeStore

# ══════════════════════════════════════════════════════════════
# 5. OnlineLoop  ──  在线感知循环
# ══════════════════════════════════════════════════════════════

class OnlineLoop:
    """
    在线循环：单次感知输入 → NPC 响应。

    处理流程：
      ① 语义激活：embed(scene) → top-k 种子碎片（动态注意力排序）
      ② 构建叙事上下文：种子碎片的情感基调 + 语义中心 → NarrativeContext
      ③ 上下文调制图扩展：BFS 2 跳（情感轴 × 语义轴调制 + 矛盾检测 + 在线强化）
      ④ 组装 Prompt：上下文碎片 + 信念强度 + 活跃目标 + 叙事张力警告
      ⑤ LLM 生成响应
    """

    def __init__(self, store: NarrativeStore, graph: NarrativeGraph,
                 llm: DeepSeekLLM, npc_name: str):
        self.store    = store
        self.graph    = graph
        self.llm      = llm
        self.npc_name = npc_name

    def _prepare(self, scene: str) -> dict:
        """感知前奏（无 LLM）：激活 → 上下文 → 图扩展 → 组装 prompt。

        返回 system/user_prompt 与所有认知前奏字段，供 process / process_stream 共用。
        """
        # ① 语义激活
        seed     = self.store.activate(scene, top_k=CONFIG.online.activate_top_k)
        seed_ids = {f["id"] for f in seed}

        # ② 叙事上下文（情感基调 + 语义中心）
        context = self.store.build_context(seed)

        # ③ 上下文调制图扩展（BFS + 双轴调制 + 矛盾检测）
        extra, conflict_pairs, n_reinforced = self._graph_expand(seed, seed_ids, context)
        conflict_ids = {cid for _, cid in conflict_pairs}

        # ④ 组装 Prompt 上下文字符串
        def _abs(f: dict) -> float:
            return f["metadata"].get("abstraction_score", 0.0)

        ctx_lines: list[str] = []
        for f in sorted(seed, key=_abs):
            ctx_lines.append(
                f"[语义|abs={_abs(f):.2f}|att={f.get('attention',0):.2f}] {f['content']}"
            )
        for f in sorted(extra, key=_abs):
            label = "⚡矛盾" if f["id"] in conflict_ids else "↑图推导"
            ctx_lines.append(
                f"[{label}|abs={_abs(f):.2f}|act={f.get('activation_score',0):.2f}] {f['content']}"
            )
        narrative_ctx = "\n".join(ctx_lines) if ctx_lines else "（暂无相关记忆）"

        belief_block  = self._belief_summary_block(seed + extra)
        goal_block    = self._goal_block()
        tension_block = self._tension_block(conflict_pairs, seed)

        system = (
            f"你是 {self.npc_name}，一个认知由叙事碎片构成的 NPC。\n"
            "abs 越低越具体（事件），越高越抽象（信念/世界观）。\n"
            "str 是信念/目标强度（0~1），>0.6 倾向坚持，<0.4 倾向动摇。\n"
            "「↑图推导」是更高层信念，「⚡矛盾」与已有叙事冲突。\n"
            f"{belief_block}{goal_block}{tension_block}\n"
            "以 JSON 回答（attitude/emotion/goal/action/dialogue/inner_conflict）。\n"
            "goal 字段须反映当前活跃目标（如有），不得凭空捏造。\n"
            "所有字段值必须用中文自然语言。"
            "dialogue 是 NPC 真正说出口的话，inner_conflict 是内心独白。"
        )
        user_prompt = f"场景：{scene}\n\n叙事碎片：\n{narrative_ctx}"

        return {
            "scene":                scene,
            "context":              str(context),
            "seed_count":           len(seed),
            "expanded_count":       len(extra),
            "has_conflict":         bool(conflict_pairs),
            "reinforced_conflicts": n_reinforced,
            "top_activated":        [{"c": f["content"][:30],
                                      "att": round(f.get("attention", 0), 3)}
                                     for f in seed[:3]],
            "system":               system,
            "user_prompt":          user_prompt,
        }

    def process(self, scene: str) -> dict:
        """非流式感知（Gradio 与测试沿用）。"""
        p = self._prepare(scene)
        try:
            response = self.llm.chat_json(p["system"], p["user_prompt"], temperature=0.8)
        except Exception as e:
            response = {"error": str(e)}
        return {
            "scene":                p["scene"],
            "context":              p["context"],
            "seed_count":           p["seed_count"],
            "expanded_count":       p["expanded_count"],
            "has_conflict":         p["has_conflict"],
            "reinforced_conflicts": p["reinforced_conflicts"],
            "top_activated":        p["top_activated"],
            "response":             response,
        }

    def process_stream(self, scene: str) -> Iterator[tuple[str, Any]]:
        """流式感知生成器：yield (event_name, payload) 元组。

        事件序列：
          ("context", {context, seed_count, expanded_count, has_conflict,
                       reinforced_conflicts, top_activated})  —— 认知前奏，立即可送前端
          ("token", "<文本块>")                              —— LLM 流式对白片段
          ("done",  {response, ...前奏字段})                  —— 解析完成的完整结果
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

        # 流式累积全文，再解析为 JSON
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

        yield ("done", {"response": response, **prelude})

    def _graph_expand(
        self,
        seed: list[dict],
        seed_ids: set[str],
        context: NarrativeContext,
    ) -> tuple[list[dict], list[tuple[str, str]], int]:
        """
        上下文调制扩散激活（Context-Modulated Spreading Activation）。

        阶段一：无阈值 BFS（2 跳）
          沿 generalizes / supports / causes 收集所有可达候选节点。
          不提前过滤——情感权重高但边权低的节点不应被提前丢弃。
          contradicts 边单独记录为矛盾对，不参与调制。

        阶段二：批量上下文调制打分
          final_score = raw_score × emo_modulation × sem_alignment
          emo_modulation  = clamp(1 + 0.6 × tone × target_emo, 0.4, 1.6)
          sem_alignment   = clamp(1 + 0.4 × cosine(center, emb), 0.6, 1.4)

        阶段三：过滤（< GRAPH_EXPAND_THRESHOLD）+ 排序
          矛盾节点固定以 0.5 进入，不受调制。

        实时矛盾强化：检测到 contradicts 对时 +0.1（在线复述强化）。
        """
        EXPAND_RELS = tuple(CONFIG.online.expand_rels)

        candidates:    dict[str, float]       = {}
        conflict_pairs: list[tuple[str, str]] = []
        conflict_nids:  set[str]              = set()

        # 阶段一：BFS
        frontier = [(f["id"], 1.0) for f in seed]
        for _ in range(CONFIG.graph_expand.hops):
            next_frontier: list[tuple[str, float]] = []
            for fid, incoming in frontier:
                for edge in self.graph.outgoing(fid):
                    nid = edge["fragment_id"]
                    rel = edge["relation"]
                    if nid in seed_ids:
                        continue
                    if rel == "contradicts":
                        conflict_pairs.append((fid, nid))
                        conflict_nids.add(nid)
                        candidates.setdefault(nid, 0.5)
                        continue
                    if rel not in EXPAND_RELS:
                        continue
                    raw = incoming * edge["weight"]
                    if nid not in candidates or candidates[nid] < raw:
                        candidates[nid] = raw
                        next_frontier.append((nid, raw))
            frontier = next_frontier

        if not candidates:
            return [], conflict_pairs, 0

        # 阶段二：批量取 metadata + embedding，调制打分
        cand_frags = self.store.get_by_ids(list(candidates.keys()))
        emb_map: dict[str, np.ndarray] = {}
        if context.semantic_center is not None:
            emb_map = self.store.get_embeddings_batch([f["id"] for f in cand_frags])

        scored: list[dict] = []
        for f in cand_frags:
            raw = candidates[f["id"]]
            if f["id"] in conflict_nids:
                f["activation_score"] = raw
                scored.append(f)
                continue
            emo_mod = context.emo_modulation(f["metadata"].get("emotional_weight", 0.0))
            sem_mod = context.sem_alignment(emb_map.get(f["id"]))
            final   = raw * emo_mod * sem_mod
            if final >= GRAPH_EXPAND_THRESHOLD:
                f["activation_score"] = final
                scored.append(f)

        scored.sort(key=lambda x: x.get("activation_score", 0), reverse=True)

        # 矛盾实时强化
        n_reinforced = 0
        for aid, cid in conflict_pairs:
            self.graph.add_edge(aid, cid, "contradicts", weight=0.0,
                                reinforce=CONFIG.edges.reinforce_bonus)
            n_reinforced += 1

        return scored, conflict_pairs, n_reinforced

    def _belief_summary_block(self, frags: list[dict]) -> str:
        lines = [
            f"  [{f['content'][:24]}] str={f['metadata'].get('strength', 0.5):.2f}"
            for f in frags
            if f["metadata"].get("fragment_type") in ("seed", "pattern")
        ]
        if not lines:
            return ""
        return "\n当前相关信念强度：\n" + "\n".join(lines) + "\n"

    def _goal_block(self) -> str:
        goal_frags = self.store.get_by_type(["goal"], limit=6)
        active = sorted(
            [g for g in goal_frags if g["metadata"].get("strength", 0) > 0.3],
            key=lambda x: x["metadata"].get("strength", 0), reverse=True
        )
        if not active:
            return ""
        lines = "\n".join(
            f"  [{g['content'][:36]}] "
            f"str={g['metadata'].get('strength',0.5):.2f} "
            f"({'追求' if g['metadata'].get('valence','pursue')=='pursue' else '回避'})"
            for g in active
        )
        return f"\n当前活跃目标（驱动行为策略）：\n{lines}\n"

    def _tension_block(self, conflict_pairs: list[tuple[str, str]], seed: list[dict]) -> str:
        if not conflict_pairs:
            return ""
        lines: list[str] = []
        for aid, cid in conflict_pairs:
            af = next((f for f in seed if f["id"] == aid), None)
            cf = self.store.get_by_ids([cid])
            if af and cf:
                lines.append(f"  {af['content'][:40]}  ⚡  {cf[0]['content'][:40]}")
        if not lines:
            return ""
        return (
            "\n⚠️ 叙事张力（contradicts 边，已实时强化）：\n"
            + "  ".join(lines) + "\n"
            + "你的反应必须体现内心撕裂，inner_conflict 不能为空。"
        )


