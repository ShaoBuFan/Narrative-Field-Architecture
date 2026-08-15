# 传统设计文档（Design）

> Narrative Field Architecture v7.0 的描述性技术文档（01–09）。与源码 1:1 核对，标注默认值。这是五类文档中的"设计文档"类；五类总览见 [`../README.md`](../README.md)。

## 文档导航

| # | 文档 | 内容 | 适合谁读 |
|---|---|---|---|
| 01 | [设计哲学](01-design-philosophy.md) | 核心命题、五大设计原则、与传统架构对照 | 所有人，先读这篇 |
| 02 | [架构](02-architecture.md) | 三层存储、两循环、模块职责、数据流 | 想理解整体结构 |
| 03 | [数据结构](03-data-structures.md) | 碎片、边、三层表结构、图表示法 | 想理解存储细节 |
| 04 | [核心算法](04-algorithms.md) | 注意力/抽象度/情感/信念强度/目标强度/图扩展/衰减 全部公式 | 想理解认知机制 |
| 05 | [认知循环](05-cognitive-cycles.md) | perceive/sleep/reorganize 8步/reconsolidate 完整流程 | 想理解运行时行为 |
| 06 | [API 参考](06-api-reference.md) | FastAPI 端点、SSE、契约、并发模型 | 前端/外部集成 |
| 07 | [前端](07-frontend.md) | React 架构、组件、SSE 消费、图谱可视化 | 前端开发 |
| 08 | [版本演进](08-version-evolution.md) | v2→v7 演进脉络、各版本设计决策 | 想理解设计来由 |
| 09 | [开发指南](09-development-guide.md) | 环境/运行/测试/配置/扩展点/已知限制 | 想动手改代码 |

> 编码幻觉与叙事收敛属"思考"类，见 [`../thinking/10-encoding-hallucination-and-narrative-convergence.md`](../thinking/10-encoding-hallucination-and-narrative-convergence.md)。

## 推荐阅读路径

### 快速了解（30 分钟）
1. [01 设计哲学](01-design-philosophy.md) —— 这个项目在反什么、主张什么
2. [02 架构](02-architecture.md) §1-3 —— 整体长什么样
3. [README](../../README.md) —— 怎么跑起来

### 深入理解认知机制（2 小时）
1. 01 → 02 → 03（数据结构）
2. [04 核心算法](04-algorithms.md) —— 全部公式，重点
3. [05 认知循环](05-cognitive-cycles.md) —— 算法在运行时怎么串起来

### 动手开发
1. [09 开发指南](09-development-guide.md) —— 环境/测试/扩展点
2. [06 API 参考](06-api-reference.md) + [07 前端](07-frontend.md) —— 改接口/前端
3. [04 核心算法](04-algorithms.md) —— 改认知逻辑时必读

### 理解设计来由
1. [08 版本演进](08-version-evolution.md) —— 为什么这么设计
2. [`../settled/`](../settled/) —— v4.0 重构依据与决策
3. [`../thinking/`](../thinking/) —— 编码幻觉与叙事收敛构想
4. [`../../archive/`](../../archive/) —— v2–v4 历史代码与文档

## 核心概念速查

- **叙事碎片（fragment）**：唯一认知原语。记忆/信念/目标/矛盾都是 fragment，靠 `fragment_type` 区分。
- **结构派生**：所有数值（抽象度/重要度/情感/强度）由图拓扑算，LLM 只给内容和 confidence。
- **三层存储**：原始经历（SQLite）+ 向量层（Chroma，节点）+ 关系层（SQLite，边），fragment id 关联。
- **两循环**：在线 perceive（实时响应，1 次 LLM）+ 离线 sleep（深度整合，多次 LLM）。
- **五大原则**：结构派生、软删除、情感涌现、上下文调制、目标一等公民。

## 文档约定

- 公式与代码 1:1 对应，均从源码逐行核对，标注默认值（`settings.json`）。
- 文件引用用相对路径，如 `backend/narrative_field_8/offline.py:298`。
- 算法默认参数来自 `settings.json`，可调；文档标注默认值供参考。
- 中文撰写，公式/代码/字段名用英文。
- 本目录描述性（与源码一致）；[`../thinking/`](../thinking/) 是构想（可能与源码不一致），勿混。

## 相关文档（项目根）

- [`../../README.md`](../../README.md) —— 项目主页（快速开始）
- [`../../CLAUDE.md`](../../CLAUDE.md) —— AI 助手代码库导览
- [`../thinking/paper.md`](../thinking/paper.md) —— 理论文档
- [`../settled/refactor.md`](../settled/refactor.md) —— v4.0 重构设计
- [`../settled/v8-migration.md`](../settled/v8-migration.md) —— v7→v8.2 迁移记录（本目录设计文档为 v7，v8 增量见此）
- [`../../archive/`](../../archive/) —— 历史版本（v2 设计文档 / v3.0 v3.1 v4.0 实现）
