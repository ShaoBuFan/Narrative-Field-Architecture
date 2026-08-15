# 08 · 版本演进

> 本篇梳理项目从 v2.0 理论到 v7.0 工程化的演进脉络，每个版本的设计决策与动机。历史代码与文档见 `../../archive/`。
>
> ⚠️ v8（ActivationRuntime + Encoding Loop + v8.2 reconsolidate 场连接）未收入本文，见 [`../settled/v8-migration.md`](../settled/v8-migration.md)。

## 演进时间线

```
v2.0  理论设计      ────  v3.0/v3.1  首批实现  ────  v4.0  单体工程化
（叙事场理论）          （模式冻结/DAG）        （抽象度+注意力+信念层）
                                                       │
                                                       ▼
                              v7.0  包化 + 配置化 + 类型修复 + React/FastAPI + 角色卡
```

## v2.0 — 叙事场理论设计

**文档**：[`archive/README_v2_design.md`](../../archive/README_v2_design.md)、[`paper.md`](../thinking/paper.md)

提出核心命题：**人格、关系、价值观、世界观并非独立结构，而是同一种认知对象（叙事碎片）在不同抽象层级上的表现形式**。反对把记忆/人格/信念当作不同类型数据分别存储的传统模型。

确立五大设计原则的雏形：结构派生、软删除、情感涌现、上下文调制、目标一等公民。这一版只有理论，无可运行代码。

## v3.0 — 首批可运行实现

**代码**：[`archive/v3.0_ainpc.py`](../../archive/v3.0_ainpc.py)

把理论落成首个可运行实现。建立了三层存储雏形（原始经历 / 向量-图双存储），实现在线/离线两循环。LLM 直接给数值（importance/emotional_weight），数值与结构脱节。

## v3.1 — 模式冻结与图局部性

**代码**：[`archive/v3.1_narrative_graph.py`](../../archive/v3.1_narrative_graph.py)
**评审**：[`archive/NOTE1.md`](../../archive/NOTE1.md)、[`archive/CLAUDE_v3.md`](../../archive/CLAUDE_v3.md)

引入两个关键机制：

- **模式冻结**：只有 neutral/seed 可作归纳源，高层信念只作矛盾参考——防止 pattern→pattern 无限递归膨胀。
- **图局部性（Graph Locality）**：reorganize 增量化，只处理焦点集合（新碎片 + 语义近邻），不全量扫描。`_last_reorganize` 持久化到 meta 表。

**遗留问题**（`../../archive/ANALYSIS.md` 记录）：抽象度二值坍塌（全画 supports 时 score=0）、冷启动死锁（abs 全 0 建不了 generalizes）、`emotional_weight` 仍由 LLM 给。

## v4.0 — 单体工程化

**代码**：[`archive/v4.0_narrative_field.py`](../../archive/v4.0_narrative_field.py)（64KB 单体）
**自检**：[`archive/v4.0_selftest.py`](../../archive/v4.0_selftest.py)
**重构设计**：[`refactor.md`](../settled/refactor.md)

基于 `../../archive/ANALYSIS.md` 的事实验证清单，系统性重构：

1. **复合抽象度**：`0.4·depth + 0.4·evidence + 0.2·span`，三维合成。evidence 计 `generalizes + supports` 入度——修复 v3.1 的二值坍塌。
2. **动态注意力**：`relevance × (1+0.5·imp) × (1+0.8·|emo|) × (1+recency) × retention`，创伤/温暖优先。
3. **信念强度层**：`strength = clamp(0.5 + 0.15·Σ linked_emo)`，含链式传导。
4. **情感结构派生**：`emotional_weight` 从事件-信念边方向派生（不再 LLM 给），tanh 压缩。
5. **软删除**：碎片 retention 耗尽 → archived，不硬删。
6. **冷启动修复**：generalizes 方向由 LLM 给 direction，代码只纠正非法方向，不因 abs 相近丢弃。
7. **目标作为一等公民**：goal fragment + motivates 边 + strength 派生。
8. **再固化**：reconsolidate 接入 sleep，带 confabulation guard。

确立了 **LLM 不提供数值**的纪律（仅 confidence 例外）。

## v7.0 — 包化 + 交互层

当前版本。在 v4.0 单体基础上：

### 工程化重构
- **拆包**：64KB 单体 → `backend/narrative_field_7/` 13 模块（config/utils/context/archive/graph/store/llm/online/offline/agent/generator/coggraph）。
- **配置化**：所有可调变量抽到 `settings.json`，嵌套 dataclass schema，缺键回退默认。
- **类型修复**：pyright 0 errors（修了 `_Section` 动态属性、Chroma Optional 下划线、`mkdir parents` 等）。
- **流式**：`DeepSeekLLM.chat_stream` + `OnlineLoop.process_stream`，支持 SSE 打字机对白。

### 交互层
- **生成器**：`generator.py` 模板+填表确定性播种，零 token 数值初始化（直接跑 reorganize ④-⑧）。
- **FastAPI 服务层**：`server.py` REST + SSE，per-NPC Lock 串行化，agent 注册表。
- **React 前端**：`frontend/` Vite+React+TS，react-force-graph 认知图谱，SSE 流式对白。
- **角色卡存档**：profile.json + 扫描 npc_db + 导出/导入 zip。
- **Gradio 备用**：`interactive.py` 保留作快速原型。

### 架构纪律延续
v7.0 严格延续 v4.0 的"LLM 不提供数值"——`process_stream` 的 ④-⑧ 仍是纯结构派生，流式只流 LLM 的对白文本，数值层不动。

## 关键设计决策的演进

| 决策 | v3.x | v4.0 | v7.0 |
|---|---|---|---|
| 数值来源 | LLM 给 | 结构派生（仅 confidence 例外） | 同 v4.0，纪律延续 |
| 抽象度 | 二值坍塌 | 三维合成 | 同 v4.0 + 配置化权重 |
| 情感 | LLM 给 | 事件-信念边方向派生 | 同 v4.0 |
| generalizes 方向 | abs 相近不建（死锁） | LLM 给 direction + 代码纠正 | 同 v4.0 |
| reorganize | 全量扫描 | 增量（Graph Locality） | 同 v4.0 + 持久化 meta |
| 再固化 | skeleton | 接入 sleep + confabulation guard | 同 v4.0 |
| 交互 | 无 | 脚本 demo | Gradio → React/FastAPI |
| 持久化 | — | 可恢复 | + 角色卡 profile.json + 导入导出 |

## 设计哲学的一贯性

从 v2.0 理论到 v7.0 工程化，**核心命题从未改变**：结构涌现替代数值赋值。每个版本的演进都是在更严格地贯彻这条纪律——从 v3.x 的"LLM 给数值"到 v4.0 的"结构派生"，再到 v7.0 的"流式只流文本、数值层不动"。代码在变，哲学不变。

---

上一篇：[07 · 前端](07-frontend.md) ｜ 下一篇：[09 · 开发指南](09-development-guide.md)
