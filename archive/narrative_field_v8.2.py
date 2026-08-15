"""
Narrative Field Architecture v8.2 — Dynamic Narrative Cognitive Field
======================================================================

设计哲学演进
────────────
v1   Text is Memory                      叙事碎片即记忆
v2   Memory participates in Perception   记忆参与感知
v3   Narrative is Cognition               叙事即认知
v7.3 ActivationRuntime as living state   场是激活分布，不是节点列表
v7.4 Unified field across both loops     在线/离线共用同一套场动力学
v7.5 Persistent field, energy-driven propagation, state/render split
v8.0 Goal/Emotion unified through Runtime; Belief write path deliberately not
v8.1 First empirically-tested version — 一个真实回归被测出并修复
v8.2 Reconsolidation reconnected to the field（当前）

v8.2 变更：reconsolidate() 补上"叙事场参与感知"这条原则
  上一轮分析发现：`reconsolidate()` 一直停留在"叙事场参与感知"重写之前
  的做法——候选记忆按 archive 时间倒序（ORDER BY created_at DESC）挑，
  信念/矛盾上下文按 get_by_type 前 10 条抓（无关此刻是否还被想起），
  neighbor 检索直接 store.activate()，三处都完全绕开 ActivationRuntime。
  这与 reconsolidate 自身的前提矛盾：它的整个原理就是"当前叙事框架导致
  旧记忆被重新解读"，而"当前叙事框架"现在有具体所指（runtime 的激活
  分布与 mood），不该还靠类型/时间做替代。

  三处修正，均已写测试验证（非只读代码推断）：
    · _reorder_by_field_relevance()：候选经历按 field_center() 语义
      相关度重排，取代纯时间倒序——场此刻在关注什么，决定哪些旧记忆
      更容易被重新提起（"情绪一致性再固化"的输入端实现）。
      field_center() 为空（冷启动）时保留原顺序，不强行打乱。
    · _prioritized_beliefs()：belief/conflict 候选池改为"场活跃优先，
      静态池兜底"——场稀疏时退化为旧版 get_by_type 行为，不会比旧版
      更差，只在场活跃时提供更贴合当下的信念框架。
    · system prompt 显式注入 runtime.mood() 摘要，给 LLM 一个不需要
      从信念列表反推的、直接的情绪基调读数。
  neighbor 检索维持 store.activate()（纯语义近邻查找）不变——这是
  "客观上什么与这段记忆相关"，不该被此刻心情调制，道理与
  extract_edges()/reorganize() 的焦点集构建刻意不接场相同（这两处
  经重新审视后判断维持现状是对的，未改动，理由见各自方法注释）。

  顺带修了一个测试基建里的小问题：test/fakes.py 的 FakeStore 早先给
  存储的碎片 embedding 用 content+fragment_id 混合哈希，但 self.store
  ._enc.encode() 编码新文本时只用纯 content——两条路径的哈希输入不一致，
  会让"新文本 vs 已存碎片"的相似度比较产生系统性偏差。改为两边都只用
  纯 content，与真实 bge-m3 的行为一致（embedding 只是内容的函数，
  不该掺入内部 id）。

  dump() 也补上了此前完全缺失的 state 层可视化（field state 小节：
  当前激活快照 + mood + convergence_score），此前只能像调试时那样
  自己写脚本查 runtime._act 才能看到"这个 NPC 此刻在想什么"。

v8.1 变更：从"纸面设计"到"跑起来验证"
  v1 到 v8.0 的每一次改动，验证方式都止于 ast.parse——语法正确即视为完成。
  没有一行代码真正被执行过。本轮搭建了一个不依赖 chromadb/sentence-
  transformers/openai 真实安装的最小测试环境（fake_deps.py 用 sys.modules
  注入满足 import，fakes.py 提供确定性的 FakeStore/FakeGraph，唯独
  build_context 不重新实现——直接绑定真实 NarrativeStore.build_context
  跑，测的是真实算法而非复述），针对 v7.3~v8.0 文档里逐条声称的行为
  写了测试（test/test_activation_runtime.py，v8.2 起 31 项，均通过），
  第一次真正执行了 ActivationRuntime。

  结果：绝大多数文档声称的行为被证实成立——自调制传播的同向放大/异向
  压缩、contradicts 的双向检测修复、motivates 通道的精确系数、
  apply_goal_baseline 的 max-not-overwrite 语义、tick/begin_cycle 的
  持久/瞬时分层、state()零I/O、build_context 键名修复——全部有真实数字
  支撑，不再只是文档里的自然语言保证。

  但测出了一个真实的、纯靠读代码没发现的跨版本回归：

  evolve() 能量驱动停机被 v8.0 的 apply_goal_baseline 悄悄破坏
    旧实现检查 sum(self._act.values())——对整个持久场绝对值求和。
    v8.0 引入的 goal baseline 会让多个目标的背景激活累积（实测：6 个
    strength=0.5 的目标，floor_scale=0.6，背景基线总和=1.8），单独就
    超过 energy_floor（默认 0.15~0.20）。实测数字：干净场下微弱刺激
    1 步就停，加上背景目标后同样的微弱刺激跑到 4 步——"弱刺激提前停"
    这条 v7.5 的核心设计性质被静默架空，只要背景基线还在，全场绝对能量
    检查就几乎永远不会触发提前停止。

    修正：改为跟踪相对于本次 evolve() 开始前场状态的净增量（每节点
    current - baseline 取正部分再求和），而非全场绝对值。未被本轮激发
    的背景节点（如未被触及的 goal 基线）只会随自身衰减而 current <
    baseline，贡献 0，不再被误当作"还有能量"的理由。修复后实测：
    干净场 1 步、带背景目标场同样 1 步，回归消失；强弱刺激的基本区分度
    （1 步 vs 4 步）未被破坏。

  另记录一处观察（非 bug，未改动，供未来参考）：
    convergence_score 在纯衰减、无新传播发生时几乎立刻饱和到 1.0——
    数学上正确（等比例衰减不改变分布方向，cosine 自然趋近 1），但意味着
    perceive() 的迭代解释循环里，若 reactivate 没有触达真正新的语义领域，
    "场已收敛"这个信号可能过早触发。是否需要调整、如何调整，需要真实
    使用数据而非更多推演来决定，此处先如实记录，不臆测解法。

v8.0 变更：评审 v8 愿景（"ActivationRuntime 成为唯一实时认知状态，
Belief/Goal/Emotion/Sleep 全部读写它"）的落地与取舍

  落地前必须先回答一个问题：这四者是否应该被同一套机制对待？
  答案是否定的——它们在时间尺度上根本不同，强行统一会丢失有意义的区分：

    trait 层（persisted，慢，图拓扑结构派生）
      信念/目标的"长期成色"——陈少羿三个月来对某人的信任，
      不应该因为这一刻场里恰好没激活相关碎片就形同不存在。
      这层继续由 reorganize() 在 sleep 时批量计算，不变。

    state 层（ActivationRuntime，快，跨调用持久但会衰减）
      "此刻在想/在意什么"——同一条信念，在被当前对话触发时应该
      更"在场"，没被触发时应该淡出但不清零。这层是 v8.0 新增/修正的重点。

  逐项对照评审的四个箭头：

  ① Goal：从"静态过滤"改为"场驱动"
     旧：_goal_block() 独立查 store.get_by_type(["goal"])，用持久 strength
        字段做 > 0.3 的硬阈值过滤——完全绕过 ActivationRuntime，目标是否
        出现只取决于它的历史强度，与"现在的场景有没有讲到相关的事"无关。
     新：apply_goal_baseline()（背景基线）+ motivates 边成为 step() 内
        第三条传播通道（证据驱动）+ _goal_block() 直接从 process() 已经
        算好的 activation_snapshot() 里筛，不再单独查 store。

  ② Emotion：本来就该经过 runtime，但有个静默 bug，顺手修了
     mood() 一直通过 build_context(activation_snapshot()) 计算情感基调，
     但 activation_snapshot() 产出的字典用键名 field_activation，而
     build_context() 只认遗留键名 attention——两者对不上，静默 fallback
     成每条碎片权重都是 1.0。v7.4/v7.5 的"mood 随场自身状态调制"从未
     真正按激活强度加权过。已在 build_context() 加键名兼容，并让
     mood()/field_center() 统一排除 goal 类型碎片。

  ③ Sleep：v7.5 已经做完，本轮只多做一件事：明确 perceive() 不调用
     apply_goal_baseline()，理由见下方"刻意不做"同一条纪律的延伸。

  ④ Belief：刻意不做结构强度的实时写入，且不打算做
     信念的 strength 是结构派生数值层（v4.0 就确立的原则：LLM 不注入
     数值，图拓扑决定数值），如果改成对话中一句模糊的话就实时挪动长期
     strength，等于在 Encoding Hallucination 之外再开一个"Online Belief
     Drift"的口子。信念在线上唯一允许的写入仍是已有的 tension 强化
     （+0.1，只作用于矛盾边本身），这是刻意保留的边界，不是待办事项。

  额外完成：OnlineLoop 里 LLM 生成的 dialogue/inner_conflict 现在会以
  较低强度 reactivate() 回场——补上"LLM → Runtime"在线路径原本缺失的
  那条回边（离线路径的 reactivate 在 v7.3 就有了）。

核心范式（Architecture Proposal）
  旧范式：Experience → Retrieve(Top-K) → LLM → Memory（一次性编码，孤立解释）
  新范式：Experience 注入持久场 → 能量驱动自调制演化（含 goal 基线/motivates）
           → LLM 在状态渲染中解释 → 预测误差 → 误差高则再激活 → 场再演化
           → 场收敛 → 提交长期记忆；LLM 输出同时以较低强度回写场；
           sleep 时旧记忆的重新解读同样在场的当前状态下进行（reconsolidate）

Known Limitations（诚实记录，非全部留给"下一版"——部分是刻意的设计边界）
  设计边界（不是缺口，是选择）：
  · Belief 的结构强度只在 sleep 时通过图拓扑批量更新，在线对话不实时
    改写；这是防止 Encoding Hallucination 的同一条纪律延伸到在线路径。
  · extract_edges()/reorganize() 的焦点集构建刻意不接场——找"客观叙事
    关系"不该被此刻心情调制。_update_belief_strengths() 的 BFS 链式
    传导（trait 层）与 ActivationRuntime.step() 的能量驱动传播（state
    层）是两套独立机制，经重新审视判断分离是对的：trait 该保守、该有
    硬边界，不该让一次对话就无限传导整张图。

  真正的技术限制：
  · ActivationRuntime.step() 的传播仍按边类型筛选，Graph 仍然决定
    "能不能传"，Activation 只决定"传多少轮"——完全脱离图结构的连续
    场方程仍未实现。
  · motivates 传播假设"该边只指向 goal，不从 goal 指出"，代码没有
    运行时校验这个假设（test_motivates_channel 里专门验证过这一点：
    若违反约定，激活确实会从 goal 反向传播出去，未定义行为）。
  · goal 碎片的 emotional_weight 恒为 0.0，mood()/field_center() 已
    排除 goal 参与内容层计算规避了稀释问题，但"目标本身该不该有情感
    色彩"这个更根本的问题还没有设计方案，只是绕开了。
  · convergence_score 在纯衰减场景下过快饱和（见 v8.1 变更"另记录一处
    观察"）——已确认是真实现象，如何处理留待真实使用数据出现后再定。
  · apply_goal_baseline 的 floor_scale（0.6）、motivates 传播的
    MOTIVATES_DECAY（0.85）、在线 reactivate-on-speech 的强度（0.30）、
    修复后 evolve() 的 energy_floor 默认值，均为未经大规模实测校准的
    启发式常量，彼此耦合但从未联合调优过。
  · tick() 的衰减因子仍是固定启发式常量，未接入真实/模拟时钟。
  · 预测误差仍以 embedding cosine 单点比较，未做分布级比较。
  · mood() 每步重新计算（activation_snapshot 无 limit 的全量拉取），
    大规模 fragment 场景的真实性能代价尚未测量，只有理论怀疑。

关键洞见
  · Encoding Hallucination 比 Output Hallucination 危险——错误写入长期记忆后
    所有后续 Belief / Goal / Planning 都建立在错误基础上。
  · 根本原因：Experience 被孤立解释，LLM 无叙事上下文只能依赖统计先验。
  · Prediction 不是独立模块/对象，是 ActivationRuntime 当前状态的涌现读数。
  · 不是所有认知概念都该被同一套机制统一——trait 与 state 是两个真实
    存在的时间尺度，混为一谈不是"更统一"，是丢失区分度。
  · 纯靠推理设计出的架构，哪怕每一步都写了详尽的理由，也可能在跨版本
    交互处产生设计时任何一方单独看都合理、组合起来才暴露的问题——
    这正是 evolve() 那个回归的教训，运行代码这一步不能再被省略。
  · "叙事场参与感知"不是只对第一次编码生效的一次性原则——任何会产生
    新叙事内容的 LLM 调用（perceive 的迭代解释、reconsolidate 的记忆
    重解读）都该问同一个问题："这一步知不知道场此刻的状态？"

数据流（三层 + 两循环，共用同一个持久场运行时）
  原始经历层     ExperienceArchive（SQLite）
                 │ log → perceive
                 ▼
  向量-图双存储层 NarrativeStore（Chroma）  ← embedding + 动态注意力（trait 层）
                 NarrativeGraph（SQLite）   ← 有向带权边（约束传播路径）
                 │
  持久场运行时    ActivationRuntime（内存，跨调用持久，不落盘；state 层）
                 │  goal 通过 apply_goal_baseline + motivates 传播接入
                 │
                 ├── 在线循环（OnlineLoop，Thinking Focus）
                 │     tick→begin_cycle→inject(write_recency=True)
                 │     →apply_goal_baseline→evolve(能量驱动，v8.1增量能量)
                 │     →snapshot→LLM→响应内容 reactivate 回场
                 │
                 └── 离线循环（OfflineLoop / sleep，Encoding Loop）
                       perceive：tick→begin_cycle→inject→evolve(能量驱动，
                       不含 goal baseline）→迭代解释→预测误差/场收敛判定→提交
                       extract_edges → reorganize（trait 层批量更新）
                       → reconsolidate（v8.2 起：候选经历按 field_center
                       重排 + belief 上下文场优先 + mood 注入 prompt）
                       → decay

Principle of Least Revision
  新经历应寻找对已有叙事场修改最少的解释。
  修正成本由叙事场自身动态决定，不依赖外部规则或实体注册表。

测试：test/test_activation_runtime.py（31 项，均通过；覆盖 ActivationRuntime
全部公开方法 + OfflineLoop 的两个场连接方法 _reorder_by_field_relevance /
_prioritized_beliefs）

依赖：pip install chromadb sentence-transformers openai numpy
"""

import json
import math
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import chromadb
import numpy as np
from openai import OpenAI
from sentence_transformers import SentenceTransformer

try:
    import torch
    _TORCH_AVAILABLE = True
except ImportError:
    _TORCH_AVAILABLE = False


# ══════════════════════════════════════════════════════════════
# 配置
# ══════════════════════════════════════════════════════════════

EMBED_MODEL    = "D:/CodeProject/AI/AiNPC/bge-m3"  # 本地 bge-m3 路径（或 HuggingFace model ID）
DEEPSEEK_MODEL = "deepseek-v4-pro"
DEEPSEEK_URL   = "https://api.deepseek.com"

# 关系类型（motivates 是信念→目标的专属边，不参与普通叙事推理）
RelationType = Literal["supports", "causes", "contradicts", "generalizes", "motivates"]

# LLM 置信度门槛：低于此值的边不建立
EDGE_CONFIDENCE_THRESHOLD = 0.80

# 向量去重门槛：cosine 相似度高于此值视为重复碎片
DEDUP_SIMILARITY_THRESHOLD = 0.92

# 注意力衰减：每小时 recency bonus 的衰减因子（0.9^hours 约 10 小时归零）
RECENCY_DECAY_PER_HOUR = 0.90

# 碎片 retention 衰减因子（每次 sleep 乘以此值）
FRAGMENT_DECAY_FACTOR = 0.97

# retention 低于此值时软删除（标记 archived，移出检索，保留数据）
FRAGMENT_ARCHIVE_FLOOR = 0.10

# 被激活时 retention 回血量（复述强化：想起一次，记忆更牢）
FRAGMENT_REACTIVATION_BOOST = 0.15

# 图扩展时的激活强度最低阈值（低于此值的候选节点不纳入扩展集）
GRAPH_EXPAND_THRESHOLD = 0.30

# ── 感知循环（Encoding Loop）参数 ────────────────────────
# 最大迭代次数（超出后提交最后一轮解释）
MAX_ENCODING_ITERATIONS    = 3
# 激活场语义中心与解释的 cosine：高于此值视为收敛
CONVERGENCE_THRESHOLD      = 0.85
# 激活场语义中心与解释的 cosine：低于此值视为预测误差过高，触发注意力扩展
PREDICTION_ERROR_THRESHOLD = 0.45


# ══════════════════════════════════════════════════════════════
# 工具
# ══════════════════════════════════════════════════════════════

def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _safe_chroma_name(raw: str) -> str:
    """Chroma 集合名只允许 [a-zA-Z0-9._-]，中文名做 MD5 映射。"""
    import hashlib, re
    slug = re.sub(r"[^a-zA-Z0-9._-]", "_", raw.lower().strip())
    slug = re.sub(r"^[^a-zA-Z0-9]+|[^a-zA-Z0-9]+$", "", slug)
    if 3 <= len(slug) <= 512:
        return slug
    digest = hashlib.md5(raw.encode()).hexdigest()[:16]
    return f"npc_{digest}"


# ══════════════════════════════════════════════════════════════
# NarrativeContext
# ══════════════════════════════════════════════════════════════

@dataclass
class NarrativeContext:
    """
    当前叙事状态：对图扩展的边激活进行双轴调制。

    来源
      activate() 返回的 top-k 种子碎片的加权统计。

    情感轴（emotional_tone）
      当前情绪极性与目标碎片 emotional_weight 同号 → 边激活放大。
      异号 → 压缩。
      效果：悲伤/恐惧状态下更容易联想到其他负面记忆（mood-congruent retrieval）。

    语义轴（semantic_center）
      目标碎片 embedding 与当前语义中心越接近 → 额外放大。
      效果：当前关注"女儿安危"时，相关记忆的边激活强于无关记忆。

    contradicts 边不受任何轴调制——矛盾是客观图结构，不应被情绪屏蔽。
    """
    emotional_tone:  float               # [-1, +1]  负=恐惧/愤怒  正=信任/感激
    semantic_center: np.ndarray | None   # 当前语义中心（激活碎片 embedding 的 attention 加权均值）

    def emo_modulation(self, target_emo: float) -> float:
        """情感对齐系数 [0.4, 1.6]：同极性放大，异极性压缩。"""
        return _clamp(1.0 + 0.6 * self.emotional_tone * target_emo, lo=0.4, hi=1.6)

    def sem_alignment(self, target_emb: np.ndarray | None) -> float:
        """语义对齐系数 [0.6, 1.4]：与当前语义中心 cosine 越高，系数越大。"""
        if self.semantic_center is None or target_emb is None:
            return 1.0
        return _clamp(1.0 + 0.4 * float(np.dot(target_emb, self.semantic_center)),
                      lo=0.6, hi=1.4)

    def __str__(self) -> str:
        label = ("负向" if self.emotional_tone < -0.2
                 else "正向" if self.emotional_tone > 0.2 else "中性")
        return f"tone={self.emotional_tone:+.2f}({label})"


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


# ══════════════════════════════════════════════════════════════
# 1. ExperienceArchive  ──  原始经历层
# ══════════════════════════════════════════════════════════════

class ExperienceArchive:
    """
    原始经历的持久化存储（SQLite）。

    压缩后不删除原文——这是 Memory Reconsolidation 的存储前提：
    已被压缩的原始经历在高 retention 时仍可被重新激活并重新解读。

    衰减逻辑：retention 以 0.95^days 指数下降，低于 0.05 硬删除。
    """

    def __init__(self, db_path: str):
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS experiences (
                id         TEXT PRIMARY KEY,
                content    TEXT NOT NULL,
                retention  REAL DEFAULT 1.0,
                created_at INTEGER
            )
        """)
        self._conn.commit()

    def add(self, content: str) -> str:
        eid = str(uuid.uuid4())
        self._conn.execute(
            "INSERT INTO experiences VALUES (?, ?, 1.0, ?)",
            (eid, content, int(time.time()))
        )
        self._conn.commit()
        return eid

    def decay(self, days: float = 1.0):
        factor = 0.95 ** days
        self._conn.execute("UPDATE experiences SET retention = retention * ?", (factor,))
        self._conn.execute("DELETE FROM experiences WHERE retention < 0.05")
        self._conn.commit()

    def get_fresh(self, min_retention: float = 0.5) -> list[dict]:
        """取 retention 高于阈值的新鲜经历（可参与再固化）。"""
        rows = self._conn.execute(
            "SELECT id, content, retention FROM experiences "
            "WHERE retention >= ? ORDER BY created_at DESC",
            (min_retention,)
        ).fetchall()
        return [{"id": r[0], "content": r[1], "retention": r[2]} for r in rows]

    def count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM experiences").fetchone()[0]


# ══════════════════════════════════════════════════════════════
# 2. NarrativeGraph  ──  关系边层
# ══════════════════════════════════════════════════════════════

class NarrativeGraph:
    """
    叙事关系图（SQLite）。存储碎片间的有向带权边，并提供图算法。

    边类型语义：
      supports    from 是 to 的支撑证据
      causes      from 直接导致 to
      contradicts from 与 to 矛盾（视为无向，防止双向重复）
      generalizes from（具体）→ to（抽象），抽象度低→高
      motivates   from（信念/事件）→ to（Goal），驱动目标强度

    abstraction_score 计算（三维合成）：
      score = 0.4 × 层高 + 0.4 × 证据规模 + 0.2 × 概念跨度
      层高     沿 generalizes 的拓扑深度
      证据规模 log(1 + generalizes入度 + supports入度)，归一化
      概念跨度 沿 generalizes 向下可达的叶节点数，归一化
      supports 也贡献证据 → 修复"全画 supports 时抽象度为 0"的二值坍塌。
    """

    def __init__(self, db_path: str):
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS edges (
                id              TEXT PRIMARY KEY,
                source_id       TEXT NOT NULL,
                target_id       TEXT NOT NULL,
                relation        TEXT NOT NULL,
                weight          REAL DEFAULT 1.0,
                created_at      INTEGER,
                last_reinforced INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_src ON edges(source_id);
            CREATE INDEX IF NOT EXISTS idx_tgt ON edges(target_id);
            CREATE INDEX IF NOT EXISTS idx_rel ON edges(relation);
            CREATE TABLE IF NOT EXISTS meta (
                key   TEXT PRIMARY KEY,
                value TEXT
            );
        """)
        self._conn.commit()

    # ── 元数据 KV ────────────────────────────

    def get_meta(self, key: str, default=None):
        row = self._conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_meta(self, key: str, value):
        self._conn.execute(
            "INSERT INTO meta(key, value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value))
        )
        self._conn.commit()

    # ── 写入 ─────────────────────────────────

    def add_edge(self, source_id: str, target_id: str, relation: str,
                 weight: float = 1.0, reinforce: float = 0.0) -> str:
        """
        新增或强化边。

        若同类型、同方向（contradicts 为双向）的边已存在：
          weight += 0.2 + reinforce，上限 3.0。
        否则新建边。
        reinforce 参数供在线循环的矛盾回写使用（每次复述 +0.1）。
        """
        now = int(time.time())

        if relation == "contradicts":
            # contradicts 视为无向：双向都命中，避免 A→B 和 B→A 分别建边
            existing = self._conn.execute(
                "SELECT id, weight FROM edges "
                "WHERE ((source_id=? AND target_id=?) OR (source_id=? AND target_id=?)) "
                "AND relation=?",
                (source_id, target_id, target_id, source_id, relation)
            ).fetchone()
        else:
            existing = self._conn.execute(
                "SELECT id, weight FROM edges "
                "WHERE source_id=? AND target_id=? AND relation=?",
                (source_id, target_id, relation)
            ).fetchone()

        if existing:
            new_w = min(existing[1] + 0.2 + reinforce, 3.0)
            self._conn.execute(
                "UPDATE edges SET weight=?, last_reinforced=? WHERE id=?",
                (new_w, now, existing[0])
            )
            self._conn.commit()
            return existing[0]

        eid = str(uuid.uuid4())
        self._conn.execute(
            "INSERT INTO edges VALUES (?,?,?,?,?,?,?)",
            (eid, source_id, target_id, relation, weight, now, now)
        )
        self._conn.commit()
        print(f"  [Edge {relation}] {source_id[:8]} → {target_id[:8]}  w={weight:.2f}")
        return eid

    # ── 查询 ─────────────────────────────────

    def outgoing(self, fid: str, relation: str | None = None) -> list[dict]:
        q = "SELECT id, target_id, relation, weight FROM edges WHERE source_id=?"
        args: tuple = (fid,)
        if relation:
            q += " AND relation=?"; args = (fid, relation)
        return [{"edge_id": r[0], "fragment_id": r[1], "relation": r[2], "weight": r[3]}
                for r in self._conn.execute(q, args).fetchall()]

    def incoming(self, fid: str, relation: str | None = None) -> list[dict]:
        q = "SELECT id, source_id, relation, weight FROM edges WHERE target_id=?"
        args: tuple = (fid,)
        if relation:
            q += " AND relation=?"; args = (fid, relation)
        return [{"edge_id": r[0], "fragment_id": r[1], "relation": r[2], "weight": r[3]}
                for r in self._conn.execute(q, args).fetchall()]

    def in_degree(self, fid: str, relations: tuple[str, ...]) -> int:
        ph = ",".join("?" * len(relations))
        return self._conn.execute(
            f"SELECT COUNT(*) FROM edges WHERE target_id=? AND relation IN ({ph})",
            (fid, *relations)
        ).fetchone()[0]

    def contradictions(self, fid: str) -> list[str]:
        """返回与 fid 存在 contradicts 边的所有碎片 ID（双向）。"""
        out = {e["fragment_id"] for e in self.outgoing(fid, "contradicts")}
        inc = {e["fragment_id"] for e in self.incoming(fid, "contradicts")}
        return list(out | inc)

    def provenance(self, fid: str) -> list[str]:
        """返回通过 generalizes 指向 fid 的碎片 ID（= fid 的具体来源）。"""
        rows = self._conn.execute(
            "SELECT source_id FROM edges WHERE target_id=? AND relation='generalizes'",
            (fid,)
        ).fetchall()
        return [r[0] for r in rows]

    def traverse_up(self, fid: str, depth: int = 3) -> list[str]:
        """沿 generalizes 向上（具体→抽象）BFS，返回所有可达节点 ID。"""
        visited, queue, result = {fid}, [(fid, 0)], []
        while queue:
            cur, d = queue.pop(0)
            if d >= depth:
                continue
            for e in self.outgoing(cur, "generalizes"):
                nid = e["fragment_id"]
                if nid not in visited:
                    visited.add(nid)
                    result.append(nid)
                    queue.append((nid, d + 1))
        return result

    # ── 图算法 ───────────────────────────────

    def compute_all_abstraction_scores(self) -> dict[str, float]:
        """
        为所有出现在图中的节点计算 abstraction_score。

        只使用 generalizes / supports 边（不含 motivates，
        避免 Goal 节点被错误纳入并得到 score=0 的计算结果）。

        返回 {fragment_id: score}，调用方负责跳过 goal 类型的碎片。
        """
        # 只取 generalizes/supports 边，排除 motivates（Goal 不参与抽象度算法）
        rows = self._conn.execute(
            "SELECT DISTINCT source_id FROM edges WHERE relation != 'motivates' "
            "UNION "
            "SELECT DISTINCT target_id FROM edges WHERE relation != 'motivates'"
        ).fetchall()
        all_nodes: set[str] = {r[0] for r in rows}
        if not all_nodes:
            return {}

        # generalizes 子图：source(具体) → target(抽象)
        gen_edges = self._conn.execute(
            "SELECT source_id, target_id FROM edges WHERE relation='generalizes'"
        ).fetchall()
        # parents[target] = [source, ...]（指向 target 的更具体节点列表）
        parents: dict[str, list[str]] = {}
        for src, tgt in gen_edges:
            parents.setdefault(tgt, []).append(src)

        # 层高：迭代收敛（处理可能存在的环）
        level: dict[str, int] = {n: 0 for n in all_nodes}
        for _ in range(len(all_nodes) + 1):
            changed = False
            for node, ps in parents.items():
                new_lvl = max(level.get(p, 0) for p in ps) + 1
                if level.get(node, 0) != new_lvl:
                    level[node] = new_lvl
                    changed = True
            if not changed:
                break
        max_lvl = max(level.values()) if level else 0

        # 证据规模 & 概念跨度
        evidence = {n: self.in_degree(n, ("generalizes", "supports")) for n in all_nodes}
        span     = {n: self._leaf_descendants(n, parents) for n in all_nodes}
        max_ev   = max(evidence.values()) if evidence else 0
        max_span = max(span.values()) if span else 0

        scores: dict[str, float] = {}
        for n in all_nodes:
            depth_term = (level[n] / max_lvl) if max_lvl > 0 else 0.0
            ev_term    = (math.log1p(evidence[n]) / math.log1p(max_ev)) if max_ev > 0 else 0.0
            span_term  = (span[n] / max_span) if max_span > 0 else 0.0
            scores[n]  = round(0.4 * depth_term + 0.4 * ev_term + 0.2 * span_term, 4)
        return scores

    def _leaf_descendants(self, root: str, parents: dict[str, list[str]]) -> int:
        """
        概念跨度：沿 generalizes 向下（抽象→具体方向）可达的叶节点数。
        叶节点 = 没有更具体节点指向它的节点（即具体事件）。
        generalizes 是具体→抽象，所以"向下"= 沿 parents 反向遍历。
        """
        visited: set[str] = {root}
        stack = [root]
        leaves = 0
        while stack:
            cur = stack.pop()
            more_specific = parents.get(cur, [])
            if not more_specific:
                if cur != root:
                    leaves += 1
                continue
            for s in more_specific:
                if s not in visited:
                    visited.add(s)
                    stack.append(s)
        return leaves

    # ── 衰减 & 工具 ──────────────────────────

    def decay_edges(self, factor: float = 0.98):
        """所有边权重乘以 factor，低于 0.1 的边删除。"""
        self._conn.execute("UPDATE edges SET weight = weight * ?", (factor,))
        self._conn.execute("DELETE FROM edges WHERE weight < 0.1")
        self._conn.commit()

    def edge_count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]

    def dump(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT source_id, target_id, relation, weight FROM edges ORDER BY weight DESC"
        ).fetchall()
        return [{"src": r[0][:8], "tgt": r[1][:8], "rel": r[2], "w": round(r[3], 2)}
                for r in rows]


# ══════════════════════════════════════════════════════════════
# 3. NarrativeStore  ──  向量层 + 动态注意力
# ══════════════════════════════════════════════════════════════

class NarrativeStore:
    """
    碎片向量存储（Chroma）+ 动态注意力检索。

    碎片元数据字段：
      abstraction_score  抽象度 [0,1]，由图结构派生（reorganize ④ 步）
      importance         重要度 [0,1]，由入度派生（reorganize ⑤ 步）
      emotional_weight   情感权重 [-1,1]，由事件-信念边方向派生（reorganize ⑥ 步）
      confidence         置信度 [0,1]，仅在生成时由 LLM 提供
      fragment_type      neutral / seed / pattern / contradiction / tension / goal / archived
      strength           信念/目标强度 [0,1]（neutral 碎片无意义）
      valence            "pursue" / "avoid"（仅 goal 有意义）
      retention          留存率 [0,1]，衰减后耗尽则软删除
      created_at         UNIX 时间戳
      last_activated     上次被 activate 的时间戳（用于 recency 计算）

    注意力公式：
      attention = relevance
                × (1 + 0.5·importance)
                × (1 + 0.8·|emotional_weight|)
                × (1 + recency_bonus)
                × retention
    """

    def __init__(self, name: str, persist_path: str):
        self._chroma = chromadb.PersistentClient(path=persist_path)
        self._col    = self._chroma.get_or_create_collection(
            name=name, metadata={"hnsw:space": "cosine"}
        )
        print(f"[Store] 加载 {EMBED_MODEL} …")
        device = ("cuda" if _TORCH_AVAILABLE and __import__("torch").cuda.is_available()
                  else "cpu")
        self._enc = SentenceTransformer(EMBED_MODEL, device=device)
        print(f"[Store] 就绪 | device={device} | Fragment={self._col.count()}")

    # ── 写入 ─────────────────────────────────

    def add(
        self,
        content:           str,
        abstraction_score: float = 0.0,
        importance:        float = 0.5,
        emotional_weight:  float = 0.0,
        confidence:        float = 1.0,
        fragment_type:     str   = "neutral",
        strength:          float = 0.5,
        valence:           str   = "",        # "pursue" / "avoid"，仅 goal 有效
    ) -> str:
        """
        添加碎片并存入向量库。

        importance / emotional_weight / strength 初始值仅作占位；
        真实值由 reorganize 循环的结构派生步骤覆写。
        LLM 不直接注入这些数值（confidence 除外）。
        """
        fid = str(uuid.uuid4())
        now = int(time.time())
        emb = self._enc.encode(content, normalize_embeddings=True).tolist()
        self._col.add(
            ids=[fid], embeddings=[emb], documents=[content],
            metadatas=[{
                "abstraction_score": abstraction_score,
                "importance":        importance,
                "emotional_weight":  emotional_weight,
                "confidence":        confidence,
                "fragment_type":     fragment_type,
                "strength":          strength,
                "valence":           valence,
                "retention":         1.0,
                "created_at":        now,
                "last_activated":    now,
            }],
        )
        _BADGE = {"contradiction": "⚡", "tension": "〰", "pattern": "◆",
                  "seed": "◇", "goal": "◎"}
        print(f"  [{_BADGE.get(fragment_type,'·')} "
              f"abs={abstraction_score:.2f} str={strength:.2f}] {content[:60]}")
        return fid

    def update_metadata(self, fid: str, **patch):
        """部分更新 metadata（embedding 和 document 不变）。"""
        res = self._col.get(ids=[fid], include=["metadatas"])
        if not res["ids"]:
            return
        meta = dict(res["metadatas"][0])
        meta.update(patch)
        self._col.update(ids=[fid], metadatas=[meta])

    def update_abstraction_score(self, fid: str, score: float):
        self.update_metadata(fid, abstraction_score=score)

    def update_strength(self, fid: str, strength: float):
        self.update_metadata(fid, strength=_clamp(strength))

    # ── 向量工具 ─────────────────────────────

    def get_embeddings_batch(self, ids: list[str]) -> dict[str, np.ndarray]:
        """批量拉取 embedding（用于 NarrativeContext 语义中心计算和图扩展语义轴打分）。"""
        if not ids:
            return {}
        res = self._col.get(ids=ids, include=["embeddings"])
        return {fid: np.array(e, dtype=np.float32)
                for fid, e in zip(res["ids"], res["embeddings"])}

    def build_context(self, frags: list[dict]) -> NarrativeContext:
        """
        从激活碎片集合构建当前叙事上下文。

        emotional_tone  = Σ(emo × weight) / Σ(weight)
        semantic_center = normalize(Σ(embedding × weight))

        weight 取 field_activation（ActivationRuntime.activation_snapshot
        产出的键名）优先，取不到则退回遗留键名 attention（NarrativeStore.activate
        产出的键名），两者都取不到才用 1.0。

        v8.0 修正：此前只认 attention 键，但唯一调用方 ActivationRuntime.mood()
        传入的 frags 用的是 field_activation 键，键名不匹配导致静默 fallback
        成所有碎片权重均为 1.0——mood() 从 v7.4 引入起就没有真正按激活强度
        加权过，是未加权平均，而非文档声称的"激活强度加权"。
        """
        if not frags:
            return NarrativeContext(0.0, None)

        def _w(f: dict) -> float:
            return f.get("field_activation", f.get("attention", 1.0))

        total_w = sum(_w(f) for f in frags)
        tone = sum(
            f["metadata"].get("emotional_weight", 0.0) * _w(f)
            for f in frags
        ) / max(total_w, 1e-6)

        emb_map = self.get_embeddings_batch([f["id"] for f in frags])
        embs, weights = [], []
        for f in frags:
            e = emb_map.get(f["id"])
            if e is not None:
                embs.append(e)
                weights.append(_w(f))

        center = None
        if embs:
            w   = np.array(weights, dtype=np.float32)
            raw = (np.stack(embs) * w[:, None]).sum(axis=0)
            nrm = np.linalg.norm(raw)
            center = raw / nrm if nrm > 1e-6 else raw

        return NarrativeContext(float(tone), center)

    def find_similar(self, content: str, threshold: float = DEDUP_SIMILARITY_THRESHOLD) -> str | None:
        """碎片去重：返回高度相似已有碎片的 id，无则 None。"""
        if self._col.count() == 0:
            return None
        emb = self._enc.encode(content, normalize_embeddings=True).tolist()
        res = self._col.query(query_embeddings=[emb], n_results=1, include=["distances"])
        if res["ids"][0] and (1.0 - res["distances"][0][0]) >= threshold:
            return res["ids"][0][0]
        return None

    # ── 检索 ─────────────────────────────────

    def activate(self, query: str, top_k: int = 8, write_recency: bool = True) -> list[dict]:
        """
        动态注意力检索（Focus Engine）。

        先用 Chroma 向量检索拉取候选集（top_k × 3 以补偿归档碎片的缺口），
        过滤 archived 碎片，按注意力公式重新排序后返回 top_k。

        write_recency=True 时：被命中的碎片 last_activated 更新，retention 回血。
        write_recency=False 时：只读，用于离线分析场景（不污染 recency 状态）。
        """
        if self._col.count() == 0:
            return []
        emb     = self._enc.encode(query, normalize_embeddings=True).tolist()
        fetch_k = min(top_k * 3, self._col.count())
        res = self._col.query(
            query_embeddings=[emb],
            n_results=fetch_k,
            include=["documents", "metadatas", "distances"],
        )
        now = int(time.time())
        fragments: list[dict] = []
        for i, doc in enumerate(res["documents"][0]):
            fid  = res["ids"][0][i]
            meta = dict(res["metadatas"][0][i])
            if meta.get("fragment_type") == "archived":
                continue
            rel = 1.0 - res["distances"][0][i]
            fragments.append({"id": fid, "content": doc, "metadata": meta, "relevance": rel})
            if write_recency:
                meta["last_activated"] = now
                meta["retention"] = min(1.0, meta.get("retention", 1.0)
                                        + FRAGMENT_REACTIVATION_BOOST)
                self._col.update(ids=[fid], metadatas=[meta])
            if len(fragments) >= top_k:
                break

        for f in fragments:
            m = f["metadata"]
            hours = max(0.0, (now - m.get("last_activated", now)) / 3600.0)
            f["attention"] = (
                max(f["relevance"], 0.0)
                * (1 + 0.5  * m.get("importance", 0.5))
                * (1 + 0.8  * abs(m.get("emotional_weight", 0.0)))
                * (1 + RECENCY_DECAY_PER_HOUR ** hours)
                * max(m.get("retention", 1.0), 0.05)
            )
        return sorted(fragments, key=lambda x: x["attention"], reverse=True)

    # ── 批量读取 ─────────────────────────────

    def get_by_ids(self, ids: list[str]) -> list[dict]:
        if not ids:
            return []
        res = self._col.get(ids=ids, include=["documents", "metadatas"])
        return [{"id": res["ids"][i], "content": res["documents"][i],
                 "metadata": res["metadatas"][i]}
                for i in range(len(res["ids"]))]

    def get_since(self, timestamp: int, limit: int = 60) -> list[dict]:
        res = self._col.get(
            where={"created_at": {"$gte": timestamp}},
            include=["documents", "metadatas"],
            limit=limit,
        )
        items = [{"id": res["ids"][i], "content": res["documents"][i],
                  "metadata": res["metadatas"][i]}
                 for i in range(len(res["ids"]))]
        if len(items) >= limit:
            print(f"  [Store] get_since 命中 limit={limit}，可能有碎片被截断")
        return items

    def get_by_type(self, types: list[str], limit: int = 40) -> list[dict]:
        res = self._col.get(
            where={"fragment_type": {"$in": types}},
            include=["documents", "metadatas"],
            limit=limit,
        )
        return [{"id": res["ids"][i], "content": res["documents"][i],
                 "metadata": res["metadatas"][i]}
                for i in range(len(res["ids"]))]

    def get_all(self, limit: int = 200, active_only: bool = True) -> list[dict]:
        total = self._col.count()
        res   = self._col.get(include=["documents", "metadatas"], limit=limit)
        items = [{"id": res["ids"][i], "content": res["documents"][i],
                  "metadata": res["metadatas"][i]}
                 for i in range(len(res["ids"]))]
        if active_only:
            items = [it for it in items if it["metadata"].get("fragment_type") != "archived"]
        if total > limit:
            print(f"  [Store] get_all 截断：共 {total}，仅返回 {limit}")
        return items

    def count(self) -> int:
        return self._col.count()

    def count_active(self) -> int:
        if self._col.count() == 0:
            return 0
        all_meta = self._col.get(include=["metadatas"])["metadatas"]
        return sum(1 for m in all_meta if m.get("fragment_type") != "archived")

    # ── 衰减 ─────────────────────────────────

    def decay_fragments(self, factor: float = FRAGMENT_DECAY_FACTOR,
                        floor: float = FRAGMENT_ARCHIVE_FLOOR) -> int:
        """
        碎片衰减：所有未归档碎片 retention × factor。
        低于 floor 时软删除（fragment_type → "archived"），移出检索，保留数据。

        常被 activate 命中的碎片会因 FRAGMENT_REACTIVATION_BOOST 回血而长期留存；
        被遗忘的碎片 retention 逐渐归零后淡出（但 ExperienceArchive 中的原文仍在）。
        返回本次归档的碎片数。
        """
        if self._col.count() == 0:
            return 0
        res      = self._col.get(include=["metadatas"])
        archived = 0
        for i, fid in enumerate(res["ids"]):
            meta = dict(res["metadatas"][i])
            if meta.get("fragment_type") == "archived":
                continue
            new_ret = meta.get("retention", 1.0) * factor
            if new_ret < floor:
                meta["fragment_type"] = "archived"
            meta["retention"] = new_ret
            self._col.update(ids=[fid], metadatas=[meta])
            if meta["fragment_type"] == "archived":
                archived += 1
        return archived


# ══════════════════════════════════════════════════════════════
# 4. DeepSeekLLM  ──  LLM 接口
# ══════════════════════════════════════════════════════════════

class DeepSeekLLM:
    """
    DeepSeek API 封装（OpenAI 兼容协议）。

    chat_json 在 JSON 解析失败时重试一次，并注入格式纠正提示。
    """

    def __init__(self, api_key: str, base_url: str = DEEPSEEK_URL):
        self._client = OpenAI(api_key=api_key, base_url=base_url)

    def chat(self, system: str, user: str, temperature: float = 0.7) -> str:
        r = self._client.chat.completions.create(
            model=DEEPSEEK_MODEL,
            messages=[{"role": "system", "content": system},
                      {"role": "user",   "content": user}],
            temperature=temperature,
        )
        return r.choices[0].message.content

    def chat_json(self, system: str, user: str, temperature: float = 0.3) -> dict:
        raw = self.chat(system + "\n只输出纯 JSON，不加 markdown。", user, temperature)
        try:
            return json.loads(self._strip_fences(raw))
        except json.JSONDecodeError:
            raw2 = self.chat(
                system + "\n你上次的输出不是合法 JSON。请只输出纯 JSON 对象，不含任何额外文字。",
                user, temperature=0.0,
            )
            return json.loads(self._strip_fences(raw2))

    @staticmethod
    def _strip_fences(raw: str) -> str:
        raw = raw.strip()
        if raw.startswith("```"):
            raw = "\n".join(raw.split("\n")[1:])
            if raw.endswith("```"):
                raw = raw[:raw.rfind("```")]
        return raw.strip()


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

    def process(self, scene: str) -> dict:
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

        try:
            response = self.llm.chat_json(
                system, f"场景：{scene}\n\n叙事碎片：\n{narrative_ctx}", temperature=0.8
            )
        except Exception as e:
            response = {"error": str(e)}

        # ⑦ 响应内容低强度回场（v8.0）：说出口的话/内心冲突反过来强化
        #    相关记忆的当前激活。强度刻意低于 inject 的真实回忆（0.30 vs 1.0）
        #    ——这是 LLM 生成内容的自我强化，不应该和外部真实刺激同等权重，
        #    否则场可能被 LLM 自己的输出越推越极端（正反馈失控）。
        spoken = " ".join(
            str(response.get(k, "")) for k in ("dialogue", "inner_conflict")
        ).strip()
        if spoken and "error" not in response:
            self.runtime.reactivate(spoken, strength=0.30)

        injected_active = sorted(
            (f for f in snapshot if f["id"] in injected),
            key=lambda x: x.get("field_activation", 0), reverse=True
        )

        return {
            "scene":                scene,
            "context":              str(context),
            "field_steps":          n_steps,
            "seed_count":           len(injected_active),
            "expanded_count":       len(snapshot) - len(injected_active),
            "has_conflict":         bool(tension_pairs),
            "reinforced_conflicts": n_reinforced,
            "top_activated":        [{"c": f["content"][:30],
                                      "att": round(f.get("field_activation", 0), 3)}
                                     for f in injected_active[:3]],
            "response":             response,
        }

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
                        s_abs = candidates[idx]["metadata"].get("abstraction_score", 0.0)
                        t_abs = nf["metadata"].get("abstraction_score", 0.0) if direction == "cand_to_target" \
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

        for bid, tgt in direct_target.items():
            final_strength[bid] = tgt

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

    叙事场运行时（self.runtime）只存在于内存，不持久化到磁盘——
    它代表 NPC"此刻在想什么"的工作记忆状态，程序重启即自然清空，
    这与 Store/Graph 的长期记忆持久化是不同时间尺度的两件事（v7.5）。
    """

    def __init__(self, npc_name: str, api_key: str,
                 base_url: str = DEEPSEEK_URL, db_path: str = "./ng_db"):
        Path(db_path).mkdir(exist_ok=True)
        store   = NarrativeStore(_safe_chroma_name(npc_name), f"{db_path}/chroma")
        graph   = NarrativeGraph(f"{db_path}/graph.db")
        archive = ExperienceArchive(f"{db_path}/graph.db")
        llm     = DeepSeekLLM(api_key=api_key, base_url=base_url)

        # 唯一的叙事场运行时，在线/离线循环共享，贯穿 NPC 整个生命周期（v7.5）
        runtime = ActivationRuntime(store, graph)

        self.store    = store
        self.graph    = graph
        self.archive  = archive
        self.runtime  = runtime
        self.online   = OnlineLoop(store, graph, llm, npc_name, runtime)
        self.offline  = OfflineLoop(store, graph, archive, llm, runtime)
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
        """离线整合：perceive → extract_edges → reorganize → reconsolidate → decay。"""
        print(f"\n[{self.npc_name}] ── Offline Loop ──")
        new_frags = self.offline.perceive()
        print(f"  Perceive      : {len(new_frags)} Fragment")
        n_edges   = self.offline.extract_edges(new_frags)
        print(f"  EdgeExtract   : {n_edges} Edge")
        n_reorg   = self.offline.reorganize()
        print(f"  Reorganize    : {n_reorg} 新增（Edge + Fragment）")
        n_recon   = self.offline.reconsolidate()
        print(f"  Reconsolidate : {n_recon} 再固化碎片")
        self.offline.decay(days=days)
        print(f"  Store={self.store.count()} Fragment | "
              f"Graph={self.graph.edge_count()} Edge | "
              f"Archive={self.archive.count()} 原始经历\n")

    def dump(self):
        """打印当前叙事场全貌（trait 层：碎片+目标 motivates 边+边摘要；
        state 层：runtime 当前激活快照+mood+收敛分数）。"""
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

        # 场状态（state 层，Change 逐一解决 ④）：此前 dump() 只显示 trait
        # 层（Store/Graph 的持久数值），完全看不到"此刻在想什么"——
        # 想看只能像调试时那样自己写脚本查 runtime._act。这里单独成块，
        # 不混入上面的 trait 层列表，呼应整个项目 trait/state 分离的原则。
        snapshot = self.runtime.activation_snapshot(limit=10, threshold=0.05)
        print(f"\n  ── Field State（此刻在场上，state 层）──")
        if not snapshot:
            print("  （场为空——尚无激活，或距上次交互已久已完全衰减）")
        else:
            mood = self.runtime.mood()
            conv = self.runtime.convergence_score
            print(f"  mood={mood}  convergence={conv:.2f}")
            for f in snapshot:
                ftype = f["metadata"].get("fragment_type", "neutral")
                act   = f.get("field_activation", 0.0)
                print(f"  {_BADGE.get(ftype,'·')} [act={act:.2f}] {f['content'][:40]}")
        print(f"{'═'*72}\n")


# ══════════════════════════════════════════════════════════════
# Demo
# ══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import os, shutil

    API_KEY = os.getenv("DEEPSEEK_API_KEY")
    if not API_KEY:
        raise SystemExit("请先设置环境变量 DEEPSEEK_API_KEY")

    shutil.rmtree("./demo_ng_db", ignore_errors=True)
    npc = NarrativeFieldAgent("老板娘", API_KEY, db_path="./demo_ng_db")

    def show(r: dict):
        print(f"  context={r.get('context','')} "
              f" conflict={r['has_conflict']} reinforced={r['reinforced_conflicts']}")
        print(f"  top: {r['top_activated']}")
        print(json.dumps(r["response"], ensure_ascii=False, indent=2))

    # ═══ 阶段 1：信任建立 ═══
    print("═══ 阶段1 信任建立 ═══")
    f1      = npc.seed("玩家在暴风雪中救了我女儿", strength=0.5)
    f2      = npc.seed("玩家借给我100金币渡过难关", strength=0.5)
    f3      = npc.seed("玩家帮我赶走了骚扰我的醉汉", strength=0.5)
    f_belief = npc.seed("玩家总是在我最困难时出现", strength=0.5)
    f_trust  = npc.seed("我信任这个玩家", strength=0.5)
    npc.seed_edge(f1,      f_belief, "supports",   0.90)
    npc.seed_edge(f2,      f_belief, "supports",   0.85)
    npc.seed_edge(f3,      f_belief, "supports",   0.80)
    npc.seed_edge(f_belief, f_trust, "generalizes", 0.90)
    npc.seed_edge(f1,      f_trust, "generalizes",  0.80)

    # 目标初始化
    g_protect = npc.seed_goal("保护女儿不再受到伤害",       valence="pursue", strength=0.55)
    g_dignity = npc.seed_goal("守护酒馆和自身尊严",         valence="pursue", strength=0.50)
    g_guard   = npc.seed_goal("不再轻信任何人的表面好意",   valence="avoid",  strength=0.25)
    npc.seed_edge(f1,      g_protect, "motivates", 0.90)
    npc.seed_edge(f_trust, g_protect, "motivates", 0.70)
    npc.seed_edge(f3,      g_dignity, "motivates", 0.80)
    npc.seed_edge(f_belief, g_dignity, "motivates", 0.70)

    print("\n── 感知：玩家走进酒馆 ──")
    show(npc.perceive("玩家走进酒馆，微笑着向我打招呼"))
    npc.sleep()

    # ═══ 阶段 2：小摩擦 ═══
    print("\n═══ 阶段2 小摩擦 ═══")
    npc.store.add("玩家喝醉后对我大声呵斥")
    npc.store.add("玩家忘记归还借我的钱，装作没这回事")
    npc.sleep()
    print("\n── 感知：玩家又来喝酒 ──")
    show(npc.perceive("玩家大咧咧走进酒馆，拍着桌子要酒"))

    # ═══ 阶段 3：修复 ═══
    print("\n═══ 阶段3 修复 ═══")
    npc.store.add("玩家第二天专程来道歉，还多还了利息")
    npc.store.add("玩家帮我修好了漏雨的屋顶")
    npc.sleep()
    print("\n── 感知：玩家温和地来帮忙 ──")
    show(npc.perceive("玩家提着工具箱走进酒馆，说要帮我修屋顶"))

    # ═══ 阶段 4：重大背叛 ═══
    print("\n═══ 阶段4 重大背叛 ═══")
    b1 = npc.store.add("玩家出卖了我女儿的藏身之处给仇家")
    b2 = npc.store.add("玩家拒绝还钱并威胁举报我私藏违禁品")
    b3 = npc.store.add("玩家当众羞辱我，说我是个不值钱的女人")
    npc.seed_edge(b1, f_trust,  "contradicts", 0.95)
    npc.seed_edge(b2, f_trust,  "contradicts", 0.90)
    npc.seed_edge(b3, f_trust,  "contradicts", 0.85)
    npc.seed_edge(b1, f_belief, "contradicts", 0.90)
    npc.seed_edge(b1, g_protect, "motivates",  0.95)
    npc.seed_edge(b1, g_guard,   "motivates",  0.90)
    npc.seed_edge(b2, g_guard,   "motivates",  0.85)
    npc.seed_edge(b3, g_dignity, "motivates",  0.80)
    npc.sleep()
    print("\n── 感知：背叛后玩家竟又出现 ──")
    show(npc.perceive("玩家推开酒馆大门，像往常一样走向吧台"))

    # ═══ 阶段 5：部分弥补 ═══
    print("\n═══ 阶段5 部分弥补 ═══")
    npc.store.add("玩家偷偷帮我女儿逃出了仇家追杀")
    npc.store.add("玩家托人送来一袋金币和一封没有署名的信")
    npc.seed_edge(npc.store.add("玩家又救了我女儿一次"), f_trust, "supports", 0.9)
    npc.sleep()
    print("\n── 感知：得知玩家暗中救人 ──")
    show(npc.perceive("我听说女儿是被一个蒙面人救走的，那身影很像他"))

    # ═══ 阶段 6：最终对峙 ═══
    print("\n═══ 阶段6 最终对峙 ═══")
    npc.sleep()
    print("\n── 感知：玩家要求了断 ──")
    show(npc.perceive("玩家径直走到我面前，低声说：我们之间的事，今天得说清楚"))

    npc.dump()
