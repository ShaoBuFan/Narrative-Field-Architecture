# 07 · 前端

> 本篇阐述 React 前端（`frontend/`）的架构、组件、状态管理、SSE 消费、图谱可视化。
> v8 增量见 [`../settled/v8-migration.md`](../settled/v8-migration.md)

## 1. 技术栈

- **Vite 5** + **React 18** + **TypeScript**（strict）
- **react-force-graph-2d** —— Obsidian 风格力导向认知图谱（Canvas 自绘）
- **react-markdown** —— 对白 markdown 渲染
- 无 UI 框架，单 CSS 文件，深色 Obsidian 风

开发：`npm run dev`（:5173，代理 `/api` → :8000）。生产：`npm run build` → `frontend/dist`，FastAPI 挂载。

## 2. 目录结构

```
frontend/
├─ package.json / vite.config.ts / tsconfig.json / index.html
└─ src/
   ├─ main.tsx                 # 入口
   ├─ App.tsx                  # 三视图 + tabs
   ├─ styles.css               # 全局深色样式
   ├─ types.ts                 # TS 类型契约（与后端对齐）
   ├─ api.ts                   # fetch 封装 + SSE 消费
   ├─ hooks/
   │  └─ useNpc.ts             # NPC 状态机
   └─ components/
      ├─ SaveSelect.tsx        # 角色卡选择首页
      ├─ NpcPanel.tsx          # 新建表单
      ├─ ChatPanel.tsx         # 消息列表 + 输入 + 命令
      ├─ MessageBubble.tsx     # 对白气泡
      ├─ CognitionPanel.tsx    # 认知侧栏
      └─ CognitiveGraph.tsx    # 认知图谱
```

## 3. 视图状态机 `App.tsx`

三视图，由 `view` state 切换：

```
home（角色卡首页）──「+ 新建」──▶ create（新建表单）
   │                                 │
   │「载入」                          │ 创建成功
   ▼                                 ▼
chat（对话 + 图谱 tabs）◀────────────┘
```

- `home`：`SaveSelect` 角色卡网格，载入/删除/导出/导入
- `create`：`NpcPanel` 新建表单（带返回按钮）
- `chat`：tabs（对话 / 认知图谱）+ 顶栏 NPC 状态

点标题回首页。创建/载入 NPC 成功后（`state.name && state.status`）自动切 chat。

## 4. 状态管理 `useNpc.ts`

单一 hook 管全部 NPC 状态，避免 prop drilling：

```typescript
interface NpcState {
  name: string | null;
  status: NpcStatus | null;
  messages: ChatMessage[];
  graph: GraphData;
  beliefs: Belief[];
  prelude: Prelude | null;     // 认知前奏（context 事件）
  loading: boolean;
  streaming: boolean;
  error: string | null;
}

const { state, createNpc, loadSave, send, doSleep, doDump, reset } = useNpc();
```

### 4.1 `send(scene)` —— SSE 流式对话核心

```typescript
const send = (scene) => {
  // 1. 立即插入用户消息 + 助手占位（streaming: true）
  setState(s => ({ ...s, streaming: true, messages: [...s.messages, userMsg, asstMsg] }));

  abortRef.current = streamPerceive(name, scene, {
    onContext: (p) => patch({ prelude: p }),                    // 认知前奏即时更新侧栏
    onToken: (delta) => setState(s => ({ ...s,
      messages: s.messages.map(m => m.id === asstId
        ? { ...m, content: m.content + delta } : m) })),        // 打字机累积
    onSleeping: () => setState(s => ({ ...s,
      messages: [...s.messages, { role: "assistant", content: "（NPC 进入睡眠整合…）" }] })),
    onDone: (done) => {
      setState(s => ({ ...s, streaming: false, status: {...}, prelude: done,
        messages: s.messages.map(m => m.id === asstId           // 最终化：dialogue + inner
          ? { ...m, streaming: false, content: done.response.dialogue, inner: done.response.inner_conflict }
          : m) }));
      refreshGraph(name);                                       // 刷新图谱 + 信念
    },
    onError: (msg) => setState(s => ({ ...s, streaming: false,
      messages: s.messages.map(m => m.id === asstId
        ? { ...m, streaming: false, content: `⚠️ ${msg}`, error: true } : m) })),
  });
};
```

**关键**：`onDone` 后调 `refreshGraph(name)` → `GET /graph` + `GET /beliefs` → 更新 `state.graph` → 触发图谱重绘。

### 4.2 自动 sleep

后端在 perceive/stream 内部处理（yield `sleeping` 事件），前端只需监听 `onSleeping` 显示提示。`round_count` 由后端管，前端不维护。

### 4.3 命令处理 `ChatPanel`

输入框拦截 `/sleep` `/dump`：

```typescript
if (text === "/sleep") onSleep();        // doSleep → POST /sleep + refreshGraph
else if (text === "/dump") onDump();      // doDump → GET /dump → 追加代码块消息
else onSend(text);                        // 正常 SSE 对话
```

## 5. SSE 消费 `api.ts`

用 `fetch` + `ReadableStream`（非 `EventSource`——后者不支持自定义处理且仅 GET，这里需更可控）：

```typescript
export function streamPerceive(name, scene, cb) {
  const ctrl = new AbortController();
  (async () => {
    const r = await fetch(url, { signal: ctrl.signal });
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      while ((sep = buf.indexOf("\n\n")) >= 0) {     // 按 \n\n 分割事件
        const msg = buf.slice(0, sep);
        buf = buf.slice(sep + 2);
        // 解析 event: / data: 行 → handle(event, data, cb)
      }
    }
  })();
  return ctrl;        // 可 abort
}
```

事件分发：`token` → `onToken(delta)`；`context`/`done` → JSON.parse → 对应回调；`sleeping`/`error` → 对应回调。

## 6. 认知图谱 `CognitiveGraph.tsx`

react-force-graph-2d 自绘 Canvas。

### 6.1 数据适配（vis shape → react-force-graph）

```typescript
const adapted = useMemo(() => ({
  nodes: data.nodes.map(n => ({ id: n.id, color: n.color, val: n.value, name: n.label, title: n.title, shape: n.shape })),
  links: data.edges.map(e => ({ source: e.from, target: e.to, color: e.color.color, width: e.width, dashed: e.dashes, directed: e.arrows === "to", title: e.title })),
}), [data]);
```

### 6.2 自绘节点 `nodeCanvasObject`

- `dot`：实心圆，`r = sqrt(val)*2`，fill=color
- `diamond`（goal）：4 点多边形，fill=color + 深色描边
- 标签：节点下方 12px 白字（按 globalScale 反算保持视觉像素恒定）

### 6.3 自绘边 `linkCanvasObject`

- 线：strokeStyle=color，lineWidth=width，dashed 时 `setLineDash([4,3])`
- 有向边：终点绘小三角箭头

### 6.4 实时刷新（关键修复）

```typescript
useEffect(() => {
  const fg = fgRef.current;
  if (!fg) return;
  fg.d3ReheatSimulation();                          // 重启力导向布局
  const t = setTimeout(() => fg.zoomToFit(300, 40), 350);  // 收敛后适配视图
  return () => clearTimeout(t);
}, [adapted]);                                      // data 变化时触发
```

**问题背景**：`cooldownTicks=100` 用尽后 simulation 停止，sleep 产生的新节点不参与布局、不重绘 → 图谱不更新。`d3ReheatSimulation` 重启布局让新节点被排布。

### 6.5 悬停 tooltip

`onNodeHover` → state 存 hovered node → 绝对定位 div `dangerouslySetInnerHTML`（node.title 已是 HTML）跟随鼠标。

### 6.6 图例

节点类型色块 + 边类型线段（contradicts 虚线无箭头，其余实线带 ▶）。

## 7. 消息气泡 `MessageBubble.tsx`

- 流式时（`streaming: true`）：纯文本渲染（避免 markdown 半截解析闪烁）
- 完成后：`react-markdown` 渲染
- 内心独白：`msg.inner` 非空时灰色斜体 `💭 {inner}`
- 错误：红色边框
- streaming 状态：光标 `▋` 闪烁动画

## 8. 认知侧栏 `CognitionPanel.tsx`

四面板，`context` 事件即时更新前三个，`done` 事件补全第四个 + 触发图谱刷新：

1. **情感基调**：`prelude.context`（`tone=+0.42(正向)`）
2. **冲突**：`has_conflict` → `⚡ 叙事冲突（强化 N 处）`
3. **激活记忆**：`top_activated` 列表
4. **信念强度**：`beliefs` 列表（`store.get_by_type` 读，无 LLM）

## 9. 角色卡首页 `SaveSelect.tsx`

- 启动 `getSaves()` 列出角色卡网格
- 每卡：头像（模板色）+ 名字 + 模板标签 + 碎片/边/目标数 + 背景 + 创建时间
- 操作：载入（`loadSave`）/ 导出（`<a href=exportUrl download>`）/ 删除（确认后 `deleteSave`）
- 顶部：+ 新建 / 导入(zip) / 刷新
- 导入：`<input type=file>` → `importSave(file)` → 刷新

## 10. 类型契约 `types.ts`

与后端 `server.py` + `coggraph.py` 逐字段对齐：`Template / NpcStatus / CreateNpcReq / SaveCard / GraphNode / GraphEdge / GraphData / Belief / Prelude / DoneEvent / ChatMessage`。改动后端契约须同步改 types.ts。

---

上一篇：[06 · API 参考](06-api-reference.md) ｜ 下一篇：[08 · 版本演进](08-version-evolution.md)
