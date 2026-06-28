"""
Narrative Field Architecture v3.0
Vector Space → Narrative Graph

新增结构：
  NarrativeEdge    supports | causes | contradicts | generalizes
  NarrativeGraph   SQLite 持久化 + 图算法
  ExperienceArchive 原始经历衰减存储（Memory Reconsolidation 基础）
  abstraction_score 由 generalizes 边入度计算，不由 LLM 赋值

依赖：
  pip install chromadb sentence-transformers openai
"""

import json
import math
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Literal

import chromadb
from openai import OpenAI
from sentence_transformers import SentenceTransformer

# Chroma 集合名只允许 [a-zA-Z0-9._-]，且必须以字母数字开头/结尾。
# 中文名（如"老板娘"）会触发校验错误，这里做一次安全映射。
def _safe_collection_name(raw: str) -> str:
    import hashlib
    import re
    slug = re.sub(r"[^a-zA-Z0-9._-]", "_", raw.lower().strip())
    slug = re.sub(r"^[^a-zA-Z0-9]+|[^a-zA-Z0-9]+$", "", slug)
    if 3 <= len(slug) <= 512:
        return slug
    # 去掉非法字符后过短（例如纯中文），退化为稳定哈希。
    digest = hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]
    return f"npc_{digest}"

# ──────────────────────────────────────────────
# Config
# ──────────────────────────────────────────────

EMBED_MODEL    = "D:/CodeProject/AI/AiNPC/bge-m3"   # 本地路径，避免联网下载
DEEPSEEK_MODEL = "deepseek-v4-pro"
DEEPSEEK_URL   = "https://api.deepseek.com"

RelationType = Literal["supports", "causes", "contradicts", "generalizes"]

# ══════════════════════════════════════════════
# 1. ExperienceArchive
#    原始经历存储，带衰减。不在 Compression 后删除。
#    retention *= 0.95 / day，< 0.05 才清除。
#    支持未来 Memory Reconsolidation。
# ══════════════════════════════════════════════

class ExperienceArchive:

    def __init__(self, db_path: str):
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS experiences (
                id          TEXT PRIMARY KEY,
                content     TEXT NOT NULL,
                retention   REAL DEFAULT 1.0,
                created_at  INTEGER
            )
        """)
        self._conn.commit()

    def add(self, content: str) -> str:
        eid = str(uuid.uuid4())
        self._conn.execute(
            "INSERT INTO experiences VALUES (?, ?, 1.0, ?)",
            (eid, content, int(time.time()))
        )
        self._conn.commit()
        return eid

    def decay(self, days: float = 1.0):
        """每次 sleep() 调用一次，模拟时间流逝"""
        factor = 0.95 ** days
        self._conn.execute("UPDATE experiences SET retention = retention * ?", (factor,))
        self._conn.execute("DELETE FROM experiences WHERE retention < 0.05")
        self._conn.commit()

    def get_fresh(self, min_retention: float = 0.5) -> list[dict]:
        """Compression 使用：返回尚新鲜的原始经历"""
        rows = self._conn.execute(
            "SELECT id, content, retention FROM experiences "
            "WHERE retention >= ? ORDER BY created_at DESC",
            (min_retention,)
        ).fetchall()
        return [{"id": r[0], "content": r[1], "retention": r[2]} for r in rows]

    def get_all(self) -> list[dict]:
        """Reconsolidation 使用：返回全部存活原始经历"""
        rows = self._conn.execute(
            "SELECT id, content, retention FROM experiences ORDER BY created_at DESC"
        ).fetchall()
        return [{"id": r[0], "content": r[1], "retention": r[2]} for r in rows]

    def count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM experiences").fetchone()[0]

# ══════════════════════════════════════════════
# 2. NarrativeGraph
#    Edge 存储 + 图算法层。
#
#    Edge 类型：
#      supports    A 是 B 的支撑证据
#      causes      A 导致 B（因果）
#      contradicts A 与 B 矛盾（实际为无向）
#      generalizes A 被 B 抽象概括（A 更具体，B 更抽象）
#
#    abstraction_score(fid) = sigmoid(generalizes 入度)
#      — 入边越多（被更多碎片"归纳"指向），抽象度越高
#      — 不由 LLM 主观打分，由图结构决定
# ══════════════════════════════════════════════

class NarrativeGraph:

    def __init__(self, db_path: str):
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS edges (
                id               TEXT PRIMARY KEY,
                source_id        TEXT NOT NULL,
                target_id        TEXT NOT NULL,
                relation         TEXT NOT NULL,
                weight           REAL DEFAULT 1.0,
                created_at       INTEGER,
                last_reinforced  INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_src ON edges(source_id);
            CREATE INDEX IF NOT EXISTS idx_tgt ON edges(target_id);
            CREATE INDEX IF NOT EXISTS idx_rel ON edges(relation);
        """)
        self._conn.commit()

    # ── 写入 ────────────────────────────────

    def add_edge(
        self,
        source_id: str,
        target_id: str,
        relation: str,
        weight: float = 1.0,
    ) -> str:
        """
        若同方向同类型边已存在，加权（weight += 0.2，上限 3.0）而非重复创建。
        重复确认 = 信念加强。
        """
        now = int(time.time())
        existing = self._conn.execute(
            "SELECT id, weight FROM edges "
            "WHERE source_id=? AND target_id=? AND relation=?",
            (source_id, target_id, relation)
        ).fetchone()

        if existing:
            new_w = min(existing[1] + 0.2, 3.0)
            self._conn.execute(
                "UPDATE edges SET weight=?, last_reinforced=? WHERE id=?",
                (new_w, now, existing[0])
            )
            self._conn.commit()
            return existing[0]

        eid = str(uuid.uuid4())
        self._conn.execute(
            "INSERT INTO edges VALUES (?, ?, ?, ?, ?, ?, ?)",
            (eid, source_id, target_id, relation, weight, now, now)
        )
        self._conn.commit()
        print(f"  [Edge {relation}] {source_id[:8]} → {target_id[:8]}  w={weight:.2f}")
        return eid

    # ── 查询 ────────────────────────────────

    def outgoing(self, fid: str, relation: str | None = None) -> list[dict]:
        q = "SELECT id, target_id, relation, weight FROM edges WHERE source_id=?"
        args: tuple = (fid,)
        if relation:
            q += " AND relation=?"
            args = (fid, relation)
        rows = self._conn.execute(q, args).fetchall()
        return [{"edge_id": r[0], "fragment_id": r[1], "relation": r[2], "weight": r[3]} for r in rows]

    def incoming(self, fid: str, relation: str | None = None) -> list[dict]:
        q = "SELECT id, source_id, relation, weight FROM edges WHERE target_id=?"
        args: tuple = (fid,)
        if relation:
            q += " AND relation=?"
            args = (fid, relation)
        rows = self._conn.execute(q, args).fetchall()
        return [{"edge_id": r[0], "fragment_id": r[1], "relation": r[2], "weight": r[3]} for r in rows]

    # ── 图算法 ──────────────────────────────

    def abstraction_score(self, fid: str) -> float:
        """
        sigmoid(generalizes 入度 - 2)
        入度=0 → ≈0.12（具体事件）
        入度=2 → ≈0.50（中层叙事）
        入度=4 → ≈0.88（世界观）
        """
        count = self._conn.execute(
            "SELECT COUNT(*) FROM edges WHERE target_id=? AND relation='generalizes'",
            (fid,)
        ).fetchone()[0]
        return round(1 / (1 + math.exp(-(count - 2))), 4)

    def provenance(self, fid: str) -> list[str]:
        """返回通过 generalizes 指向此 Fragment 的全部源 ids（可追溯性）"""
        rows = self._conn.execute(
            "SELECT source_id FROM edges WHERE target_id=? AND relation='generalizes'",
            (fid,)
        ).fetchall()
        return [r[0] for r in rows]

    def traverse_up(self, fid: str, depth: int = 3) -> list[str]:
        """沿 generalizes 边向上遍历 → 找更抽象的信念"""
        visited: set[str] = {fid}
        queue   = [(fid, 0)]
        result  = []
        while queue:
            cur, d = queue.pop(0)
            if d >= depth:
                continue
            for e in self.outgoing(cur, "generalizes"):
                nid = e["fragment_id"]
                if nid not in visited:
                    visited.add(nid)
                    result.append(nid)
                    queue.append((nid, d + 1))
        return result

    def traverse_down(self, fid: str, depth: int = 3) -> list[str]:
        """沿 generalizes 边向下遍历 → 找支撑证据"""
        visited: set[str] = {fid}
        queue   = [(fid, 0)]
        result  = []
        while queue:
            cur, d = queue.pop(0)
            if d >= depth:
                continue
            for e in self.incoming(cur, "generalizes"):
                nid = e["fragment_id"]
                if nid not in visited:
                    visited.add(nid)
                    result.append(nid)
                    queue.append((nid, d + 1))
        return result

    def contradictions(self, fid: str) -> list[str]:
        """返回与此 Fragment 存在 contradicts 边的全部 ids（无向）"""
        out = {e["fragment_id"] for e in self.outgoing(fid, "contradicts")}
        inc = {e["fragment_id"] for e in self.incoming(fid, "contradicts")}
        return list(out | inc)

    def decay_edges(self, factor: float = 0.98):
        """遗忘机制：弱化所有边，删除过弱的边"""
        self._conn.execute("UPDATE edges SET weight = weight * ?", (factor,))
        self._conn.execute("DELETE FROM edges WHERE weight < 0.1")
        self._conn.commit()

    def edge_count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]

    def dump(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT source_id, target_id, relation, weight FROM edges ORDER BY weight DESC"
        ).fetchall()
        return [{"src": r[0][:8], "tgt": r[1][:8], "rel": r[2], "w": round(r[3], 2)} for r in rows]

# ══════════════════════════════════════════════
# 3. NarrativeStore（Chroma 层，已更新）
# ══════════════════════════════════════════════

class NarrativeStore:

    LEVEL_LABELS = {0: "具体事件", 1: "事件总结", 2: "关系认知", 3: "性格认知", 4: "世界观"}

    def __init__(self, name: str, persist_path: str):
        self._chroma  = chromadb.PersistentClient(path=persist_path)
        self._col     = self._chroma.get_or_create_collection(
            name=name, metadata={"hnsw:space": "cosine"}
        )
        print(f"[Store] 加载 {EMBED_MODEL} …")
        import torch
        device = "cuda" if torch.cuda.is_available() else "cpu"
        self._enc = SentenceTransformer(EMBED_MODEL, device=device)
        print(f"[Store] 就绪，Fragment 数：{self._col.count()}")

    def add(
        self,
        content: str,
        abstraction_score: float = 0.12,   # 默认 L0 水平
        importance:        float = 0.5,
        emotional_weight:  float = 0.0,
        confidence:        float = 1.0,
        fragment_type:     str   = "neutral",
    ) -> str:
        fid = str(uuid.uuid4())
        now = int(time.time())
        emb = self._enc.encode(content, normalize_embeddings=True).tolist()
        self._col.add(
            ids        = [fid],
            embeddings = [emb],
            documents  = [content],
            metadatas  = [{
                "abstraction_score": abstraction_score,
                "importance":        importance,
                "emotional_weight":  emotional_weight,
                "confidence":        confidence,
                "fragment_type":     fragment_type,
                "created_at":        now,
                "last_activated":    now,
            }],
        )
        badge = {"contradiction": "⚡", "tension": "〰", "pattern": "◆", "seed": "◇"}.get(fragment_type, "·")
        print(f"  [{badge} abs={abstraction_score:.2f}] {content[:60]}")
        return fid

    def update_abstraction_score(self, fid: str, score: float):
        """Reorganize 后由图结构更新"""
        res = self._col.get(ids=[fid], include=["metadatas"])
        if not res["ids"]:
            return
        meta = dict(res["metadatas"][0])
        meta["abstraction_score"] = score
        self._col.update(ids=[fid], metadatas=[meta])

    def activate(self, query: str, top_k: int = 8) -> list[dict]:
        if self._col.count() == 0:
            return []
        emb = self._enc.encode(query, normalize_embeddings=True).tolist()
        res = self._col.query(
            query_embeddings = [emb],
            n_results        = min(top_k, self._col.count()),
            include          = ["documents", "metadatas", "distances"],
        )
        now       = int(time.time())
        fragments = []
        for i, doc in enumerate(res["documents"][0]):
            fid  = res["ids"][0][i]
            meta = dict(res["metadatas"][0][i])
            rel  = 1.0 - res["distances"][0][i]
            fragments.append({"id": fid, "content": doc, "metadata": meta, "relevance": rel})
            meta["last_activated"] = now
            self._col.update(ids=[fid], metadatas=[meta])
        return sorted(fragments, key=lambda x: x["metadata"]["abstraction_score"])

    def get_by_ids(self, ids: list[str]) -> list[dict]:
        if not ids:
            return []
        res = self._col.get(ids=ids, include=["documents", "metadatas"])
        return [
            {"id": res["ids"][i], "content": res["documents"][i], "metadata": res["metadatas"][i]}
            for i in range(len(res["ids"]))
        ]

    def get_all(self, limit: int = 200) -> list[dict]:
        res = self._col.get(include=["documents", "metadatas"], limit=limit)
        return [
            {"id": res["ids"][i], "content": res["documents"][i], "metadata": res["metadatas"][i]}
            for i in range(len(res["ids"]))
        ]

    def count(self) -> int:
        return self._col.count()

# ══════════════════════════════════════════════
# 4. DeepSeekLLM
# ══════════════════════════════════════════════

class DeepSeekLLM:

    def __init__(self, api_key: str, base_url: str = DEEPSEEK_URL):
        self._c = OpenAI(api_key=api_key, base_url=base_url)

    def chat(self, system: str, user: str, temperature: float = 0.7) -> str:
        r = self._c.chat.completions.create(
            model       = DEEPSEEK_MODEL,
            messages    = [{"role": "system", "content": system},
                           {"role": "user",   "content": user}],
            temperature = temperature,
        )
        return r.choices[0].message.content

    def chat_json(self, system: str, user: str, temperature: float = 0.3) -> dict:
        raw = self.chat(system + "\n只输出纯 JSON，不加 markdown。", user, temperature)
        raw = raw.strip()
        if raw.startswith("```"):
            raw = "\n".join(raw.split("\n")[1:])
            raw = raw[: raw.rfind("```")] if raw.endswith("```") else raw
        return json.loads(raw.strip())

# ══════════════════════════════════════════════
# 5. OnlineLoop（图感知版）
#
#    语义激活 → 图扩展 → 矛盾检测 → 动态 Prompt
# ══════════════════════════════════════════════

class OnlineLoop:

    def __init__(self, store: NarrativeStore, graph: NarrativeGraph, llm: DeepSeekLLM, npc_name: str):
        self.store    = store
        self.graph    = graph
        self.llm      = llm
        self.npc_name = npc_name

    def process(self, scene: str) -> dict:
        # ① 语义激活（向量检索）
        seed = self.store.activate(scene, top_k=6)
        seed_ids = {f["id"] for f in seed}

        # ② 图扩展
        #   - 沿 generalizes 向上找高层信念（personality / worldview）
        #   - 找 contradicts 边检测矛盾
        expanded_ids: set[str] = set()
        conflict_pairs: list[tuple[str, str]] = []   # (激活碎片, 矛盾碎片)

        for f in seed:
            for uid in self.graph.traverse_up(f["id"], depth=2):
                expanded_ids.add(uid)
            for cid in self.graph.contradictions(f["id"]):
                conflict_pairs.append((f["id"], cid))
                expanded_ids.add(cid)

        # ③ 获取扩展碎片
        extra = self.store.get_by_ids(list(expanded_ids - seed_ids))
        all_frags = seed + extra
        conflict_ids = {cid for _, cid in conflict_pairs}

        # ④ 构造上下文（带来源标签）
        ctx: list[str] = []
        for f in seed:
            score = f["metadata"].get("abstraction_score", 0.12)
            ctx.append(f"[语义 | abs={score:.2f}] {f['content']}")
        for f in extra:
            score = f["metadata"].get("abstraction_score", 0.12)
            if f["id"] in conflict_ids:
                ctx.append(f"[⚡矛盾 | abs={score:.2f}] {f['content']}")
            else:
                ctx.append(f"[↑图推导 | abs={score:.2f}] {f['content']}")

        narrative_ctx = "\n".join(ctx) if ctx else "（暂无相关记忆）"

        # ⑤ 张力警告（如有）
        tension_block = ""
        if conflict_pairs:
            lines = []
            for aid, cid in conflict_pairs:
                a_frags = [f for f in seed if f["id"] == aid]
                c_frags = self.store.get_by_ids([cid])
                if a_frags and c_frags:
                    lines.append(f"  {a_frags[0]['content'][:40]}  ⚡  {c_frags[0]['content'][:40]}")
            if lines:
                tension_block = f"""
⚠️ 叙事张力（来自图结构 contradicts 边）：
{"  ".join(lines)}
你的反应必须体现内心撕裂，inner_conflict 不能为空。"""

        system = f"""你是 {self.npc_name}，一个认知由叙事碎片构成的 NPC。
碎片按抽象度排列：abs≈0.12 具体事件 → abs≈0.88 世界观。
「↑图推导」是你当前信念系统中更高层的信念，「⚡矛盾」与已有叙事存在冲突。
{tension_block}
以 JSON 回答：
  attitude       对场景的总体态度
  emotion        当前情绪（1~3词）
  goal           此刻内心目标
  action         具体行动（第三人称）
  dialogue       对玩家说的话（无则空字符串）
  inner_conflict 内心矛盾（无则空字符串）"""

        try:
            response = self.llm.chat_json(system, f"场景：{scene}\n\n叙事碎片：\n{narrative_ctx}", temperature=0.8)
        except Exception as e:
            response = {"error": str(e)}

        return {
            "scene":          scene,
            "seed_count":     len(seed),
            "expanded_count": len(extra),
            "has_conflict":   bool(conflict_pairs),
            "response":       response,
        }

# ══════════════════════════════════════════════
# 6. OfflineLoop（图感知版）
#
#    compress_and_store  → 经历压缩为 Fragment
#    extract_edges       → LLM 提取 Fragment 间的边
#    reorganize          → 全量图扫描，生成高层叙事 + 更新 abstraction_score
#    decay               → 边权衰减 + 原始经历衰减
# ══════════════════════════════════════════════

class OfflineLoop:

    def __init__(self, store: NarrativeStore, graph: NarrativeGraph,
                 archive: ExperienceArchive, llm: DeepSeekLLM):
        self.store   = store
        self.graph   = graph
        self.archive = archive
        self.llm     = llm
        self._buffer: list[str] = []

    def log(self, experience: str):
        self._buffer.append(experience)
        self.archive.add(experience)

    # ── Compression ─────────────────────────

    def compress_and_store(self) -> list[dict]:
        """压缩缓冲区经历 → Fragment。原始经历保留在 Archive，不删除。"""
        if not self._buffer:
            return []

        raw = "\n".join(self._buffer)
        system = """叙事压缩器。将原始经历压缩为叙事碎片。
删除：天气、场景装饰、无关细节。
保留：人物、背景、因果、结果、情感节点。
输出 JSON：
{"fragments": [{"content": "...", "importance": 0~1, "emotional_weight": -1~1}]}"""

        new_frags: list[dict] = []
        try:
            data = self.llm.chat_json(system, f"原始经历：\n{raw}")
            for f in data.get("fragments", []):
                fid = self.store.add(
                    content          = f["content"],
                    abstraction_score= 0.12,   # 新经历默认最具体，后续由图更新
                    importance       = f.get("importance", 0.5),
                    emotional_weight = f.get("emotional_weight", 0.0),
                    fragment_type    = "neutral",
                )
                new_frags.append({"id": fid, "content": f["content"]})
        except Exception as e:
            print(f"[Compress] 异常：{e}，fallback")
            for exp in self._buffer:
                fid = self.store.add(exp, abstraction_score=0.12)
                new_frags.append({"id": fid, "content": exp})

        self._buffer.clear()
        return new_frags

    # ── Edge Extraction ──────────────────────

    def extract_edges(self, new_frags: list[dict], context_k: int = 4) -> int:
        """
        对每个新 Fragment，检索 context_k 个语义相近的已有 Fragment，
        让 LLM 判断关系类型，建立 Edge。
        批量处理以控制 API 调用次数。
        """
        if not new_frags:
            return 0

        total = 0
        for nf in new_frags:
            candidates = self.store.activate(nf["content"], top_k=context_k + 1)
            candidates = [c for c in candidates if c["id"] != nf["id"]][:context_k]
            if not candidates:
                continue

            cand_text = "\n".join(
                f"[{i}|{c['id'][:8]}] {c['content']}"
                for i, c in enumerate(candidates)
            )

            system = """分析目标碎片与候选碎片的叙事关系。

关系类型：
  supports    候选是目标的支撑证据（候选→目标）
  causes      候选直接导致目标（候选→目标）
  contradicts 候选与目标矛盾（无向）
  generalizes 目标是候选的抽象概括（候选→目标，候选更具体）
  none        无显著关系

规则：
  confidence < 0.65 不输出
  generalizes 表示"候选是更具体的事件，目标是它的抽象"

输出 JSON：
{"edges": [{"idx": 0, "relation": "supports", "confidence": 0.8}]}
无显著关系则 edges 为空数组。"""

            try:
                data = self.llm.chat_json(
                    system,
                    f"目标碎片：{nf['content']}\n\n候选碎片：\n{cand_text}",
                    temperature=0.2,
                )
                for e in data.get("edges", []):
                    idx = e.get("idx")
                    if idx is None or idx >= len(candidates):
                        continue
                    cid = candidates[idx]["id"]
                    rel = e["relation"]
                    if rel == "none":
                        continue
                    # generalizes: 候选（具体）→ 目标（抽象）
                    # 其他：候选 → 目标
                    self.graph.add_edge(cid, nf["id"], rel, weight=e.get("confidence", 0.7))
                    total += 1
            except Exception as ex:
                print(f"[EdgeExtract] {nf['id'][:8]} 异常：{ex}")

        return total

    # ── Reorganize ───────────────────────────

    def reorganize(self) -> int:
        """
        全量扫描（L0~L4），分批让 LLM 识别 Fragment 间的关系。
        生成 pattern / contradiction / tension 叙事（作为竞争者并存）。
        最后更新所有 Fragment 的 abstraction_score。
        """
        all_frags = self.store.get_all(limit=120)
        if len(all_frags) < 3:
            return 0

        # ① 批量边提取（每批 6 条，跨全量）
        batch_size = 6
        new_edge_count = 0
        for i in range(0, len(all_frags), batch_size):
            batch = all_frags[i:i + batch_size]
            if len(batch) < 2:
                continue

            frag_text = "\n".join(
                f"[{j}|{f['id'][:8]}|abs={f['metadata'].get('abstraction_score', 0):.2f}] {f['content']}"
                for j, f in enumerate(batch)
            )

            system = """分析叙事碎片之间的关系，提取有意义的边。

关系类型（同上次定义）：
  supports    i 支持 j（i 是 j 的证据）
  causes      i 导致 j
  contradicts i 与 j 矛盾（可写两个方向或只写一次）
  generalizes i 是 j 的抽象概括的基础（i 更具体，j 更抽象）

规则：
  confidence < 0.65 不输出
  优先识别 generalizes（这是 abstraction_score 的来源）
  注意高 abs 碎片通常是低 abs 碎片的归纳

输出 JSON：
{"edges": [{"from": 0, "to": 1, "relation": "generalizes", "confidence": 0.85}]}"""

            try:
                data = self.llm.chat_json(system, f"碎片：\n{frag_text}", temperature=0.2)
                for e in data.get("edges", []):
                    fi, ti = e.get("from"), e.get("to")
                    if fi is None or ti is None or fi >= len(batch) or ti >= len(batch):
                        continue
                    self.graph.add_edge(
                        batch[fi]["id"], batch[ti]["id"],
                        e["relation"], weight=e.get("confidence", 0.7)
                    )
                    new_edge_count += 1
            except Exception as ex:
                print(f"[Reorganize/Batch] 异常：{ex}")

        # ② 高层叙事生成（强模式 → pattern，冲突 → contradiction/tension）
        text_for_llm = "\n".join(
            f"[{f['id'][:8]}|abs={f['metadata'].get('abstraction_score', 0):.2f}|"
            f"type={f['metadata'].get('fragment_type','?')}] {f['content']}"
            for f in all_frags
        )

        system2 = """你是叙事重组器，扫描全量碎片（含已有高层信念）。

生成两类新叙事：

【pattern】至少 3 条低层碎片共同支撑 → 归纳为更高层叙事
【contradiction】低层事实与已有高层信念冲突 → 生成反驳叙事（需说明挑战的是哪条信念）
【tension】证据指向不明确的矛盾张力

规则：
  新叙事以竞争者身份并存，不覆盖旧叙事
  必须有 ≥3 条碎片支撑才生成 pattern
  必须有 ≥2 条低层碎片冲突才生成 contradiction

输出 JSON：
{
  "new_fragments": [
    {"content": "...", "fragment_type": "pattern|contradiction|tension",
     "importance": 0~1, "confidence": 0~1}
  ]
}"""

        new_frag_count = 0
        try:
            data2 = self.llm.chat_json(system2, f"全量碎片：\n{text_for_llm}", temperature=0.3)
            for f in data2.get("new_fragments", []):
                ftype = f.get("fragment_type", "pattern")
                fid = self.store.add(
                    content          = f["content"],
                    abstraction_score= 0.5,   # 初始中层，后续由图更新
                    importance       = f.get("importance", 0.7),
                    confidence       = f.get("confidence", 0.8),
                    fragment_type    = ftype,
                )
                new_frag_count += 1
        except Exception as ex:
            print(f"[Reorganize/Gen] 异常：{ex}")

        # ③ 更新全部 Fragment 的 abstraction_score
        all_updated = self.store.get_all(limit=200)
        for f in all_updated:
            score = self.graph.abstraction_score(f["id"])
            if abs(score - f["metadata"].get("abstraction_score", 0)) > 0.01:
                self.store.update_abstraction_score(f["id"], score)

        return new_edge_count + new_frag_count

    # ── Decay ────────────────────────────────

    def decay(self, days: float = 1.0):
        """模拟时间流逝：边权衰减 + 原始经历衰减"""
        self.graph.decay_edges(factor=0.98 ** days)
        self.archive.decay(days=days)

# ══════════════════════════════════════════════
# 7. NarrativeFieldAgent（完整入口）
# ══════════════════════════════════════════════

class NarrativeFieldAgent:

    def __init__(self, npc_name: str, api_key: str,
                 base_url: str = DEEPSEEK_URL, db_path: str = "./ng_db"):
        Path(db_path).mkdir(exist_ok=True)

        chroma_path = f"{db_path}/chroma"
        sqlite_path = f"{db_path}/graph.db"

        store   = NarrativeStore(_safe_collection_name(npc_name), chroma_path)
        graph   = NarrativeGraph(sqlite_path)
        archive = ExperienceArchive(sqlite_path)
        llm     = DeepSeekLLM(api_key=api_key, base_url=base_url)

        self.store    = store
        self.graph    = graph
        self.archive  = archive
        self.online   = OnlineLoop(store, graph, llm, npc_name)
        self.offline  = OfflineLoop(store, graph, archive, llm)
        self.npc_name = npc_name

    def seed(self, content: str, abstraction_score: float = 0.12,
             importance: float = 0.7, emotional_weight: float = 0.0) -> str:
        return self.store.add(
            content, abstraction_score, importance, emotional_weight, fragment_type="seed"
        )

    def seed_edge(self, src_id: str, tgt_id: str, relation: str, weight: float = 1.0):
        """手动注入初始 Edge（用于设定确定的背景关系）"""
        self.graph.add_edge(src_id, tgt_id, relation, weight)

    def perceive(self, scene: str) -> dict:
        result = self.online.process(scene)
        self.offline.log(f"场景：{scene}")
        return result

    def sleep(self, days: float = 1.0):
        print(f"\n[{self.npc_name}] ── Offline Loop ──")
        new_frags = self.offline.compress_and_store()
        print(f"  Compression  : {len(new_frags)} Fragment")
        n_edges   = self.offline.extract_edges(new_frags)
        print(f"  EdgeExtract  : {n_edges} Edge")
        n_reorg   = self.offline.reorganize()
        print(f"  Reorganize   : {n_reorg} 新增（Edge + Fragment）")
        self.offline.decay(days=days)
        print(f"  Store: {self.store.count()} Fragment | Graph: {self.graph.edge_count()} Edge")
        print(f"  Archive: {self.archive.count()} 原始经历\n")

    def dump(self):
        print(f"\n{'═'*60}")
        print(f"  {self.npc_name} — Narrative Graph")
        print(f"{'═'*60}")

        frags = self.store.get_all()
        frags.sort(key=lambda x: x["metadata"].get("abstraction_score", 0))
        BADGES = {"seed": "◇", "pattern": "◆", "contradiction": "⚡", "tension": "〰", "neutral": "·"}
        for f in frags:
            score = f["metadata"].get("abstraction_score", 0)
            ftype = f["metadata"].get("fragment_type", "neutral")
            badge = BADGES.get(ftype, "·")
            prov  = self.graph.provenance(f["id"])
            prov_str = f"  ← {len(prov)} 源" if prov else ""
            print(f"  {badge} [{f['id'][:8]} abs={score:.2f}] {f['content'][:55]}{prov_str}")

        print(f"\n  ── Edges ({self.graph.edge_count()}) ──")
        for e in self.graph.dump()[:15]:
            print(f"  {e['src']} --[{e['rel']}]--> {e['tgt']}  w={e['w']}")
        print(f"{'═'*60}\n")

# ══════════════════════════════════════════════
# Demo
# ══════════════════════════════════════════════

if __name__ == "__main__":
    import os
    import shutil

    API_KEY = os.getenv("DEEPSEEK_API_KEY", "sk-YOUR_DEEPSEEK_API_KEY")

    # 每次 demo 重置（生产中去掉）
    shutil.rmtree("./demo_ng_db", ignore_errors=True)

    npc = NarrativeFieldAgent("老板娘", API_KEY, db_path="./demo_ng_db")

    # ① 注入背景 Fragment 并手动建初始 Edge
    print("\n── 注入背景 ──")
    f1 = npc.seed("玩家在暴风雪中救了我女儿",        abstraction_score=0.12, importance=0.95, emotional_weight=0.9)
    f2 = npc.seed("玩家借给我100金币渡过难关",        abstraction_score=0.12, importance=0.85, emotional_weight=0.7)
    f3 = npc.seed("玩家总是在我最困难时出现",         abstraction_score=0.25, importance=0.8,  emotional_weight=0.6)
    f4 = npc.seed("我信任这个玩家",                   abstraction_score=0.73, importance=0.9,  emotional_weight=0.8)

    # 手动建初始因果链（救女儿 / 借钱 → 总在困难时出现 → 我信任）
    npc.seed_edge(f1, f3, "supports",    weight=0.9)
    npc.seed_edge(f2, f3, "supports",    weight=0.85)
    npc.seed_edge(f3, f4, "generalizes", weight=0.9)
    npc.seed_edge(f1, f4, "generalizes", weight=0.8)

    # ② 第一次感知（信任期）
    print("\n── 场景 A（信任期）──")
    rA = npc.perceive("玩家走进酒馆，坐在角落里")
    print(json.dumps(rA["response"], ensure_ascii=False, indent=2))

    # ③ 第一次 sleep
    npc.sleep()

    # ④ 注入背刺经历（直接写入 archive + store，模拟新事件）
    print("\n── 注入背刺经历 ──")
    b1 = npc.store.add("玩家出卖了我女儿的藏身之处",     abstraction_score=0.12, importance=0.95, emotional_weight=-0.95)
    b2 = npc.store.add("玩家拒绝还钱并威胁举报我",       abstraction_score=0.12, importance=0.9,  emotional_weight=-0.85)
    b3 = npc.store.add("玩家当众羞辱了我",               abstraction_score=0.12, importance=0.8,  emotional_weight=-0.8)
    # 手动建矛盾边：背刺事件 → contradicts → 信任叙事
    npc.seed_edge(b1, f4, "contradicts", weight=0.95)
    npc.seed_edge(b2, f4, "contradicts", weight=0.9)

    # ⑤ 第二次 sleep（Reorganize 会发现矛盾）
    npc.sleep()

    # ⑥ 第二次感知（矛盾期，has_conflict 应为 True）
    print("\n── 场景 B（矛盾期）──")
    rB = npc.perceive("玩家推开酒馆大门，像往常一样走向吧台")
    print(f"has_conflict: {rB['has_conflict']}")
    print(json.dumps(rB["response"], ensure_ascii=False, indent=2))

    # ⑦ 打印 Narrative Graph 全貌
    npc.dump()