# 03 · 数据结构

> 本篇详述系统的核心数据结构：叙事碎片、关系边、三层存储的表结构、图的表示法。
> v8 增量见 [`../settled/v8-migration.md`](../settled/v8-migration.md)

## 1. 核心原语：叙事碎片（Fragment）

整个系统的唯一认知原语。记忆、信念、目标、矛盾、张力——全是 fragment，只是 `fragment_type` 不同。

### 1.1 碎片类型

| 类型 | 符号 | 语义 | 抽象度 | 极性 |
|---|---|---|---|---|
| `neutral` | · | 中性事件（压缩自原始经历） | 0（最低，具体） | — |
| `seed` | ◇ | 手工注入的种子信念 | 派生 | 正 |
| `pattern` | ◆ | LLM 归纳的高层信念（≥3 来源支撑） | 0.5 初始，派生 | 正 |
| `contradiction` | ⚡ | 与已有信念冲突的反驳叙事 | 派生 | 负 |
| `tension` | 〰 | 证据指向不明的矛盾张力 / 再固化产物 | 0.25 | 负/ ambivalent |
| `goal` | ◎ | 意志向量（pursue/avoid） | 0.4（固定） | 由 valence |
| `archived` | ✗ | 软删除的碎片（retention 耗尽） | — | — |

**极性决定情感方向**（见算法篇）：seed/pattern = 正，contradiction/tension = 负，goal 按 valence。

### 1.2 碎片的物理表示（Chroma 记录）

一个碎片在 Chroma 里是一条记录，四元组：

```
id         : str          # uuid，全局唯一，图节点身份 + 边的外键
embeddings : float[1024]  # bge-m3 归一化向量，语义检索用
documents  : str          # 碎片文本内容
metadatas  : dict         # 全部数值/状态字段（见下）
```

`metadatas` 字段（11 个）：

| 字段 | 类型 | 范围 | 含义 | 写入时机 |
|---|---|---|---|---|
| `fragment_type` | str | 7 种 | 碎片类型 | 创建时 |
| `abstraction_score` | float | [0,1] | 抽象度（拓扑层高+证据+跨度） | reorganize ④ |
| `importance` | float | [0,1] | 重要度（入度派生） | reorganize ⑤ |
| `emotional_weight` | float | [-1,1] | 情感权重（事件-信念边方向派生） | reorganize ⑥ |
| `strength` | float | [0,1] | 信念/目标强度 | reorganize ⑦⑧ |
| `confidence` | float | [0,1] | LLM 自评置信度（**唯一 LLM 数值**） | 创建时 |
| `valence` | str | pursue/avoid | 目标方向（仅 goal） | 创建时 |
| `retention` | float | [0,1] | 留存率，衰减归零则软删除 | 衰减/激活回血 |
| `created_at` | int | UNIX ts | 创建时间 | 创建时 |
| `last_activated` | int | UNIX ts | 上次激活时间（recency） | 检索时 |

**关键设计**：碎片**不存邻接关系**。它只是"我是什么 + 我有多重要/多情感/多强"。"我连到谁"全在边表里。

## 2. 关系边（Edge）

### 2.1 边类型

有向带权边，5 种关系：

| 关系 | 方向语义 | 方向 | 调制 | 衰减率 |
|---|---|---|---|---|
| `supports` | from 是 to 的支撑证据 | 有向 | 受双轴调制 | 0.98^days |
| `causes` | from 直接导致 to | 有向 | 受双轴调制 | 0.98^days |
| `contradicts` | from 与 to 矛盾 | **无向**（双向去重） | **豁免调制** | 0.98^days |
| `generalizes` | from（具体）→ to（抽象） | 有向 | 受双轴调制 | 0.98^days |
| `motivates` | from（信念/事件）→ to（目标） | 有向 | 不参与图扩展 | 0.98^days |

**方向约定**：
- `generalizes`：具体→抽象（事件→信念）。抽象度沿此边递增。
- `motivates`：信念/事件→目标。目标强度沿此边派生。
- `supports`/`causes`：证据→结论。
- `contradicts`：无向，A→B 和 B→A 视为同一条（避免双向稀释）。

### 2.2 边的物理表示（SQLite `edges` 表）

```sql
CREATE TABLE edges (
    id              TEXT PRIMARY KEY,    -- uuid
    source_id       TEXT NOT NULL,       -- 起点碎片 id（Chroma 外键）
    target_id       TEXT NOT NULL,       -- 终点碎片 id
    relation        TEXT NOT NULL,       -- 5 种之一
    weight          REAL DEFAULT 1.0,    -- 权重 [0, 3]，强化叠加
    created_at      INTEGER,
    last_reinforced INTEGER              -- 上次强化时间（衰减参考）
);
CREATE INDEX idx_src ON edges(source_id);
CREATE INDEX idx_tgt ON edges(target_id);
CREATE INDEX idx_rel ON edges(relation);
```

### 2.3 边的强化（去重叠加）

`add_edge(source, target, relation, weight, reinforce)` 语义：

```
若同 source + target + relation 的边已存在（contradicts 双向匹配）:
    weight = min(weight + 0.2 + reinforce, 3.0)   # 叠加，封顶
否则:
    插入新边
```

- `0.2` = `reinforce_step`（每次复述的基础强化）
- `reinforce` = 在线矛盾回写的额外 bonus（默认 0.1）
- 封顶 `3.0` = `weight_cap`

效果：**反复提起的关系越来越强**，但不无限增长。

## 3. 图的表示法：边集表 + 索引

### 3.1 不是邻接表，是"索引化邻接"

经典三种图表示：

| 表示法 | 结构 | 本项目 |
|---|---|---|
| 邻接矩阵 | V×V 数组 | ❌ 稀疏浪费 |
| 邻接表 | 每节点挂邻居链表 | ❌ 没有挂载结构 |
| **边集表+索引** | 边平铺 + B-tree 索引 | ✅ |

边平铺在 `edges` 表，靠 `idx_src`/`idx_tgt` 索引按起点/终点查询：

```python
# 出边：走 idx_src
SELECT target_id, relation, weight FROM edges WHERE source_id = X
# 入度：走 idx_tgt
SELECT COUNT(*) FROM edges WHERE target_id = X AND relation IN (...)
# 边存在性：走索引（去重强化用）
SELECT id, weight FROM edges WHERE source_id=? AND target_id=? AND relation=?
```

`idx_src` 等价于"按起点分组的邻接表"，`idx_tgt` 等价于"逆邻接表"——但物理上边是平铺的，不挂在节点上。

### 3.2 为什么这样选

- **持久化**：NPC 记忆要跨会话恢复，SQLite 边表天然持久。
- **动态增删**：碎片/边频繁增删（sleep 建边、衰减删边），B-tree 索引维护稳。
- **复杂查询**：抽象度合成要 BFS、拓扑排序、入度统计、双向 contradicts 去重——SQL + 索引直接写。
- **边存在性快查**：去重强化需判断"u→v 这条边存不存在"，索引 O(log E)，比邻接表扫链表 O(deg) 快。
- **多关系类型共存**：一张表存 5 种关系，`idx_rel` 按关系过滤。

### 3.3 与向量层的 join

节点在 Chroma（向量检索），边在 SQLite（精确图查询），fragment id 做外键：

```
图算法 (graph.py)            向量检索 (store.py)
  │                            │
  │  outgoing(X) → SQLite      │  activate(query) → Chroma
  │  返回 target_id 列表       │  返回碎片 dict（含 id+meta）
  │                            │
  └──────── id 关联 ───────────┘
                │
                ▼
       完整图算法（如抽象度合成）：
       SQLite 取 generalizes 子图 → 算层高 → 回写 Chroma 的 abstraction_score
```

## 4. 三层存储总览

```
npc_db/{name}/
│
├─ chroma/                    NarrativeStore（向量层）
│   └─ ChromaDB PersistentClient
│       collection: _safe_chroma_name(name)  # 中文名 MD5
│       每条记录 = {id, embedding[1024], document, metadatas[11字段]}
│       索引: HNSW (cosine)
│
├─ graph.db                   单个 SQLite 文件，三表共享
│   ├─ edges 表               NarrativeGraph（边层）
│   │   + idx_src/idx_tgt/idx_rel
│   ├─ experiences 表         ExperienceArchive（原始经历层）
│   └─ meta 表                KV（_last_reorganize 等状态）
│
└─ profile.json               角色卡元信息（模板/背景/记忆/目标/创建时间）
                                DB 不存的字段，供角色卡展示
```

### 4.1 三层衰减分层

| 层 | 衰减率 | 删除底线 | 删除方式 |
|---|---|---|---|
| 碎片（向量层） | 0.97^days | retention < 0.10 | **软删除**（→archived，保留数据） |
| 边（关系层） | 0.98^days | weight < 0.10 | 硬删除 |
| 原始经历 | 0.95^days | retention < 0.05 | 硬删除 |

**分层设计意图**：碎片衰减最快（0.97）、边次之（0.98）、原始经历最慢（0.95）。→ **interpretations shift before the underlying evidence vanishes**（解读先于证据消散）。被遗忘的碎片先软删除保留拓扑，原始经历作为"证据"留存最久供再固化。

### 4.2 激活回血（复述强化）

被 `activate` 命中的碎片：`retention += 0.15`（封顶 1.0），`last_activated = now`。

→ **frequently-recalled memories stay alive while forgotten ones fade**（常回忆的记忆留存，被遗忘的淡出）。这与衰减形成闭环。

## 5. 元数据 KV 表 `meta`

```sql
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
```

目前存：

- `_last_reorganize`：上次 reorganize 的时间戳。**重启不全量扫描**——reorganize 是增量的，只处理 `get_since(_last_reorganize)` 之后的新碎片。

---

上一篇：[02 · 架构](02-architecture.md) ｜ 下一篇：[04 · 核心算法](04-algorithms.md)
