"""对外入口：持有所有组件，提供 seed/perceive/sleep/dump。"""
from pathlib import Path
from .archive import ExperienceArchive
from .config import DEEPSEEK_URL
from .graph import NarrativeGraph
from .llm import DeepSeekLLM
from .offline import OfflineLoop
from .online import OnlineLoop
from .store import NarrativeStore
from .utils import _safe_chroma_name

# ══════════════════════════════════════════════════════════════
# 7. NarrativeFieldAgent  ──  完整入口
# ══════════════════════════════════════════════════════════════

class NarrativeFieldAgent:
    """
    对外入口。持有所有组件，提供 seed/perceive/sleep/dump 四类操作。

    典型用法：
      npc = NarrativeFieldAgent("老板娘", api_key)
      npc.seed("玩家在暴风雪中救了我女儿")
      npc.seed_goal("保护女儿不再受到伤害", valence="pursue")
      npc.perceive("玩家推开门走进酒馆")
      npc.sleep()
      npc.dump()

    数据目录结构（db_path）：
      db_path/
        chroma/   ← Chroma 向量库（NarrativeStore）
        graph.db  ← SQLite（NarrativeGraph 边表 + ExperienceArchive 经历表 + meta）
    """

    def __init__(self, npc_name: str, api_key: str | None = None,
                 base_url: str = DEEPSEEK_URL, db_path: str = "./ng_db"):
        Path(db_path).mkdir(parents=True, exist_ok=True)
        store   = NarrativeStore(_safe_chroma_name(npc_name), f"{db_path}/chroma")
        graph   = NarrativeGraph(f"{db_path}/graph.db")
        archive = ExperienceArchive(f"{db_path}/graph.db")
        llm     = DeepSeekLLM(api_key=api_key, base_url=base_url)

        self.store    = store
        self.graph    = graph
        self.archive  = archive
        self.online   = OnlineLoop(store, graph, llm, npc_name)
        self.offline  = OfflineLoop(store, graph, archive, llm)
        self.npc_name = npc_name

    def seed(self, content: str, abstraction_score: float = 0.0,
             strength: float = 0.5) -> str:
        """
        注入种子碎片（seed 类型）。
        seeds 是手工设置的初始叙事基础，不进入 ExperienceArchive，不参与再固化。
        importance / emotional_weight 不由调用方提供，由 reorganize 步骤结构派生。
        """
        return self.store.add(content, abstraction_score=abstraction_score,
                              fragment_type="seed", strength=strength)

    def seed_goal(self, content: str, valence: str = "pursue",
                  strength: float = 0.5) -> str:
        """
        注入持久化目标（goal 类型）。

        Goal 是意志向量，不是事实描述，不参与 generalizes 层高算法。
        abstraction_score 固定为 0.4（介于事件和信念之间），不被 reorganize ④ 覆写。
        strength 初始值由调用方设定，由 reorganize ⑧ 步的 motivates 边信念强度结构派生。

        valence:
          "pursue"  追求型目标，正面信念 motivates 时目标越强
          "avoid"   回避型目标，负面信念 motivates 时目标越强
        """
        return self.store.add(content, abstraction_score=0.4,
                              fragment_type="goal", strength=strength, valence=valence)

    def seed_edge(self, src_id: str, tgt_id: str,
                  relation: str, weight: float = 1.0):
        """手工建边（用于 seed/goal 阶段注入已知叙事关系）。"""
        self.graph.add_edge(src_id, tgt_id, relation, weight)

    def perceive(self, scene: str) -> dict:
        """在线感知：处理一次场景输入，返回 NPC 响应，并将场景记录到 buffer。"""
        result = self.online.process(scene)
        self.offline.log(f"场景：{scene}")
        return result

    def sleep(self, days: float = 1.0):
        """离线整合：执行完整的 compress → reorganize → reconsolidate → decay 流程。"""
        print(f"\n[{self.npc_name}] ── Offline Loop ──")
        new_frags = self.offline.compress_and_store()
        print(f"  Compression   : {len(new_frags)} Fragment")
        n_edges   = self.offline.extract_edges(new_frags)
        print(f"  EdgeExtract   : {n_edges} Edge")
        n_reorg   = self.offline.reorganize()
        print(f"  Reorganize    : {n_reorg} 新增（Edge + Fragment）")
        # Reconsolidation 在 Reorganize 之后（信念最新）、Decay 之前（不提前软删触发框架）
        n_recon   = self.offline.reconsolidate()
        print(f"  Reconsolidate : {n_recon} 再固化碎片")
        self.offline.decay(days=days)
        print(f"  Store={self.store.count()} Fragment | "
              f"Graph={self.graph.edge_count()} Edge | "
              f"Archive={self.archive.count()} 原始经历\n")

    def dump(self):
        """打印当前叙事场全貌（碎片 + 目标 motivates 边 + 边摘要）。"""
        _BADGE = {"seed": "◇", "pattern": "◆", "contradiction": "⚡",
                  "tension": "〰", "goal": "◎", "neutral": "·", "archived": "✗"}
        active = self.store.count_active()
        print(f"\n{'═'*72}")
        print(f"  {self.npc_name} — Narrative Field  "
              f"[{active} active / {self.store.count()} total | {self.graph.edge_count()} edge]")
        print("  ◇seed ◆pattern ⚡contradiction 〰tension ◎goal ·neutral ✗archived")
        print("  str=信念/目标强度  ret=留存率")
        print(f"{'═'*72}")

        frags = self.store.get_all(active_only=False)
        frags.sort(key=lambda x: (
            x["metadata"].get("fragment_type") == "archived",
            x["metadata"].get("fragment_type") != "goal",
            -x["metadata"].get("strength", 0) if x["metadata"].get("fragment_type") == "goal"
            else x["metadata"].get("abstraction_score", 0),
        ))

        for f in frags:
            ftype = f["metadata"].get("fragment_type", "neutral")
            strg  = f["metadata"].get("strength", 0.5)
            imp   = f["metadata"].get("importance", 0.5)
            emo   = f["metadata"].get("emotional_weight", 0.0)
            ret   = f["metadata"].get("retention", 1.0)
            abs_  = f["metadata"].get("abstraction_score", 0)
            prov  = len(self.graph.provenance(f["id"]))

            str_mark = ""
            if ftype == "goal":
                v = f["metadata"].get("valence", "pursue")
                l = "↑追" if strg > 0.6 else "↓弱" if strg < 0.4 else "～"
                str_mark = f" str={strg:.2f}{l}({'追求' if v=='pursue' else '回避'})"
            elif ftype in ("seed", "pattern"):
                l = "↑信" if strg > 0.6 else "↓疑" if strg < 0.4 else "～纠"
                str_mark = f" str={strg:.2f}{l}"

            print(
                f"  {_BADGE.get(ftype,'·')} "
                f"[{f['id'][:8]} abs={abs_:.2f} imp={imp:.2f} emo={emo:+.2f}"
                f"{str_mark}"
                f"{'' if ret >= 0.99 else f' ret={ret:.2f}'}"
                f"] {f['content'][:38]}"
                f"{'  ←' + str(prov) + '源' if prov else ''}"
            )

        # 目标的 motivates 入边
        goal_frags = [f for f in frags if f["metadata"].get("fragment_type") == "goal"]
        if goal_frags:
            print("\n  ── Goal motivates ──")
            for gf in goal_frags:
                for e in sorted(self.graph.incoming(gf["id"], "motivates"),
                                key=lambda x: x["weight"], reverse=True)[:4]:
                    srcs = self.store.get_by_ids([e["fragment_id"]])
                    src_txt = srcs[0]["content"][:28] if srcs else "?"
                    print(f"    [{src_txt}] --motivates--> [{gf['content'][:28]}]"
                          f"  w={e['weight']:.2f}")

        print(f"\n  ── Edges (top 15) ──")
        for e in self.graph.dump()[:15]:
            print(f"  {e['src']} --[{e['rel']}]--> {e['tgt']}  w={e['w']}")
        print(f"{'═'*72}\n")


