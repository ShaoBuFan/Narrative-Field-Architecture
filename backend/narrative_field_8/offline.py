"""离线整合循环（v8）：Encoding Loop perceive + 重组 + 再固化 + 衰减。

本模块逐字迁自 archive/narrative_field_v8.2.py 的 OfflineLoop，算法与默认常量不变
（MAX_ENCODING_ITERATIONS=3 / CONVERGENCE_THRESHOLD=0.85 / PREDICTION_ERROR_THRESHOLD=0.45 /
 perceive tick=0.30 / evolve max_steps=6 decay=0.65 energy_floor=0.15 / reactivate=0.40 /
 reconsolidate 每次 4 条 / confidence floor=0.75 等）。
"""
import math
import time

import numpy as np

from .config import (EDGE_CONFIDENCE_THRESHOLD, FRAGMENT_DECAY_FACTOR,
                     FRAGMENT_ARCHIVE_FLOOR)
from .utils import _clamp
from .archive import ExperienceArchive
from .graph import NarrativeGraph
from .llm import DeepSeekLLM
from .store import NarrativeStore
from .runtime import ActivationRuntime

# ── 感知循环（Encoding Loop）参数 ────────────────────────
# 最大迭代次数（超出后提交最后一轮解释）
MAX_ENCODING_ITERATIONS    = 3
# 激活场语义中心与解释的 cosine：高于此值视为收敛
CONVERGENCE_THRESHOLD      = 0.85
# 激活场语义中心与解释的 cosine：低于此值视为预测误差过高，触发注意力扩展
PREDICTION_ERROR_THRESHOLD = 0.45


# ══════════════════════════════════════════════════════════════
# 6. OfflineLoop  ──  离线整合循环
# ══════════════════════════════════════════════════════════════

class OfflineLoop:
    """
    离线循环（sleep 时触发）：感知 + 整合 + 衰减。

    阶段顺序：
      perceive      → 叙事感知（Encoding Loop）
                       Experience 扰动叙事场 → 激活传播 → 迭代解释 → 收敛提交
      extract_edges → 新碎片与已有叙事建立关系边
      reorganize    → 增量图分析 + 数值层全量更新（8 步）
      reconsolidate → Memory Reconsolidation（原始记忆在当前叙事框架下重新解读）
      decay         → 边权重 / 碎片 retention / 原始经历 retention 全部衰减

    核心范式：
      perceive 是整个系统最重要的步骤，实现 Narrative is Cognition。
      不是压缩存储，而是动态叙事场中的认知收敛过程。
    """

    META_LAST_REORG = "last_reorganize"

    def __init__(self, store: NarrativeStore, graph: NarrativeGraph,
                 archive: ExperienceArchive, llm: DeepSeekLLM,
                 runtime: ActivationRuntime):
        self.store    = store
        self.graph    = graph
        self.archive  = archive
        self.llm      = llm
        self.runtime  = runtime   # 与 OnlineLoop 共享，跨调用持久（v7.5）
        self._buffer: list[str] = []
        self._last_reorganize = int(self.graph.get_meta(self.META_LAST_REORG, 0) or 0)

    def log(self, experience: str):
        """记录原始经历：同时写入内存 buffer（待压缩）和 Archive（永久保留）。"""
        self._buffer.append(experience)
        self.archive.add(experience)

    # ── 压缩 ─────────────────────────────────

    def perceive(self) -> list[dict]:
        """
        叙事感知（Narrative Perception）——离线编码循环。

        范式：Experience 不是被一次性压缩，而是在叙事场中被理解。

        三个阶段：
        ① Pre-attentive 激活（LLM 调用前）
            tick（被动衰减白天累积的残留场）→ begin_cycle（清空单轮记账）
            → 经历文本注入运行时 → 场演化（自调制，能量驱动停机）→ 激活轮廓形成
            此时 LLM 还未调用，场已先"预感"到相关叙事（GPT 反馈 §第八处）

            v7.5：runtime 不再是 perceive() 内部新建的局部对象，而是与
            OnlineLoop 共享的持久实例（NarrativeFieldAgent 持有，对应评审
            第①点）。这意味着 sleep 时整理白天经历，场里仍残留着白天最后
            几轮对话的激活痕迹（tick 衰减过，但未必完全归零）——
            白天对话的情绪基调会真实地影响夜里整理经历时的解读倾向，
            而不是每次 perceive 都从一张白纸开始。

            evolve 默认 modulate=True，与 OnlineLoop 共用同一套自调制场动力学。
            这带来心情一致性编码（mood-congruent encoding）：
            NPC 处于负面情绪基调时，编码新经历也会偏向负面关联，
            不只是回忆时偏向负面（原设计只覆盖检索端，现在编码端同样适用）。

            v8.0：这里刻意不调用 apply_goal_baseline()——编码新经历时若
            混入目标背景基线，等于让"如何理解这段经历"系统性偏向目标
            一致的方向（motivated reasoning），是本项目一直在防的编码
            幻觉的另一种形式。motivates 传播通道（在 step() 内，两个
            循环都会用到）仍然生效——若这段经历本身激活了与某个目标
            相关的信念/事件，目标会因为这个具体证据而被驱动，这与
            "不管场景说了什么，目标总有一份背景在场"是两回事，边界
            详见 apply_goal_baseline() docstring。

        ② 迭代解释循环
            LLM 在激活快照中形成解释 → 预测误差检测
            误差高 → reactivate（场扩展去理解解释）→ 场再演化
            收敛条件二选一：
              · 预测误差 < 阈值（解释已落在场的预测方向上）
              · 场激活分布本身稳定（convergence_score ≥ 阈值，至少 1 轮之后才检查）

        ③ 提交到长期记忆（收敛后才写入）

        收敛改进（对应 GPT 反馈 §第三处）：
          旧：比较连续两轮解释文本的 embedding 相似度（间接，测量解释相似度）
          新：直接比较激活分布 convergence_score（直接，测量场本身的稳定性）
          真正应该收敛的是场，不是 LLM 输出的文本。
        """
        if not self._buffer:
            return []

        experiences = list(self._buffer)
        self._buffer.clear()

        # ① Pre-attentive 激活：被动衰减残留场，清空记账，再注入新经历演化
        self.runtime.tick(decay=0.30)   # sleep 间隔通常远长于单轮对话，衰减应比默认更激进
        self.runtime.begin_cycle()
        n_steps = 0
        if self.store.count() > 0:
            combined = " ".join(e[:150] for e in experiences[:3])
            self.runtime.inject(combined, strength=1.0, write_recency=False)
            n_steps = self.runtime.evolve(max_steps=6, decay=0.65,
                                          modulate=True, energy_floor=0.15)
        runtime = self.runtime   # 局部别名，下方沿用既有变量名

        # ② 迭代解释循环
        committed:       list[dict] = []
        prev_candidates: list[dict] = []

        for iteration in range(MAX_ENCODING_ITERATIONS):
            candidates = self._interpret(experiences, runtime)

            if not candidates:
                committed = prev_candidates
                break

            pred_error = self._prediction_error(candidates, runtime)
            field_conv = runtime.convergence_score
            print(f"  [Perceive] iter={iteration} pre_attentive_steps={n_steps} "
                  f"pred_error={pred_error:.3f} field_conv={field_conv:.3f}")

            if pred_error < PREDICTION_ERROR_THRESHOLD:
                committed = candidates
                break

            if iteration > 0 and field_conv >= CONVERGENCE_THRESHOLD:
                committed = candidates
                print(f"  [Perceive] 场收敛（field_conv={field_conv:.3f}）")
                break

            # 预测误差高：再激活（场扩展去理解超出预期的解释），而非拒绝
            for c in candidates:
                runtime.reactivate(c["content"], strength=0.40)
            prev_candidates = candidates

        else:
            committed = prev_candidates or []

        # ③ 提交到长期记忆（去重，统一存为 neutral；fine-grained 分类由 reorganize 完成）
        stored: list[dict] = []
        for c in committed:
            if self.store.find_similar(c["content"]):
                continue
            fid = self.store.add(content=c["content"], abstraction_score=0.0,
                                 fragment_type="neutral")
            stored.append({"id": fid, "content": c["content"]})

        if stored:
            print(f"  [Perceive] 提交 {len(stored)} 条碎片")

        return stored

    def _interpret(self, experiences: list[str], runtime: "ActivationRuntime") -> list[dict]:
        """
        在当前激活快照中形成叙事解释（Narrative Assimilation）。

        LLM 看到的是 Activation Snapshot，不是泛义的"Context"——
        快照反映的是叙事场此刻真实的激活分布，而非通用检索结果（GPT 反馈 §第四处）。
        LLM 异常时 fallback：直接存入原始经历，确保经历不丢失。
        """
        snapshot = runtime.snapshot_string(limit=8)
        raw      = "\n".join(experiences)

        system = (
            ("当前叙事场激活快照（Activation Snapshot）：\n" + snapshot + "\n\n"
             if snapshot else "")
            + "叙事同化（Narrative Assimilation）。\n"
            "在已有叙事场中理解新经历，选择对叙事场修改最少的解释。\n"
            "保留：人物、因果、情感节点、叙事张力。\n"
            "删除：场景装饰、无关细节。\n"
            "若新经历与叙事场存在张力，如实保留，不要强行调和。\n"
            '只输出内容：{"fragments": [{"content": "..."}]}'
        )
        try:
            data = self.llm.chat_json(system, f"新经历：\n{raw}")
            return [{"content": f["content"]}
                    for f in data.get("fragments", []) if f.get("content")]
        except Exception as e:
            print(f"  [Perceive/Interpret] 异常：{e}，fallback")
            return [{"content": exp} for exp in experiences]

    def _prediction_error(self, candidates: list[dict], runtime: "ActivationRuntime") -> float:
        """
        预测误差：解释 embedding 与场语义中心向量的 cosine 偏离。

        场中心向量是激活分布的语义涌现结果——场此刻隐式"预期"的内容方向，
        不是独立的 PredictionEngine（GPT 反馈 §第二处：Prediction 不是对象，
        是 Activation Field 当前状态的涌现读数）。

          cos=1 → 解释完全在场的预测方向上（低误差）
          cos=0 → 解释与场正交（中误差，意外方向）
          cos<0 → 解释与场语义相反（高误差，需要再激活）

        冷启动（场为空）时返回 0，不阻塞首批经历的编码。
        """
        field_vec = runtime.field_center()
        if field_vec is None or not candidates:
            return 0.0

        combined   = " ".join(c["content"] for c in candidates[:3])
        interp_emb = self.store._enc.encode(combined, normalize_embeddings=True)
        cos        = float(np.dot(interp_emb, field_vec))
        return _clamp(0.5 - cos * 0.5)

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
                        src, tgt = ((cid, nf["id"]) if direction == "cand_to_target"
                                    else (nf["id"], cid))
                        # 纠正非法方向（高抽象度→低抽象度时翻转）
                        # nf 在真实调用链（perceive/reorganize/reconsolidate）里只有 {id,content}，
                        # 无 metadata——用 .get("metadata", {}) 兜底为 0.0（= v7 的 nf_abs=0.0 语义），
                        # 修复 v8.2 蓝图此处对 nf["metadata"] 直接取值的 KeyError 回归，算法不变。
                        s_abs = candidates[idx]["metadata"].get("abstraction_score", 0.0)
                        t_abs = nf.get("metadata", {}).get("abstraction_score", 0.0) if direction == "cand_to_target" \
                                else candidates[idx]["metadata"].get("abstraction_score", 0.0)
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
        new_frags = self.store.get_since(since, limit=60)

        if not new_frags:
            print("  [Reorganize] 无新 Fragment，跳过")
            self._last_reorganize = now
            self.graph.set_meta(self.META_LAST_REORG, now)
            return 0

        # ① 焦点集合（新碎片 + 各自的语义近邻）
        focal_ids: set[str] = {f["id"] for f in new_frags}
        for nf in new_frags:
            for n in self.store.activate(nf["content"], top_k=5, write_recency=False):
                focal_ids.add(n["id"])
        focal_frags = self.store.get_by_ids(list(focal_ids))
        if len(focal_frags) < 2:
            self._last_reorganize = now
            self.graph.set_meta(self.META_LAST_REORG, now)
            return 0

        # ② 批量边提取（焦点集合内，每批 6 条）
        new_edge_count = 0
        for i in range(0, len(focal_frags), 6):
            batch = focal_frags[i:i + 6]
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
        all_updated = self.store.get_all(limit=200)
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
            imp = _clamp(0.4 + 0.12 * deg)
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
                mag = 0.3 + 0.7 * b["metadata"].get("strength", 0.5)
                # ⚠️ v8.2 蓝图遗留空操作行（"走一遍触发判断"），实际逻辑在下方 if/else；
                #    按"算法不变"要求逐字保留，无副作用（_polarity 已在下方再次调用）。
                (pos if _polarity(b) == "pos" else neg).__class__  # 走一遍触发判断
                if _polarity(b) == "pos":
                    pos += mag
                else:
                    neg += mag
            # contradicts：反对方向，极性翻转
            for e in self.graph.outgoing(ev["id"], "contradicts"):
                b = belief_by_id.get(e["fragment_id"])
                if not b:
                    continue
                mag = 0.3 + 0.7 * b["metadata"].get("strength", 0.5)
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
        old_strength = {f["id"]: f["metadata"].get("strength", 0.5)
                        for f in all_frags if f["id"] in belief_ids}

        # 直接命中
        direct_target: dict[str, float] = {}
        for bid in belief_ids:
            linked_emos: list[float] = []
            for e in (self.graph.incoming(bid, "supports")
                      + self.graph.incoming(bid, "contradicts")
                      + self.graph.incoming(bid, "generalizes")):
                ev = event_by_id.get(e["fragment_id"])
                if ev:
                    emo = emo_map.get(ev["id"], ev["metadata"].get("emotional_weight", 0.0))
                    linked_emos.append(emo)
            if linked_emos:
                direct_target[bid] = _clamp(0.5 + 0.15 * sum(linked_emos))

        # 链式传导
        final_strength: dict[str, float] = dict(old_strength)
        for bid, tgt in direct_target.items():
            delta = tgt - old_strength[bid]
            if abs(delta) < 1e-4:
                continue
            # 向上（outgoing generalizes）和向下（incoming generalizes）各 2 层
            neighbors: set[str] = set(self.graph.traverse_up(bid, depth=2))
            visited, queue = {bid}, [(bid, 0)]
            while queue:
                cur, d = queue.pop(0)
                if d >= 2:
                    continue
                for e in self.graph.incoming(cur, "generalizes"):
                    nid = e["fragment_id"]
                    if nid not in visited:
                        visited.add(nid); neighbors.add(nid); queue.append((nid, d + 1))

            for nb in neighbors:
                if nb not in belief_ids or nb == bid or nb in direct_target:
                    continue
                # 邻居以自身原始 strength 为基准，朝同向偏移 delta 的一半
                contributed = old_strength.get(nb, 0.5) + delta * 0.5
                cur_val     = final_strength.get(nb, old_strength[nb])
                final_strength[nb] = _clamp(
                    min(cur_val, contributed) if delta < 0 else max(cur_val, contributed)
                )

        # ⚠️ v8.2 蓝图遗留：下方 updated = sum(...) 块会副作用调用 update_strength，
        #    随即被"改为正常循环"的重写覆盖。双写幂等、count 被覆盖，行为等价。
        #    按"算法不变"要求逐字保留，不清理。
        updated = sum(
            1 for bid, new_s in final_strength.items()
            if abs(new_s - old_strength[bid]) > 0.01
            and not self.store.update_strength(bid, new_s)  # update_strength 返回 None
        )
        # 上面写法有问题，改为正常循环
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
                    sign = 1.0 if b_type in ("seed", "pattern") else -0.5
                else:
                    sign = 1.0 if b_type in ("contradiction", "tension") else -0.5
                weighted.append(sign * b_str * e["weight"])

            if not weighted:
                continue
            new_s = _clamp(0.3 + 0.5 * sum(weighted) / max(len(weighted), 1))
            old_s = gf["metadata"].get("strength", 0.5)
            if abs(new_s - old_s) > 0.01:
                self.store.update_strength(gf["id"], new_s)
                updated += 1

        if updated:
            print(f"  [Reorganize/Goal] 更新 {updated} 个目标 strength")

    # ── 再固化 ───────────────────────────────

    def _reorder_by_field_relevance(self, experiences: list[dict]) -> list[dict]:
        """
        候选经历按场语义中心重排序（Change 逐一解决 ②，从 reconsolidate 内联
        代码抽出，便于独立单元测试，不必启动真实 LLM 才能验证这段逻辑）。

        场为空（field_center() 返回 None，冷启动或场刚清空）时原样返回，
        不强行打乱输入顺序——调用方传入的顺序（当前是按 created_at DESC）
        在场空时仍是合理的退化行为。
        """
        field_vec = self.runtime.field_center()
        if field_vec is None:
            return experiences

        def _relevance(exp: dict) -> float:
            emb = self.store._enc.encode(exp["content"], normalize_embeddings=True)
            return float(np.dot(emb, field_vec))

        return sorted(experiences, key=_relevance, reverse=True)

    def _prioritized_beliefs(self, types: tuple[str, ...], limit: int) -> list[dict]:
        """
        信念/矛盾候选池：场内当前激活的优先，不足时用结构存在但未激活的
        静态池补齐（Change 逐一解决 ①）。

        activation_snapshot() 本身已按 field_activation 降序返回，直接
        按类型筛选即可，不需要额外排序。静态池兜底确保场稀疏时（冷启动、
        或长时间没有相关对话导致场里恰好没激活这类碎片）reconsolidate
        不会因此无货可用——这是对旧版"get_by_type 前 N 条"行为的加强，
        不是替换：场活跃时优先反映"此刻真的在意什么"，场空时退化为旧版
        "结构上存在什么"，任何情况下都至少不比旧版差。
        """
        active = [f for f in self.runtime.activation_snapshot(limit=50, threshold=0.05)
                  if f["metadata"].get("fragment_type") in types]
        if len(active) >= limit:
            return active[:limit]
        active_ids  = {f["id"] for f in active}
        static_pool = self.store.get_by_type(list(types), limit=limit * 2)
        padding     = [f for f in static_pool if f["id"] not in active_ids]
        return (active + padding)[:limit]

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

        场连接（此前的架构缺口，现已修正）
          "当前叙事框架"曾经是三处静态查询拼出来的：get_by_type 按类型
          抓前 10 条（无关此刻是否还被想起）、archive 按时间倒序取最近
          4 条（无关此刻是否语义相关）、neighbor 检索完全绕过 runtime。
          这与整个项目"叙事场参与感知"的核心原则不一致——reconsolidate
          恰恰是最应该读场的地方：它的前提就是"当前框架导致旧记忆被
          重新解读"，而"当前框架"现在有了具体所指（runtime 的激活分布
          与 mood），不该还靠类型/时间做替代。修正为：
            · 候选经历按场语义中心重新排序（field_center 为空即冷启动
              时保留原有的按时间倒序，不强行改变）
            · belief/conflict 上下文改为 _prioritized_beliefs（场活跃
              优先，静态池兜底）
            · system prompt 显式注入 mood() 摘要
          neighbor 检索维持 store.activate（纯语义近邻查找），未接入
          场——这是"找什么客观上与这段记忆相关"，不该被此刻心情调制，
          道理与 extract_edges/reorganize 的焦点集构建刻意不接场相同。
        """
        fresh = self.archive.get_fresh(min_retention=0.5)
        if not fresh:
            return 0

        # 候选经历按场语义中心重排序：场此刻在关注什么，决定哪些旧记忆
        # 更容易被重新提起——这是"情绪一致性再固化"在输入端的实现，
        # 取代原来单纯的"最近优先"。field_center 为空（冷启动/场刚清空）
        # 时不重排，保留原有顺序，不让空场强行打乱经历选取。
        fresh = self._reorder_by_field_relevance(fresh)

        # 信念/矛盾上下文：场活跃优先，静态池兜底（见 _prioritized_beliefs）
        conflict_frags = self._prioritized_beliefs(("contradiction", "tension"), limit=10)
        belief_frags   = self._prioritized_beliefs(("seed", "pattern"), limit=10)
        all_beliefs    = conflict_frags + belief_frags
        if not all_beliefs:
            print("  [Reconsolidate] 无高层信念，跳过")
            return 0

        belief_ctx = "\n".join(
            f"[{f['id'][:8]}|{f['metadata'].get('fragment_type','?')}|"
            f"str={f['metadata'].get('strength',0.5):.2f}"
            f"{'|act='+format(f['field_activation'],'.2f') if 'field_activation' in f else ''}] "
            f"{f['content']}"
            for f in all_beliefs
        )
        known_prefixes = {f["id"][:8] for f in all_beliefs}
        mood_str = str(self.runtime.mood())

        generated: list[dict] = []

        for exp in fresh[:4]:  # 每次 sleep 最多处理 4 条，控制 LLM 调用量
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
                "⚠️ 约束：\n"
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
                    f"当前信念框架：\n{belief_ctx}\n\n"
                    f"当前场情绪基调：{mood_str}",
                    temperature=0.4,
                )
            except Exception as ex:
                print(f"  [Reconsolidate] LLM 异常：{ex}")
                continue

            if not data.get("reconsolidated"):
                continue
            conf = data.get("confidence", 0.0)
            if conf < 0.75:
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
        self.graph.decay_edges(factor=0.98 ** days)
        self.archive.decay(days=days)
        archived = self.store.decay_fragments(
            factor=FRAGMENT_DECAY_FACTOR ** days,
            floor=FRAGMENT_ARCHIVE_FLOOR,
        )
        if archived:
            print(f"  [Decay] {archived} 个碎片软删除（archived）")
