"""
FastAPI 服务层：把认知引擎暴露为 REST + SSE API，供 React 前端消费。

架构
  dict[name → _Entry] 持有 NarrativeFieldAgent，每 NPC 一个 threading.Lock 串行化阻塞操作。
  perceive/stream 用 SSE：context → token*N → (sleeping?) → done。
  自动 sleep 在 done 前由服务层处理（前端无需管 round_count）。

开发：Vite :5173 代理 /api → 本服务 :8000（CORS 允许 localhost:5173）。
生产：挂 frontend/dist 于 /（SPA）。
"""

import asyncio
import contextlib
import io
import json
import shutil
import threading
import zipfile
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse, FileResponse
from pydantic import BaseModel

from .agent import NarrativeFieldAgent
from .config import CONFIG
from .coggraph import build_graph_data
from .generator import TEMPLATES, generate_npc, resume_npc, read_profile
from .utils import _safe_chroma_name


# ══════════════════════════════════════════════════════════════
# Agent 注册表
# ══════════════════════════════════════════════════════════════

class _Entry:
    """单个 NPC 的运行时持有：agent + 串行锁 + 轮次计数。"""
    def __init__(self, npc: NarrativeFieldAgent):
        self.npc = npc
        self.lock = threading.Lock()
        self.round_count = 0

    def counts(self) -> dict:
        return {"fragment": self.npc.store.count(),
                "edge": self.npc.graph.edge_count(),
                "archive": self.npc.archive.count()}

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self.npc.graph._conn.close()


_NPCS: dict[str, _Entry] = {}


def _get_entry(name: str) -> _Entry:
    e = _NPCS.get(name)
    if e is None:
        raise HTTPException(status_code=404, detail=f"NPC「{name}」未加载，请先创建/恢复")
    return e


# ══════════════════════════════════════════════════════════════
# 请求模型
# ══════════════════════════════════════════════════════════════

class NpcCreateReq(BaseModel):
    mode: str                       # "new" | "resume"
    template: str = ""
    name: str
    background: str = ""
    memories: list[str] | None = None
    goals: list[tuple[str, str]] | None = None
    db_path: str | None = None


# ══════════════════════════════════════════════════════════════
# SSE 工具
# ══════════════════════════════════════════════════════════════

def _sse(event: str, data_str: str) -> str:
    """格式化一条 SSE 事件。data 含换行时拆成多行 data:。"""
    lines = data_str.split("\n")
    body = "\n".join(f"data: {ln}" for ln in lines)
    return f"event: {event}\n{body}\n\n"


def _j(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


# ══════════════════════════════════════════════════════════════
# App
# ══════════════════════════════════════════════════════════════

app = FastAPI(title="AiNPC 叙事场 API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/templates")
def list_templates():
    return [{"label": t.label, "description": t.description} for t in TEMPLATES.values()]


@app.post("/api/npc")
def create_or_resume_npc(req: NpcCreateReq):
    name = req.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="名字不能为空")
    try:
        if req.mode == "resume":
            npc = resume_npc(name, db_path=req.db_path)
            warning = npc.store.count() == 0
        else:
            npc = generate_npc(req.template, name, req.background.strip(),
                               memories=req.memories, goals=req.goals,
                               db_path=req.db_path)
            warning = False
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    # 替换旧实例
    old = _NPCS.get(name)
    if old is not None:
        old.close()
    entry = _Entry(npc)
    _NPCS[name] = entry
    return {"name": name, "warning": warning,
            "round_count": 0, "sleep_every": CONFIG.interaction.auto_sleep_every,
            **entry.counts()}


@app.get("/api/npc/{name}")
def npc_status(name: str):
    e = _get_entry(name)
    return {"name": name, "round_count": e.round_count,
            "sleep_every": CONFIG.interaction.auto_sleep_every, **e.counts()}


@app.delete("/api/npc/{name}")
def unload_npc(name: str):
    e = _NPCS.pop(name, None)
    if e is None:
        raise HTTPException(status_code=404, detail=f"NPC「{name}」未加载")
    e.close()
    return {"ok": True}


@app.get("/api/npc/{name}/graph")
def npc_graph(name: str):
    e = _get_entry(name)
    with e.lock:
        return build_graph_data(e.npc)


@app.get("/api/npc/{name}/beliefs")
def npc_beliefs(name: str):
    e = _get_entry(name)
    with e.lock:
        bs = e.npc.store.get_by_type(["seed", "pattern"], limit=30)
        return [{"id": b["id"], "content": b["content"],
                 "type": b["metadata"].get("fragment_type", "seed"),
                 "strength": b["metadata"].get("strength", 0.5)}
                for b in bs]


@app.get("/api/npc/{name}/dump")
def npc_dump(name: str):
    e = _get_entry(name)
    buf = io.StringIO()
    with e.lock, contextlib.redirect_stdout(buf):
        e.npc.dump()
    return JSONResponse({"text": buf.getvalue()})


@app.post("/api/npc/{name}/sleep")
def npc_sleep(name: str):
    e = _get_entry(name)
    with e.lock:
        e.npc.sleep(days=1.0)
        e.round_count = 0
        return {"round_count": 0, "slept": True, **e.counts()}


@app.get("/api/npc/{name}/perceive/stream")
async def npc_perceive_stream(name: str, scene: str = Query(...)):
    """SSE 流式感知。事件：context → token*N → sleeping? → done | error。

    自动 sleep：round_count 达 sleep_every 时，在 done 前 yield sleeping 并跑 sleep。
    """
    e = _get_entry(name)
    npc = e.npc
    sleep_every = CONFIG.interaction.auto_sleep_every
    loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue()

    def worker():
        try:
            with e.lock:
                npc.offline.log(f"场景：{scene}")  # 与 agent.perceive 一致：记入 archive
                for event, payload in npc.online.process_stream(scene):
                    if event == "done":
                        e.round_count += 1
                        slept = False
                        if e.round_count >= sleep_every:
                            asyncio.run_coroutine_threadsafe(
                                q.put(("sleeping", _j({}))), loop).result()
                            npc.sleep(days=1.0)
                            e.round_count = 0
                            slept = True
                        payload["fragment"] = npc.store.count()
                        payload["edge"] = npc.graph.edge_count()
                        payload["round_count"] = e.round_count
                        payload["sleep_every"] = sleep_every
                        payload["slept"] = slept
                        asyncio.run_coroutine_threadsafe(
                            q.put(("done", _j(payload))), loop).result()
                    elif event == "token":
                        asyncio.run_coroutine_threadsafe(
                            q.put(("token", payload)), loop).result()
                    else:  # context / error
                        asyncio.run_coroutine_threadsafe(
                            q.put((event, _j(payload))), loop).result()
        except Exception as ex:
            asyncio.run_coroutine_threadsafe(
                q.put(("error", _j({"error": str(ex)}))), loop).result()
        finally:
            asyncio.run_coroutine_threadsafe(q.put(None), loop).result()

    threading.Thread(target=worker, daemon=True).start()

    async def event_gen():
        while True:
            item = await q.get()
            if item is None:
                break
            event, data_str = item
            yield _sse(event, data_str)

    return StreamingResponse(event_gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


# ══════════════════════════════════════════════════════════════
# 存档：角色卡列表 / 删除 / 导出 / 导入
# ══════════════════════════════════════════════════════════════

def _saves_root() -> Path:
    return Path(CONFIG.interaction.db_root)


def _npc_dir(name: str) -> Path:
    return _saves_root() / _safe_chroma_name(name)


@app.get("/api/saves")
def list_saves():
    """扫描 db_root 下所有 NPC 子目录，返回角色卡清单。

    每张卡：name/template/background/created_at（profile.json，可能缺失）+
    fragment/edge/goal_count（从 DB 读，读失败则 -1 表示损坏）。
    """
    root = _saves_root()
    if not root.exists():
        return []
    cards = []
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        profile = read_profile(str(d)) or {}
        name = profile.get("name", d.name)
        # 尝试读 DB 计数（不加载 encoder，直接开 SQLite）
        fragment = edge = goal_count = -1
        gdb = d / "graph.db"
        if gdb.exists():
            try:
                import sqlite3
                conn = sqlite3.connect(str(gdb))
                # graph.db 同时有 edges 表（graph）和 experiences 表（archive）
                edge = conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
                # 碎片在 Chroma，SQLite 没有；用 chroma collection count
                conn.close()
                import chromadb
                col = chromadb.PersistentClient(path=str(d / "chroma")).get_or_create_collection(
                    name=_safe_chroma_name(name), metadata={"hnsw:space": "cosine"})
                fragment = col.count()
                got = col.get(include=["metadatas"])
                metas = got.get("metadatas") if got else None
                if metas:
                    goal_count = sum(1 for m in metas
                                     if m.get("fragment_type") == "goal")
            except Exception:
                pass
        cards.append({
            "name": name,
            "slug": d.name,
            "template": profile.get("template", ""),
            "background": profile.get("background", ""),
            "created_at": profile.get("created_at", 0),
            "fragment": fragment,
            "edge": edge,
            "goal_count": goal_count,
        })
    return cards


@app.delete("/api/saves/{name}")
def delete_save(name: str):
    """删除角色卡及其 npc_db/{name}/ 全部数据。若 NPC 在内存中也卸载。"""
    d = _npc_dir(name)
    if not d.exists():
        raise HTTPException(status_code=404, detail=f"存档「{name}」不存在")
    # 护栏：必须在 db_root 之下
    try:
        d.resolve().relative_to(_saves_root().resolve())
    except ValueError:
        raise HTTPException(status_code=400, detail="拒绝删除 db_root 之外的目录")
    e = _NPCS.pop(name, None)
    if e is not None:
        e.close()
    shutil.rmtree(d, ignore_errors=True)
    return {"ok": True, "name": name}


@app.get("/api/saves/{name}/export")
def export_save(name: str):
    """导出为 zip（含 profile.json + chroma/ + graph.db）。"""
    d = _npc_dir(name)
    if not d.exists():
        raise HTTPException(status_code=404, detail=f"存档「{name}」不存在")
    # 流式打包到内存
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in d.rglob("*"):
            if f.is_file():
                zf.write(f, f.relative_to(d))
    buf.seek(0)
    fname = f"{_safe_chroma_name(name)}.zip"
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@app.post("/api/saves/import")
async def import_save(file: UploadFile = File(...)):
    """导入 zip 角色卡。zip 内顶层即 NPC 目录内容（profile.json 在根）。"""
    data = await file.read()
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="不是合法 zip 文件")
    # 读 profile.json 确定名字
    profile_entry = next((n for n in zf.namelist()
                          if n.endswith("profile.json")), None)
    if not profile_entry:
        raise HTTPException(status_code=400, detail="zip 内未找到 profile.json")
    profile = json.loads(zf.read(profile_entry))
    name = profile.get("name", "")
    if not name:
        raise HTTPException(status_code=400, detail="profile.json 缺少 name")
    target = _npc_dir(name)
    # 护栏
    try:
        target.resolve().relative_to(_saves_root().resolve())
    except ValueError:
        raise HTTPException(status_code=400, detail="目标目录在 db_root 之外")
    # 若已存在同名，先卸载内存实例并清空目录
    e = _NPCS.pop(name, None)
    if e is not None:
        e.close()
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True, exist_ok=True)
    # 解压：zip 内路径可能带前缀目录，统一拍平到 target
    prefix = ""
    names = [n for n in zf.namelist() if not n.endswith("/")]
    # 若所有文件共享一个顶层目录前缀，剥掉它
    if names:
        first_parts = names[0].split("/")
        common = first_parts[0] if all(n.startswith(first_parts[0] + "/") or n == first_parts[0]
                                       for n in names) else ""
        prefix = (common + "/") if common else ""
    for n in names:
        rel = n[len(prefix):] if prefix and n.startswith(prefix) else n
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(zf.read(n))
    return {"ok": True, "name": name,
            "template": profile.get("template", ""),
            "background": profile.get("background", "")}


# ══════════════════════════════════════════════════════════════
# 生产环境：挂载 React 构建产物（SPA）
# ══════════════════════════════════════════════════════════════

_WEB_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if _WEB_DIST.exists():
    from fastapi.staticfiles import StaticFiles

    app.mount("/", StaticFiles(directory=str(_WEB_DIST), html=True), name="web")
