# AiNPC — 叙事场认知架构

一个 AI NPC 认知系统：把 NPC 的记忆建模为 **向量空间 → 叙事图 → 信念场**。NPC 把经历记成相互连接的叙事碎片，通过复合抽象度评分、动态注意力、数值化信念强度层涌现出人格、关系、世界观——而非把它们当作不同类型的数据结构分别存储。

> 核心命题：人格、记忆、信念、目标不是不同的数据，而是同一种认知对象（叙事碎片）在不同抽象层级上的表现。所有数值（重要度 / 情感权重 / 信念强度）由图拓扑和边方向**结构派生**，LLM 只提供内容和置信度。

📚 **完整技术文档见 [`docs/`](docs/README.md)** —— 分五类：设计文档、思考、沉淀、讨论、开放问题。

带 **React + FastAPI** 交互界面：模板生成 NPC、SSE 流式对白、Obsidian 风格实时认知图谱、角色卡存档/读档。

---

## 特性

- **三层存储 + 持久场运行时 + 两循环**：原始经历（SQLite）→ 向量-图双存储（Chroma + SQLite，trait 层）→ `ActivationRuntime`（内存 state 层）→ 在线感知 / 离线整合两循环共享同一持久场。
- **结构派生数值**：抽象度（拓扑层高 + 证据 + 跨度）、重要度（入度）、情感权重（事件-信念边方向）、信念/目标强度——全部不靠 LLM 赋值。
- **ActivationRuntime（v8）**：场 = 激活分布（非节点列表），能量驱动自调制演化（mood 双轴调制 + motivates 第三通道），跨调用持久但衰减；trait（持久数值）/ state（此刻激活）两层刻意分离，信念强度在线不实时改写。
- **Encoding Loop（v8）**：离线 `perceive` 不再一次性压缩，而是注入场 → 迭代解释 → 预测误差 → 场收敛 → 提交——L2 编码幻觉缓解。
- **动态注意力**：相关性 × 重要度 × 情感权重 × recency × retention，创伤/温暖优先浮出。
- **上下文调制激活**：图扩展受情感基调 + 语义中心双轴调制（mood-congruent retrieval）。
- **目标作为一等公民**：Goal 是意志向量，strength 由 motivates 边的信念强度派生；在线路径有背景基线（chronic goal accessibility）。
- **记忆再固化（Reconsolidation，v8.2 场连接）**：候选经历按场语义中心重排、信念上下文场活跃优先、prompt 注入 mood——再固化现在真正读场，事实不变但意义/情感着色改变。
- **React 交互界面**：流式打字机对白、实时力导向认知图谱、角色卡存档/导出/导入。

## 快速开始

### 1. 安装依赖

```powershell
# Python 后端
pip install chromadb sentence-transformers openai fastapi uvicorn numpy
# （可选）Gradio 备用界面
pip install gradio

# 前端
cd frontend
npm install
```

嵌入模型 `BAAI/bge-m3` 放在 `./bge-m3`（可用 modelscope 下载；路径在 `settings.json → embedding.model` 改）。

### 2. 配置 API key

在 `settings.json` 的 `llm.api_key` 填入 DeepSeek key（或设环境变量 `$env:DEEPSEEK_API_KEY`）：

```json
"llm": { "model": "deepseek-v4-pro", "base_url": "https://api.deepseek.com", "api_key": "你的key" }
```

key 解析顺序：参数 → `DEEPSEEK_API_KEY` env → `OPENAI_API_KEY` env → `settings.json`。

### 3. 启动

```powershell
# 终端 1：后端（在仓库根运行）
python backend/run_npc_react.py            # FastAPI :8000

# 终端 2：前端（开发模式）
cd frontend
npm run dev                        # Vite :5173，代理 /api → :8000
```

浏览器打开 `http://localhost:5173`。

**生产模式**（单进程，同源无 CORS）：
```powershell
cd frontend && npm run build            # 产出 frontend/dist
python backend/run_npc_react.py            # 访问 http://127.0.0.1:8000
```

### 4. 使用

1. **角色卡首页**：进应用先看到已有 NPC 卡片，可载入 / 导出 / 删除；点「+ 新建 NPC」创建；「导入」可载入分享的 zip 存档。
2. **新建**：选模板（老板娘 / 守卫 / 商人）→ 填名字 / 背景 / 初始记忆 / 目标 → 创建。
3. **对话**：输入玩家行动/台词，NPC 流式返回对白（含内心独白），右侧实时显示情感基调 / 冲突 / 激活记忆 / 信念强度。
4. **认知图谱**：切到「认知图谱」tab，看 Obsidian 风格力导向图——节点=碎片（按类型着色），边=关系（按类型着色，矛盾为虚线），每轮对话 / sleep 后实时更新。
5. **离线整合**：每 N 轮（默认 5，`settings.json → interaction.auto_sleep_every`）自动 sleep 整合记忆；`/sleep` 手动触发，`/dump` 查看叙事场全貌。
6. **持久化**：NPC 数据存于 `npc_db/{name}/`，同名重新载入即恢复全部记忆。

---

## 架构

```
浏览器 (React + react-force-graph)
   │  REST + SSE (fetch / EventSource)
   ▼
FastAPI (backend/narrative_field_8/server.py, uvicorn :8000)
   │  dict[name → Agent] + per-name Lock
   ▼
backend/narrative_field_8/ 认知引擎
   ├─ ActivationRuntime（state 层，持久激活分布，在线/离线共享同一实例）
   ├─ 在线循环 perceive：tick→inject→goal基线→evolve→snapshot→LLM→响应回场
   └─ 离线循环 sleep：perceive(编码循环)→边提取→重组(8步)→再固化(v8.2场连接)→衰减
```

### 认知引擎包 `backend/narrative_field_8/`

| 模块 | 职责 |
|---|---|
| `config.py` | 嵌套 dataclass schema + `settings.json` 加载，缺键回退默认 |
| `runtime.py` | **`ActivationRuntime`（v8 核心）**：持久激活分布 + 能量驱动演化 + mood/field_center |
| `store.py` | Chroma 向量层 + 动态注意力检索（encoder 跨 NPC 共享单例） |
| `graph.py` | SQLite 有向带权边 + 图算法（抽象度合成等） |
| `archive.py` | 原始经历层（SQLite，不硬删，供再固化） |
| `context.py` | 叙事上下文：情感轴 + 语义轴双轴调制 |
| `online.py` | 在线感知循环（`_prepare` + `process` / `process_stream`，场驱动 + LLM 回场） |
| `offline.py` | 离线整合循环（perceive 编码循环 / 边提取 / 重组 8 步 / 再固化 v8.2 场连接 / 衰减） |
| `llm.py` | DeepSeek 封装（`chat` / `chat_stream` / `chat_json`，env key 回退） |
| `agent.py` | `NarrativeFieldAgent` 顶层入口（持有唯一 runtime） |
| `generator.py` | 角色模板 + 模板填表生成器（零 token 数值初始化） |
| `coggraph.py` | 认知图谱数据构建（vis-network shape） |
| `server.py` | FastAPI 服务层（REST + SSE） |
| `interactive.py` | Gradio 备用界面 |

### 前端 `frontend/`

Vite + React 18 + TypeScript。`react-force-graph-2d` 认知图谱、`react-markdown` 对白渲染、fetch+ReadableStream 消费 SSE。

## 配置

所有可调参数在 `settings.json`（缺键自动回退内置默认，文件缺失也能跑）：

- `llm` — 模型 / base_url / api_key
- `edges` — 置信度门槛、强化步长、权重上限、衰减
- `fragment` / `archive` — 各层衰减率与软删除底线
- `attention` / `modulation` / `abstraction` — 注意力公式、上下文调制、抽象度三维权重
- `belief_strength` / `goal_strength` — 信念/目标强度派生参数
- `interaction` — `auto_sleep_every`（自动 sleep 轮数）、`default_template`、`db_root`

详见 `CLAUDE.md` 的 Architecture 段。

## 测试

```powershell
python -m pytest test/ -v                  # 31 项 ActivationRuntime/OfflineLoop 单测（FakeStore/FakeGraph，免装真实依赖，~9s）
python backend/_smoke8.py                  # 认知引擎纯逻辑回归（mock LLM，真实 bge-m3，无 key）
python backend/_smoke_server.py            # FastAPI 后端 TestClient（SSE/自动sleep/存档全链路）
python backend/_smoke_interactive.py       # Gradio 交互层回归
```

## 备用：Gradio 界面

```powershell
python backend/run_npc.py            # Gradio :7860（需 gradio）
```

功能与 React 版等价，保留作快速原型。

## 文档与历史

- [`docs/`](docs/README.md) — 技术文档集（五类：设计 / 思考 / 沉淀 / 讨论 / 开放问题）
- [`docs/thinking/paper.md`](docs/thinking/paper.md) — 叙事场架构理论（结构涌现替代数值赋值）
- [`docs/settled/refactor.md`](docs/settled/refactor.md) — v4.0 重构设计
- [`docs/discussion/note1.md`](docs/discussion/note1.md) — GPT 对 v3.0/v3.1 的设计评审
- [`archive/`](archive/) — 历史版本（v2 设计文档、v3.0/v3.1 实现、v4.0 单体及其自检）
- [`CLAUDE.md`](CLAUDE.md) — 给 AI 助手的代码库导览（架构细节、运行、依赖）

## 版本演进

- **v2.0** — 叙事场理论设计（`archive/README_v2_design.md`）
- **v3.0 / v3.1** — 首批可运行实现（模式冻结、DAG 层级、图局部性）
- **v4.0** — 单体实现（`archive/v4.0_narrative_field.py`），复合抽象度 + 动态注意力 + 信念强度层
- **v7.0** — 拆为 `backend/narrative_field_7/` 包 + 配置化 + 类型修复 + React/FastAPI 交互层 + 角色卡存档
- **v8.2** — 引入 `ActivationRuntime`（state 层，在线/离线共享持久场）；`perceive` 升级为 Encoding Loop（迭代解释 + 预测误差 + 场收敛）；`reconsolidate` 接入场（v8.2）；31 项 pytest 单测。蓝图 `archive/narrative_field_v8.2.py`，迁移记录 `docs/settled/v8-migration.md`

## 依赖

```
Python: chromadb  sentence-transformers  openai  fastapi  uvicorn  numpy  (+ gradio 备用)
Node 18+ : react / react-force-graph-2d / react-markdown / vite / typescript
```

嵌入模型 `BAAI/bge-m3`（本地路径，CPU/CUDA 自适应）。LLM 用 DeepSeek API（OpenAI 兼容协议）。

## 已知限制 / 未来方向

- 多 NPC 并发切换（注册表已支持，前端未做切换 UI）
- 图谱节点点击下钻（查看/编辑碎片详情）
- Concept Graph（语义→情景激活）——正确长期方向，待当前层稳定后推进
- `reconsolidate()` 已实现并接入 sleep，可进一步调优
