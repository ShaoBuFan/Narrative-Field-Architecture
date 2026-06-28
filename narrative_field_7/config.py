"""配置 schema 与加载器：从 settings.json 读取可调变量，缺失键回退 dataclass 默认。"""
import json
from dataclasses import dataclass, field, fields, is_dataclass, MISSING
from pathlib import Path
from typing import Literal

# ══════════════════════════════════════════════════════════════
# 配置：从 settings.json 读取可调变量，缺失键回退到 dataclass 默认
# ══════════════════════════════════════════════════════════════

# 关系类型（motivates 是信念→目标的专属边，不参与普通叙事推理）
RelationType = Literal["supports", "causes", "contradicts", "generalizes", "motivates"]


# 用嵌套 dataclass 做类型化 schema：既是默认值，又给 Pylance/IDE 完整补全。
# settings.json 结构与之逐字段对应；缺字段自动回退到这里的默认。
@dataclass
class EmbeddingCfg:
    model: str = "D:/CodeProject/AI/AiNPC/bge-m3"


@dataclass
class LLMCfg:
    model:    str = "deepseek-v4-pro"
    base_url: str = "https://api.deepseek.com"
    api_key:  str = ""  # 可选；留空时按 env 回退（DEEPSEEK_API_KEY → OPENAI_API_KEY）


@dataclass
class EdgesCfg:
    confidence_threshold: float = 0.80
    reinforce_step:       float = 0.20
    reinforce_bonus:      float = 0.10
    weight_cap:           float = 3.0
    decay_factor:         float = 0.98
    delete_floor:         float = 0.10


@dataclass
class DedupCfg:
    similarity_threshold: float = 0.92


@dataclass
class RecencyCfg:
    decay_per_hour: float = 0.90


@dataclass
class FragmentCfg:
    decay_factor:        float = 0.97
    archive_floor:       float = 0.10
    reactivation_boost:  float = 0.15


@dataclass
class GraphExpandCfg:
    threshold: float = 0.30
    hops:      int   = 2


@dataclass
class AttentionCfg:
    importance_coef: float = 0.5
    emotion_coef:    float = 0.8
    min_retention:   float = 0.05


@dataclass
class ModulationCfg:
    emo_coef: float = 0.6
    emo_lo:   float = 0.4
    emo_hi:   float = 1.6
    sem_coef: float = 0.4
    sem_lo:   float = 0.6
    sem_hi:   float = 1.4


@dataclass
class AbstractionCfg:
    depth_weight:    float = 0.4
    evidence_weight: float = 0.4
    span_weight:     float = 0.2


@dataclass
class ImportanceCfg:
    base:       float = 0.4
    per_degree: float = 0.12


@dataclass
class EmoMagnitudeCfg:
    base:         float = 0.3
    strength_coef: float = 0.7


@dataclass
class BeliefStrengthCfg:
    base:        float = 0.5
    per_emo:     float = 0.15
    chain_decay: float = 0.5
    chain_depth: int   = 2


@dataclass
class GoalStrengthCfg:
    base:           float = 0.3
    scale:          float = 0.5
    opposing_sign:  float = -0.5


@dataclass
class ArchiveCfg:
    decay_factor:                  float = 0.95
    delete_floor:                  float = 0.05
    fresh_min_retention:           float = 0.5
    reconsolidate_per_sleep:       int   = 4
    reconsolidate_confidence_floor: float = 0.75


@dataclass
class OnlineCfg:
    activate_top_k: int      = 6
    expand_rels:    list[str] = field(default_factory=lambda: ["generalizes", "supports", "causes"])


@dataclass
class ReorganizeCfg:
    focal_neighbor_k: int = 5
    batch_size:       int = 6
    get_since_limit:  int = 60
    get_all_limit:    int = 200


@dataclass
class InteractionCfg:
    auto_sleep_every: int = 5      # 每 N 轮 perceive 后自动触发一次 sleep 整合
    default_template: str = "老板娘"
    db_root:          str = "./npc_db"  # 单 NPC 数据目录根，每个 NPC 占一个子目录


@dataclass
class Settings:
    embedding:      EmbeddingCfg      = field(default_factory=EmbeddingCfg)
    llm:            LLMCfg            = field(default_factory=LLMCfg)
    edges:          EdgesCfg          = field(default_factory=EdgesCfg)
    dedup:          DedupCfg          = field(default_factory=DedupCfg)
    recency:        RecencyCfg        = field(default_factory=RecencyCfg)
    fragment:       FragmentCfg       = field(default_factory=FragmentCfg)
    graph_expand:   GraphExpandCfg    = field(default_factory=GraphExpandCfg)
    attention:      AttentionCfg      = field(default_factory=AttentionCfg)
    modulation:     ModulationCfg     = field(default_factory=ModulationCfg)
    abstraction:    AbstractionCfg    = field(default_factory=AbstractionCfg)
    importance:     ImportanceCfg     = field(default_factory=ImportanceCfg)
    emo_magnitude:  EmoMagnitudeCfg   = field(default_factory=EmoMagnitudeCfg)
    belief_strength: BeliefStrengthCfg = field(default_factory=BeliefStrengthCfg)
    goal_strength:  GoalStrengthCfg   = field(default_factory=GoalStrengthCfg)
    archive:        ArchiveCfg        = field(default_factory=ArchiveCfg)
    online:         OnlineCfg         = field(default_factory=OnlineCfg)
    reorganize:     ReorganizeCfg     = field(default_factory=ReorganizeCfg)
    interaction:    InteractionCfg    = field(default_factory=InteractionCfg)


def _build_cfg(cls, data: dict):
    """递归把 dict 构造成嵌套 dataclass；缺字段用 dataclass 默认。"""
    kwargs: dict = {}
    for f in fields(cls):
        val = data.get(f.name) if isinstance(data, dict) else None
        if is_dataclass(f.type):
            kwargs[f.name] = _build_cfg(f.type, val if isinstance(val, dict) else {})
        elif val is None:
            if f.default is not MISSING:
                kwargs[f.name] = f.default
            elif f.default_factory is not MISSING:  # type: ignore[misc]
                kwargs[f.name] = f.default_factory()  # type: ignore[misc]
            else:
                kwargs[f.name] = None
        else:
            kwargs[f.name] = val
    return cls(**kwargs)


def _load_config() -> Settings:
    # settings.json 位于项目根（包目录的上一级），而非包内部
    path = Path(__file__).resolve().parent.parent / "settings.json"
    user: dict = {}
    if path.exists():
        try:
            user = json.loads(path.read_text(encoding="utf-8"))
            print(f"[Config] 已加载 {path.name}")
        except Exception as e:
            print(f"[Config] 读取 settings.json 失败（{e}），使用默认值")
    else:
        print(f"[Config] 未找到 {path.name}，使用默认值")
    return _build_cfg(Settings, user)


CONFIG: Settings = _load_config()

# 旧常量名保留为别名 → 指向 CONFIG，向后兼容（其余代码可直接引用）
EMBED_MODEL                 = CONFIG.embedding.model
DEEPSEEK_MODEL              = CONFIG.llm.model
DEEPSEEK_URL                = CONFIG.llm.base_url
EDGE_CONFIDENCE_THRESHOLD   = CONFIG.edges.confidence_threshold
DEDUP_SIMILARITY_THRESHOLD  = CONFIG.dedup.similarity_threshold
RECENCY_DECAY_PER_HOUR      = CONFIG.recency.decay_per_hour
FRAGMENT_DECAY_FACTOR       = CONFIG.fragment.decay_factor
FRAGMENT_ARCHIVE_FLOOR      = CONFIG.fragment.archive_floor
FRAGMENT_REACTIVATION_BOOST = CONFIG.fragment.reactivation_boost
GRAPH_EXPAND_THRESHOLD      = CONFIG.graph_expand.threshold


