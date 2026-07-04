# v7 → v8.2 迁移记录

> 落定事实清单。记录把 `archive/narrative_field_v8.2.py`（单文件蓝图）拆为 `backend/narrative_field_8/` 包时做了什么、为什么、刻意没做什么。

## 起因

v7 包（`backend/narrative_field_7/`，现归档于 `archive/narrative_field_7_package/`）的认知引擎核心是"检索（top-K activate）"。v8.2 蓝图把核心换成 **`ActivationRuntime`——场作为活的激活分布**，并重写离线 `perceive` 为 Encoding Loop。本分支 `feat/encoding-hallucination-convergence` 的主题正是用 v8.2 蓝图升级架构。

## 形态决策

**包 + 模块拆分**（非单文件，非"单文件引擎 + 薄包装"）。理由：项目刚做过前后端分离重构（v7 是包），`server/interactive/generator/coggraph/config` 这些基础设施层 v8.2 蓝图没有、必须复用 v7 的；拆分后每个模块可读，且与 v7 模块 1:1 对应便于 diff。

**算法逐字保留**：v8.2 蓝图的认知算法、默认常量、docstring 全部原样迁入对应模块，不做"改进"。仅做机械拆分 + 必要的包内 import 改写。

## 模块来源

| v8 模块 | 来源 | 备注 |
|---|---|---|
| `runtime.py` | v8.2 `ActivationRuntime` | **v8 核心新模块**，逐字迁入 |
| `online.py` | v8.2 `OnlineLoop` | + 新增 `process_stream()`（见下） |
| `offline.py` | v8.2 `OfflineLoop` | 逐字迁入 + 1 处 bug 修复（见下） |
| `agent.py` | v8.2 `NarrativeFieldAgent` | + v7 `__init__` 签名（见下） |
| `store.py` | v7 + v8.2 `build_context` 键名修复 | 唯一算法差异：v8.0 的 `_w` helper |
| `context.py` / `archive.py` / `graph.py` / `utils.py` | v7 原样 | CONFIG 化 + `_get`/`_query` + `all_edges`，算法值不变 |
| `config.py` / `llm.py` / `generator.py` / `coggraph.py` / `interactive.py` / `server.py` / `__init__.py` | v7 原样 | coggraph/interactive 的 `static` 路径改 `narrative_field_8` |

## 两处"基础设施还原"（不算改算法）

v8.2 蓝图是单文件原型，为聚焦 `ActivationRuntime` 简化掉了两处 v7 已有的基础设施。还原它们不改变认知算法，但否则前端/Key 解析会坏：

1. **`llm.py` 用 v7 版而非 v8.2 版**。v7 `DeepSeekLLM` 是 v8.2 的超集：`chat`/`chat_json` 语义完全相同（同 prompt 后缀、JSON 重试、`_parse_json = json.loads(_strip_fences(...))`），额外多 `chat_stream`（SSE 必需）+ env key 回退（`DEEPSEEK_API_KEY` → `OPENAI_API_KEY` → settings）+ `_parse_json` classmethod。
2. **`agent.__init__` 用 v7 签名**（`api_key: str | None = None`、`mkdir(parents=True, exist_ok=True)`），配合 v7 llm 的 env 回退，让 `generator` 传 `api_key=None` 不炸。v8.2 蓝图是 `api_key: str` 必填。

## 一处对 v8.2 的必要扩展（SSE 契约）

**给 `OnlineLoop` 加 `process_stream()`**。v8.2 蓝图只有非流式 `process()`；v7 `server.py` + React 前端依赖 `context|token|sleeping|done|error` SSE 流。把 `process()` 拆成 `_prepare()`（组装 prompt + 认知前奏，对齐前端 `Prelude`）→ `chat_stream` yield token → LLM 后 `reactivate(spoken, 0.30)` 回场 → `done`。prompt 文本、reactivate 强度、返回字段与 v8.2 逐字一致；`field_steps` 作为 `done` 额外字段附带给调试用。

## 一处 bug 修复（v8.2 回归，非算法）

`extract_edges` 的 generalizes 方向纠正：

```python
# v8.2 蓝图（崩溃）：
t_abs = nf["metadata"].get("abstraction_score", 0.0) if direction == "cand_to_target" ...
# v8（修复）：
t_abs = nf.get("metadata", {}).get("abstraction_score", 0.0) if direction == "cand_to_target" ...
```

`extract_edges` 在真实调用链（`perceive`/`reorganize` ③/`reconsolidate`）里**始终**收到 `nf = {"id", "content"}`（无 `metadata`）——v8.2 直接 `nf["metadata"]` 会 KeyError。v7 原版用 `nf_abs = 0.0`（注释"新压缩碎片 abstraction_score 恒为 0"）。修复用 `.get("metadata", {})` 兜底为 0.0，语义与 v7 一致、算法（高→低方向翻转）不变。`_smoke8` Test B 验证。

## 死代码保留（"算法不变"纪律）

按"保守保留比误删安全"，v8.2 蓝图两处 WIP 遗留逐字保留 + 注释标记：

- `_update_belief_strengths`：`updated = sum(... not self.store.update_strength(...))` 冗余块 + "改为正常循环"重写。双写幂等、count 被覆盖，行为等价。
- `_derive_emotional_weights`：`(pos if _polarity(b)=="pos" else neg).__class__` 空操作行（注释"走一遍触发判断"），实际逻辑在下方 if/else。

## 配置策略

- v7 已 CONFIG 化的旋钮（embedding/llm/edges/fragment/recency/graph_expand/attention/modulation/abstraction 等）仍走 `config.py` + `settings.json`；v8.2 内联的同名常量改 CONFIG 别名，**值不变**。
- v8.2 **新引入**的引擎常量（`MAX_ENCODING_ITERATIONS=3`、`CONVERGENCE_THRESHOLD=0.85`、`PREDICTION_ERROR_THRESHOLD=0.45`、`MOTIVATES_DECAY=0.85`、`MIN_ACTIVATION=0.01`、各 `energy_floor`/`floor_scale`/`decay`/`reactivate` 强度）**保留为各模块模块级常量**（`runtime.py`/`offline.py`），值与 v8.2 蓝图逐字一致，不强行 CONFIG 化（避免引入行为风险）。`settings.example.json` 不接线这些，仅在 CLAUDE.md 记录默认值。

## 测试基建（v8.1"首次实测"纪律的延续）

v8.2 蓝图 docstring 自称 31 项测试已通过，但 `test/` 不在仓库里。本次重建：

- `conftest.py`（仓库根）：把 `backend/` 加进 `sys.path`，使 `python -m pytest test/` 可 import `narrative_field_8`。
- `test/fake_deps.py`：`sys.modules` 桩（仅真实模块不可导入时注入；本机已装为 no-op）。
- `test/fakes.py`：`FakeStore`/`FakeGraph`，纯 content 哈希 embedding（v8.2 修过的那个 fake 坑），`build_context` 绑定真实 `NarrativeStore.build_context`。
- `test/test_activation_runtime.py`：**31 项**，覆盖 v8.2 docstring 声称已验证的全部载荷行为——tick/begin_cycle 分层、inject 取 max、step 三通道（PROPAGATE 调制 / contradicts 固定双向不调制 / motivates 系数 0.85 不调制）、emo_modulation 同向放大异向压缩、**evolve 增量能量修正（v8.1 回归：goal baseline 不再架空弱刺激提前停）**、apply_goal_baseline max-not-overwrite、convergence_score 余弦、state 零 I/O、`_content_frags`/mood/field_center 排除 goal、`_reorder_by_field_relevance` 冷启动原样、`_prioritized_beliefs` 活跃优先+静态兜底。

## 验证门槛（全部通过）

| 门槛 | 结果 |
|---|---|
| `python -m pytest test/ -v` | **31/31 passed**（fidelity gate：拆分后引擎行为 = v8.2 声称行为） |
| `python backend/_smoke8.py` | **13/13 ALL PASS**（mock LLM + 真实 bge-m3，端到端引擎回归） |
| `python backend/_smoke_server.py` | **22/22 ALL PASS**（FastAPI TestClient，SSE/自动sleep/存档全链路） |
| `python backend/_smoke_interactive.py` | **8/8 ALL PASS**（Gradio 层，含自动 sleep + 恢复） |

## DB 兼容性

v8 的 DB schema 与 v7 兼容（同 `edges`/`experiences`/`meta` SQLite 表 + 同 Chroma metadata 字段）。v7 存档（`npc_db/{name}/`）可直接载入。`ActivationRuntime` 只存内存不落盘——程序重启即清空，这是 state 层的本意（"此刻在想什么"不该跨重启持久）。

## 未在本次范围

- `docs/design/01-09` 的 v7→v8 全量重写（9 文件 1:1，独立大工程；本文件作为 v8 差异权威，design/ 保留 v7 描述）。
- v8.2 Known Limitations 里需真实使用数据才能定的调优（convergence 纯衰减饱和处理、启发式常量联合调优、goal 情感色彩方案）。
- 前端改动（API 契约不变，零改动；`field_steps` 等新字段前端忽略）。
