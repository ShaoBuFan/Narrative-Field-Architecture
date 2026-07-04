"""
Narrative Field Architecture v8.2 — Dynamic Narrative Cognitive Field
======================================================================

v8 相对 v7 的核心变化：引入 ActivationRuntime——叙事场作为"活的激活分布"，
在线/离线两循环共享同一持久场运行时（state 层），与 Store/Graph 的 trait 层分离。

数据流（三层 + 两循环 + 一个持久场运行时）
  原始经历层     ExperienceArchive（SQLite）
  向量-图双存储层 NarrativeStore（Chroma）/ NarrativeGraph（SQLite）—— trait 层
  持久场运行时    ActivationRuntime（内存，跨调用持久，不落盘）—— state 层
                 在线/离线两循环共用同一实例
  在线循环 OnlineLoop（Thinking Focus）：tick→begin_cycle→inject→apply_goal_baseline
                 →evolve(能量驱动)→snapshot→LLM→响应 reactivate 回场
  离线循环 OfflineLoop（Encoding Loop）：perceive(迭代解释+预测误差+场收敛)→extract_edges
                 →reorganize(8步数值派生)→reconsolidate(v8.2 场连接)→decay

核心原则
  1. 结构派生：LLM 不提供任何数值（importance/emotional_weight/strength），
     全部由图拓扑和边方向计算；LLM 只提供内容和置信度。
  2. trait/state 分层：信念/目标的长期成色（trait，reorganize 批量算）与
     "此刻在想什么"（state，ActivationRuntime）是两个时间尺度，刻意不统一。
     Belief 的结构强度只在 sleep 时更新，在线不实时改写——防止 Encoding Hallucination
     的同一条纪律延伸到在线路径。
  3. 软删除：碎片 retention 耗尽后标记 archived，不硬删，供 Memory Reconsolidation。
  4. 情感作为涌现属性：事件 emotional_weight 由它指向的信念极性决定。
  5. 上下文调制激活：图扩展受情感基调 + 语义中心双轴调制（mood-congruent retrieval）。
  6. 目标作为一等公民：Goal 是意志向量，strength 由 motivates 入边信念强度结构派生。

蓝图与迁移记录：archive/narrative_field_v8.2.py（单文件蓝图）、docs/settled/v8-migration.md。

依赖：pip install chromadb sentence-transformers openai numpy
      （gradio 仅 interactive / run_npc.py 需要；fastapi/uvicorn 仅 server 需要）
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
from .runtime import ActivationRuntime
from .llm import DeepSeekLLM
from .online import OnlineLoop
from .offline import OfflineLoop
from .agent import NarrativeFieldAgent
from .generator import RoleTemplate, TEMPLATES, generate_npc, resume_npc

__all__ = [
    'NarrativeFieldAgent', 'ActivationRuntime', 'NarrativeStore', 'NarrativeGraph',
    'ExperienceArchive', 'DeepSeekLLM', 'OnlineLoop', 'OfflineLoop', 'NarrativeContext',
    'CONFIG', 'Settings', 'RelationType',
    '_clamp', '_get', '_query', '_safe_chroma_name',
    'EMBED_MODEL', 'DEEPSEEK_MODEL', 'DEEPSEEK_URL',
    'EDGE_CONFIDENCE_THRESHOLD', 'DEDUP_SIMILARITY_THRESHOLD',
    'RECENCY_DECAY_PER_HOUR', 'FRAGMENT_DECAY_FACTOR',
    'FRAGMENT_ARCHIVE_FLOOR', 'FRAGMENT_REACTIVATION_BOOST', 'GRAPH_EXPAND_THRESHOLD',
    'RoleTemplate', 'TEMPLATES', 'generate_npc', 'resume_npc',
]
