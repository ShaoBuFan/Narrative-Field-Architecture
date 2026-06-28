# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Narrative Field Architecture v7.0 — an AI NPC cognition system that models NPC memory as a **vector space → narrative graph → belief field**. NPCs remember experiences as narrative fragments connected by typed edges, with composite abstraction scoring, dynamic attention, a numerical belief-strength layer, first-class goal fragments, and context-modulated spreading activation. (CLAUDE.md notes v4.0-origin sections inline; the running code is the `backend/narrative_field_7/` package.)

## Version History (see `archive/`)

- `archive/README_v2_design.md` — v2.0 design vision (Narrative Field theory)
- `archive/v3.0_ainpc.py` — v3.0 first runnable implementation
- `archive/v3.1_narrative_graph.py` — v3.1 (pattern freezing, DAG levels, graph locality)
- `archive/NOTE1.md` — GPT design-level review of v3.0/v3.1
- `archive/ANALYSIS.md` — **line-by-line + runtime analysis**, the factual basis for v4.0
- `archive/v4.0_narrative_field.py` — v4.0 monolith（被 `backend/narrative_field_7/` 包取代）
- `archive/v4.0_selftest.py` — v4.0 纯逻辑自检（对应上述单体）
- `archive/narrative_field_7.0.py` — legacy v7.0 monolith（被 `backend/narrative_field_7/` 包取代，勿改）
- `docs/settled/refactor.md` — v4.0 refactor design (what changed and why)

## Running

认知引擎包 `backend/narrative_field_7/` 是当前后端，前端在 `frontend/`。所有命令在**仓库根目录**运行（`sys.path[0]` 解析到 `backend/`，`db_root` 落在根的 `npc_db/`）。两种前端：

```powershell
# API key 默认读 backend/settings.json → llm.api_key（已填则无需环境变量）。
# 也可用环境变量覆盖：$env:DEEPSEEK_API_KEY = "your-key"

# ── React 版（主界面）──
python backend/run_npc_react.py            # FastAPI 后端 :8000（生产模式同时服务 frontend/dist）
cd frontend; npm install                # 首次
cd frontend; npm run dev                # 前端 :5173（开发，代理 /api → :8000）
#   生产：cd frontend && npm run build 后，python backend/run_npc_react.py，访问 http://127.0.0.1:8000

# ── Gradio 版（备用，保留）──
python backend/run_npc.py                  # Gradio 交互界面 :7860（需 gradio）

# ── 测试（不烧 token）──
python backend/_smoke7.py                  # 认知引擎纯逻辑回归
python backend/_smoke_server.py            # FastAPI 后端 TestClient（SSE/自动sleep）
python backend/_smoke_interactive.py       # Gradio 交互层回归
```

NPC 数据持久化于根目录 `npc_db/{name}/`（`backend/settings.json` → `interaction.db_root` 可配）；同名 + 同 db_path 重新创建即恢复记忆。

## Dependencies

```
chromadb  sentence-transformers  openai  fastapi  uvicorn  gradio        # Python
node 18+  +  frontend/package.json                                             # 前端（react / react-force-graph-2d / react-markdown / vite）
```

- Embedding model: `BAAI/bge-m3` loaded from local path `./bge-m3` (downloaded via modelscope; set `EMBED_MODEL` to change). CUDA auto-detected, falls back to CPU. **encoder 跨 NPC 共享单例**（`store.py` 模块级缓存）。
- LLM: DeepSeek API（`deepseek-v4-pro`）。key 解析顺序：参数 → `DEEPSEEK_API_KEY` → `OPENAI_API_KEY` → `settings.json` `llm.api_key`。`chat_stream` 支持 SSE 流式对白。
- `fastapi`/`uvicorn` 用于 React 版后端（`backend/narrative_field_7.server`）；`gradio` 仅 Gradio 备用界面需要。认知引擎本身两者都不依赖。
- VS Code uses conda (see `.vscode/settings.json`).

## Architecture (v7.0 — backend/narrative_field_7 包)

认知引擎拆为 `backend/narrative_field_7/` 包（`config/utils/context/archive/graph/store/llm/online/offline/agent/generator/coggraph`），交互层有两套前端：
- **React 版**（主）：`server.py`（FastAPI）暴露 REST+SSE，`frontend/` 是 Vite+React+TS 前端（react-force-graph 认知图谱 + SSE 流式对白）。
- **Gradio 版**（备用）：`backend/narrative_field_7/interactive.py` + `backend/run_npc.py`。

Layered memory system:

### Storage Layers (persisted to disk)

| Layer | Storage | Purpose |
|---|---|---|
| `ExperienceArchive` | SQLite (`graph.db`) | Raw experiences with decay (`0.95^days`, deleted < 0.05). Never deleted during compression — Reconsolidation storage prerequisite. |
| `NarrativeGraph` | SQLite (`graph.db`) | Typed directed edges + `meta` kv table (persists `_last_reorganize`). Edges decay `0.98^days`, deleted < 0.1. |
| `NarrativeStore` | ChromaDB (`chroma/`) | Vector embeddings + metadata (abstraction_score, importance, emotional_weight, confidence, strength, retention, last_activated). Fragments decay `0.97^days` (see Decay below). |

### Edge Types

`supports` / `causes` / `contradicts` (treated undirected on query + write) / `generalizes` (concrete→abstract) / `motivates` (belief→goal; **does not participate in ordinary narrative reasoning** — only drives goal-strength derivation).

Re-adding an existing edge increments weight (+0.2, cap 3.0). `contradicts` merges reverse-direction edges (no bidirectional dilution).

### abstraction_score (composite, v4.0 fix)

`abstraction_score = 0.4·depth + 0.4·evidence + 0.2·span`

- **depth**: topological level along `generalizes` (iterative convergence for cycles)
- **evidence**: `log(1 + generalizes_in + supports_in)` — **supports also contributes** (fixes v3.1's binary collapse where supports-only nodes scored 0.00)
- **span**: leaf-descendant count along `generalizes` (concept coverage)

Computed purely from graph structure, not by LLM. All edge endpoints participate in scoring (not just generalizes-graph nodes).

### Dynamic Attention (Focus Engine, v4.0 new)

`activate()` ranks by attention, not just abstraction_score:

```
attention = relevance
          × (1 + 0.5·importance)
          × (1 + 0.8·|emotional_weight|)   # trauma/warmth surface first
          × (1 + recency_bonus)            # rehearsal: recently-activated easier to recall
```

Trauma (high `|emotional_weight|`) surfaces first — memory drives emotion, not just the system-prompt tension block.

### Context-Modulated Spreading Activation (v7.0 new)

During graph expansion the activation score is modulated by the current narrative context (mood-congruent retrieval + semantic locality), not just raw similarity:

```
final_score = raw_score × emo_modulation × sem_alignment
emo_modulation = clamp(1 + 0.6·emotional_tone·target_emo, 0.4, 1.6)   # mood-congruent
sem_alignment  = closeness to context.semantic_center                 # focal locality
```

`NarrativeContext` carries `emotional_tone` and `semantic_center`; see `context.py` (`emo_modulation` / `sem_alignment`). Coefficients live under `modulation` / `graph_expand` in `settings.json`.

### Core Principle: LLM provides NO numbers

Only `confidence` (an LLM self-report on its own edge judgment) is LLM-assigned. Every other numeric field is **structure-derived** — the architecture's defining discipline, carried through consistently:

- `abstraction_score` — graph topology (depth + evidence + span)
- `importance` — `clamp(0.4 + 0.12·in_degree)` over generalizes/supports/causes
- `emotional_weight` — derived from the event's edge direction toward beliefs. All high-level fragments are "beliefs" — `seed`/`pattern` (positive) and `contradiction`/`tension` (negative/ambivalent). `supports`/`generalizes` → positive belief = positive emotion; → negative belief = negative emotion (endorsing betrayal); `contradicts` → reverses the target belief's polarity. Magnitude = `tanh(Σ sign·(0.3 + 0.7·belief_strength))`. Emotion is an **emergent collision** between event and belief, not an intrinsic event property.
- `strength` (belief) — `clamp(0.5 + 0.15·Σ linked_events.emotional_weight)`, applies to all belief types (seed/pattern/contradiction/tension)

`emotional_weight` and `strength` form a closed loop, converging over multiple `sleep` cycles.

### Belief Strength Layer (v4.0 new)

`seed`/`pattern` fragments carry a `strength` scalar (0–1, default 0.5). Updated during `reorganize` from the net emotional_weight of linked events (see principle above). `>0.6` leans commit, `<0.4` leans doubt, between = conflict zone. This drives "serve wine vs grip knife" **without depending on the abstraction layer**.

### Goal Fragments (v7.0 new — Goal as First-Class Citizen)

`goal` fragments (◎) are **will-vectors, not facts**: they carry a `valence` of `pursue` or `avoid` and a `strength` scalar. Goal strength is structure-derived from `motivates` incoming edges — a goal's strength = net sign-weighted strength of the beliefs motivating it. `pursue` goals are driven by positive (seed/pattern) beliefs; `avoid` goals by negative (contradiction/tension) beliefs (signs flip per `goal_strength.opposing_sign`). Goals do **not** serve as归纳-sources or contradiction references; they enter the graph only via `motivates`. Step 8 of `reorganize` (`_update_goal_strengths`) recomputes goal strength each sleep.

### Decay & Forgetting (v4.0 complete)

All three layers decay each `sleep`:
- **Archive** raw experiences: `0.95^days`, deleted at retention < 0.05
- **Graph** edge weights: `0.98^days`, deleted at weight < 0.1
- **Store** fragments: `retention × 0.97^days`, soft-deleted (fragment_type → "archived", excluded from retrieval) at retention < 0.10

Fragment decay closes the loop with `last_activated` (finally used): being activated **replenishes** retention by +0.15 (rehearsal — recalling a memory makes it stick). So frequently-recalled memories stay alive while forgotten ones fade. Archived fragments are soft-deleted (data preserved for potential reconsolidation), excluded from `activate`/`get_all(active_only)`/reorganize. The three decay rates are deliberately tiered: fragments fade fastest (0.97), then edges (0.98), then raw experiences (0.95) — interpretations shift before the underlying evidence vanishes.

### Processing Loops

**OnlineLoop** (`perceive`): semantic activation (attention-ranked) → graph expansion up `generalizes` → `contradicts` detection with **real-time writeback** (+0.1 weight reinforcement) → context with labels → tension block injected on conflict → belief-strength summary → LLM JSON response.

**OfflineLoop** (`sleep`): `compress_and_store` (with fragment dedup) → `extract_edges` (confidence ≥ 0.80, LLM gives direction, code only corrects illegal direction — no cold-start deadlock) → `reorganize` (8 steps: focal set → batch edge extraction → pattern generation → abstraction_score synthesis → importance derivation → emotional_weight derivation → belief-strength update with chain propagation → **goal-strength update via `motivates`**) → `reconsolidate` (Memory Reconsolidation — reinterprets fresh raw experiences under the current narrative frame; LLM may return `reconsolidated:false` if confidence < 0.75) → `decay`. `auto_sleep_every` (default 5) auto-triggers one `sleep` after every N `perceive` calls.

`_last_reorganize` persisted in SQLite `meta` table — restarts do not collapse to full-scan.

### Top-Level API (`NarrativeFieldAgent`)

```python
npc = NarrativeFieldAgent("NPC Name", api_key, db_path="./db")
npc.seed(content, abstraction_score, importance, emotional_weight, strength)
npc.seed_goal(content, valence="pursue"|"avoid", strength=0.5)   # v7.0 goal fragment
npc.seed_edge(src_id, tgt_id, relation, weight)                  # relation may be "motivates"
npc.perceive(scene) → dict   # real-time: response + conflict info + top_activated
npc.sleep(days=1.0)          # offline: compress → edges → reorganize → reconsolidate → decay
npc.dump()                   # print field state (abs/imp/emo/strength per fragment)
```

`seed()` accepts only `content`/`abstraction_score`/`strength` — never importance/emotional_weight (those are structure-derived). `seed_goal()` injects a will-vector goal; pair it with `seed_edge(belief_id, goal_id, "motivates")` to give it structure-derived strength.

### Fragment Types

`seed` (◇) / `pattern` (◆) / `contradiction` (⚡) / `tension` (〰) / `goal` (◎) / `neutral` (·). Pattern freezing: only `neutral`/`seed` may be归纳-sources; high-level beliefs only serve as contradiction references — prevents pattern→pattern recursion. All fragments coexist as competitors; old narratives are never overwritten.

## Known Limitations / Future Work (from docs/settled/refactor.md)

- `reconsolidate()` is now wired into `sleep` (v7.0); it reinterprets only the `reconsolidate_per_sleep` (default 4) freshest raw experiences per cycle to bound LLM cost, and skips any whose reconsolidation confidence < 0.75.
- Concept Graph (semantic→episodic activation) is the correct long-term direction but deferred until the current layers are stabilized.
- `emotional_weight` is derived from the event's edges toward beliefs, so a freshly-seeded event with no edges yet has emo=0 until the first `sleep`. This is intended (emotion emerges from collision), but means the first `perceive` before any `sleep` relies on pure relevance.
- **Encoding Hallucination** (open): `compress_and_store()` compresses Experience→Fragment with **no Narrative Field participation** — the LLM sees only raw text, so it can fabricate claims ("我是老板女儿的父亲") that then pollute all downstream Belief/Goal. Worse than response hallucusion because errors persist. Unlike `reconsolidate()` (which already grounds in `activate` neighbors + belief context + a `grounded_in` Confabulation Guard + confidence floor), compression has none of these. Remediation path (L1 grounding-port → L2 iterative convergence → L3 least-revision / Narrative Constraint Engine) is documented in `docs/thinking/10-encoding-hallucination-and-narrative-convergence.md` (with the action-level breakdown in `docs/thinking/action-encoding-hallucination.md`); see also `docs/open-problems/encoding-hallucination.md`. **L2 is explicitly unresolved** (its convergence criterion depends on L3's cost metric; iteration ≠ reusing the online Focus system, which is stateless single-pass). The defining discipline still holds: any fix must keep numbers structure-derived, LLM gives only candidates + confidence.

## Reference Docs

文档分五类（总览见 `docs/README.md`）：

- `docs/design/` — 传统设计文档（01–09）。**描述性、与源码 1:1 核对、标默认值**；深改前必读。
- `docs/thinking/` — 思考/方向沉淀（`paper.md` 理论、`10-encoding-hallucination-...`、`action-encoding-hallucination.md`）。构想性，可能与源码不一致。
- `docs/settled/` — 已落定的事实清单与重构决策（`refactor.md`）。
- `docs/discussion/` — 设计评审与讨论（`note1.md`）。
- `docs/open-problems/` — 未解决的关键问题（`encoding-hallucination.md`）。
- `archive/` — v2–v4 历史（见 Version History；legacy 单体 `narrative_field_7.0.py` 亦归档于此）。
- `backend/settings.example.json` — 完整可调参数模板（含注释）；复制为 `backend/settings.json`。每个旋钮与 `backend/narrative_field_7/config.py` 的 dataclass 字段 1:1 对应。
