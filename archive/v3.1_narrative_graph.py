"""
Narrative Field Architecture v3.1
Vector Space → Narrative Graph

v3.1 修复：
  Pattern 冻结     只有 neutral/seed 类型的碎片可作为 pattern 归纳源
                   防止 pattern→pattern 的无限递归膨胀
  DAG 层高         abstraction_score 改为拓扑层高归一化
                   替代 sigmoid(in-degree)，语义更准确
  Graph Locality   reorganize 只处理上次以来的新 Fragment + 语义邻居
                   从 O(n) 全量扫描降为增量处理
  置信度阈值       边提取门限从 0.65 提升到 0.80，减少幻觉边
  方向校验         generalizes 强制 abs 低→高，双重保护（prompt + 代码）
  新叙事建边       reorganize 生成新叙事后立即 extract_edges（Bug 1 修复）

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

# ──────────────────────────────────────────────
# 工具函数
# ──────────────────────────────────────────────

def _safe_collection_name(raw: str) -> str:
    """Chroma 集合名只允许 [a-zA-Z0-9._-]，中文名做安全映射"""
    import hashlib, re
    slug = re.sub(r"[^a-zA-Z0-9._-]", "_", raw.lower().strip())
    slug = re.sub(r"^[^a-zA-Z0-9]+|[^a-zA-Z0-9]+$", "", slug)
    if 3 <= len(slug) <= 512:
        return slug
    digest = hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]
    return f"npc_{digest}"

# ──────────────────────────────────────────────
# Config（按本地环境修改这里）
# ──────────────────────────────────────────────

EMBED_MODEL    = "D:/CodeProject/AI/AiNPC/bge-m3"   # 本地 bge-m3 路径
DEEPSEEK_MODEL = "deepseek-v4-pro"
DEEPSEEK_URL   = "https://api.deepseek.com"

RelationType = Literal["supports", "causes", "contradicts", "generalizes"]

# 边置信度阈值（低于此值的边不建立）
CONFIDENCE_THRESHOLD = 0.80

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
        factor = 0.95 ** days
        self._conn.execute("UPDATE experiences SET retention = retention * ?", (factor,))
        self._conn.execute("DELETE FROM experiences WHERE retention < 0.05")
        self._conn.commit()

    def get_fresh(self, min_retention: float = 0.5) -> list[dict]:
        rows = self._conn.execute(
            "SELECT id, content, retention FROM experiences "
            "WHERE retention >= ? ORDER BY created_at DESC",
            (min_retention,)
        ).fetchall()
        return [{"id": r[0], "content": r[1], "retention": r[2]} for r in rows]

    def get_all(self) -> list[dict]:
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
#      contradicts A 与 B 矛盾（无向）
#      generalizes A → B（A 更具体，B 更抽象）
#
#    abstraction_score = DAG 拓扑层高归一化
#      level(root) = 0，level(node) = max(parent_levels) + 1
#      score = level / max_level（0~1）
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

    def add_edge(self, source_id: str, target_id: str, relation: str, weight: float = 1.0) -> str:
        """若同方向同类型边已存在，加权（weight += 0.2，上限 3.0）"""
        now = int(time.time())
        existing = self._conn.execute(
            "SELECT id, weight FROM edges WHERE source_id=? AND target_id=? AND relation=?",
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
        q, args = "SELECT id, target_id, relation, weight FROM edges WHERE source_id=?", (fid,)
        if relation:
            q += " AND relation=?"; args = (fid, relation)
        rows = self._conn.execute(q, args).fetchall()
        return [{"edge_id": r[0], "fragment_id": r[1], "relation": r[2], "weight": r[3]} for r in rows]

    def incoming(self, fid: str, relation: str | None = None) -> list[dict]:
        q, args = "SELECT id, source_id, relation, weight FROM edges WHERE target_id=?", (fid,)
        if relation:
            q += " AND relation=?"; args = (fid, relation)
        rows = self._conn.execute(q, args).fetchall()
        return [{"edge_id": r[0], "fragment_id": r[1], "relation": r[2], "weight": r[3]} for r in rows]

    # ── 图算法 ──────────────────────────────

    def compute_all_abstraction_scores(self) -> dict[str, float]:
        """
        DAG 拓扑层高归一化（替代 sigmoid in-degree）。

        generalizes 边方向：concrete(source) → abstract(target)
        level(node) = max(level(parent) for parent in incoming_generalizes) + 1
        level(root) = 0（没有 incoming generalizes 的节点）

        score = level / max_level，归一化到 0~1。

        处理环：迭代收敛，最多 n+1 轮，环内节点取能收敛的最大值。
        """
        rows = self._conn.execute(
            "SELECT source_id, target_id FROM edges WHERE relation='generalizes'"
        ).fetchall()

        if not rows:
            return {}

        # parents[tgt] = [src, ...]（incoming generalizes）
        parents: dict[str, list[str]] = {}
        all_nodes: set[str] = set()
        for src, tgt in rows:
            all_nodes.add(src)
            all_nodes.add(tgt)
            parents.setdefault(tgt, []).append(src)

        level: dict[str, int] = {n: 0 for n in all_nodes}

        # 迭代直到收敛（处理环）
        for _ in range(len(all_nodes) + 1):
            changed = False
            for node, ps in parents.items():
                new_lvl = max(level.get(p, 0) for p in ps) + 1
                if level.get(node, 0) != new_lvl:
                    level[node] = new_lvl
                    changed = True
            if not changed:
                break

        max_lvl = max(level.values()) if level else 0
        if max_lvl == 0:
            return {fid: 0.0 for fid in level}
        return {fid: round(lvl / max_lvl, 4) for fid, lvl in level.items()}

    def provenance(self, fid: str) -> list[str]:
        """通过 generalizes 指向此 Fragment 的全部源 ids"""
        rows = self._conn.execute(
            "SELECT source_id FROM edges WHERE target_id=? AND relation='generalizes'", (fid,)
        ).fetchall()
        return [r[0] for r in rows]

    def traverse_up(self, fid: str, depth: int = 3) -> list[str]:
        """沿 generalizes 向上遍历 → 更抽象的信念"""
        visited: set[str] = {fid}
        queue, result = [(fid, 0)], []
        while queue:
            cur, d = queue.pop(0)
            if d >= depth: continue
            for e in self.outgoing(cur, "generalizes"):
                if e["fragment_id"] not in visited:
                    visited.add(e["fragment_id"])
                    result.append(e["fragment_id"])
                    queue.append((e["fragment_id"], d + 1))
        return result

    def traverse_down(self, fid: str, depth: int = 3) -> list[str]:
        """沿 generalizes 向下遍历 → 支撑证据"""
        visited: set[str] = {fid}
        queue, result = [(fid, 0)], []
        while queue:
            cur, d = queue.pop(0)
            if d >= depth: continue
            for e in self.incoming(cur, "generalizes"):
                if e["fragment_id"] not in visited:
                    visited.add(e["fragment_id"])
                    result.append(e["fragment_id"])
                    queue.append((e["fragment_id"], d + 1))
        return result

    def contradictions(self, fid: str) -> list[str]:
        """与此 Fragment 存在 contradicts 边的全部 ids（无向）"""
        out = {e["fragment_id"] for e in self.outgoing(fid, "contradicts")}
        inc = {e["fragment_id"] for e in self.incoming(fid, "contradicts")}
        return list(out | inc)

    def decay_edges(self, factor: float = 0.98):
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
# 3. NarrativeStore（Chroma 层）
# ══════════════════════════════════════════════

class NarrativeStore:

    def __init__(self, name: str, persist_path: str):
        self._chroma = chromadb.PersistentClient(path=persist_path)
        self._col    = self._chroma.get_or_create_collection(
            name=name, metadata={"hnsw:space": "cosine"}
        )
        print(f"[Store] 加载 {EMBED_MODEL} …")
        import torch
        device = "cuda" if torch.cuda.is_available() else "cpu"
        self._enc = SentenceTransformer(EMBED_MODEL, device=device)
        print(f"[Store] 就绪 | device={device} | Fragment={self._col.count()}")

    def add(
        self,
        content:           str,
        abstraction_score: float = 0.0,
        importance:        float = 0.5,
        emotional_weight:  float = 0.0,
        confidence:        float = 1.0,
        fragment_type:     str   = "neutral",
    ) -> str:
        fid = str(uuid.uuid4())
        now = int(time.time())
        emb = self._enc.encode(content, normalize_embeddings=True).tolist()
        self._col.add(
            ids=[fid], embeddings=[emb], documents=[content],
            metadatas=[{
                "abstraction_score": abstraction_score,
                "importance":        importance,
                "emotional_weight":  emotional_weight,
                "confidence":        confidence,
                "fragment_type":     fragment_type,
                "created_at":        now,
                "last_activated":    now,
            }],
        )
        BADGE = {"contradiction": "⚡", "tension": "〰", "pattern": "◆", "seed": "◇"}
        print(f"  [{BADGE.get(fragment_type,'·')} abs={abstraction_score:.2f}] {content[:60]}")
        return fid

    def update_abstraction_score(self, fid: str, score: float):
        res = self._col.get(ids=[fid], include=["metadatas"])
        if not res["ids"]: return
        meta = dict(res["metadatas"][0])
        meta["abstraction_score"] = score
        self._col.update(ids=[fid], metadatas=[meta])

    def activate(self, query: str, top_k: int = 8) -> list[dict]:
        if self._col.count() == 0: return []
        emb = self._enc.encode(query, normalize_embeddings=True).tolist()
        res = self._col.query(
            query_embeddings=[emb],
            n_results=min(top_k, self._col.count()),
            include=["documents", "metadatas", "distances"],
        )
        now, fragments = int(time.time()), []
        for i, doc in enumerate(res["documents"][0]):
            fid  = res["ids"][0][i]
            meta = dict(res["metadatas"][0][i])
            fragments.append({"id": fid, "content": doc, "metadata": meta,
                               "relevance": 1.0 - res["distances"][0][i]})
            meta["last_activated"] = now
            self._col.update(ids=[fid], metadatas=[meta])
        return sorted(fragments, key=lambda x: x["metadata"]["abstraction_score"])

    def get_by_ids(self, ids: list[str]) -> list[dict]:
        if not ids: return []
        res = self._col.get(ids=ids, include=["documents", "metadatas"])
        return [{"id": res["ids"][i], "content": res["documents"][i], "metadata": res["metadatas"][i]}
                for i in range(len(res["ids"]))]

    def get_since(self, timestamp: int, limit: int = 60) -> list[dict]:
        """返回 created_at >= timestamp 的 Fragment（Graph Locality 用）"""
        res = self._col.get(
            where={"created_at": {"$gte": timestamp}},
            include=["documents", "metadatas"],
            limit=limit,
        )
        return [{"id": res["ids"][i], "content": res["documents"][i], "metadata": res["metadatas"][i]}
                for i in range(len(res["ids"]))]

    def get_by_type(self, types: list[str], limit: int = 40) -> list[dict]:
        """按 fragment_type 过滤"""
        res = self._col.get(
            where={"fragment_type": {"$in": types}},
            include=["documents", "metadatas"],
            limit=limit,
        )
        return [{"id": res["ids"][i], "content": res["documents"][i], "metadata": res["metadatas"][i]}
                for i in range(len(res["ids"]))]

    def get_all(self, limit: int = 200) -> list[dict]:
        res = self._col.get(include=["documents", "metadatas"], limit=limit)
        return [{"id": res["ids"][i], "content": res["documents"][i], "metadata": res["metadatas"][i]}
                for i in range(len(res["ids"]))]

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
            model=DEEPSEEK_MODEL,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            temperature=temperature,
        )
        return r.choices[0].message.content

    def chat_json(self, system: str, user: str, temperature: float = 0.3) -> dict:
        raw = self.chat(system + "\n只输出纯 JSON，不加 markdown。", user, temperature).strip()
        if raw.startswith("```"):
            raw = "\n".join(raw.split("\n")[1:])
            raw = raw[:raw.rfind("```")] if raw.endswith("```") else raw
        return json.loads(raw.strip())


# ══════════════════════════════════════════════
# 5. OnlineLoop
#    语义激活 → 图扩展 → 矛盾检测 → 动态 Prompt
# ══════════════════════════════════════════════

class OnlineLoop:

    def __init__(self, store: NarrativeStore, graph: NarrativeGraph, llm: DeepSeekLLM, npc_name: str):
        self.store    = store
        self.graph    = graph
        self.llm      = llm
        self.npc_name = npc_name

    def process(self, scene: str) -> dict:
        # ① 语义激活
        seed     = self.store.activate(scene, top_k=6)
        seed_ids = {f["id"] for f in seed}

        # ② 图扩展：沿 generalizes 向上 + 检测 contradicts
        expanded_ids:   set[str]              = set()
        conflict_pairs: list[tuple[str, str]] = []

        for f in seed:
            for uid in self.graph.traverse_up(f["id"], depth=2):
                expanded_ids.add(uid)
            for cid in self.graph.contradictions(f["id"]):
                conflict_pairs.append((f["id"], cid))
                expanded_ids.add(cid)

        # ③ 获取扩展碎片
        extra        = self.store.get_by_ids(list(expanded_ids - seed_ids))
        conflict_ids = {cid for _, cid in conflict_pairs}

        # ④ 构造上下文
        ctx = []
        for f in seed:
            ctx.append(f"[语义|abs={f['metadata'].get('abstraction_score',0):.2f}] {f['content']}")
        for f in extra:
            label = "⚡矛盾" if f["id"] in conflict_ids else "↑图推导"
            ctx.append(f"[{label}|abs={f['metadata'].get('abstraction_score',0):.2f}] {f['content']}")

        narrative_ctx = "\n".join(ctx) if ctx else "（暂无相关记忆）"

        # ⑤ 张力警告
        tension_block = ""
        if conflict_pairs:
            lines = []
            for aid, cid in conflict_pairs:
                af = next((f for f in seed if f["id"] == aid), None)
                cf = self.store.get_by_ids([cid])
                if af and cf:
                    lines.append(f"  {af['content'][:40]}  ⚡  {cf[0]['content'][:40]}")
            if lines:
                tension_block = (
                    f"\n⚠️ 叙事张力（图结构 contradicts 边）：\n{'  '.join(lines)}\n"
                    "你的反应必须体现内心撕裂，inner_conflict 不能为空。"
                )

        system = (
            f"你是 {self.npc_name}，一个认知由叙事碎片构成的 NPC。\n"
            f"abs 越低越具体（事件），越高越抽象（信念/世界观）。\n"
            f"「↑图推导」是更高层信念，「⚡矛盾」与已有叙事冲突。\n"
            f"{tension_block}\n"
            "以 JSON 回答（attitude/emotion/goal/action/dialogue/inner_conflict）："
        )

        try:
            response = self.llm.chat_json(
                system, f"场景：{scene}\n\n叙事碎片：\n{narrative_ctx}", temperature=0.8
            )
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
# 6. OfflineLoop
#    compress_and_store → 经历压缩为 Fragment
#    extract_edges      → LLM 提取边（置信度 ≥ 0.80，方向校验）
#    reorganize         → 增量处理 + Pattern冻结 + DAG分数更新
#    decay              → 边权 + 原始经历衰减
# ══════════════════════════════════════════════

class OfflineLoop:

    def __init__(self, store: NarrativeStore, graph: NarrativeGraph,
                 archive: ExperienceArchive, llm: DeepSeekLLM):
        self.store   = store
        self.graph   = graph
        self.archive = archive
        self.llm     = llm
        self._buffer:           list[str] = []
        self._last_reorganize:  int       = 0   # unix timestamp，Graph Locality 用

    def log(self, experience: str):
        self._buffer.append(experience)
        self.archive.add(experience)

    # ── Compression ─────────────────────────

    def compress_and_store(self) -> list[dict]:
        """压缩缓冲区经历 → Fragment。原始经历保留在 Archive。"""
        if not self._buffer:
            return []

        raw    = "\n".join(self._buffer)
        system = (
            "叙事压缩器。将原始经历压缩为叙事碎片。\n"
            "删除：天气、场景装饰、无关细节。\n"
            "保留：人物、背景、因果、结果、情感节点。\n"
            '输出 JSON：{"fragments": [{"content": "...", "importance": 0~1, "emotional_weight": -1~1}]}'
        )
        new_frags: list[dict] = []
        try:
            data = self.llm.chat_json(system, f"原始经历：\n{raw}")
            for f in data.get("fragments", []):
                fid = self.store.add(
                    content=f["content"], abstraction_score=0.0,
                    importance=f.get("importance", 0.5),
                    emotional_weight=f.get("emotional_weight", 0.0),
                    fragment_type="neutral",
                )
                new_frags.append({"id": fid, "content": f["content"]})
        except Exception as e:
            print(f"[Compress] 异常：{e}，fallback")
            for exp in self._buffer:
                fid = self.store.add(exp, abstraction_score=0.0)
                new_frags.append({"id": fid, "content": exp})

        self._buffer.clear()
        return new_frags

    # ── Edge Extraction ──────────────────────

    def extract_edges(self, new_frags: list[dict], context_k: int = 4) -> int:
        """
        对每个新 Fragment，检索 context_k 个语义相近的已有 Fragment，
        LLM 判断关系类型并建立 Edge。

        置信度阈值：0.80（减少幻觉边）
        generalizes 方向校验：abs 低 → abs 高（prompt + 代码双重保护）
        """
        if not new_frags:
            return 0

        total = 0
        for nf in new_frags:
            nf_abs    = nf.get("abstraction_score", 0.0)
            candidates = self.store.activate(nf["content"], top_k=context_k + 1)
            candidates = [c for c in candidates if c["id"] != nf["id"]][:context_k]
            if not candidates:
                continue

            cand_text = "\n".join(
                f"[{i}|{c['id'][:8]}|abs={c['metadata'].get('abstraction_score',0):.2f}] {c['content']}"
                for i, c in enumerate(candidates)
            )

            system = (
                "分析目标碎片与候选碎片的叙事关系。\n\n"
                "关系类型：\n"
                "  supports    候选是目标的支撑证据\n"
                "  causes      候选直接导致目标\n"
                "  contradicts 候选与目标矛盾（无向）\n"
                "  generalizes 某一方是另一方的抽象概括（abs 低→具体，abs 高→抽象）\n"
                "  none        无显著关系\n\n"
                f"规则：\n"
                f"  confidence < {CONFIDENCE_THRESHOLD} 不输出（严格过滤，不确定就填 none）\n"
                "  generalizes 方向：direction 字段\n"
                "    cand_to_target 候选→目标（候选 abs 更低，是具体事件）\n"
                "    target_to_cand 目标→候选（目标 abs 更低，候选是抽象信念）\n\n"
                '输出 JSON：{"edges": [{"idx": 0, "relation": "supports", '
                '"confidence": 0.85, "direction": "cand_to_target"}]}\n'
                "无显著关系则 edges 为空数组。"
            )

            try:
                data = self.llm.chat_json(
                    system,
                    f"目标碎片（abs={nf_abs:.2f}）：{nf['content']}\n\n候选碎片：\n{cand_text}",
                    temperature=0.2,
                )
                for e in data.get("edges", []):
                    idx = e.get("idx")
                    if idx is None or idx >= len(candidates): continue
                    if e.get("confidence", 0) < CONFIDENCE_THRESHOLD: continue

                    cid      = candidates[idx]["id"]
                    cand_abs = candidates[idx]["metadata"].get("abstraction_score", 0.0)
                    rel      = e["relation"]
                    if rel == "none": continue

                    if rel == "generalizes":
                        direction = e.get("direction", "cand_to_target")
                        if direction == "target_to_cand":
                            src, tgt, src_abs, tgt_abs = nf["id"], cid, nf_abs, cand_abs
                        else:
                            src, tgt, src_abs, tgt_abs = cid, nf["id"], cand_abs, nf_abs

                        # abs 兜底：source 必须 ≤ target
                        if src_abs > tgt_abs + 0.05:
                            src, tgt = tgt, src   # 纠正
                        elif abs(src_abs - tgt_abs) < 0.05:
                            continue              # 差距过小，跳过

                        self.graph.add_edge(src, tgt, rel, weight=e["confidence"])
                    else:
                        self.graph.add_edge(cid, nf["id"], rel, weight=e["confidence"])
                    total += 1
            except Exception as ex:
                print(f"[EdgeExtract] {nf['id'][:8]} 异常：{ex}")

        return total

    # ── Reorganize ───────────────────────────

    def reorganize(self) -> int:
        """
        增量叙事重组（Graph Locality + Pattern冻结 + DAG分数更新）

        Graph Locality：
          只处理上次 reorganize 以来的新 Fragment + 其语义邻居
          不再全量扫描，控制 O(n) 增长

        Pattern 冻结：
          只有 neutral / seed 类型的碎片可以作为 pattern 归纳源
          pattern/contradiction/tension 只能被引用，不能继续生成衍生品
          防止「总结的总结」无限膨胀
        """
        since     = self._last_reorganize
        now       = int(time.time())
        new_frags = self.store.get_since(since, limit=60)

        if not new_frags:
            print("  [Reorganize] 无新 Fragment，跳过")
            self._last_reorganize = now
            return 0

        # ① 扩展焦点集合（新 Fragment + 语义邻居）
        focal_ids: set[str] = {f["id"] for f in new_frags}
        for nf in new_frags:
            neighbors = self.store.activate(nf["content"], top_k=5)
            focal_ids.update(n["id"] for n in neighbors)

        focal_frags = self.store.get_by_ids(list(focal_ids))
        if len(focal_frags) < 2:
            self._last_reorganize = now
            return 0

        # ② 批量边提取（仅 focal 集合内，每批 6 条）
        new_edge_count = 0
        batch_size = 6
        for i in range(0, len(focal_frags), batch_size):
            batch = focal_frags[i:i + batch_size]
            if len(batch) < 2: continue

            frag_text = "\n".join(
                f"[{j}|{f['id'][:8]}|abs={f['metadata'].get('abstraction_score',0):.2f}] {f['content']}"
                for j, f in enumerate(batch)
            )

            system = (
                "分析叙事碎片之间的关系，提取有意义的边。\n"
                "每条碎片格式：[序号|id|abs=抽象度]，abs 越低越具体，越高越抽象。\n\n"
                "关系类型：\n"
                "  supports    from 是 to 的支撑证据\n"
                "  causes      from 导致 to\n"
                "  contradicts from 与 to 矛盾（只写一次）\n"
                "  generalizes from → to（from.abs < to.abs，具体→抽象）\n\n"
                f"规则：\n"
                f"  confidence < {CONFIDENCE_THRESHOLD} 不输出\n"
                "  generalizes 方向错误（from.abs ≥ to.abs）宁可不输出\n\n"
                '输出 JSON：{"edges": [{"from": 0, "to": 1, "relation": "generalizes", "confidence": 0.85}]}'
            )

            try:
                data = self.llm.chat_json(system, f"碎片：\n{frag_text}", temperature=0.2)
                for e in data.get("edges", []):
                    fi, ti = e.get("from"), e.get("to")
                    if fi is None or ti is None or fi >= len(batch) or ti >= len(batch): continue
                    if e.get("confidence", 0) < CONFIDENCE_THRESHOLD: continue

                    src_id  = batch[fi]["id"]
                    tgt_id  = batch[ti]["id"]
                    rel     = e["relation"]
                    src_abs = batch[fi]["metadata"].get("abstraction_score", 0.0)
                    tgt_abs = batch[ti]["metadata"].get("abstraction_score", 0.0)

                    if rel == "generalizes":
                        if src_abs > tgt_abs + 0.05:
                            src_id, tgt_id = tgt_id, src_id   # 纠正方向
                        elif abs(src_abs - tgt_abs) < 0.05:
                            continue                           # 差距过小

                    self.graph.add_edge(src_id, tgt_id, rel, weight=e["confidence"])
                    new_edge_count += 1
            except Exception as ex:
                print(f"[Reorganize/Batch] 异常：{ex}")

        # ③ Pattern 生成（Pattern 冻结：只用 neutral/seed 作为来源）
        #    source_frags：focal 集合中允许被归纳的碎片
        #    ref_frags：已有高层信念（pattern/contradiction/tension），仅做矛盾参考
        source_frags = [
            f for f in focal_frags
            if f["metadata"].get("fragment_type", "neutral") in ("neutral", "seed")
        ]
        ref_frags = self.store.get_by_type(["pattern", "contradiction", "tension"], limit=30)

        if source_frags:
            src_text = "\n".join(
                f"[{f['id'][:8]}|abs={f['metadata'].get('abstraction_score',0):.2f}] {f['content']}"
                for f in source_frags
            )
            ref_text = "\n".join(
                f"[已有|{f['id'][:8]}|{f['metadata'].get('fragment_type','?')}] {f['content']}"
                for f in ref_frags
            ) if ref_frags else "（暂无）"

            system2 = (
                "你是叙事重组器。\n\n"
                "【可归纳来源】（neutral/seed 碎片，允许从这里生成新信念）：\n"
                f"{src_text}\n\n"
                "【已有高层信念】（仅用于矛盾检测，不要生成这些的衍生物）：\n"
                f"{ref_text}\n\n"
                "生成规则：\n"
                "  pattern      ≥3 条来源碎片共同支撑 → 归纳为新信念\n"
                "  contradiction 来源碎片与已有高层信念明确冲突 → 生成反驳叙事\n"
                "  tension      证据指向不明确的矛盾张力\n"
                "  ⚠️ 绝不从「已有高层信念」继续归纳新信念（防止无限膨胀）\n"
                "  ⚠️ 无足够证据则 new_fragments 为空数组\n\n"
                '输出 JSON：{"new_fragments": [{"content": "...", '
                '"fragment_type": "pattern|contradiction|tension", '
                '"importance": 0~1, "confidence": 0~1}]}'
            )

            new_frag_count  = 0
            generated_frags: list[dict] = []
            try:
                data2 = self.llm.chat_json(system2, "请分析并生成。", temperature=0.3)
                for f in data2.get("new_fragments", []):
                    ftype = f.get("fragment_type", "pattern")
                    fid   = self.store.add(
                        content=f["content"], abstraction_score=0.5,
                        importance=f.get("importance", 0.7),
                        confidence=f.get("confidence", 0.8),
                        fragment_type=ftype,
                    )
                    # 携带 abstraction_score 让 extract_edges 方向校验有据可依
                    generated_frags.append({"id": fid, "content": f["content"], "abstraction_score": 0.5})
                    new_frag_count += 1
            except Exception as ex:
                print(f"[Reorganize/Gen] 异常：{ex}")
                new_frag_count = 0

            # 对新生成的高层叙事立即建边（Bug 1 修复）
            if generated_frags:
                n_gen_edges = self.extract_edges(generated_frags, context_k=5)
                print(f"  [Reorganize/GenEdge] 新叙事建边：{n_gen_edges}")
                new_edge_count += n_gen_edges
        else:
            new_frag_count = 0

        # ④ 更新全部 Fragment 的 abstraction_score（DAG 层高）
        score_map   = self.graph.compute_all_abstraction_scores()
        all_updated = self.store.get_all(limit=200)
        updated_cnt = 0
        for f in all_updated:
            score = score_map.get(f["id"], 0.0)
            if abs(score - f["metadata"].get("abstraction_score", 0)) > 0.005:
                self.store.update_abstraction_score(f["id"], score)
                updated_cnt += 1
        if updated_cnt:
            print(f"  [Reorganize/Score] 更新 {updated_cnt} 个 abstraction_score")

        self._last_reorganize = now
        return new_edge_count + new_frag_count

    # ── Decay ────────────────────────────────

    def decay(self, days: float = 1.0):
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

    def seed(self, content: str, abstraction_score: float = 0.0,
             importance: float = 0.7, emotional_weight: float = 0.0) -> str:
        return self.store.add(content, abstraction_score, importance, emotional_weight,
                              fragment_type="seed")

    def seed_edge(self, src_id: str, tgt_id: str, relation: str, weight: float = 1.0):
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
        print(f"  Store={self.store.count()} Fragment | Graph={self.graph.edge_count()} Edge "
              f"| Archive={self.archive.count()} 原始经历\n")

    def dump(self):
        BADGE = {"seed": "◇", "pattern": "◆", "contradiction": "⚡", "tension": "〰", "neutral": "·"}
        print(f"\n{'═'*62}")
        print(f"  {self.npc_name} — Narrative Graph  "
              f"[{self.store.count()} frag | {self.graph.edge_count()} edge]")
        print(f"  ◇seed ◆pattern ⚡contradiction 〰tension ·neutral")
        print(f"{'═'*62}")

        frags = self.store.get_all()
        frags.sort(key=lambda x: x["metadata"].get("abstraction_score", 0))
        for f in frags:
            score    = f["metadata"].get("abstraction_score", 0)
            ftype    = f["metadata"].get("fragment_type", "neutral")
            prov_cnt = len(self.graph.provenance(f["id"]))
            prov_str = f"  ←{prov_cnt}源" if prov_cnt else ""
            print(f"  {BADGE.get(ftype,'·')} [{f['id'][:8]} abs={score:.2f}] {f['content'][:55]}{prov_str}")

        print(f"\n  ── Edges (top 15) ──")
        for e in self.graph.dump()[:15]:
            print(f"  {e['src']} --[{e['rel']}]--> {e['tgt']}  w={e['w']}")
        print(f"{'═'*62}\n")


# ══════════════════════════════════════════════
# Demo
# ══════════════════════════════════════════════

if __name__ == "__main__":
    import os, shutil

    API_KEY = os.getenv("DEEPSEEK_API_KEY", "sk-YOUR_DEEPSEEK_API_KEY")

    shutil.rmtree("./demo_ng_db", ignore_errors=True)

    npc = NarrativeFieldAgent("老板娘", API_KEY, db_path="./demo_ng_db")

    # ① 注入背景
    print("\n── 注入背景 ──")
    f1 = npc.seed("玩家在暴风雪中救了我女儿",  abstraction_score=0.0, importance=0.95, emotional_weight=0.9)
    f2 = npc.seed("玩家借给我100金币渡过难关",  abstraction_score=0.0, importance=0.85, emotional_weight=0.7)
    f3 = npc.seed("玩家总是在我最困难时出现",   abstraction_score=0.0, importance=0.8,  emotional_weight=0.6)
    f4 = npc.seed("我信任这个玩家",             abstraction_score=0.0, importance=0.9,  emotional_weight=0.8)

    # 手动建初始边（seed 阶段，不走 LLM）
    npc.seed_edge(f1, f3, "supports",    weight=0.9)
    npc.seed_edge(f2, f3, "supports",    weight=0.85)
    npc.seed_edge(f3, f4, "generalizes", weight=0.9)   # f3 具体 → f4 抽象
    npc.seed_edge(f1, f4, "generalizes", weight=0.8)   # f1 具体 → f4 抽象

    # ② 信任期感知
    print("\n── 场景 A（信任期）──")
    rA = npc.perceive("玩家走进酒馆，坐在角落里")
    print(json.dumps(rA["response"], ensure_ascii=False, indent=2))

    npc.sleep()

    # ③ 注入背刺事件
    print("\n── 注入背刺经历 ──")
    b1 = npc.store.add("玩家出卖了我女儿的藏身之处", abstraction_score=0.0, importance=0.95, emotional_weight=-0.95)
    b2 = npc.store.add("玩家拒绝还钱并威胁举报我",   abstraction_score=0.0, importance=0.9,  emotional_weight=-0.85)
    b3 = npc.store.add("玩家当众羞辱了我",           abstraction_score=0.0, importance=0.8,  emotional_weight=-0.8)
    npc.seed_edge(b1, f4, "contradicts", weight=0.95)
    npc.seed_edge(b2, f4, "contradicts", weight=0.9)

    npc.sleep()

    # ④ 矛盾期感知
    print("\n── 场景 B（矛盾期）──")
    rB = npc.perceive("玩家推开酒馆大门，像往常一样走向吧台")
    print(f"has_conflict: {rB['has_conflict']}")
    print(json.dumps(rB["response"], ensure_ascii=False, indent=2))

    npc.dump()
