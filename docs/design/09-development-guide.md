# 09 · 开发指南

> 本篇是给开发者的实操指南：环境搭建、运行、测试、配置、扩展点、已知限制。
>
> ⚠️ 本文描述 v7；v8 路径为 `backend/narrative_field_8/`、测试为 `_smoke8.py` + `python -m pytest test/`，见 [`../settled/v8-migration.md`](../settled/v8-migration.md) 与 [`../../CLAUDE.md`](../../CLAUDE.md)。

## 1. 环境搭建

### 1.1 依赖

**Python**（3.10+）：
```
chromadb  sentence-transformers  openai  fastapi  uvicorn  numpy
# 可选（Gradio 备用界面）
gradio
```

**Node.js**（18+）：前端构建用。

**嵌入模型**：`BAAI/bge-m3` 放在 `./bge-m3`（modelscope 下载；路径在 `settings.json → embedding.model` 改）。CPU/CUDA 自适应。

### 1.2 安装

```powershell
# Python 后端
pip install chromadb sentence-transformers openai fastapi uvicorn numpy

# 前端
cd frontend
npm install
```

### 1.3 配置 API key

`settings.json → llm.api_key` 填 DeepSeek key（或环境变量 `$env:DEEPSEEK_API_KEY`）：

```json
"llm": { "model": "deepseek-v4-pro", "base_url": "https://api.deepseek.com", "api_key": "你的key" }
```

key 解析顺序：参数 → `DEEPSEEK_API_KEY` env → `OPENAI_API_KEY` env → `settings.json`。

> ⚠️ `settings.json` 含明文 key，进 git 前建议加 `.gitignore` 或清空该字段改用环境变量。

## 2. 运行

### 2.1 React 版（主界面）

```powershell
# 终端 1：后端（在仓库根运行）
python backend/run_npc_react.py            # FastAPI :8000

# 终端 2：前端（开发）
cd frontend
npm run dev                        # Vite :5173，代理 /api → :8000
```

浏览器开 `http://localhost:5173`。

**生产模式**（单进程同源）：
```powershell
cd frontend && npm run build            # 产出 frontend/dist
python backend/run_npc_react.py            # 访问 http://127.0.0.1:8000
```

### 2.2 Gradio 版（备用）

```powershell
python backend/run_npc.py                  # Gradio :7860（需 gradio）
```

### 2.3 纯认知引擎（无界面）

```python
# 在 backend/ 目录下运行（或 sys.path.insert(0, "backend")）
from narrative_field_7 import NarrativeFieldAgent

npc = NarrativeFieldAgent("老板娘", db_path="./my_db")
npc.seed("玩家在暴风雪中救了我女儿", strength=0.5)
result = npc.perceive("玩家走进酒馆")
print(result["response"]["dialogue"])
npc.sleep()
npc.dump()
```

## 3. 测试（不烧 token）

三套无 LLM/无 key 烟雾测试：

```powershell
python backend/_smoke7.py            # 认知引擎纯逻辑回归（mock LLM，7 项）
python backend/_smoke_server.py      # FastAPI 后端 TestClient（SSE/自动sleep/存档，22 项）
python backend/_smoke_interactive.py # Gradio 交互层回归（8 项）
```

测试用 `api_key="dummy-key"` 构造（OpenAI client 懒加载不验证），mock `chat_json`/`chat_stream` 返回固定 JSON。

### 3.1 加新测试

认知引擎新逻辑 → 加到 `backend/_smoke7.py`；后端端点 → 加到 `backend/_smoke_server.py`（用 `TestClient`）；遵循现有 mock 模式。

## 4. 配置 `settings.json`

所有可调参数集中在此，缺键自动回退内置默认（文件缺失也能跑）。主要分段：

| 段 | 含义 | 关键参数 |
|---|---|---|
| `embedding` | bge-m3 路径 | `model` |
| `llm` | 模型/key/url | `model` `api_key` `base_url` |
| `edges` | 边强化/衰减 | `confidence_threshold=0.80` `weight_cap=3.0` `decay_factor=0.98` |
| `fragment` | 碎片衰减 | `decay_factor=0.97` `archive_floor=0.10` `reactivation_boost=0.15` |
| `attention` | 注意力公式 | `importance_coef=0.5` `emotion_coef=0.8` |
| `modulation` | 双轴调制 | `emo_coef=0.6` `sem_coef=0.4` |
| `abstraction` | 抽象度三维权重 | `depth_weight=0.4` `evidence_weight=0.4` `span_weight=0.2` |
| `belief_strength` | 信念强度 | `per_emo=0.15` `chain_decay=0.5` `chain_depth=2` |
| `goal_strength` | 目标强度 | `scale=0.5` `opposing_sign=-0.5` |
| `archive` | 再固化 | `reconsolidate_per_sleep=4` `reconsolidate_confidence_floor=0.75` |
| `interaction` | 交互层 | `auto_sleep_every=5` `default_template="老板娘"` `db_root="./npc_db"` |

调参只改 JSON，不改代码。`config.py` 的 `Settings` dataclass 是 schema + 默认值。

## 5. 类型检查

```powershell
python -m pyright backend/narrative_field_7/ backend/run_npc_react.py    # 后端 0 errors
cd frontend && npm run build                                    # 前端 tsc + vite build
```

后端用 pyright strict（`reportAttributeAccessIssue`/`reportOptionalSubscript` 等）。前端用 TS strict。

## 6. 扩展点

### 6.1 加新角色模板

`generator.py` 的 `TEMPLATES` 注册表，照 `老板娘` 结构加：

```python
_register(RoleTemplate(
    key="merchant", label="商人", description="...",
    beliefs=[("玩家做买卖从不欺我", 0.5), ("我视玩家为长期伙伴", 0.5)],
    belief_edges=[(0, 1, "generalizes", 0.90)],
    default_goals=[("扩展商路", "pursue", 0.55), ...],
    goal_motivates=[(1, 0, 0.70), (0, 1, 0.70)],
    default_memories=[("玩家按约付款", 0.5), ...],
))
```

### 6.2 加新边类型

1. `graph.py` 的 `add_edge` / 查询方法支持新 relation
2. `online.py` 的 `EXPAND_RELS` 决定是否参与图扩展
3. `offline.py` 的边提取 LLM prompt 加新类型说明
4. `coggraph.py` 的 `EDGE_COLORS` 加配色
5. 前端 `CognitiveGraph` 的 `EDGE_LEGEND` 加图例

### 6.3 加新碎片类型

1. `store.py` 的 `_BADGE` 加符号
2. `offline.py` 的 `_polarity` / 归纳源判断加类型
3. `coggraph.py` 的 `NODE_COLORS` 加配色
4. 前端图例同步

### 6.4 加新认知算法

reorganize 的 ④-⑧ 是纯结构派生模板。加新步骤：
1. `offline.py` 加 `_derive_xxx(all_frags, ...)` 方法
2. `reorganize` 末尾调用
3. `_derive_structure_no_llm`（generator 零 token 初始化）同步调用
4. `backend/_smoke7.py` 加测试

### 6.5 加新 API 端点

`server.py` 照现有端点模式：取 `_get_entry(name)` → `with e.lock:` → `asyncio.to_thread` 或直接同步 → 返回 JSON。SSE 端点照 `npc_perceive_stream` 的 worker + Queue 模式。

## 7. 调试技巧

- **看叙事场全貌**：前端 `/dump` 命令，或 `npc.dump()`
- **看图结构**：`npc.graph.dump()`（截断 id）/ `npc.graph.all_edges()`（完整 id）
- **看碎片**：`npc.store.get_all(active_only=False)`（含 archived）
- **跟踪 sleep**：sleep 会打印每步统计（Compression/EdgeExtract/Reorganize/Reconsolidate/Decay + 最终 Store/Graph/Archive 计数）
- **mock LLM 调试**：`npc.online.llm.chat_json = lambda s,u,temperature=0.3: {...}` / `chat_stream = lambda s,u,temperature=0.8: iter([...])`

## 8. 已知限制

- **多 NPC 并发切换**：注册表已支持，前端未做切换 UI（单 NPC 为主）。
- **图谱节点点击下钻**：未实现（查看/编辑碎片详情）。
- **SentenceTransformer 加载**：首次 10-30s，多 NPC 共享单例已优化但单次仍慢。
- **sleep 阻塞**：自动 sleep 在 perceive/stream 内联，会暂停对话 10-40s（多 LLM 调用）。可调大 `auto_sleep_every`。
- **Concept Graph**：语义→情景激活是正确长期方向，待当前层稳定后推进。
- **`share=True` 不可用**：Gradio 版 agent 不可序列化，仅本地。React 版无此限制。
- **SQLite 并发**：per-NPC Lock 串行化，单 NPC 内 perceive/sleep 不能并发。

## 9. 项目结构速查

```
AiNPC/
├─ backend/                    # 后端（Python 认知引擎 + 启动器 + 测试 + 配置）
│  ├─ narrative_field_7/       # 认知引擎包（13 模块）
│  ├─ run_npc_react.py         # React 版启动器
│  ├─ run_npc.py               # Gradio 版启动器
│  ├─ _smoke7.py / _smoke_server.py / _smoke_interactive.py  # 测试
│  ├─ settings.json            # 可调参数（gitignore，不入库）
│  └─ settings.example.json    # 配置模板
├─ frontend/                   # 前端（Vite + React + TS）
├─ docs/                       # 文档集（五类：design/thinking/settled/discussion/open-problems）
├─ archive/                    # 历史版本（v2/v3/v4 代码与文档）
├─ bge-m3/                     # 嵌入模型（gitignore）
├─ npc_db/                     # NPC 运行数据（gitignore）
├─ CLAUDE.md                   # AI 助手导览
└─ README.md                   # 项目主页
```

## 10. 贡献准则

- **延续架构纪律**：LLM 不提供数值（除 confidence）。新功能若需数值，优先结构派生。
- **测试先行**：新逻辑加无 token 烟雾测试，pyright/npm build 保持 0 错误。
- **配置化**：可调参数进 `settings.json`，不硬编码。
- **文档同步**：改契约（端点/数据结构）同步改 `docs/` 与前端 `types.ts`。
- **软删除优先**：涉及遗忘用软删除（archived），保留拓扑供再固化。

---

上一篇：[08 · 版本演进](08-version-evolution.md) ｜ [返回文档索引](README.md)
