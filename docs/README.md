# AiNPC 文档集

> Narrative Field Architecture v7.0 的文档按性质分为五类。下表是入口导航。

## 五类文档

| 类别 | 目录 | 性质 | 入口 |
|---|---|---|---|
| 传统设计文档 | [`design/`](design/README.md) | 描述性，与源码 1:1 核对，标注默认值。改认知逻辑/API/前端前必读。 | [`design/README.md`](design/README.md) |
| 思考 | [`thinking/`](thinking/) | 方向沉淀与构想，可能尚未实现，**不保证与当前代码一致**。 | [`thinking/`](thinking/) |
| 沉淀 | [`settled/`](settled/) | 已落定的事实清单与重构决策，作为后续工作的依据。 | [`settled/`](settled/) |
| 讨论 | [`discussion/`](discussion/) | 设计评审与来回讨论记录。 | [`discussion/`](discussion/) |
| 开放问题 | [`open-problems/`](open-problems/) | 当前未解决的关键问题与缓解路径。 | [`open-problems/`](open-problems/) |

## 推荐阅读路径

### 快速了解（30 分钟）
1. [`design/01 设计哲学`](design/01-design-philosophy.md) —— 这个项目在反什么、主张什么
2. [`design/02 架构`](design/02-architecture.md) §1-3 —— 整体长什么样
3. [`../README.md`](../README.md) —— 怎么跑起来

### 深入理解认知机制（2 小时）
1. design/01 → 02 → [`03 数据结构`](design/03-data-structures.md)
2. [`04 核心算法`](design/04-algorithms.md) —— 全部公式，重点
3. [`05 认知循环`](design/05-cognitive-cycles.md) —— 算法在运行时怎么串起来

### 动手开发
1. [`09 开发指南`](design/09-development-guide.md) —— 环境/测试/扩展点
2. [`06 API 参考`](design/06-api-reference.md) + [`07 前端`](design/07-frontend.md) —— 改接口/前端
3. [`04 核心算法`](design/04-algorithms.md) —— 改认知逻辑时必读

### 理解设计来由与未竟方向
1. [`design/08 版本演进`](design/08-version-evolution.md) —— 为什么这么设计
2. [`settled/`](settled/) —— v4.0 重构依据与决策
3. [`thinking/`](thinking/) —— 编码幻觉与叙事收敛（10）、Memory→Cognition（11）、竞争动力学（[`12`](thinking/12-competitive-narrative-dynamics.md)）等构想
4. [`open-problems/`](open-problems/) —— 当前 3 个关键问题（编码幻觉 / 短期记忆缺失 / 信念强度张力缺口），总览见 [`README.md`](open-problems/README.md)
5. [`discussion/linda-session-report.md`](discussion/linda-session-report.md) —— v8 非脚本涌现实证（linda 32 轮会话分析）
6. [`../archive/`](../archive/) —— v2–v4 历史代码与文档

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
- `design/` 描述性（与源码一致）；`thinking/` 是构想（可能与源码不一致）；二者性质不同，勿混。

## 相关文档（项目根）

- [`../README.md`](../README.md) —— 项目主页（快速开始）
- [`../CLAUDE.md`](../CLAUDE.md) —— AI 助手代码库导览
- [`../archive/`](../archive/) —— 历史版本（v2 设计文档 / v3.0 v3.1 v4.0 实现）
