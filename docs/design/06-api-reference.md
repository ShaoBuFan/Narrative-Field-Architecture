# 06 · API 参考

> 本篇是 FastAPI 服务层（`backend/narrative_field_8/server.py`）的完整 API 参考，供前端与外部集成使用。
>
> ⚠️ 本文描述 v7；v8 增量（`OnlineLoop.process_stream` / SSE `done` 事件新增 `field_steps` 字段）见 [`../settled/v8-migration.md`](../settled/v8-migration.md)。

## 1. 基础

- **Base URL**：`http://127.0.0.1:8000`（开发期 Vite :5173 代理 `/api` → 此处）
- **内容类型**：REST 端点 `application/json`；SSE 端点 `text/event-stream`
- **CORS**：允许 `http://localhost:5173` / `127.0.0.1:5173`（开发）
- **生产**：FastAPI 同时挂载 `frontend/dist` 于 `/`（SPA），同源无 CORS

## 2. 认知引擎 API（Python）

`NarrativeFieldAgent` 顶层入口（`agent.py`）：

```python
npc = NarrativeFieldAgent(npc_name, api_key=None, base_url=DEEPSEEK_URL, db_path="./ng_db")

npc.seed(content, abstraction_score=0.0, strength=0.5) -> str        # 注入 seed 碎片，返回 fid
npc.seed_goal(content, valence="pursue", strength=0.5) -> str        # 注入 goal（abs 固定 0.4）
npc.seed_edge(src_id, tgt_id, relation, weight=1.0)                  # 手工建边
npc.perceive(scene) -> dict                                          # 在线感知
npc.sleep(days=1.0)                                                  # 离线整合
npc.dump()                                                           # 打印叙事场全貌

# 公开属性
npc.store / npc.graph / npc.archive / npc.online / npc.offline / npc.npc_name
```

## 3. REST 端点

### 3.1 模板

#### `GET /api/templates`
列出角色模板。

**响应**：
```json
[{"label": "老板娘", "description": "酒馆老板娘，独自带着女儿经营酒馆，见惯人情冷暖。"}, ...]
```

### 3.2 NPC 生命周期

#### `POST /api/npc`
创建或恢复 NPC。

**请求体**：
```json
{
  "mode": "new",              // "new" | "resume"
  "template": "老板娘",        // new 模式必填
  "name": "琳达",
  "background": "酒馆老板",    // 可选
  "memories": ["玩家救了我女儿"],  // 可选，每条一个；空则用模板默认
  "goals": [["保护女儿", "pursue"]],  // 可选，[content, valence]；空则用模板默认
  "db_path": null             // 可选，空则 db_root/{slug}
}
```

**响应**：
```json
{
  "name": "琳达",
  "warning": false,           // resume 时若 count==0 为 true（未找到记忆）
  "round_count": 0,
  "sleep_every": 5,
  "fragment": 9,
  "edge": 8,
  "archive": 0
}
```

new 模式：`generate_npc`（擦该 NPC 目录 → 播种 → 零 token 数值派生 → 写 profile.json）。
resume 模式：`resume_npc`（不擦库，同 name+db_path 重载全部记忆）。

#### `GET /api/npc/{name}`
当前状态。

**响应**：`{name, round_count, sleep_every, fragment, edge, archive}`

#### `DELETE /api/npc/{name}`
从内存注册表卸载 NPC（关 SQLite 连接，不删磁盘数据）。

### 3.3 认知操作

#### `GET /api/npc/{name}/perceive/stream?scene=...`
**SSE 流式感知**。核心端点。

**SSE 事件序列**：

| event | data | 时机 |
|---|---|---|
| `context` | `{context, seed_count, expanded_count, has_conflict, reinforced_conflicts, top_activated}` | 认知前奏完成（无 LLM），立即可送前端 |
| `token` | `"<文本块>"` | LLM 流式对白片段（多次） |
| `sleeping` | `{}` | 自动 sleep 触发（round_count 达 sleep_every） |
| `done` | `{response, ...前奏字段, fragment, edge, round_count, sleep_every, slept}` | 解析完成 |
| `error` | `{"error": "..."}` | 任一阶段异常 |

**`response` 子结构**（LLM 生成）：`{attitude, emotion, goal, action, dialogue, inner_conflict}`，异常时 `{error}`。

**前端消费**：用 `fetch` + `ReadableStream`（非 EventSource，因需自定义处理），按 `\n\n` 分割事件，`event:` / `data:` 行解析。见 `frontend/src/api.ts` 的 `streamPerceive`。

#### `POST /api/npc/{name}/sleep`
手动触发离线整合。重置 round_count。

**响应**：`{round_count: 0, slept: true, fragment, edge, archive}`

#### `GET /api/npc/{name}/graph`
认知图谱数据（`build_graph_data`）。

**响应**：
```json
{
  "nodes": [{"id", "label", "title", "shape": "dot|diamond", "color", "value", "borderWidth"}],
  "edges": [{"id", "from", "to", "color": {"color", "opacity"}, "width", "arrows": "to|", "dashes", "title"}]
}
```
排除 archived 碎片；边的两端都必须是活跃节点，否则丢弃。这是 vis-network shape，前端 `CognitiveGraph` 适配为 react-force-graph 格式。

#### `GET /api/npc/{name}/beliefs`
信念强度列表。

**响应**：`[{id, content, type, strength}]`（type ∈ seed/pattern）

#### `GET /api/npc/{name}/dump`
叙事场全貌文本（捕获 `npc.dump()` stdout）。

**响应**：`{"text": "..."}`

### 3.4 存档（角色卡）

#### `GET /api/saves`
扫描 `db_root` 下所有 NPC 子目录，返回角色卡清单。

**响应**：
```json
[{
  "name": "琳达", "slug": "npc_5f3a...",
  "template": "老板娘", "background": "酒馆老板",
  "created_at": 1719500000,
  "fragment": 9, "edge": 8, "goal_count": 3
}]
```
计数从 DB 读；损坏存档计数为 -1。

#### `DELETE /api/saves/{name}`
删除角色卡及 `npc_db/{name}/` 全部数据（内存实例也卸载）。带 db_root 护栏。

#### `GET /api/saves/{name}/export`
导出为 zip（含 profile.json + chroma/ + graph.db）。

**响应**：`application/zip`，`Content-Disposition: attachment; filename="{slug}.zip"`

#### `POST /api/saves/import`
导入 zip 角色卡。`multipart/form-data`，字段 `file`。

自动剥顶层目录前缀，同名先卸载清空。**响应**：`{ok, name, template, background}`

## 4. SSE 格式细节

每条事件：
```
event: <event_name>\n
data: <json 或文本>\n
\n
```

`data` 含换行时拆成多行 `data:`（`token` 事件 data 是纯文本块）。

服务端用 `asyncio.Queue` 桥接后台 worker 线程（阻塞 LLM 调用）与异步 SSE 生成器：

```python
@app.get("/api/npc/{name}/perceive/stream")
async def npc_perceive_stream(name, scene):
    e = _get_entry(name)
    loop = asyncio.get_running_loop()
    q = asyncio.Queue()
    def worker():
        with e.lock:                          # per-NPC 锁串行化
            for event, payload in npc.online.process_stream(scene):
                asyncio.run_coroutine_threadsafe(q.put((event, _j(payload))), loop).result()
            # ... 自动 sleep 逻辑 ...
    threading.Thread(target=worker, daemon=True).start()
    async def event_gen():
        while True:
            item = await q.get()
            if item is None: break
            yield _sse(*item)
    return StreamingResponse(event_gen(), media_type="text/event-stream")
```

## 5. Agent 注册表与并发

```python
class _Entry:
    npc: NarrativeFieldAgent
    lock: threading.Lock       # per-NPC，串行化 perceive/sleep
    round_count: int

_NPCS: dict[str, _Entry] = {}
```

- **per-NPC 锁**：同一 NPC 的 perceive/sleep 串行，避免 SQLite 并发写竞争。
- **阻塞操作线程化**：LLM + embedding + SQLite 都在 worker 线程，不阻塞事件循环。
- **句柄管理**：`_close_npc` 关闭 `npc.graph._conn`，防泄漏。

## 6. 错误处理

- `404`：NPC 未加载 / 存档不存在
- `400`：参数错误（名字空、模板未知、db_root 之外删除、zip 非法）
- LLM 错误：不抛 HTTP 错误，通过 SSE `error` 事件送达前端

## 7. 配置依赖

端点行为受 `settings.json` 影响：
- `interaction.auto_sleep_every` —— 自动 sleep 轮数（默认 5）
- `interaction.db_root` —— 存档根目录（默认 `./npc_db`）
- `interaction.default_template` —— 默认模板
- `llm.api_key` —— key 解析：参数 → `DEEPSEEK_API_KEY` env → `OPENAI_API_KEY` env → settings.json

---

上一篇：[05 · 认知循环](05-cognitive-cycles.md) ｜ 下一篇：[07 · 前端](07-frontend.md)
