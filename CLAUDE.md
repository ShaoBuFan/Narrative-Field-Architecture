# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Narrative Field Architecture v8.2 — an AI NPC cognition system that models NPC memory as a **vector space → narrative graph → belief field → living activation distribution**. NPCs remember experiences as narrative fragments connected by typed edges; the field's activation distribution (`ActivationRuntime`) is the NPC's "what's on my mind right now" state, shared persistently across online/offline loops. All numeric fields (importance / emotional_weight / strength) remain **structure-derived**; the LLM provides only content + confidence. The running code is the `backend/narrative_field_8/` package.

v8 over v7's headline change: a persistent `ActivationRuntime` (state layer) sits between Store/Graph (trait layer) and the loops. The offline `perceive` is no longer a one-shot compress — it's an **Encoding Loop** (inject → evolve → iterative explain → prediction error → reactivate → converge → commit), the L2 remediation for Encoding Hallucination. Blueprint: `archive/narrative_field_v8.2.py` (single-file monolith the package was split from). Migration record: `docs/settled/v8-migration.md`.

## Version History (see `archive/`)

- `archive/README_v2_design.md` — v2.0 design vision (Narrative Field theory)
- `archive/v3.0_ainpc.py` / `archive/v3.1_narrative_graph.py` — v3.0/v3.1 runnable implementations
- `archive/NOTE1.md` / `archive/ANALYSIS.md` — GPT review + line-by-line analysis (basis for v4.0)
- `archive/v4.0_narrative_field.py` / `archive/v4.0_selftest.py` — v4.0 monolith + self-test
- `archive/narrative_field_7.0.py` — legacy v7.0 monolith launcher（勿改）
- `archive/narrative_field_7_package/` — v7.0 package（被 `backend/narrative_field_8/` 取代，归档参考）
- `archive/narrative_field_v8.2.py` — **v8.2 单文件蓝图**（v8 包逐字拆分自此，算法不变）
- `archive/_smoke7.py` / `_smoke_server.py` / `_smoke_interactive.py` — v7 smoke 脚本（归档参考）
- `docs/settled/refactor.md` — v4.0 refactor design; `docs/settled/v8-migration.md` — v7→v8 迁移记录

## Running

认知引擎包 `backend/narrative_field_8/` 是当前后端，前端在 `frontend/`。所有命令在**仓库根目录**运行（`sys.path[0]` 解析到 `backend/`，`db_root` 落在根的 `npc_db/`）。两种前端：

```powershell
# API key 默认读 backend/settings.json → llm.api_key（已填则无需环境变量）。
# 也可用环境变量覆盖：$env:DEEPSEEK_API_KEY = "your-key"

# ── React 版（主界面）──
python backend/run_npc_react.py            # FastAPI 后端 :8000（生产模式同时服务 frontend/dist）
cd frontend; npm install                # 首次
cd frontend; npm run dev                # 前端 :5173（开发，代理 /api → :8000）
#   生产：cd frontend && npm run build 后，python backend/run_npc_react.py，访问 http://127.0.0.1:8000
#   类型检查：cd frontend && npx tsc -b（无 ESLint；`npm run build` = `tsc -b && vite build`，TS 类型错误会阻断构建）

# ── Gradio 版（备用，保留）──
python backend/run_npc.py                  # Gradio 交互界面 :7860（需 gradio）

# ── 测试 ──
python -m pytest test/ -v                  # 31 项 ActivationRuntime/OfflineLoop 单测（FakeStore/FakeGraph，免装真实依赖）
python backend/_smoke8.py                  # 认知引擎纯逻辑回归（mock LLM，真实 bge-m3，无 key）
python backend/_smoke_server.py            # FastAPI 后端 TestClient（SSE/自动sleep/存档全链路）
python backend/_smoke_interactive.py       # Gradio 交互层回归
```

两套测试互补：`pytest test/` 用 FakeStore/FakeGraph 跑 ActivationRuntime 的场动力学单测（快，~9s，不加载 encoder）；三个 `_smoke*.py` 跑真实 encoder + mock LLM 的端到端回归（慢，~30s 加载 bge-m3，但不烧 token）。改 `runtime.py`/`offline.py` 算法 → 先 pytest；改 `server.py`/`interactive.py`/`generator.py` → 对应 smoke。跑单个测试：`python -m pytest test/test_activation_runtime.py::test_motivates_channel_coefficient -v`。

NPC 数据持久化于根目录 `npc_db/{name}/`（`backend/settings.json` → `interaction.db_root` 可配）；同名 + 同 db_path 重新创建即恢复记忆。v8 的 DB schema 与 v7 兼容（同 `edges`/`experiences`/`meta` SQLite 表 + 同 Chroma metadata 字段），v7 存档可直接载入。`ActivationRuntime` 只存内存，不落盘（程序重启即清空——这是 state 层的本意）。

## Dependencies

```
chromadb  sentence-transformers  openai  fastapi  uvicorn  numpy  pytest  gradio   # Python
node 18+  +  frontend/package.json                                              # 前端（react / react-force-graph-2d / react-markdown / vite）
```

- Embedding model: `BAAI/bge-m3` loaded from local path `./bge-m3` (set `EMBED_MODEL` to change). CUDA auto-detected, falls back to CPU. **encoder 跨 NPC 共享单例**（`store.py` 模块级缓存）。
- LLM: DeepSeek API（`deepseek-v4-pro`）。key 解析顺序：参数 → `DEEPSEEK_API_KEY` → `OPENAI_API_KEY` → `settings.json` `llm.api_key`。`chat_stream` 支持 SSE 流式对白。
- `fastapi`/`uvicorn` 用于 React 版后端（`backend/narrative_field_8.server`）；`gradio` 仅 Gradio 备用界面需要；`pytest` 仅单测需要。认知引擎本身都不依赖。
- VS Code uses conda (see `.vscode/settings.json`).

## Architecture (v8.2 — backend/narrative_field_8 包)

认知引擎拆为 `backend/narrative_field_8/` 包：`config/utils/context/archive/graph/store/runtime/llm/online/offline/agent/generator/coggraph/interactive/server`。`runtime.py`（`ActivationRuntime`）是 v8 新增的核心模块。交互层两套前端：
- **React 版**（主）：`server.py`（FastAPI）暴露 REST+SSE，`frontend/` 是 Vite+React+TS 前端（react-force-graph 认知图谱 + SSE 流式对白）。
- **Gradio 版**（备用）：`interactive.py` + `backend/run_npc.py`。

### trait / state 两层（v8 核心范式）

- **trait 层**（持久、慢、图拓扑派生）：信念/目标的"长期成色"。`NarrativeStore`（Chroma）+ `NarrativeGraph`（SQLite）+ `ExperienceArchive`（SQLite）。由 `reorganize()` 在 sleep 时批量计算。
- **state 层**（`ActivationRuntime`，内存、跨调用持久但衰减、不落盘）："此刻在想什么"。在线/离线两循环共享同一实例（`NarrativeFieldAgent` 持有）。不是节点列表，是激活分布 `_act: dict[fragment_id → float]`。
- **刻意不统一**：Belief 的结构 strength 只在 sleep 时更新，**在线对话不实时改写**——这是防止 Encoding Hallucination 的同一条纪律延伸到在线路径（避免"Online Belief Drift"）。唯一允许的在线写入是矛盾边 +0.1 强化。

### Storage Layers (persisted to disk)

| Layer | Storage | Purpose |
|---|---|---|
| `ExperienceArchive` | SQLite (`graph.db`) | Raw experiences with decay (`0.95^days`, deleted < 0.05). Never deleted during compression — Reconsolidation storage prerequisite. |
| `NarrativeGraph` | SQLite (`graph.db`) | Typed directed edges + `meta` kv table (persists `_last_reorganize`). Edges decay `0.98^days`, deleted < 0.1. |
| `NarrativeStore` | ChromaDB (`chroma/`) | Vector embeddings + metadata (abstraction_score, importance, emotional_weight, confidence, strength, retention, last_activated). Fragments decay `0.97^days`. |

### Edge Types

`supports` / `causes` / `contradicts` (treated undirected on query + write) / `generalizes` (concrete→abstract) / `motivates` (belief→goal; **does not participate in ordinary narrative reasoning** — but in v8 it IS a propagation channel in `step()`, see below).

Re-adding an existing edge increments weight (+0.2, cap 3.0). `contradicts` merges reverse-direction edges (no bidirectional dilution).

### abstraction_score (composite, unchanged since v4.0)

`abstraction_score = 0.4·depth + 0.4·evidence + 0.2·span` (depth along `generalizes`; evidence = `log(1 + generalizes_in + supports_in)`; span = leaf-descendant count). Computed purely from graph structure, not by LLM. Goals excluded (they'd score 0 and overwrite their seeded 0.4).

### ActivationRuntime (v8 core — state layer)

持久场运行时。每轮调用前先 `tick()`（被动衰减，代表交互间流逝的时间）再 `begin_cycle()`（清空单轮记账 `_injected_ids`/`_tension_pairs`，保留持久 `_act`/`_history`）。

- `inject(text, strength, write_recency)` — 语义激活最相关节点，与已有激活取 max。
- `step(decay=0.65, modulate=True)` — 场演化一步，**三通道传播**：
  - `PROPAGATE_RELS`（supports/causes/generalizes，outgoing-only）— `source × weight`，按场自身 `mood()` 调制（情感轴×语义轴）后衰减写入。自身衰减项不调制。
  - `contradicts`（无向，outgoing+incoming）— 固定激活 `max(source×0.5, 0.45)`，**不调制**（矛盾是客观结构）。
  - `motivates`（outgoing-only，v8.0）— `source × weight × MOTIVATES_DECAY(0.85)`，**不调制**（信念/事件已被 mood 调制过，传导给目标不二次调制）。goal 是 sink，不外传（图数据约定，无运行时校验）。
- `evolve(max_steps, decay, energy_floor)` — 多步演化，**能量驱动停机**：v8.1 修了真实回归——改为跟踪相对演化前基线的**净增量**能量（非全场绝对值），否则 v8.0 的 goal 背景基线会架空"弱刺激提前停"。
- `apply_goal_baseline(floor_scale=0.6)` — 标准 goal 背景基线（chronic goal accessibility），**只在 OnlineLoop 调用**——编码时混入会成 motivated reasoning = 编码幻觉。
- `reactivate(text, strength=0.45)` — 预测误差驱动再激活：inject + 一步演化。
- `convergence_score` — 最近两步激活分布的余弦（取代旧的解释文本 embedding 余弦）。稳定的应该是场，不是文本。
- `state()`（零 I/O 纯数据）/ `activation_snapshot()`（渲染层，附带 content/metadata + `field_activation` 键）/ `mood()` / `field_center()`（均排除 goal 碎片）。
- v8.0 修了 `build_context` 键名 bug：`activation_snapshot` 用 `field_activation` 键，`build_context` 原只认 `attention`，静默 fallback 成全 1.0——mood 从 v7.4 起就没真正按激活加权过。已加键名兼容。

### Core Principle: LLM provides NO numbers

Only `confidence` is LLM-assigned. Every other numeric field is **structure-derived**:

- `abstraction_score` — graph topology (depth + evidence + span)
- `importance` — `clamp(0.4 + 0.12·in_degree)` over generalizes/supports/causes
- `emotional_weight` — emergent collision: event's edge direction toward beliefs. `supports`/`generalizes` → positive belief = positive emotion; → negative belief = negative emotion; `contradicts` reverses polarity. Magnitude = `tanh(Σ sign·(0.3 + 0.7·belief_strength))`.
- `strength` (belief) — `clamp(0.5 + 0.15·Σ linked_events.emotional_weight)` + chain propagation along `generalizes` (50% decay/hop, 2 hops). trait 层，sleep 时批量更新。
- `strength` (goal) — `clamp(0.3 + 0.5·Σ(sign × belief_str × edge_weight)/n)` over `motivates` incoming. pursue goals driven by seed/pattern; avoid by contradiction/tension.

### Goal Fragments (unchanged: First-Class Citizen)

`goal` (◎) = will-vector with `valence` (`pursue`/`avoid`) + `strength`. v8 adds: `apply_goal_baseline` 给 goal 背景激活下限（在线 only），`motivates` 成为 `step()` 第三传播通道。Goals 不参与抽象度算法（abstraction_score 固定 0.4）。

### Decay & Forgetting

All three trait layers decay each `sleep`: Archive `0.95^days` (del < 0.05), Graph `0.98^days` (del < 0.1), Store `retention × 0.97^days` (soft-delete < 0.10). Activation replenishes retention +0.15 (rehearsal). 三层衰减率刻意分层：碎片先淡（0.97）、边次之（0.98）、原文最慢（0.95）——解读先于证据消失。state 层（`_act`）每轮 `tick`/`step` 衰减，不落盘。

### Processing Loops (v8)

**OnlineLoop** (`process`/`process_stream`，Thinking Focus)：`tick→begin_cycle→inject(write_recency=True)→apply_goal_baseline→evolve(能量驱动)→tensions 在线强化→snapshot→LLM→响应 dialogue/inner_conflict 以 0.30 强度 reactivate 回场`（v8.0 LLM→Runtime 在线回边）。`process_stream` 拆成 `_prepare` + SSE 流（context→token→done），与 server.py/前端契约一致。

**OfflineLoop** (`sleep`，Encoding Loop)：
1. `perceive` — **Encoding Loop**（v8 核心，取代 v7 的 `compress_and_store`）：`tick→begin_cycle→inject(write_recency=False)→evolve` → 迭代（≤3 次）：`_interpret`（LLM 在激活快照中同化新经历）→ `_prediction_error`（解释 embedding vs `field_center` cosine）→ 误差高则 `reactivate` → 场收敛或低误差则提交。冷启动/空场不阻塞。
2. `extract_edges` — confidence ≥ 0.80，LLM 给 direction，代码只纠正非法方向（高→低翻转）。
3. `reorganize` — 8 步数值派生（焦点集→批量建边→pattern 生成→抽象度合成→importance→emotional_weight→信念 strength 含链式传导→goal strength via motivates）。
4. `reconsolidate` — Memory Reconsolidation，**v8.2 场连接**：候选经历按 `field_center` 重排（`_reorder_by_field_relevance`，冷启动原样）、belief/conflict 上下文场活跃优先（`_prioritized_beliefs`，静态池兜底）、prompt 注入 `mood()` 摘要。neighbor 检索维持 `store.activate`（纯语义，不接场——同 `extract_edges`/`reorganize` 焦点集不接场的纪律）。Confabulation Guard：`grounded_in` 必须引用已知碎片 id 前缀，confidence < 0.75 丢弃。
5. `decay`。

`auto_sleep_every`（默认 5）每 N 轮 perceive 自动触发一次 sleep。`_last_reorganize` 持久化在 SQLite `meta`——重启不退化为全量扫描。

### Top-Level API (`NarrativeFieldAgent`)

```python
npc = NarrativeFieldAgent("NPC Name", api_key=None, db_path="./db")  # api_key=None 走 env/settings 回退
npc.seed(content, abstraction_score=0.0, strength=0.5)
npc.seed_goal(content, valence="pursue"|"avoid", strength=0.5)
npc.seed_edge(src_id, tgt_id, relation, weight)        # relation may be "motivates"
npc.perceive(scene) → dict   # 在线：response + field_steps + conflict info + top_activated
npc.sleep(days=1.0)          # 离线：perceive → extract_edges → reorganize → reconsolidate → decay
npc.dump()                   # trait 层（碎片/边）+ state 层（Field State：激活快照/mood/convergence）
```

`seed()` accepts only `content`/`abstraction_score`/`strength` — never importance/emotional_weight (structure-derived). `perceive()` 返回额外含 `field_steps`（本轮 evolve 实际步数）。

### Fragment Types

`seed` (◇) / `pattern` (◆) / `contradiction` (⚡) / `tension` (〰) / `goal` (◎) / `neutral` (·) / `archived` (✗). Pattern freezing: only `neutral`/`seed` may be归纳-sources; high-level beliefs only serve as contradiction references.

## Known Limitations (v8.2 诚实清单)

设计边界（不是缺口，是选择）：
- Belief 结构强度只在 sleep 时图拓扑批量更新，在线不实时改写——防 Encoding Hallucination 延伸到在线路径。
- `extract_edges`/`reorganize` 焦点集构建刻意不接场——找"客观叙事关系"不该被此刻心情调制。`_update_belief_strengths` 的 BFS 链式传导（trait）与 `ActivationRuntime.step` 的能量传播（state）是两套独立机制，分离是对的。

真正的技术限制：
- `convergence_score` 在纯衰减、无新传播时几乎立刻饱和到 1.0（数学正确，但 perceive 迭代里可能过早触发"场已收敛"）。已确认是真实现象，如何处理留待真实使用数据。
- `motivates` 传播假设"该边只指向 goal，不从 goal 指出"，代码无运行时校验（违反约定会从 goal 反向传播，未定义行为）。
- goal 碎片 `emotional_weight` 恒 0.0，`mood`/`field_center` 已排除 goal 规避稀释，但"目标本身该不该有情感色彩"尚无设计方案。
- `apply_goal_baseline` 的 `floor_scale`(0.6)、`MOTIVATES_DECAY`(0.85)、在线 reactivate-on-speech 强度(0.30)、`evolve` 的 `energy_floor` 默认值，均为未经大规模实测校准的启发式常量，彼此耦合但从未联合调优。
- `tick` 衰减因子是固定启发式，未接真实时钟；预测误差仍是 embedding cosine 单点比较；`mood` 每步全量拉取 activation_snapshot，大规模 fragment 场景性能未测。
- **短期对话记忆缺失**：在线 prompt 只有当前轮 scene + 已有碎片激活，**无对话历史**——同一对话内刚说的内容（如一串数字）在 sleep 编码前回忆不出。叙事场是长期身份记忆，缺正交的短期工作记忆层（设计缺口，非 bug）。已设计缓解（对话缓冲）但未实现；详见 `docs/open-problems/short-term-conversation-memory.md`。
- **信念强度不追踪经由 tension 中转的背叛**：`_update_belief_strengths` 只数 neutral 事件 emo、contradicts 入边不翻转符号，故 tension/contradiction 碎片承载的矛盾对信念 strength 零贡献。linda 实测：trust 被 6 条 tension contradicts（均触顶 3.0）否定时 strength 反升至 0.78。详见 `docs/open-problems/belief-strength-tension-gap.md`。

## Reference Docs

文档分五类（总览见 `docs/README.md`）：

- `docs/design/` — 传统设计文档（01–09）。**描述性、与 v7 源码 1:1 核对**；v8 差异见 `docs/settled/v8-migration.md`。深改前必读。
- `docs/thinking/` — 思考/方向沉淀（`paper.md` 理论、`10-encoding-hallucination-...`、`11-from-narrative-memory-to-narrative-cognition.md`、`action-encoding-hallucination.md`、`12-competitive-narrative-dynamics.md`（信念强度动力学瓶颈→竞争/抑制方向，未实现））。构想性，可能与源码不一致。
- `docs/settled/` — 已落定的事实清单与重构决策（`refactor.md` v4.0、`v8-migration.md` v7→v8）。
- `docs/discussion/` — 设计评审与讨论（`note1.md`）。
- `docs/open-problems/` — 未解决的关键问题（`encoding-hallucination.md` / `short-term-conversation-memory.md` / `belief-strength-tension-gap.md`，总览见 `README.md`）。
- `archive/` — v2–v4 + v7 历史（见 Version History；`narrative_field_v8.2.py` 单文件蓝图亦归档于此）。
- `backend/settings.example.json` — 完整可调参数模板；复制为 `backend/settings.json`。旋钮与 `backend/narrative_field_8/config.py` 的 dataclass 字段 1:1 对应。v8 引擎新常量（`MAX_ENCODING_ITERATIONS`/`CONVERGENCE_THRESHOLD`/`PREDICTION_ERROR_THRESHOLD`/`MOTIVATES_DECAY`/`MIN_ACTIVATION`/各 `energy_floor`/`floor_scale`/reactivate 强度）目前保留为各模块模块级常量（`runtime.py`/`offline.py`），未接线到 settings——值与 v8.2 蓝图逐字一致。
