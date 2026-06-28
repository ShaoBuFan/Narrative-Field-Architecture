"""
Narrative Field Architecture
=============================

认知架构概述
─────────────
NPC 的认知不是规则表，而是从原始经历压缩、关系提取、概念重组后涌现出来的叙事场。

数据流（三层 + 两循环）：

  原始经历层
    ExperienceArchive（SQLite）
          │ log → compress
          ▼
  向量-图双存储层
    NarrativeStore（Chroma）  ←──── embedding + 动态注意力
    NarrativeGraph（SQLite）  ←──── 有向带权边（supports/causes/contradicts/generalizes/motivates）
          │
          ├── 在线循环（OnlineLoop）
          │     激活种子 → 构建叙事上下文 → 上下文调制图扩展
          │     → 矛盾检测（在线强化）→ 组装 Prompt → LLM 生成响应
          │
          └── 离线循环（OfflineLoop / sleep）
                压缩 → 边提取 → 重组（抽象度合成 + 信念强度更新 + 目标强度更新）
                → 再固化（Memory Reconsolidation）→ 衰减

核心设计原则
─────────────
1. 结构派生：LLM 不提供任何数值（importance / emotional_weight / strength）。
   所有数值由图拓扑和边方向计算，LLM 只提供内容和置信度。

2. 软删除：碎片 retention 耗尽后标记为 archived，不硬删。
   保留数据供 Memory Reconsolidation 重新激活。

3. 情感作为涌现属性：事件的 emotional_weight 由它指向的信念极性决定。
   同一段记忆在不同叙事框架下情感着色可以完全相反。

4. 上下文调制激活（Context-Modulated Spreading Activation）：
   图扩展时的边激活强度受当前叙事上下文调制——
   情感基调（emotional_tone）决定哪些记忆更容易被联想到（mood-congruent retrieval）；
   语义中心（semantic_center）决定当前焦点附近的记忆优先浮出。

5. 目标作为一等公民（Goal as First-Class Fragment）：
   Goal fragment 是意志向量，不是事实描述。
   strength 由 motivates 入边的信念 strength 结构派生，
   pursue 目标被正面信念驱动，avoid 目标被负面信念驱动。

依赖：
  pip install chromadb sentence-transformers openai numpy gradio
  （gradio 仅交互界面 narrative_field_7.interactive / run_npc.py 需要）
"""

from .config import (CONFIG, Settings, RelationType, EMBED_MODEL, DEEPSEEK_MODEL,
                     DEEPSEEK_URL, EDGE_CONFIDENCE_THRESHOLD, DEDUP_SIMILARITY_THRESHOLD,
                     RECENCY_DECAY_PER_HOUR, FRAGMENT_DECAY_FACTOR, FRAGMENT_ARCHIVE_FLOOR,
                     FRAGMENT_REACTIVATION_BOOST, GRAPH_EXPAND_THRESHOLD)
from .utils import _clamp, _get, _query, _safe_chroma_name
from .context import NarrativeContext
from .archive import ExperienceArchive
from .graph import NarrativeGraph
from .store import NarrativeStore
from .llm import DeepSeekLLM
from .online import OnlineLoop
from .offline import OfflineLoop
from .agent import NarrativeFieldAgent
from .generator import RoleTemplate, TEMPLATES, generate_npc, resume_npc

__all__ = [
    'NarrativeFieldAgent', 'NarrativeStore', 'NarrativeGraph', 'ExperienceArchive',
    'DeepSeekLLM', 'OnlineLoop', 'OfflineLoop', 'NarrativeContext',
    'CONFIG', 'Settings', 'RelationType',
    '_clamp', '_get', '_query', '_safe_chroma_name',
    'EMBED_MODEL', 'DEEPSEEK_MODEL', 'DEEPSEEK_URL',
    'EDGE_CONFIDENCE_THRESHOLD', 'DEDUP_SIMILARITY_THRESHOLD',
    'RECENCY_DECAY_PER_HOUR', 'FRAGMENT_DECAY_FACTOR',
    'FRAGMENT_ARCHIVE_FLOOR', 'FRAGMENT_REACTIVATION_BOOST', 'GRAPH_EXPAND_THRESHOLD',
    'RoleTemplate', 'TEMPLATES', 'generate_npc', 'resume_npc',
]
