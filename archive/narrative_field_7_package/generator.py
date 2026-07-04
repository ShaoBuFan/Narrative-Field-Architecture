"""
NPC 生成器：模板 + 用户填表 → 确定性播种，零 LLM token 初始化数值层。

设计
────
demo（narrative_field_7.0.py 阶段1）的手工播种模式被固化为角色模板：
  模板信念（seed） → belief_edges（generalizes 信任层）
  用户记忆（seed 事件） → supports 主信念 + 首条记忆 generalizes 顶点信念
  目标（goal） → motivates（信念/事件 → 目标）

generate_npc 完成播种后，若 init_derive=True，直接跑 reorganize 的 ④-⑧
（纯结构派生，无 LLM）：抽象度 / importance / emotional_weight / 信念 strength /
目标 strength。新 NPC 第一轮 perceive 不再是"平"的。

零 token 原则与 [[narrative-field-architecture]] 一致：LLM 只提供内容与置信度，
所有数值结构派生。
"""

import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from .agent import NarrativeFieldAgent
from .config import CONFIG
from .utils import _clamp, _safe_chroma_name


# ══════════════════════════════════════════════════════════════
# 角色模板
# ══════════════════════════════════════════════════════════════

@dataclass
class RoleTemplate:
    """角色模板：固定信念框架与默认目标/记忆，用户可覆盖记忆与目标。

    beliefs[-1] 是顶点信任信念（事件 generalizes 指向它）。
    belief_edges / goal_motivates 的下标分别基于 beliefs / 最终目标列表。
    """
    key: str                                              # "innkeeper"
    label: str                                            # "老板娘"
    description: str
    beliefs: list[tuple[str, float]]                      # [(content, strength)]
    belief_edges: list[tuple[int, int, str, float]]       # (src_idx, tgt_idx, relation, weight)
    primary_belief_idx: int = 0                           # 用户记忆 supports 指向此信念
    default_goals: list[tuple[str, str, float]] = field(default_factory=list)      # [(content, valence, strength)]
    goal_motivates: list[tuple[int, int, float]] = field(default_factory=list)     # (belief_idx, goal_idx, weight)
    default_memories: list[tuple[str, float]] = field(default_factory=list)        # [(content, strength)]


TEMPLATES: dict[str, RoleTemplate] = {}


def _register(tpl: RoleTemplate) -> RoleTemplate:
    TEMPLATES[tpl.label] = tpl
    return tpl


# ── 老板娘（权威示例，精确复刻 demo 阶段1 拓扑）──
_register(RoleTemplate(
    key="innkeeper", label="老板娘",
    description="酒馆老板娘，独自带着女儿经营酒馆，见惯人情冷暖。",
    beliefs=[
        ("玩家总是在我最困难时出现", 0.5),   # idx 0 — 主信念
        ("我信任这个玩家",           0.5),   # idx 1 — 顶点信任
    ],
    belief_edges=[
        (0, 1, "generalizes", 0.90),          # 主信念 → 信任
    ],
    primary_belief_idx=0,
    default_goals=[
        ("保护女儿不再受到伤害",     "pursue", 0.55),  # idx 0
        ("守护酒馆和自身尊严",       "pursue", 0.50),  # idx 1
        ("不再轻信任何人的表面好意", "avoid",  0.25),  # idx 2
    ],
    goal_motivates=[
        (1, 0, 0.70),   # 信任 → 保护女儿
        (0, 1, 0.70),   # 主信念 → 尊严
    ],
    default_memories=[
        ("玩家在暴风雪中救了我女儿",     0.5),
        ("玩家借给我100金币渡过难关",   0.5),
        ("玩家帮我赶走了骚扰我的醉汉", 0.5),
    ],
))

# ── 守卫 ──
_register(RoleTemplate(
    key="guard", label="守卫",
    description="城门守卫，忠于职守，看重战友之间的托付。",
    beliefs=[
        ("玩家从不畏惧强敌", 0.5),           # idx 0 — 主信念
        ("我敬重这个玩家",   0.5),           # idx 1 — 顶点敬意
    ],
    belief_edges=[
        (0, 1, "generalizes", 0.90),
    ],
    primary_belief_idx=0,
    default_goals=[
        ("守住院门的安宁",             "pursue", 0.55),
        ("成为值得托付后背的战友",     "pursue", 0.50),
        ("不再因疏忽让同伴蒙受损失",   "avoid",  0.25),
    ],
    goal_motivates=[
        (1, 0, 0.70),
        (0, 1, 0.70),
    ],
    default_memories=[
        ("玩家和我并肩守住了被围攻的院门", 0.5),
        ("玩家在寒冬把口粮分给我一半",     0.5),
        ("玩家替我挡下过一次暗箭",         0.5),
    ],
))

# ── 商人 ──
_register(RoleTemplate(
    key="merchant", label="商人",
    description="行商多年的商人，精明但重信誉，把长期伙伴看得比单笔买卖重。",
    beliefs=[
        ("玩家做买卖从不欺我",   0.5),       # idx 0 — 主信念
        ("我视玩家为长期伙伴",   0.5),       # idx 1 — 顶点伙伴关系
    ],
    belief_edges=[
        (0, 1, "generalizes", 0.90),
    ],
    primary_belief_idx=0,
    default_goals=[
        ("把商路扩展到北方",           "pursue", 0.55),
        ("守住信誉与家底",             "pursue", 0.50),
        ("不再被表面高价蒙蔽",         "avoid",  0.25),
    ],
    goal_motivates=[
        (1, 0, 0.70),
        (0, 1, 0.70),
    ],
    default_memories=[
        ("玩家在一笔亏本买卖里仍按约定付了款", 0.5),
        ("玩家帮我识破过一次以次充好的货物",   0.5),
        ("玩家引荐我认识了一条新的商路",       0.5),
    ],
))


# ══════════════════════════════════════════════════════════════
# 零 token 数值派生（复刻 reorganize ④-⑧）
# ══════════════════════════════════════════════════════════════

def _derive_structure_no_llm(npc: NarrativeFieldAgent) -> None:
    """直接跑 reorganize 的 ④-⑧（纯结构派生，无 LLM），让新 NPC 数值层就位。

    复刻 offline.py:298-330，但不触发 ②（批量边提取）③（pattern 生成）这两步烧 token 的环节。
    """
    g = npc.graph
    st = npc.store
    off = npc.offline

    # ④ 抽象度合成（goal 不参与）
    score_map = g.compute_all_abstraction_scores()
    all_frags = st.get_all(limit=CONFIG.reorganize.get_all_limit)
    for f in all_frags:
        if f["metadata"].get("fragment_type") == "goal":
            continue
        st.update_abstraction_score(f["id"], score_map.get(f["id"], 0.0))

    # ⑤ importance（入度派生）
    for f in all_frags:
        deg = g.in_degree(f["id"], ("generalizes", "supports", "causes"))
        st.update_metadata(f["id"], importance=_clamp(
            CONFIG.importance.base + CONFIG.importance.per_degree * deg))

    # ⑥ emotional_weight
    emo_map = off._derive_emotional_weights(all_frags)
    # ⑦ 信念 strength
    off._update_belief_strengths(all_frags, emo_map)
    # ⑧ 目标 strength
    off._update_goal_strengths()

    # 标记已重组，避免恢复后 sleep 退化为全量扫描
    g.set_meta(off.META_LAST_REORG, int(time.time()))


# ══════════════════════════════════════════════════════════════
# 生成器
# ══════════════════════════════════════════════════════════════

def _resolve_db_path(name: str, db_path: str | None) -> str:
    """解析数据目录：显式传入优先，否则 db_root/{slug}。"""
    if db_path:
        return db_path
    return f"{CONFIG.interaction.db_root}/{_safe_chroma_name(name)}"


def _wipe_db(db_path: str) -> None:
    """擦除该 NPC 的数据目录（仅限 db_root 之下，防误删）。"""
    root = Path(CONFIG.interaction.db_root).resolve()
    target = Path(db_path).resolve()
    # 护栏：拒绝擦 db_root 之外或上游路径
    try:
        target.relative_to(root)
    except ValueError:
        raise ValueError(
            f"拒绝擦除 db_root 之外的目录：{db_path}（root={root}）。"
            f"如需自定义路径，请确保它在 {root} 之下。"
        )
    shutil.rmtree(target, ignore_errors=True)


def _parse_goals(text: str | None) -> list[tuple[str, str]] | None:
    """解析目标文本：每行 '内容|pursue或avoid'。空文本返回 None（用模板默认）。"""
    if not text or not text.strip():
        return None
    goals: list[tuple[str, str]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if "|" in line:
            content, val = line.rsplit("|", 1)
            val = val.strip().lower()
            if val not in ("pursue", "avoid"):
                val = "pursue"
            goals.append((content.strip(), val))
        else:
            goals.append((line, "pursue"))
    return goals or None


def generate_npc(
    template_name: str,
    name: str,
    background: str = "",
    memories: list[str] | None = None,
    goals: list[tuple[str, str]] | None = None,
    db_path: str | None = None,
    api_key: str | None = None,
    init_derive: bool = True,
) -> NarrativeFieldAgent:
    """
    模板 + 用户填表 → 确定性播种生成 NPC。

    参数
      template_name  TEMPLATES 的 label（如 "老板娘"）
      name           NPC 名字（恢复时必须完全一致）
      background     一句话背景（可选）
      memories       用户记忆列表；None → 用模板默认
      goals          用户目标 [(content, valence)]；None → 用模板默认
      db_path        数据目录；None → db_root/{slug}
      api_key        LLM key；None → 走 env/settings 回退
      init_derive    True → 零 token 跑 ④-⑧ 初始化数值层

    返回就绪的 NarrativeFieldAgent。
    """
    if template_name not in TEMPLATES:
        raise ValueError(f"未知模板：{template_name}（可选：{list(TEMPLATES.keys())}）")
    if not name or not name.strip():
        raise ValueError("NPC 名字不能为空")
    tpl = TEMPLATES[template_name]
    name = name.strip()

    db = _resolve_db_path(name, db_path)
    _wipe_db(db)  # 新建模式：擦该 NPC 目录

    # 构造 agent（缺 key 时 SystemExit 转 ValueError，便于 UI 捕获）
    try:
        npc = NarrativeFieldAgent(name, api_key=api_key, db_path=db)
    except SystemExit as e:
        raise ValueError(str(e)) from e

    # ① 背景（无边的风味碎片，可被相关性激活）
    if background and background.strip():
        npc.seed(f"背景：{background.strip()}", abstraction_score=0.0, strength=0.3)

    # ② 模板信念 + 信念内部边
    belief_fids = [npc.seed(c, strength=s) for c, s in tpl.beliefs]
    for si, ti, rel, w in tpl.belief_edges:
        npc.seed_edge(belief_fids[si], belief_fids[ti], rel, w)

    # ③ 记忆（用户 > 模板默认），seed 成事件
    if memories:
        mem_specs = [(c, 0.5) for c in memories if c and c.strip()]
    else:
        mem_specs = list(tpl.default_memories)
    if not mem_specs:
        raise ValueError("至少需要一条记忆（用户提供或模板默认）")
    mem_fids = [npc.seed(c, abstraction_score=0.0, strength=s) for c, s in mem_specs]

    # ④ 事件 → 信念 自动布线
    primary = belief_fids[tpl.primary_belief_idx]
    apex = belief_fids[-1]
    for i, mfid in enumerate(mem_fids):
        w = _clamp(max(0.70, 0.90 - 0.05 * i), lo=0.0, hi=1.0)
        npc.seed_edge(mfid, primary, "supports", w)
    # 仅首条记忆 → 顶点信念 generalizes（复刻 demo f1→f_trust）
    npc.seed_edge(mem_fids[0], apex, "generalizes", 0.80)

    # ⑤ 目标（用户 > 模板默认）
    user_overrode_goals = goals is not None
    if user_overrode_goals:
        goal_specs = [(c, v, 0.5) for c, v in goals]  # type: ignore[union-attr]
    else:
        goal_specs = list(tpl.default_goals)
    goal_fids = [npc.seed_goal(c, valence=v, strength=s) for c, v, s in goal_specs]

    # ⑥ motivates 布线
    if goal_fids:
        if not user_overrode_goals:
            # 模板下标对齐
            for bi, gi, w in tpl.goal_motivates:
                if bi < len(belief_fids) and gi < len(goal_fids):
                    npc.seed_edge(belief_fids[bi], goal_fids[gi], "motivates", w)
        else:
            # 用户改了目标：顶点信念 → 每个目标均匀布线
            for gfid in goal_fids:
                npc.seed_edge(apex, gfid, "motivates", 0.70)
        # 始终：首条记忆 → 首个目标（复刻 demo f1→g_protect 0.90）
        npc.seed_edge(mem_fids[0], goal_fids[0], "motivates", 0.90)

    # ⑦ 零 token 数值派生
    if init_derive:
        _derive_structure_no_llm(npc)

    # ⑧ 写 profile.json（模板/背景/记忆/目标/创建时间，供角色卡展示与读档）
    _write_profile(db, name, template_name, background.strip(),
                   [m[0] for m in mem_specs],
                   [(c, v) for c, v, _ in goal_specs])

    return npc


def _write_profile(db_path: str, name: str, template: str, background: str,
                   memories: list[str], goals: list[tuple[str, str]]) -> None:
    """写 npc_db/{name}/profile.json。DB 不存模板/背景，这里补一份可读档案。"""
    profile = {
        "name": name,
        "template": template,
        "background": background,
        "memories": memories,
        "goals": [{"content": c, "valence": v} for c, v in goals],
        "created_at": int(time.time()),
    }
    Path(db_path, "profile.json").write_text(
        json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")


def read_profile(db_path: str) -> dict | None:
    """读 profile.json；不存在返回 None。"""
    p = Path(db_path, "profile.json")
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def resume_npc(name: str, db_path: str | None = None,
               api_key: str | None = None) -> NarrativeFieldAgent:
    """恢复已有 NPC（不擦库）。同 name + db_path 重新构造即重载全部记忆。"""
    if not name or not name.strip():
        raise ValueError("NPC 名字不能为空")
    name = name.strip()
    db = _resolve_db_path(name, db_path)
    try:
        npc = NarrativeFieldAgent(name, api_key=api_key, db_path=db)
    except SystemExit as e:
        raise ValueError(str(e)) from e
    return npc
