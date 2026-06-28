"""离线整合循环：压缩 → 边提取 → 重组 → 再固化 → 衰减。"""
import math
import time
from .config import (CONFIG, EDGE_CONFIDENCE_THRESHOLD,
                     FRAGMENT_DECAY_FACTOR, FRAGMENT_ARCHIVE_FLOOR)
from .utils import _clamp
from .archive import ExperienceArchive
from .graph import NarrativeGraph
from .llm import DeepSeekLLM
from .store import NarrativeStore

# ══════════════════════════════════════════════════════════════
# 6. OfflineLoop  ──  离线整合循环
# ══════════════════════════════════════════════════════════════

class OfflineLoop:
    """
    离线循环（sleep 时触发）：整合白天的原始经历，重建叙事图。

    阶段顺序：
      压缩    → 原始经历 buffer 压缩为叙事碎片
      边提取  → 新碎片与已有碎片建立关系边
      重组    → 增量图分析 + 数值层全量更新（8 步）
      再固化  → Memory Reconsolidation（原始记忆在当前叙事框架下重新解读）
      衰减    → 边权重 / 碎片 retention / 原始经历 retention 全部衰减

    重组的 8 个步骤（见 reorganize 方法）：
      ① 构建焦点集合（新碎片 + 语义近邻）
      ② 批量边提取（焦点集合内）
      ③ Pattern 生成（从 neutral/seed 归纳高层信念）
      ④ 抽象度合成更新（graph 结构 → abstraction_score）
      ⑤ importance 结构派生（入度 → importance）
      ⑥ emotional_weight 结构派生（事件-信念边方向 → emo）
      ⑦ 信念 strength 更新（emo 净值 → strength + 链式传导）
      ⑧ 目标 strength 更新（motivates 入边信念 strength → goal strength）
    """

    META_LAST_REORG = "last_reorganize"

    def __init__(self, store: NarrativeStore, graph: NarrativeGraph,
                 archive: ExperienceArchive, llm: DeepSeekLLM):
        self.store   = store
        self.graph   = graph
        self.archive = archive
        self.llm     = llm
        self._buffer: list[str] = []
        # 从 SQLite 恢复上次重组时间（重启不退化为全量扫描）
        self._last_reorganize = int(self.graph.get_meta(self.META_LAST_REORG, 0) or 0)

    def log(self, experience: str):
        """记录原始经历：同时写入内存 buffer（待压缩）和 Archive（永久保留）。"""
        self._buffer.append(experience)
        self.archive.add(experience)

    # ── 压缩 ─────────────────────────────────

    def compress_and_store(self) -> list[dict]:
        """
        将 buffer 中的原始经历压缩为叙事碎片并存入 Store。

        LLM 负责语义压缩（删除无关细节，保留因果/情感节点）；
        所有数值字段（importance/emo）使用占位值，由后续 reorganize 步骤覆写。
        LLM 异常时 fallback：逐条原始存入，确保经历不丢失。
        """
        if not self._buffer:
            return []

        raw    = "\n".join(self._buffer)
        system = (
            "叙事压缩器。将原始经历压缩为叙事碎片。\n"
            "删除：天气、场景装饰、无关细节。\n"
            "保留：人物、背景、因果、结果、情感节点。\n"
            '只输出内容，不输出任何数值：{"fragments": [{"content": "..."}]}'
        )
        new_frags: list[dict] = []
        try:
            data = self.llm.chat_json(system, f"原始经历：\n{raw}")
            for f in data.get("fragments", []):
                content = f["content"]
                if self.store.find_similar(content):
                    print(f"  [Compress] 去重：跳过")
                    continue
                fid = self.store.add(content=content, abstraction_score=0.0,
                                     fragment_type="neutral")
                new_frags.append({"id": fid, "content": content})
        except Exception as e:
            print(f"[Compress] 异常：{e}，fallback")
            for exp in self._buffer:
                fid = self.store.add(exp, abstraction_score=0.0)
                new_frags.append({"id": fid, "content": exp})

        self._buffer.clear()
        return new_frags

    # ── 边提取 ───────────────────────────────

    def extract_edges(self, new_frags: list[dict], context_k: int = 4) -> int:
        """
        为每个新碎片，找 context_k 个语义近邻，请 LLM 判断叙事关系并建边。

        generalizes 方向：LLM 提供 direction 字段，代码只纠正"高→低"的非法方向，
        不因 abs 差距小而丢弃（修复冷启动时所有碎片 abs=0 导致建不了 generalizes 的死锁）。
        置信度低于 EDGE_CONFIDENCE_THRESHOLD 的边不建立。
        """
        if not new_frags:
            return 0

        total = 0
        for nf in new_frags:
            candidates = self.store.activate(nf["content"], top_k=context_k + 1,
                                             write_recency=False)
            candidates = [c for c in candidates if c["id"] != nf["id"]][:context_k]
            if not candidates:
                continue

            cand_text = "\n".join(
                f"[{i}|{c['id'][:8]}|abs={c['metadata'].get('abstraction_score',0):.2f}]"
                f" {c['content']}"
                for i, c in enumerate(candidates)
            )
            system = (
                "分析目标碎片与候选碎片的叙事关系。\n\n"
                "关系类型：\n"
                "  supports    候选是目标的支撑证据\n"
                "  causes      候选直接导致目标\n"
                "  contradicts 候选与目标矛盾（无向）\n"
                "  generalizes 某一方是另一方的抽象概括（abs低→具体，abs高→抽象）\n"
                "  none        无显著关系\n\n"
                f"规则：confidence < {EDGE_CONFIDENCE_THRESHOLD} 不输出\n"
                "  generalizes 必须给 direction：cand_to_target 或 target_to_cand\n"
                "  abs 相近时仍可建 generalizes，由 direction 决定方向\n\n"
                '输出 JSON：{"edges": [{"idx": 0, "relation": "supports", '
                '"confidence": 0.85, "direction": "cand_to_target"}]}\n'
                "无显著关系则 edges 为空数组。"
            )
            try:
                data = self.llm.chat_json(
                    system,
                    f"目标碎片：{nf['content']}\n\n候选碎片：\n{cand_text}",
                    temperature=0.2,
                )
                for e in data.get("edges", []):
                    idx = e.get("idx")
                    if idx is None or idx >= len(candidates):
                        continue
                    if e.get("confidence", 0) < EDGE_CONFIDENCE_THRESHOLD:
                        continue
                    rel = e["relation"]
                    if rel == "none":
                        continue
                    cid = candidates[idx]["id"]
                    if rel == "generalizes":
                        direction = e.get("direction", "cand_to_target")
                        cand_abs = candidates[idx]["metadata"].get("abstraction_score", 0.0)
                        nf_abs   = 0.0  # 新压缩碎片 abstraction_score 恒为 0
                        if direction == "cand_to_target":
                            src, tgt = cid, nf["id"]
                            s_abs, t_abs = cand_abs, nf_abs
                        else:  # target_to_cand
                            src, tgt = nf["id"], cid
                            s_abs, t_abs = nf_abs, cand_abs
                        # 纠正非法方向（高抽象度→低抽象度时翻转）
                        if s_abs > t_abs + 0.05:
                            src, tgt = tgt, src
                        self.graph.add_edge(src, tgt, rel, weight=e.get("confidence", 0.7))
                    else:
                        self.graph.add_edge(cid, nf["id"], rel, weight=e.get("confidence", 0.7))
                    total += 1
            except Exception as ex:
                print(f"[EdgeExtract] {nf['id'][:8]} 异常：{ex}")

        return total

    # ── 重组 ─────────────────────────────────

    def reorganize(self) -> int:
        """
        增量重组：从上次执行时间起，处理新碎片及其语义近邻（焦点集合）。
        执行 8 步数值派生，全部基于图结构，不取 LLM 数值。
        返回本次新增的边数 + 碎片数之和。
        """
        since = self._last_reorganize
        now   = int(time.time())
        new_frags = self.store.get_since(since, limit=CONFIG.reorganize.get_since_limit)

        if not new_frags:
            print("  [Reorganize] 无新 Fragment，跳过")
            self._last_reorganize = now
            self.graph.set_meta(self.META_LAST_REORG, now)
            return 0

        # ① 焦点集合（新碎片 + 各自的语义近邻）
        focal_ids: set[str] = {f["id"] for f in new_frags}
        for nf in new_frags:
            for n in self.store.activate(nf["content"],
                                         top_k=CONFIG.reorganize.focal_neighbor_k,
                                         write_recency=False):
                focal_ids.add(n["id"])
        focal_frags = self.store.get_by_ids(list(focal_ids))
        if len(focal_frags) < 2:
            self._last_reorganize = now
            self.graph.set_meta(self.META_LAST_REORG, now)
            return 0

        # ② 批量边提取（焦点集合内，每批 6 条）
        new_edge_count = 0
        bs = CONFIG.reorganize.batch_size
        for i in range(0, len(focal_frags), bs):
            batch = focal_frags[i:i + bs]
            if len(batch) < 2:
                continue
            frag_text = "\n".join(
                f"[{j}|{f['id'][:8]}|abs={f['metadata'].get('abstraction_score',0):.2f}]"
                f" {f['content']}"
                for j, f in enumerate(batch)
            )
            system = (
                "分析叙事碎片之间的关系，提取有意义的边。\n"
                "每条碎片：[序号|id|abs=抽象度]，abs 越低越具体，越高越抽象。\n\n"
                "关系类型：\n"
                "  supports    from 是 to 的支撑证据\n"
                "  causes      from 导致 to\n"
                "  contradicts from 与 to 矛盾（只写一次）\n"
                "  generalizes from → to（from.abs < to.abs；abs 相近也可建）\n\n"
                f"规则：confidence < {EDGE_CONFIDENCE_THRESHOLD} 不输出\n\n"
                '输出 JSON：{"edges": [{"from": 0, "to": 1, '
                '"relation": "generalizes", "confidence": 0.85}]}'
            )
            try:
                data = self.llm.chat_json(system, f"碎片：\n{frag_text}", temperature=0.2)
                for e in data.get("edges", []):
                    fi, ti = e.get("from"), e.get("to")
                    if (fi is None or ti is None
                            or fi >= len(batch) or ti >= len(batch)):
                        continue
                    if e.get("confidence", 0) < EDGE_CONFIDENCE_THRESHOLD:
                        continue
                    src_id, tgt_id = batch[fi]["id"], batch[ti]["id"]
                    rel = e["relation"]
                    if rel == "generalizes":
                        src_abs = batch[fi]["metadata"].get("abstraction_score", 0.0)
                        tgt_abs = batch[ti]["metadata"].get("abstraction_score", 0.0)
                        if src_abs > tgt_abs + 0.05:
                            src_id, tgt_id = tgt_id, src_id
                    self.graph.add_edge(src_id, tgt_id, rel, weight=e.get("confidence", 0.7))
                    new_edge_count += 1
            except Exception as ex:
                print(f"[Reorganize/Batch] 异常：{ex}")

        # ③ Pattern 生成（只从 neutral/seed 归纳，防止高层信念无限膨胀）
        generated_frags: list[dict] = []
        source_frags = [f for f in focal_frags
                        if f["metadata"].get("fragment_type") in ("neutral", "seed")]
        if source_frags:
            ref_frags = self.store.get_by_type(["pattern", "contradiction", "tension"], limit=30)
            src_text  = "\n".join(
                f"[{f['id'][:8]}|abs={f['metadata'].get('abstraction_score',0):.2f}]"
                f" {f['content']}"
                for f in source_frags
            )
            ref_text = "\n".join(
                f"[已有|{f['id'][:8]}|{f['metadata'].get('fragment_type','?')}] {f['content']}"
                for f in ref_frags
            ) if ref_frags else "（暂无）"
            system2 = (
                "你是叙事重组器。\n\n"
                f"【可归纳来源】（neutral/seed）：\n{src_text}\n\n"
                f"【已有高层信念】（仅用于矛盾检测）：\n{ref_text}\n\n"
                "生成规则：\n"
                "  pattern      ≥3 条来源共同支撑 → 归纳为新信念\n"
                "  contradiction 来源与已有高层信念明确冲突 → 生成反驳叙事\n"
                "  tension      证据指向不明确的矛盾张力\n"
                "  ⚠️ 绝不从已有高层信念继续归纳\n"
                "  ⚠️ 无足够证据则 new_fragments 为空数组\n\n"
                '输出 JSON：{"new_fragments": [{"content": "...", '
                '"fragment_type": "pattern|contradiction|tension", "confidence": 0~1}]}'
            )
            try:
                data2 = self.llm.chat_json(system2, "请分析并生成。", temperature=0.3)
                for f in data2.get("new_fragments", []):
                    if self.store.find_similar(f["content"]):
                        continue
                    fid = self.store.add(
                        content=f["content"], abstraction_score=0.5,
                        confidence=f.get("confidence", 0.8),
                        fragment_type=f.get("fragment_type", "pattern"),
                        strength=0.5,
                    )
                    generated_frags.append({"id": fid, "content": f["content"]})
            except Exception as ex:
                print(f"[Reorganize/Gen] 异常：{ex}")

            if generated_frags:
                n_gen = self.extract_edges(generated_frags, context_k=5)
                print(f"  [Reorganize/GenEdge] 新叙事建边：{n_gen}")
                new_edge_count += n_gen

        # ④ 抽象度合成更新
        #    Goals 不参与：它们通过 motivates 边出现在图中，
        #    compute_all_abstraction_scores 对其结果恒为 0，会覆盖初始设置的 0.4。
        score_map   = self.graph.compute_all_abstraction_scores()
        all_updated = self.store.get_all(limit=CONFIG.reorganize.get_all_limit)
        abs_cnt = 0
        for f in all_updated:
            if f["metadata"].get("fragment_type") == "goal":
                continue  # 目标不参与抽象度计算
            score = score_map.get(f["id"], 0.0)
            if abs(score - f["metadata"].get("abstraction_score", 0)) > 0.005:
                self.store.update_abstraction_score(f["id"], score)
                abs_cnt += 1
        if abs_cnt:
            print(f"  [Reorganize/Score] 更新 {abs_cnt} 个 abstraction_score")

        # ⑤ importance 结构派生（入度越高越重要）
        for f in all_updated:
            deg = self.graph.in_degree(f["id"], ("generalizes", "supports", "causes"))
            imp = _clamp(CONFIG.importance.base + CONFIG.importance.per_degree * deg)
            if abs(imp - f["metadata"].get("importance", 0)) > 0.01:
                self.store.update_metadata(f["id"], importance=imp)

        # ⑥ emotional_weight 结构派生
        emo_map = self._derive_emotional_weights(all_updated)

        # ⑦ 信念 strength 更新（emo 净值驱动 + 链式传导）
        self._update_belief_strengths(all_updated, emo_map)

        # ⑧ 目标 strength 更新
        #    ⑦ 已更新 Chroma 中的信念 strength，但 all_updated 快照已过期，
        #    因此 _update_goal_strengths 内部重新从 store 拉取最新信念强度。
        self._update_goal_strengths()

        self._last_reorganize = now
        self.graph.set_meta(self.META_LAST_REORG, now)
        return new_edge_count + len(generated_frags)

    # ── 数值派生（reorganize 子步骤）────────

    def _derive_emotional_weights(self, all_frags: list[dict]) -> dict[str, float]:
        """
        ⑥ emotional_weight 结构派生（纯图结构，不取 LLM 数值）。

        事件碎片的情感由它指向的信念/目标决定：
          支撑正面信念（seed/pattern）或 pursue 目标 → 正向
          支撑负面信念（contradiction/tension）或 avoid 目标 → 负向
          反对（contradicts 出向）则极性翻转

        强度 = Σ sign × (0.3 + 0.7 × 目标信念 strength)
        结果用 tanh 压缩到 [-1, 1]。

        情感是事件与信念碰撞的涌现属性，不是事件自带的。
        """
        belief_by_id = {f["id"]: f for f in all_frags
                        if f["metadata"].get("fragment_type") in
                        ("seed", "pattern", "contradiction", "tension", "goal")}

        def _polarity(frag: dict) -> str:
            """返回碎片极性：'pos' 或 'neg'，决定事件支撑它时产生何种情感。"""
            ft = frag["metadata"].get("fragment_type", "neutral")
            if ft == "goal":
                return ("pos" if frag["metadata"].get("valence", "pursue") == "pursue"
                        else "neg")
            return "pos" if ft in ("seed", "pattern") else "neg"

        events  = [f for f in all_frags if f["metadata"].get("fragment_type") == "neutral"]
        emo_map: dict[str, float] = {}
        updated = 0

        for ev in events:
            pos, neg = 0.0, 0.0
            # supports / generalizes：支撑方向，极性由目标决定
            for e in (self.graph.outgoing(ev["id"], "supports")
                      + self.graph.outgoing(ev["id"], "generalizes")):
                b = belief_by_id.get(e["fragment_id"])
                if not b:
                    continue
                mag = CONFIG.emo_magnitude.base + CONFIG.emo_magnitude.strength_coef * b["metadata"].get("strength", 0.5)
                if _polarity(b) == "pos":
                    pos += mag
                else:
                    neg += mag
            # contradicts：反对方向，极性翻转
            for e in self.graph.outgoing(ev["id"], "contradicts"):
                b = belief_by_id.get(e["fragment_id"])
                if not b:
                    continue
                mag = CONFIG.emo_magnitude.base + CONFIG.emo_magnitude.strength_coef * b["metadata"].get("strength", 0.5)
                if _polarity(b) == "pos":
                    neg += mag  # 反对正面信念 → 负向情感（背叛）
                else:
                    pos += mag  # 反对负面信念 → 正向情感（解脱）

            new_emo = round(math.tanh(pos - neg), 3)
            emo_map[ev["id"]] = new_emo
            if abs(new_emo - ev["metadata"].get("emotional_weight", 0.0)) > 0.01:
                self.store.update_metadata(ev["id"], emotional_weight=new_emo)
                updated += 1

        if updated:
            print(f"  [Reorganize/Emo] 派生 {updated} 个事件 emotional_weight")
        return emo_map

    def _update_belief_strengths(self, all_frags: list[dict],
                                 emo_map: dict[str, float]) -> None:
        """
        ⑦ 信念 strength 更新。

        两步：
        1. 直接命中：belief 的 strength 由关联事件 emo 净值驱动
           strength = clamp(0.5 + 0.15 × Σ linked_event_emo)
        2. 链式传导：直接命中信念的 Δ 沿 generalizes 链衰减传导给相邻信念（50% 衰减每跳）。
           传导只同向叠加（负向 Δ 只让邻居更低，不会反向拉高）。

        emo_map 优先于快照中的 emotional_weight（步骤 ⑥ 刚刚派生，快照值已过期）。
        """
        event_by_id = {f["id"]: f for f in all_frags
                       if f["metadata"].get("fragment_type") == "neutral"}
        belief_ids  = {f["id"] for f in all_frags
                       if f["metadata"].get("fragment_type") in
                       ("seed", "pattern", "contradiction", "tension")}
        old_strength: dict[str, float] = {
            f["id"]: float(f["metadata"].get("strength", 0.5) or 0.5)
            for f in all_frags if f["id"] in belief_ids
        }

        # 直接命中
        direct_target: dict[str, float] = {}
        for bid in belief_ids:
            linked_emos: list[float] = []
            for e in (self.graph.incoming(bid, "supports")
                      + self.graph.incoming(bid, "contradicts")
                      + self.graph.incoming(bid, "generalizes")):
                ev = event_by_id.get(e["fragment_id"])
                if ev:
                    emo = emo_map.get(ev["id"])
                    if emo is None:
                        emo = float(ev["metadata"].get("emotional_weight", 0.0) or 0.0)
                    linked_emos.append(emo)
            if linked_emos:
                bs = CONFIG.belief_strength
                direct_target[bid] = _clamp(bs.base + bs.per_emo * sum(linked_emos))

        # 链式传导
        final_strength: dict[str, float] = dict(old_strength)
        for bid, tgt in direct_target.items():
            delta = tgt - old_strength[bid]
            if abs(delta) < 1e-4:
                continue
            # 向上（outgoing generalizes）和向下（incoming generalizes）各 chain_depth 层
            cd = CONFIG.belief_strength.chain_depth
            neighbors: set[str] = set(self.graph.traverse_up(bid, depth=cd))
            visited, queue = {bid}, [(bid, 0)]
            while queue:
                cur, d = queue.pop(0)
                if d >= cd:
                    continue
                for e in self.graph.incoming(cur, "generalizes"):
                    nid = e["fragment_id"]
                    if nid not in visited:
                        visited.add(nid); neighbors.add(nid); queue.append((nid, d + 1))

            for nb in neighbors:
                if nb not in belief_ids or nb == bid or nb in direct_target:
                    continue
                # 邻居以自身原始 strength 为基准，朝同向偏移 delta 的 chain_decay
                contributed = float(old_strength.get(nb, 0.5)) + delta * CONFIG.belief_strength.chain_decay
                cur_val     = float(final_strength.get(nb, old_strength.get(nb, 0.5)))
                final_strength[nb] = _clamp(
                    min(cur_val, contributed) if delta < 0 else max(cur_val, contributed)
                )

        for bid, tgt in direct_target.items():
            final_strength[bid] = tgt

        updated = 0
        for bid, new_s in final_strength.items():
            if abs(new_s - old_strength[bid]) > 0.01:
                self.store.update_strength(bid, new_s)
                updated += 1
        if updated:
            print(f"  [Reorganize/Belief] 更新 {updated} 个信念 strength（含链式传导）")

    def _update_goal_strengths(self) -> None:
        """
        ⑧ 目标 strength 更新。

        Goal 是信念的涌现结果，不直接感知事件。
        strength = clamp(0.3 + 0.5 × Σ(sign × belief_str × edge_weight) / n)

        pursue 目标：正面信念（seed/pattern）正向贡献，负面信念负向贡献。
        avoid  目标：负面信念（contradiction/tension）正向贡献，正面信念负向贡献。

        注意：此方法从 store 重新拉取信念强度，而非使用 reorganize 开始时的快照。
        因为步骤 ⑦ 刚刚更新了 Chroma，快照已过期。
        """
        goal_frags = self.store.get_by_type(["goal"], limit=50)
        if not goal_frags:
            return

        # 重新拉取，拿到步骤 ⑦ 更新后的最新信念强度
        belief_frags = self.store.get_by_type(
            ["seed", "pattern", "contradiction", "tension"], limit=100
        )
        belief_map = {f["id"]: f for f in belief_frags}

        updated = 0
        for gf in goal_frags:
            motivators = self.graph.incoming(gf["id"], "motivates")
            if not motivators:
                continue

            valence  = gf["metadata"].get("valence", "pursue")
            weighted = []
            for e in motivators:
                b = belief_map.get(e["fragment_id"])
                if b is None:
                    continue
                b_str  = b["metadata"].get("strength", 0.5)
                b_type = b["metadata"].get("fragment_type", "neutral")
                if valence == "pursue":
                    sign = 1.0 if b_type in ("seed", "pattern") else CONFIG.goal_strength.opposing_sign
                else:
                    sign = 1.0 if b_type in ("contradiction", "tension") else CONFIG.goal_strength.opposing_sign
                weighted.append(sign * b_str * e["weight"])

            if not weighted:
                continue
            gs = CONFIG.goal_strength
            new_s = _clamp(gs.base + gs.scale * sum(weighted) / max(len(weighted), 1))
            old_s = gf["metadata"].get("strength", 0.5)
            if abs(new_s - old_s) > 0.01:
                self.store.update_strength(gf["id"], new_s)
                updated += 1

        if updated:
            print(f"  [Reorganize/Goal] 更新 {updated} 个目标 strength")

    # ── 再固化 ───────────────────────────────

    def reconsolidate(self) -> int:
        """
        Memory Reconsolidation：原始记忆在当前叙事框架下被重新解读。

        原理
          记忆在被激活时进入不稳定状态。若当前叙事中的矛盾/张力信念
          与原始记忆的隐含解读冲突，该记忆可被重新赋义——
          事实未变，但情感着色、归因模式、意义解读改变。
          例：
            原始经历："玩家在暴风雪中救了我女儿"（感激）
            当前叙事：玩家出卖了女儿的藏身之处（信任崩溃）
            再固化结果："当年救女儿，不知道是不是也有算计"（感激→疑惑）

        Confabulation Guard
          LLM 必须在 grounded_in 中引用现有碎片的 ID 前缀。
          代码层验证引用是否指向已知碎片——无有效引用则丢弃（防止凭空编造新事实）。

        执行时机
          reorganize 之后（信念 strength 已更新，叙事框架是最新的）；
          decay 之前（触发再固化的高层信念不应在同轮被软删除）。
        """
        fresh = self.archive.get_fresh()
        if not fresh:
            return 0

        # 优先取矛盾/张力信念（最能触发再解读），补充正面信念提供对比
        conflict_frags = self.store.get_by_type(["contradiction", "tension"], limit=10)
        belief_frags   = self.store.get_by_type(["seed", "pattern"], limit=10)
        all_beliefs    = conflict_frags + belief_frags
        if not all_beliefs:
            print("  [Reconsolidate] 无高层信念，跳过")
            return 0

        belief_ctx = "\n".join(
            f"[{f['id'][:8]}|{f['metadata'].get('fragment_type','?')}|"
            f"str={f['metadata'].get('strength',0.5):.2f}] {f['content']}"
            for f in all_beliefs
        )
        known_prefixes = {f["id"][:8] for f in all_beliefs}

        generated: list[dict] = []

        for exp in fresh[:CONFIG.archive.reconsolidate_per_sleep]:  # 每次 sleep 最多处理 N 条，控制 LLM 调用量
            neighbors = self.store.activate(exp["content"], top_k=3, write_recency=False)
            if not neighbors:
                continue
            known_prefixes |= {n["id"][:8] for n in neighbors}

            neighbor_ctx = "\n".join(
                f"[{n['id'][:8]}|{n['metadata'].get('fragment_type','?')}|"
                f"abs={n['metadata'].get('abstraction_score',0):.2f}] {n['content']}"
                for n in neighbors
            )
            system = (
                "你是叙事再固化分析器。\n\n"
                "NPC 的原始记忆在被重新激活时，可能因当前叙事框架的改变\n"
                "而被赋予新的解读——事实未变，但意义、情感着色、归因模式改变。\n\n"
                "触发条件（满足任一）：\n"
                "  ① 当前信念与原始记忆的隐含情感相反\n"
                "  ② 原始记忆的归因在当前框架下被翻转\n"
                "  ③ 当前有明确矛盾/张力信念且能重新解释这段记忆\n\n"
                "⚠️ 严格约束：\n"
                "  · 只能重新解释已有事实的意义，不能引入任何新的人物、事件、状态\n"
                "  · grounded_in 必须列出支撑再解读的碎片 id（8位前缀），且引用必须存在\n"
                "  · confidence < 0.75 则返回 reconsolidated: false\n\n"
                '输出 JSON：{"reconsolidated": true, "reinterpreted": "...", '
                '"grounded_in": ["id前缀1"], "confidence": 0.0~1.0, '
                '"emotional_shift": "感激→疑惑"}\n'
                '或：{"reconsolidated": false}'
            )
            try:
                data = self.llm.chat_json(
                    system,
                    f"原始记忆：{exp['content']}\n\n"
                    f"当前叙事近邻：\n{neighbor_ctx}\n\n"
                    f"当前信念框架：\n{belief_ctx}",
                    temperature=0.4,
                )
            except Exception as ex:
                print(f"  [Reconsolidate] LLM 异常：{ex}")
                continue

            if not data.get("reconsolidated"):
                continue
            conf = data.get("confidence", 0.0)
            if conf < CONFIG.archive.reconsolidate_confidence_floor:
                continue
            new_content = (data.get("reinterpreted") or "").strip()
            if not new_content:
                continue

            # Confabulation guard
            grounded      = data.get("grounded_in") or []
            valid_grounds = [g for g in grounded if g[:8] in known_prefixes]
            if not valid_grounds:
                print("  [Reconsolidate] ⚠️ grounded_in 无有效引用，疑似 confabulation，丢弃")
                continue
            if self.store.find_similar(new_content):
                print("  [Reconsolidate] 去重：跳过")
                continue

            shift = data.get("emotional_shift", "")
            print(f"  [Reconsolidate] {exp['content'][:28]} ⟳ {new_content[:36]}"
                  + (f"  [{shift}]" if shift else ""))

            fid = self.store.add(
                content=new_content,
                abstraction_score=0.25,  # 介于事件（0）和信念（0.5+）之间
                fragment_type="tension",
                strength=0.5,
                confidence=conf,
            )
            # 与触发近邻建边：高层信念→再固化结果 contradicts（旧解读被推翻）
            #                  事件→再固化结果 supports（是对该事件的重新解读）
            for nb in neighbors[:2]:
                nb_type = nb["metadata"].get("fragment_type", "neutral")
                if nb_type in ("seed", "pattern", "contradiction", "tension"):
                    self.graph.add_edge(fid, nb["id"], "contradicts",
                                        weight=round(conf * 0.8, 2))
                else:
                    self.graph.add_edge(fid, nb["id"], "supports",
                                        weight=round(conf * 0.7, 2))
            generated.append({"id": fid, "content": new_content})

        if generated:
            n_edges = self.extract_edges(generated, context_k=4)
            print(f"  [Reconsolidate] 生成 {len(generated)} 条再固化碎片，新建边 {n_edges}")

        return len(generated)

    # ── 衰减 ─────────────────────────────────

    def decay(self, days: float = 1.0):
        """边权重 / 碎片 retention / 原始经历 retention 全部衰减。"""
        self.graph.decay_edges(factor=CONFIG.edges.decay_factor ** days)
        self.archive.decay(days=days)
        archived = self.store.decay_fragments(
            factor=FRAGMENT_DECAY_FACTOR ** days,
            floor=FRAGMENT_ARCHIVE_FLOOR,
        )
        if archived:
            print(f"  [Decay] {archived} 个碎片软删除（archived）")


