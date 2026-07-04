# 02 · 架构

> 本篇阐述系统的整体架构：存储分层、处理循环、模块职责、数据流。
>
> ⚠️ 本文描述 v7；v8 增量（`ActivationRuntime` / Encoding Loop perceive / reconsolidate 场连接）见 [`../settled/v8-migration.md`](../settled/v8-migration.md)。

## 1. 顶层架构

```
┌─────────────────────────────────────────────────────────┐
│  浏览器 (React + react-force-graph)                      │
│   角色卡首页 / 对话面板 / 认知图谱 / 认知侧栏            │
└──────────────────────┬──────────────────────────────────┘
                       │ REST + SSE (fetch / EventSource)
┌──────────────────────▼──────────────────────────────────┐
│  FastAPI 服务层 (server.py, uvicorn :8000)               │
│   agent 注册表 dict[name→Entry] + per-name Lock          │
│   REST 端点 + SSE 流式 perceive                          │
└──────────────────────┬──────────────────────────────────┘
                       │
┌──────────────────────▼──────────────────────────────────┐
│  认知引擎包 backend/narrative_field_7/                    │
│                                                          │
│   ┌─────────────┐    ┌─────────────┐                     │
│   │ OnlineLoop  │    │ OfflineLoop │                     │
│   │  perceive   │    │   sleep     │                     │
│   └──────┬──────┘    └──────┬──────┘                     │
│          │                  │                            │
│   ┌──────▼──────────────────▼──────┐                     │
│   │   NarrativeFieldAgent (顶层)    │                     │
│   └──────┬──────────────────────────┘                     │
│          │                                               │
│   ┌──────▼──────────────────────────────────────────┐    │
│   │ 三层存储                                          │    │
│   │  NarrativeStore (Chroma)  ── 节点+向量+元数据    │    │
│   │  NarrativeGraph (SQLite)  ── 边表+图算法          │    │
│   │  ExperienceArchive (SQLite)── 原始经历            │    │
│   └─────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────┘
```

## 2. 三层存储

系统的"图"不是单一数据结构，而是**三个存储各管一半**——节点、边、原始经历物理上分开，靠 fragment id 关联。

### 2.1 原始经历层 `ExperienceArchive`

- **存储**：SQLite `experiences` 表（与边表共享 `graph.db`）
- **内容**：未经压缩的原始场景文本，带 retention
- **作用**：压缩前的原料；**不硬删**，供 Memory Reconsolidation 重新激活
- **衰减**：`0.95^days`，retention < 0.05 硬删除

```sql
CREATE TABLE experiences (
    id TEXT PRIMARY KEY, content TEXT NOT NULL,
    retention REAL DEFAULT 1.0, created_at INTEGER
);
```

### 2.2 关系边层 `NarrativeGraph`

- **存储**：SQLite `edges` 表 + `meta` 表（共享 `graph.db`）
- **内容**：有向带权边，5 种关系类型
- **图表示**：边集表 + source/target B-tree 索引（功能等价持久化邻接表，非严格邻接表）
- **衰减**：边权 `0.98^days`，weight < 0.10 删除

```sql
CREATE TABLE edges (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL, target_id TEXT NOT NULL,
    relation TEXT NOT NULL,        -- supports/causes/contradicts/generalizes/motivates
    weight REAL DEFAULT 1.0,
    created_at INTEGER, last_reinforced INTEGER
);
CREATE INDEX idx_src ON edges(source_id);
CREATE INDEX idx_tgt ON edges(target_id);
CREATE INDEX idx_rel ON edges(relation);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);  -- 存 _last_reorganize 等
```

**边的强化机制**：`add_edge` 发现同类型同方向的边已存在，则 `weight += 0.2 + reinforce`（封顶 3.0），不重复建。`contradicts` 特殊——双向去重（A→B 和 B→A 视为同一条）。这让"反复提起的矛盾"自然变粗。

### 2.3 向量层 `NarrativeStore`

- **存储**：ChromaDB PersistentClient（`chroma/` 目录）
- **内容**：叙事碎片 = 向量 + 文本 + 元数据
- **作用**：语义检索（HNSW cosine）+ 存储所有结构派生数值
- **衰减**：retention `0.97^days`，< 0.10 软删除（fragment_type → "archived"，移出检索，保留数据）

每个碎片（Chroma 记录）：

| 字段 | 含义 | 来源 |
|---|---|---|
| `id` | uuid | 创建时 |
| `embeddings` | bge-m3 1024 维归一化向量 | 创建时 |
| `documents` | 碎片文本 | 创建时 |
| `fragment_type` | neutral/seed/pattern/contradiction/tension/goal/archived | 创建时 |
| `abstraction_score` | 抽象度 [0,1] | 结构派生（reorganize ④） |
| `importance` | 重要度 [0,1] | 结构派生（reorganize ⑤） |
| `emotional_weight` | 情感权重 [-1,1] | 结构派生（reorganize ⑥） |
| `strength` | 信念/目标强度 [0,1] | 结构派生（reorganize ⑦⑧） |
| `confidence` | LLM 自评置信度 | **LLM 提供（唯一例外）** |
| `valence` | pursue/avoid（仅 goal） | 创建时 |
| `retention` | 留存率 | 衰减/激活回血 |
| `created_at` / `last_activated` | 时间戳 | 创建/检索时 |

**关键**：节点不存邻接关系——"它连到谁"全在 SQLite 边表里。Chroma 只管"这个节点是什么 + 有多相关"。

### 2.4 三层如何关联

**fragment id 是桥**：Chroma 节点的 `id` == SQLite 边的 `source_id`/`target_id`。图算法都靠这个 id 把两边 join。

```
查"节点 X 的出边":
  graph.outgoing(X_id)  → SQLite: SELECT ... WHERE source_id=X_id (走 idx_src)
                      → 返回 [{target_id, relation, weight}, ...]
                      → 每个 target_id 去 Chroma 取节点详情
```

### 2.5 持久化与恢复

```
npc_db/{name}/
  ├─ chroma/      ← NarrativeStore（向量库）
  ├─ graph.db     ← NarrativeGraph 边表 + ExperienceArchive 经历表 + meta
  └─ profile.json ← 角色卡元信息（模板/背景/创建时间，DB 不存的字段）
```

**完全可跨会话恢复**：用相同 `npc_name` + `db_path` 重新构造 `NarrativeFieldAgent`，Chroma 碎片、SQLite 边、archive 经历、`meta`（含 `_last_reorganize`）全部重载。Chroma 集合名 = `_safe_chroma_name(npc_name)`（中文名 MD5 映射），故恢复时名字必须完全一致。

## 3. 两循环

### 3.1 在线循环 `OnlineLoop.perceive(scene)`

单次感知输入 → NPC 响应。1 次 LLM 调用（或流式）。

```
① 语义激活   embed(scene) → Chroma 检索 top-k → 注意力公式重排
② 叙事上下文  种子碎片的情感基调 + 语义中心 → NarrativeContext
③ 图扩展     BFS 2 跳，双轴调制打分，矛盾检测 + 实时强化
④ 组装 Prompt 上下文碎片 + 信念强度 + 活跃目标 + 叙事张力警告
⑤ LLM 生成   chat_json / chat_stream → attitude/emotion/goal/action/dialogue/inner_conflict
```

拆分为 `_prepare`（①-④，无 LLM）+ `process`（+⑤ 非流式）/ `process_stream`（+⑤ 流式 yield context→token→done），供 React SSE 消费。

### 3.2 离线循环 `OfflineLoop.sleep(days)`

睡眠时整合记忆，重建叙事图。多次 LLM 调用。

```
压缩 compress_and_store    原始经历 → neutral 碎片（LLM 语义压缩）
   ↓
边提取 extract_edges        新碎片找近邻，LLM 判关系建边（confidence≥0.80）
   ↓
重组 reorganize（8 步）     ①焦点集合 ②批量建边 ③Pattern生成
                            ④抽象度 ⑤重要度 ⑥情感 ⑦信念强度 ⑧目标强度
   ↓
再固化 reconsolidate        原始记忆在当前框架下重新解读 → tension 碎片
   ↓
衰减 decay                  边/碎片/经历三层分层衰减
```

reorganize 的 ④-⑧ 是**纯结构派生无 LLM**（架构的纪律体现）；②③ 是 LLM 调用（边判断 + 归纳生成）。

## 4. 模块职责

### 认知引擎 `backend/narrative_field_7/`

| 模块 | 职责 | 关键类/函数 |
|---|---|---|
| `config.py` | 嵌套 dataclass schema + `settings.json` 加载，缺键回退默认 | `CONFIG: Settings` |
| `utils.py` | `_clamp` / Chroma 类型窄化包装 / 集合名安全映射 | `_get` `_query` `_safe_chroma_name` |
| `context.py` | 叙事上下文：情感轴 + 语义轴双轴调制 | `NarrativeContext` |
| `archive.py` | 原始经历层（SQLite，不硬删） | `ExperienceArchive` |
| `graph.py` | 关系边层 + 图算法（抽象度合成、BFS、入度） | `NarrativeGraph` |
| `store.py` | 向量层 + 动态注意力检索（encoder 跨 NPC 共享单例） | `NarrativeStore` |
| `llm.py` | DeepSeek 封装（`chat` / `chat_stream` / `chat_json`） | `DeepSeekLLM` |
| `online.py` | 在线感知循环（`_prepare` + `process` / `process_stream`） | `OnlineLoop` |
| `offline.py` | 离线整合循环（压缩/边提取/重组8步/再固化/衰减） | `OfflineLoop` |
| `agent.py` | 顶层入口，持有所有组件 | `NarrativeFieldAgent` |
| `generator.py` | 角色模板 + 模板填表生成器（零 token 数值初始化） | `generate_npc` `TEMPLATES` |
| `coggraph.py` | 认知图谱数据构建（vis-network shape JSON） | `build_graph_data` |
| `server.py` | FastAPI 服务层（REST + SSE + agent 注册表） | `app` |
| `interactive.py` | Gradio 备用界面 | `launch` |

### 前端 `frontend/`

| 文件 | 职责 |
|---|---|
| `App.tsx` | 三视图（角色卡首页 / 新建表单 / 对话）+ tabs（对话/图谱） |
| `hooks/useNpc.ts` | NPC 状态机：消息列表、图谱数据、SSE 回调、自动 sleep |
| `api.ts` | fetch 封装 + ReadableStream 消费 SSE |
| `components/SaveSelect.tsx` | 角色卡网格（载入/删除/导出/导入） |
| `components/NpcPanel.tsx` | 新建 NPC 表单 |
| `components/ChatPanel.tsx` | 消息列表 + 输入 + `/sleep` `/dump` 命令拦截 |
| `components/MessageBubble.tsx` | 对白气泡（markdown + 流式纯文本切换 + 内心独白） |
| `components/CognitionPanel.tsx` | 认知侧栏（基调/冲突/激活记忆/信念强度） |
| `components/CognitiveGraph.tsx` | react-force-graph-2d 认知图谱（自绘节点/边） |
| `types.ts` | TS 类型契约（与后端对齐） |

## 5. 数据流（一次完整对话）

```
用户输入 "玩家推门走进酒馆"
  │
  ▼  POST /api/npc/{name}/perceive/stream?scene=...
FastAPI server: 取 Entry, 异步 worker 持锁
  │
  ▼  npc.online.process_stream(scene)
_prepare:
  ① store.activate(scene) → Chroma 检索 + 注意力排序 → 种子碎片
  ② store.build_context(seed) → NarrativeContext(tone, center)
  ③ graph_expand(seed, ctx) → BFS 调制打分 → extra 碎片 + conflict_pairs
     └─ 实时强化：add_edge(aid, cid, "contradicts", reinforce=0.1)
  ④ 组装 system + user_prompt
yield ("context", 前奏字段)  ──→ SSE → 前端侧栏立即更新
  │
  ▼  llm.chat_stream(system, user_prompt)
逐块 yield ("token", delta)  ──→ SSE → 前端打字机渲染
  │  累积全文
  ▼  _parse_json(raw) → response dict
yield ("done", response + 前奏 + counts)  ──→ SSE → 前端最终化消息
  │
  ▼  round_count >= sleep_every?
是 → yield ("sleeping") → npc.sleep() → 重置计数 → done 含新 counts
  │
前端 onDone: refreshGraph(name) → GET /api/npc/{name}/graph → CognitiveGraph reheat
```

## 6. 并发与持久化策略

- **agent 注册表**：`dict[name → _Entry]`，每 NPC 一个 `threading.Lock` 串行化其阻塞操作（perceive/sleep 都持同一锁，避免 SQLite 并发写竞争）。
- **阻塞操作线程化**：`perceive`/`sleep` 是阻塞的（LLM + embedding + SQLite），用后台线程 + asyncio.Queue 桥接到 SSE 流。
- **encoder 单例**：`SentenceTransformer` 跨 NPC 共享（模块级 `_ENCODER_CACHE`），多 NPC 不重复加载 bge-m3（10-30s + 大内存）。
- **句柄管理**：切换/卸载 NPC 时 `npc.graph._conn.close()`，防 SQLite 文件句柄泄漏。

---

上一篇：[01 · 设计哲学](01-design-philosophy.md) ｜ 下一篇：[03 · 数据结构](03-data-structures.md)
