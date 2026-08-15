"""ActivationRuntime —— 叙事场运行时（核心活动状态，v8 新增）。

本模块逐字迁自 archive/narrative_field_v8.2.py 的 ActivationRuntime 类，
算法与默认常量保持不变（MOTIVATES_DECAY=0.85 / MIN_ACTIVATION=0.01 /
tick decay=0.50 / step decay=0.65 / evolve energy_floor=0.18 /
reactivate strength=0.45 / apply_goal_baseline floor_scale=0.6 等）。
"""
import numpy as np

from .context import NarrativeContext

# ══════════════════════════════════════════════════════════════
# ActivationRuntime  ──  叙事场运行时（核心活动状态）
# ══════════════════════════════════════════════════════════════

class ActivationRuntime:
    """
    叙事场运行时（Architecture Proposal vNext 核心）。

    这是整个系统"活着"的部分。
      NarrativeStore   提供节点内容
      NarrativeGraph   提供边结构（约束，不再是决定因素——见 evolve()）
      ActivationRuntime 维护叙事场当前的激活状态，且持久存在

    不是节点列表（Node List），而是激活分布（Activation Distribution）。
    每个节点在场中有一个连续激活值；激活在场中演化，不是离散的图搜索。

    v7.5 变更（持久化，对应评审第①点）：
      旧版每次 process()/perceive() 都 `ActivationRuntime(store, graph)` 新建一个，
      调用结束后随局部变量一起被丢弃——场在两次对话之间完全"失忆"，
      没有真正的连续性，名字叫 Runtime 但行为更像一次性工具函数集合。

      v7.5 起，NarrativeFieldAgent 持有唯一一个 ActivationRuntime 实例，
      OnlineLoop 和 OfflineLoop 共享同一个对象，贯穿 NPC 的整个生命周期。
      两个状态分层：
        持久状态（跨调用保留）   _act（激活分布）、_history（收敛检测用）
        单轮记账（每次调用清空） _injected_ids、_tension_pairs（见 begin_cycle）

      每次调用前先 tick()（被动衰减，代表两次交互之间流逝的时间），
      再 begin_cycle()（清空单轮记账，但不动持久激活分布），
      使得"刚才想到的事"在下一轮仍有残留，同时"这一轮具体关注了什么"
      不会因为场是持久的而被历史记录污染。

    使用模式（两条路径共用同一实例）：
      OfflineLoop.perceive()  编码循环（Encoding Loop）
        tick→begin_cycle→inject(pre-attentive)→evolve(自调制)→LLM
        →预测误差→reactivate→收敛→提交
      OnlineLoop.process()    思考焦点（Thinking Focus）
        tick→begin_cycle→inject(write_recency=True,真实回忆)
        →apply_goal_baseline→evolve(自调制)→snapshot→LLM→reactivate(回场)

    v8.0 变更：motivates 成为 step() 内第三条传播通道（trait/state 说明
    见模块顶部 docstring）。约定：motivates 边只应指向 goal 碎片，不应
    从 goal 碎片指出——goal 在这套传播里是终点（sink），不再向外扩散
    激活。这是一个文档化的图数据约定，不是运行时强制校验的规则。
    """
    PROPAGATE_RELS  = ("generalizes", "supports", "causes")
    TENSION_REL     = "contradicts"
    MOTIVATES_DECAY = 0.85  # 目标驱动衰减更慢——标准目标被触发后不该一步就消退
    MIN_ACTIVATION  = 0.01   # 低于此值的节点剪枝（稀疏表示）

    def __init__(self, store: "NarrativeStore", graph: "NarrativeGraph"):
        self._store   = store
        self._graph   = graph
        self._act:          dict[str, float]       = {}   # 持久激活分布
        self._history:       list[dict[str, float]] = []   # 最近 2 步历史（收敛检测用）
        self._injected_ids:  set[str]               = set()  # 本轮曾被 inject() 直接激活的节点
        self._tension_pairs: set[tuple[str, str]]   = set()  # 本轮检测到的矛盾对（已归一化）

    # ── 周期管理（v7.5 新增）──────────────────

    def tick(self, decay: float = 0.50) -> None:
        """
        被动衰减：代表两次感知/处理之间流逝的时间。

        只衰减，不传播——没有新刺激就没有新的联想链条，已有激活只是慢慢淡出。
        不计入 _history（这不是场状态演化的"一步"，只是时间流逝，
        不应被 convergence_score 当作一次有意义的状态变化）。

        decay 默认比 step() 的传播衰减更激进（0.50 vs 0.65）：
        一次"主动演化步"代表持续聚焦的一拍，一次"tick"代表注意力转移后的间隔，
        直觉上后者衰减更快——这是未经实测的启发式默认值，非精确推导。
        """
        self._act = {fid: s * decay for fid, s in self._act.items()
                     if s * decay >= self.MIN_ACTIVATION}

    def begin_cycle(self) -> None:
        """
        开始新一轮感知/思考周期。

        清空本轮的瞬时记账（曾注入的节点、检测到的张力对），
        但保留持久的激活分布 _act 与历史 _history——
        场本身"现在还在想什么"延续，只有"这一轮具体关注了什么"重新计数。

        不清空会导致：injected_ids 随对话轮数无限增长，最终人人都被标记为
        "直接感知"；tension_pairs 会让多轮之前已检测过的矛盾每轮都被重复
        在线强化，edge weight 无限膨胀。
        """
        self._injected_ids.clear()
        self._tension_pairs.clear()

    # ── 场动力学 ──────────────────────────────

    def inject(self, text: str, strength: float = 1.0,
               write_recency: bool = False) -> None:
        """
        激活注入：通过语义相似度找到场中最相关节点，注入初始激活。
        与已有激活取最大值——场只增不减，直到自然衰减。

        write_recency:
          True  ── 这是一次真实回忆（在线对话场景），命中碎片 retention 回血
                    （复述强化：想起一次，记忆更牢）
          False ── 只是感知扫描（离线编码场景），不应因新经历语义相关就
                    强化旧记忆的留存——默认值，对应原 compress_and_store 行为
        """
        if self._store.count() == 0:
            return
        seeds = self._store.activate(text, top_k=8, write_recency=write_recency)
        for f in seeds:
            s = f.get("attention", 0.5) * strength
            self._act[f["id"]] = max(self._act.get(f["id"], 0.0), s)
            self._injected_ids.add(f["id"])

    def step(self, decay: float = 0.65, modulate: bool = True) -> None:
        """
        场演化一步（场动力学，非图搜索）。

        三类边分别处理：
          PROPAGATE_RELS（方向性，outgoing-only）
            edge 贡献 = source_act × edge_weight，按场自身当前 mood 调制后衰减写入。
            自身衰减项（节点继续存在）不参与调制——持续存在不等于被重新联想到。
          TENSION_REL=contradicts（无向，outgoing+incoming 都查）
            矛盾节点固定激活进入场，不受调制——矛盾是客观图结构，不因心情而被屏蔽。
          motivates（方向性，outgoing-only，v8.0 新增）
            edge 贡献 = source_act × edge_weight × MOTIVATES_DECAY，固定写入不受
            mood 调制——目标是否被驱动取决于"什么触发了它"，不该被同一时刻的
            情绪基调放大或压制（信念/事件已经被 mood 调制过一次，不需要在
            传导给目标时再调制一次）。这条通道只把外部激活导入 goal 碎片，
            goal 本身不会作为传播源继续向外扩散（约定见类 docstring）。

        记录此步状态到历史（供 convergence_score 使用）。
        """
        mood = self.mood() if modulate else None

        # ① 收集本步候选：传播贡献（待调制）、目标驱动（固定）、张力命中（固定）
        propagated:     dict[str, float] = {}
        motivated_hits: dict[str, float] = {}
        tension_hits:   dict[str, float] = {}

        for fid, strength in self._act.items():
            for edge in self._graph.outgoing(fid):
                rel = edge["relation"]
                if rel in self.PROPAGATE_RELS:
                    nid, raw = edge["fragment_id"], strength * edge["weight"]
                    if raw > propagated.get(nid, 0.0):
                        propagated[nid] = raw
                elif rel == "motivates":
                    nid = edge["fragment_id"]
                    val = strength * edge["weight"] * self.MOTIVATES_DECAY
                    if val > motivated_hits.get(nid, 0.0):
                        motivated_hits[nid] = val

            for edge in (self._graph.outgoing(fid, self.TENSION_REL)
                         + self._graph.incoming(fid, self.TENSION_REL)):
                nid = edge["fragment_id"]
                self._tension_pairs.add(tuple(sorted((fid, nid))))
                fixed = max(strength * 0.5, 0.45)
                if fixed > tension_hits.get(nid, 0.0):
                    tension_hits[nid] = fixed

        # ② 自身衰减（不调制）
        nxt: dict[str, float] = {}
        for fid, strength in self._act.items():
            self_val = strength * decay
            if self_val >= self.MIN_ACTIVATION:
                nxt[fid] = max(nxt.get(fid, 0.0), self_val)

        # ③ 传播贡献：批量取 metadata/embedding，按场自身 mood 调制后写入
        if propagated:
            cand_ids  = list(propagated.keys())
            cand_meta = {f["id"]: f["metadata"] for f in self._store.get_by_ids(cand_ids)}
            emb_map: dict[str, np.ndarray] = {}
            if modulate and mood is not None and mood.semantic_center is not None:
                emb_map = self._store.get_embeddings_batch(cand_ids)

            for nid, raw in propagated.items():
                if modulate and mood is not None:
                    meta    = cand_meta.get(nid, {})
                    emo_mod = mood.emo_modulation(meta.get("emotional_weight", 0.0))
                    sem_mod = mood.sem_alignment(emb_map.get(nid))
                    val     = raw * emo_mod * sem_mod * decay
                else:
                    val = raw * decay
                if val >= self.MIN_ACTIVATION:
                    nxt[nid] = max(nxt.get(nid, 0.0), val)

        # ④ 张力命中固定写入（不受调制）
        for nid, val in tension_hits.items():
            nxt[nid] = max(nxt.get(nid, 0.0), val)

        # ⑤ 目标驱动固定写入（不受调制，理由见上方 docstring）
        for nid, val in motivated_hits.items():
            if val >= self.MIN_ACTIVATION:
                nxt[nid] = max(nxt.get(nid, 0.0), val)

        self._act = nxt
        # 只保留最近 2 步（收敛检测只需 prev vs curr）
        self._history = self._history[-1:] + [dict(nxt)]

    def evolve(self, max_steps: int = 5, decay: float = 0.65,
               modulate: bool = True, energy_floor: float = 0.18) -> int:
        """
        多步演化（Pre-attentive 激活阶段）。

        v7.5 变更（对应评审第③点：Graph 不应是决定传播远近的因素）：
          旧版固定执行 N 步，不论场的总能量是否早已衰竭——强弱刺激
          都被同一个步数砍断，"传多远"由调用方写死的常量决定，不是
          由激活本身决定。改为能量驱动：每步后检查能量，跌破 energy_floor
          即停止，max_steps 只是防止病态情况（如自激励环）无限循环的安全上限。

        v8.1 修正（实测发现的真实回归，非理论推演）：
          原实现检查 sum(self._act.values())——对整个持久场求和。v8.0 引入
          apply_goal_baseline 后，多个 goal 的背景基线累积起来的常驻能量
          可能单独就超过 energy_floor（例如 6 个 strength=0.5 的目标，
          floor_scale=0.6，背景基线总和=1.8，而 energy_floor 默认仅 0.15~0.20），
          导致"弱刺激提前停"这条 v7.5 的核心设计性质被静默破坏——不管本轮
          输入多弱，只要背景基线还在，全场绝对能量检查就几乎永远不会触发停止。
          这个问题不是靠读代码发现的，是写了对照测试实际测出来的：干净场
          下微弱刺激 1 步就停，加上背景目标后同样的微弱刺激跑到 4 步。

          修正：改为跟踪"相对于本次 evolve() 开始前场状态的净增量"
          （每个节点 current - baseline 取正部分，再求和），而不是全场绝对值。
          持续存在但未被本轮激发的背景节点（如未被触及的 goal 基线）只会
          随自身衰减而使 current < baseline，贡献 0（不会被计入，也不会被
          误当作"还有能量所以继续演化"的理由）；真正来自本轮传播的新增/
          增强激活才会被计入，只有它们衰竭到底才会停止演化。

        返回实际执行的步数（用于观测/调试，例如判断场是否在第一步就熄火）。
        """
        baseline = dict(self._act)   # 演化前的场状态快照，用于剥离背景常驻能量
        for i in range(max_steps):
            self.step(decay=decay, modulate=modulate)
            incremental = sum(
                max(0.0, s - baseline.get(fid, 0.0))
                for fid, s in self._act.items()
            )
            if incremental < energy_floor:
                return i + 1
        return max_steps

    def reactivate(self, text: str, strength: float = 0.45) -> None:
        """
        预测误差驱动的再激活（Architecture Proposal §7）。
        不是拒绝解释，而是让场扩展去理解它：
        将解释文本注入场，再演化一步，场的激活轮廓更新。
        """
        self.inject(text, strength=strength, write_recency=False)
        self.step(decay=0.55)

    def apply_goal_baseline(self, floor_scale: float = 0.6) -> None:
        """
        标准目标基线（Chronic Goal Accessibility，v8.0 新增）。

        goal 碎片不该只在被语义匹配或 motivates 传播命中时才进入场——
        一个结构强度很高的标准目标（比如"保护女儿"），即使这一刻的场景
        完全没提到相关内容，也该有一定的背景在场，就像人不需要被提醒
        也会持续惦记重要的事。这条方法就是把这份"背景惦记"写进场：
        每个 goal 碎片获得 floor = 结构 strength × floor_scale 的激活下限
        （与已有激活取 max，不会压低已经因为 motivates 传播而更强的目标）。

        调用边界（刻意限定，不是遗漏）：
          只在 OnlineLoop.process() 调用，不在 OfflineLoop.perceive() 调用。
          编码新经历时若混入"我想要什么"的动机基线，等于让解释系统性地
          偏向目标一致的方向（motivated reasoning），这正是本项目一直在
          防范的编码幻觉的另一种形式，所以刻意不在感知阶段启用。
          与之相对，motivates 边的传播（见 step()）两个循环都启用不受限——
          那是"这条具体被激活的内容恰好指向某个目标"的证据驱动结果，
          不是无条件的背景偏置，两个阶段都合理。
        """
        for g in self._store.get_by_type(["goal"], limit=50):
            floor = g["metadata"].get("strength", 0.5) * floor_scale
            if floor > self._act.get(g["id"], 0.0):
                self._act[g["id"]] = floor

    # ── 张力（矛盾）──────────────────────────

    def tensions(self) -> list[tuple[str, str]]:
        """本次运行期间检测到的所有矛盾对（已去重归一化，双向只计一次）。"""
        return list(self._tension_pairs)

    def tension_node_ids(self) -> set[str]:
        """当前仍在场中、因矛盾边而被激活的节点 id 集合。"""
        touched = {n for pair in self._tension_pairs for n in pair}
        return touched & set(self._act.keys())

    @property
    def injected_ids(self) -> set[str]:
        """曾被 inject() 直接激活的节点 id（区别于传播/张力带入场的节点）。"""
        return set(self._injected_ids)

    # ── 收敛检测 ──────────────────────────────

    @property
    def convergence_score(self) -> float:
        """
        场状态收敛分数（Architecture Proposal §9 核心改进）。

        比较最近两步激活分布的余弦相似度：
          1.0 → 场完全稳定
          0.0 → 场剧烈变化

        与旧版 embedding cosine 的区别：
          旧：比较 LLM 解释文本的语义接近度（间接，测量解释相似度）
          新：直接比较场的激活分布（直接，测量场的稳定性）
          稳定的应该是场，不是 embedding。
        """
        if len(self._history) < 2:
            return 0.0
        prev, curr = self._history[-2], self._history[-1]
        keys = list(set(prev) | set(curr))
        if not keys:
            return 1.0
        pv = np.array([prev.get(k, 0.0) for k in keys], dtype=np.float32)
        cv = np.array([curr.get(k, 0.0) for k in keys], dtype=np.float32)
        pn, cn = np.linalg.norm(pv), np.linalg.norm(cv)
        if pn < 1e-6 or cn < 1e-6:
            return 0.0
        return float(np.dot(pv / pn, cv / cn))

    # ── 快照与接口 ────────────────────────────

    # ── 状态层（v7.5 新增：与渲染层分离，对应评审第②点）────

    def state(self, limit: int | None = None, threshold: float = 0.0) -> list[tuple[str, float]]:
        """
        纯激活状态切片：[(fragment_id, activation_score), ...]，按强度降序。

        这是真正的 ActivationState——只读内存中的 _act 字典，
        不触发任何 store I/O（不取 content，不取 metadata）。

        与 activation_snapshot() 的区别（评审第②点：State 与 Prompt 渲染应分层）：
          state()              纯数据层：场此刻"哪些节点、多强"，无 I/O
          activation_snapshot() 渲染层：在 state() 基础上批量取回内容/元数据，
                                 是"为了给 LLM 看"而做的物化，不是状态本身
        其余只需要纯激活值的调用方（如 tension_node_ids、field_center 的
        筛选逻辑）应优先用 state() 而非 activation_snapshot()，避免不必要的
        store 调用。
        """
        ids = sorted(
            (fid for fid, s in self._act.items() if s >= threshold),
            key=lambda k: -self._act[k]
        )
        if limit is not None:
            ids = ids[:limit]
        return [(fid, self._act[fid]) for fid in ids]

    def activation_snapshot(self, limit: int = 10, threshold: float = 0.08) -> list[dict]:
        """
        激活快照（渲染层）：state() 的物化版本，附带 content/metadata。

        注意命名：这不是"Context"，而是叙事场激活状态的渲染产物。
        "Context"意味着 Prompt；"Snapshot"意味着场在此刻的真实激活分布
        被取出来给人/LLM 看的样子——状态本身是 state()，这里只是渲染它。
        """
        ids = [fid for fid, _ in self.state(limit=limit, threshold=threshold)]
        if not ids:
            return []
        frags = self._store.get_by_ids(ids)
        for f in frags:
            f["field_activation"] = self._act.get(f["id"], 0.0)
        return sorted(frags, key=lambda x: x["field_activation"], reverse=True)

    def snapshot_string(self, limit: int = 8) -> str:
        """激活快照的文本表示，注入 LLM prompt。"""
        frags = self.activation_snapshot(limit)
        if not frags:
            return ""
        return "\n".join(
            f"  [{f['metadata'].get('fragment_type','?')}|"
            f"act={f['field_activation']:.2f}|"
            f"str={f['metadata'].get('strength', 0.5):.2f}] {f['content']}"
            for f in frags
        )

    def _content_frags(self, threshold: float = 0.08) -> list[dict]:
        """
        内容层激活快照——排除 goal 类型（v8.0 新增，mood()/field_center() 共用）。

        goal 是动机/意志表达（"保护女儿"），不是对"发生了什么"的描述。
        mood() 的情感基调/语义中心、field_center() 的预测误差比较对象，
        两者的语义都是"当前场在关注的内容"，混入 goal 会引入范畴噪声——
        goal 恒定 emotional_weight=0.0（见模块 docstring Known Limitations），
        混入会把情感基调稀释向中性；goal 措辞是祈使/意图式而非描述式，
        混入语义中心会让"新经历解释是否匹配场内容"的比较变得不准确。
        """
        frags = self.activation_snapshot(threshold=threshold)
        return [f for f in frags if f["metadata"].get("fragment_type") != "goal"]

    def field_center(self) -> "np.ndarray | None":
        """
        场的语义中心向量（用于预测误差计算）。
        激活强度加权的 embedding 均值，归一化。已排除 goal（见 _content_frags）。
        """
        frags = self._content_frags()
        if not frags:
            return None
        ids     = [f["id"] for f in frags]
        emb_map = self._store.get_embeddings_batch(ids)
        embs, weights = [], []
        for f in frags:
            e = emb_map.get(f["id"])
            if e is not None:
                embs.append(e)
                weights.append(f["field_activation"])
        if not embs:
            return None
        w   = np.array(weights, dtype=np.float32)
        raw = (np.stack(embs) * w[:, None]).sum(axis=0)
        nrm = np.linalg.norm(raw)
        return raw / nrm if nrm > 1e-6 else raw

    def mood(self) -> NarrativeContext:
        """
        场自身当前的情感/语义状态——不是外部传入的快照，是场自己的状态读数。

        计算自当前激活分布（已排除 goal，见 _content_frags），用于：
          · step() 内部自调制（情感轴/语义轴影响传播强度）
          · 对外暴露场的"心情"摘要（OnlineLoop 用于 prompt 的语气描述）

        v8.0 修正：build_context() 原本按 attention 键取权重，但这里传入的
        frags 用的是 field_activation 键，两者对不上会静默 fallback 成
        权重全为 1.0（见模块 docstring v8.0 变更②）——已在 build_context()
        里加了键名兼容，这里的调用不用改，但结果现在才是真正按激活强度
        加权的，此前一直是未加权平均。
        """
        frags = self._content_frags()
        return self._store.build_context(frags) if frags else NarrativeContext(0.0, None)
