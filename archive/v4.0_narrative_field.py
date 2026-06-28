"""
Narrative Field Architecture v4.0
Vector Space → Narrative Graph → Belief Field

v4.0 相对 v3.1 的重构（依据 REFACTOR.md / archive/ANALYSIS.md）：
  动态注意力       activate 排序接入 relevance×importance×|emo|×recency，
                   创伤/重要/刚想起的记忆优先浮出（Focus Engine 接通）
  Belief 数值层    高层信念增加 strength 标量，由关联事件的 emotional_weight 净值驱动，
                   strength 决定"端酒 vs 握刀"，绕开坏掉的抽象度
  抽象度合成       abstraction_score = 0.4*层高 + 0.4*证据规模 + 0.2*概念跨度，
                   supports 也贡献证据（修复二值坍塌，恢复中间档）
  护栏对称         降低 generalizes 冷启动门槛，去掉 abs 差距<0.05 丢弃规则，
                   supports/generalizes 都贡献抽象度，消除偷懒通道
  结构派生         importance 由入度派生；emotional_weight 由事件-信念边方向派生
                   （supports=正 / contradicts=负），强度随信念 strength 涌现。
                   核心原则：LLM 不提供任何数值（仅 confidence 例外）。
  状态持久化       _last_reorganize 存入 SQLite，重启不退化为全量
  截断可观测       get_since/get_all 超限 log 丢弃数量
  在线矛盾回写     process 检测 conflict 时对 contradicts 边 +0.1（实时复述强化）
  JSON 重试        chat_json 解析失败重试 1 次
  Reconsolidation  新增 reconsolidate() 骨架（占位，未接入主流程）
  清理             删 math 死代码；demo key 仅环境变量；model=deepseek-chat；
                   contradicts 双向边去重合并；碎片向量去重

依赖：
  pip install chromadb sentence-transformers openai
"""

import json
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


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


# ──────────────────────────────────────────────
# Config（按本地环境修改这里）
# ──────────────────────────────────────────────

EMBED_MODEL    = "D:/CodeProject/AI/AiNPC/bge-m3"   # 本地 bge-m3 路径
DEEPSEEK_MODEL = "deepseek-v4-pro"                    # DeepSeek 官方模型
DEEPSEEK_URL   = "https://api.deepseek.com"

RelationType = Literal["supports", "causes", "contradicts", "generalizes"]

# 边置信度阈值（低于此值的边不建立）
CONFIDENCE_THRESHOLD = 0.80

# 碎片去重相似度阈值（高于此值视为重复，跳过生成）
DEDUP_THRESHOLD = 0.92

# 注意力衰减（每小时 recency bonus 衰减因子）
RECENCY_DECAY_PER_HOUR = 0.90

# 碎片衰减：每次 sleep retention ×此因子；低于阈值则软删除（标记 type=archived，移出检索）
FRAGMENT_RETENTION_DECAY = 0.97      # 每次 sleep 保留 97%（比边 0.98 略快，碎片先于边淡出）
FRAGMENT_RETENTION_FLOOR = 0.10      # <0.10 软删除
# 被激活时 retention 回血量（复述强化：想起一次，记忆更牢）
FRAGMENT_REACTIVATION_BOOST = 0.15


# ══════════════════════════════════════════════
# 1. ExperienceArchive
#    原始经历存储，带衰减。压缩后不删除原文（Memory Reconsolidation 存储前提）。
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
#    abstraction_score = 0.4*层高 + 0.4*证据规模 + 0.2*概念跨度
#      层高     沿 generalizes 的拓扑深度
#      证据规模 log(1 + generalizes入度 + supports入度)
#      概念跨度 向下可达的叶节点（具体事件）数量
#    supports 也贡献证据 → 修复"全画 supports 抽象度看不见"的二值坍塌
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
            CREATE TABLE IF NOT EXISTS meta (
                key   TEXT PRIMARY KEY,
                value TEXT
            );
        """)
        self._conn.commit()

    # ── meta kv（持久化 _last_reorganize 等）────────

    def get_meta(self, key: str, default=None):
        row = self._conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_meta(self, key: str, value):
        self._conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value))
        )
        self._conn.commit()

    # ── 写入 ────────────────────────────────

    def add_edge(self, source_id: str, target_id: str, relation: str, weight: float = 1.0,
                 reinforce: float = 0.0) -> str:
        """
        若同方向同类型边已存在，加权（weight += 0.2，上限 3.0）。
        reinforce: 额外强化量（在线复述用），叠加到加权上。
        contradicts 视为无向：反向同类型边也命中（合并，避免双向稀释）。
        """
        now = int(time.time())
        existing = self._conn.execute(
            "SELECT id, weight FROM edges "
            "WHERE ((source_id=? AND target_id=?) OR (source_id=? AND target_id=?)) "
            "AND relation=?",
            (source_id, target_id, target_id, source_id, relation)
            if relation == "contradicts"
            else (source_id, target_id, source_id, target_id, relation)
        ).fetchone() if relation == "contradicts" else self._conn.execute(
            "SELECT id, weight FROM edges WHERE source_id=? AND target_id=? AND relation=?",
            (source_id, target_id, relation)
        ).fetchone()

        if existing:
            new_w = min(existing[1] + 0.2 + reinforce, 3.0)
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

    def in_degree(self, fid: str, relations: tuple[str, ...]) -> int:
        ph = ",".join("?" * len(relations))
        return self._conn.execute(
            f"SELECT COUNT(*) FROM edges WHERE target_id=? AND relation IN ({ph})",
            (fid, *relations)
        ).fetchone()[0]

    # ── 图算法 ──────────────────────────────

    def _generalizes_edges(self) -> list[tuple[str, str]]:
        return self._conn.execute(
            "SELECT source_id, target_id FROM edges WHERE relation='generalizes'"
        ).fetchall()

    def compute_all_abstraction_scores(self) -> dict[str, float]:
        """
        abstraction_score = 0.4*层高 + 0.4*证据规模 + 0.2*概念跨度

        层高：沿 generalizes 的拓扑深度（迭代收敛处理环）
        证据规模：log(1 + generalizes入度 + supports入度)，归一化
        概念跨度：沿 generalizes 向下（更具体方向）可达叶节点数，归一化

        supports 也计入证据 → LLM 偷懒画 supports 时抽象度不再为 0。
        关键：所有边的端点都参与算分（不止 generalizes 图内的节点）。
        """
        import math
        # 所有边的端点都纳入（supports-only 的节点也要算分）
        all_rows = self._conn.execute(
            "SELECT DISTINCT source_id FROM edges UNION SELECT DISTINCT target_id FROM edges"
        ).fetchall()
        all_nodes: set[str] = {r[0] for r in all_rows}
        if not all_nodes:
            return {}

        # generalizes 图：source(具体) → target(抽象)
        gen_edges = self._generalizes_edges()
        parents: dict[str, list[str]] = {}   # parents[tgt] = [src,...]  即指向我的是更具体的
        for src, tgt in gen_edges:
            parents.setdefault(tgt, []).append(src)

        # 层高（迭代收敛；无 generalizes 入边的节点 level=0）
        level: dict[str, int] = {n: 0 for n in all_nodes}
        for _ in range(len(all_nodes) + 1):
            changed = False
            for node, ps in parents.items():
                new_lvl = max(level.get(p, 0) for p in ps) + 1
                if level.get(node, 0) != new_lvl:
                    level[node] = new_lvl; changed = True
            if not changed:
                break
        max_lvl = max(level.values()) if level else 0

        # 证据规模 & 概念跨度
        evidence: dict[str, int] = {}
        span: dict[str, int] = {}
        for n in all_nodes:
            evidence[n] = self.in_degree(n, ("generalizes", "supports"))
            span[n] = self._leaf_descendants(n, parents)

        max_ev = max(evidence.values()) if evidence else 0
        max_span = max(span.values()) if span else 0

        scores: dict[str, float] = {}
        for n in all_nodes:
            depth_term = (level[n] / max_lvl) if max_lvl > 0 else 0.0
            ev_term = (math.log1p(evidence[n]) / math.log1p(max_ev)) if max_ev > 0 else 0.0
            span_term = (span[n] / max_span) if max_span > 0 else 0.0
            scores[n] = round(0.4 * depth_term + 0.4 * ev_term + 0.2 * span_term, 4)
        return scores

    def _leaf_descendants(self, root: str, parents: dict[str, list[str]]) -> int:
        """
        概念跨度：沿 generalizes 向下（更具体方向）数叶节点。
        generalizes: source(具体)→target(抽象)，所以"向下找更具体"= 沿 parents（指向我的 source）。
        叶 = 无 parents（没有任何更具体节点指向它）的具体事件。
        """
        visited: set[str] = {root}
        stack = [root]
        leaves = 0
        while stack:
            cur = stack.pop()
            more_specific = parents.get(cur, [])  # 指向 cur 的 = 更具体的
            if not more_specific:
                if cur != root:
                    leaves += 1   # 自己是叶（具体事件）
                continue
            for s in more_specific:
                if s not in visited:
                    visited.add(s); stack.append(s)
        return leaves

    def provenance(self, fid: str) -> list[str]:
        rows = self._conn.execute(
            "SELECT source_id FROM edges WHERE target_id=? AND relation='generalizes'", (fid,)
        ).fetchall()
        return [r[0] for r in rows]

    def traverse_up(self, fid: str, depth: int = 3) -> list[str]:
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

    def contradictions(self, fid: str) -> list[str]:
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
# 3. NarrativeStore（Chroma 层 + 动态注意力）
# ══════════════════════════════════════════════

class NarrativeStore:

    LEVEL_LABELS = {0: "具体事件", 1: "事件总结", 2: "关系认知", 3: "性格认知", 4: "世界观"}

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
        strength:          float = 0.5,   # Belief 数值层（仅 seed/pattern 有意义）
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
                "strength":          strength,
                "retention":         1.0,        # 碎片衰减（sleep 时递减，激活时回血）
                "created_at":        now,
                "last_activated":    now,
            }],
        )
        BADGE = {"contradiction": "⚡", "tension": "〰", "pattern": "◆", "seed": "◇"}
        print(f"  [{BADGE.get(fragment_type,'·')} abs={abstraction_score:.2f} str={strength:.2f}] {content[:60]}")
        return fid

    def update_metadata(self, fid: str, **patch):
        """部分更新 metadata（不动 embedding/document）"""
        res = self._col.get(ids=[fid], include=["metadatas"])
        if not res["ids"]: return
        meta = dict(res["metadatas"][0])
        meta.update(patch)
        self._col.update(ids=[fid], metadatas=[meta])

    def update_abstraction_score(self, fid: str, score: float):
        self.update_metadata(fid, abstraction_score=score)

    def update_strength(self, fid: str, strength: float):
        self.update_metadata(fid, strength=_clamp(strength))

    def find_similar(self, content: str, threshold: float = DEDUP_THRESHOLD) -> str | None:
        """碎片去重：返回高度相似已有碎片的 id，无则 None"""
        if self._col.count() == 0:
            return None
        emb = self._enc.encode(content, normalize_embeddings=True).tolist()
        res = self._col.query(query_embeddings=[emb], n_results=1, include=["distances"])
        if res["ids"][0]:
            sim = 1.0 - res["distances"][0][0]
            if sim >= threshold:
                return res["ids"][0][0]
        return None

    def activate(self, query: str, top_k: int = 8, write_recency: bool = True) -> list[dict]:
        """
        动态注意力检索（Focus Engine）。

        attention = relevance
                  × (1 + 0.5·importance)
                  × (1 + 0.8·|emotional_weight|)   创伤/暖意更易想起
                  × (1 + recency_bonus)            刚想起过的更易再想起（rehearsal）
                  × retention                       衰减中的记忆更难想起（遗忘）

        已归档（retention 耗尽）的碎片不参与检索。
        命中时 retention 回血（复述强化：想起一次，记忆更牢）。
        """
        if self._col.count() == 0: return []
        emb = self._enc.encode(query, normalize_embeddings=True).tolist()
        # 多取一些以补偿归档碎片被过滤后的缺口
        fetch_k = min(top_k * 3, self._col.count())
        res = self._col.query(
            query_embeddings=[emb],
            n_results=fetch_k,
            include=["documents", "metadatas", "distances"],
        )
        now, fragments = int(time.time()), []
        for i, doc in enumerate(res["documents"][0]):
            fid  = res["ids"][0][i]
            meta = dict(res["metadatas"][0][i])
            if meta.get("fragment_type") == "archived":
                continue                       # 已遗忘的碎片不参与检索
            rel  = 1.0 - res["distances"][0][i]
            fragments.append({"id": fid, "content": doc, "metadata": meta, "relevance": rel})
            if write_recency:
                meta["last_activated"] = now
                # 复述强化：被想起的碎片 retention 回血（上限 1.0）
                meta["retention"] = min(1.0, meta.get("retention", 1.0) + FRAGMENT_REACTIVATION_BOOST)
                self._col.update(ids=[fid], metadatas=[meta])
            if len(fragments) >= top_k:
                break

        # 注意力分
        for f in fragments:
            m = f["metadata"]
            last = m.get("last_activated", now)
            hours = max(0.0, (now - last) / 3600.0)
            recency_bonus = RECENCY_DECAY_PER_HOUR ** hours
            retention = m.get("retention", 1.0)
            f["attention"] = (
                max(f["relevance"], 0.0)
                * (1 + 0.5 * m.get("importance", 0.5))
                * (1 + 0.8 * abs(m.get("emotional_weight", 0.0)))
                * (1 + recency_bonus)
                * max(retention, 0.05)         # 衰减中但仍可被想起，只是更难
            )
        return sorted(fragments, key=lambda x: x["attention"], reverse=True)

    def get_by_ids(self, ids: list[str]) -> list[dict]:
        if not ids: return []
        res = self._col.get(ids=ids, include=["documents", "metadatas"])
        return [{"id": res["ids"][i], "content": res["documents"][i], "metadata": res["metadatas"][i]}
                for i in range(len(res["ids"]))]

    def get_since(self, timestamp: int, limit: int = 60) -> list[dict]:
        res = self._col.get(
            where={"created_at": {"$gte": timestamp}},
            include=["documents", "metadatas"],
            limit=limit,
        )
        items = [{"id": res["ids"][i], "content": res["documents"][i], "metadata": res["metadatas"][i]}
                 for i in range(len(res["ids"]))]
        # 截断可观测
        total = self._col.count()
        # 注：Chroma where 计数需额外查询，这里用 limit 命中提示
        if len(items) >= limit:
            print(f"  [Store] get_since 命中 limit={limit}，可能有碎片被截断（总 Fragment={total}）")
        return items

    def get_by_type(self, types: list[str], limit: int = 40) -> list[dict]:
        res = self._col.get(
            where={"fragment_type": {"$in": types}},
            include=["documents", "metadatas"],
            limit=limit,
        )
        return [{"id": res["ids"][i], "content": res["documents"][i], "metadata": res["metadatas"][i]}
                for i in range(len(res["ids"]))]

    def get_all(self, limit: int = 200, active_only: bool = True) -> list[dict]:
        total = self._col.count()
        res = self._col.get(include=["documents", "metadatas"], limit=limit)
        items = [{"id": res["ids"][i], "content": res["documents"][i], "metadata": res["metadatas"][i]}
                 for i in range(len(res["ids"]))]
        if active_only:
            items = [it for it in items if it["metadata"].get("fragment_type") != "archived"]
        if total > limit:
            print(f"  [Store] get_all 截断：共 {total} Fragment，仅返回 {limit}（丢弃 {total - limit}）")
        return items

    def count(self) -> int:
        return self._col.count()

    def count_active(self) -> int:
        """未归档（retention 未耗尽）的碎片数"""
        if self._col.count() == 0:
            return 0
        # chromadb where 不等式支持因版本而异，这里取全量计数差值
        all_items = self._col.get(include=["metadatas"])
        return sum(1 for m in all_items["metadatas"]
                   if m.get("fragment_type") != "archived")

    def decay_fragments(self, factor: float = FRAGMENT_RETENTION_DECAY,
                        floor: float = FRAGMENT_RETENTION_FLOOR) -> int:
        """
        碎片衰减：所有未归档碎片 retention ×factor；低于 floor 则软删除
        （fragment_type 改为 "archived"，移出检索，但保留可恢复）。
        返回本次归档的碎片数。

        衰减只针对未被想起的碎片——刚被 activate 回血过的会从回血值开始衰，
        形成动态平衡：常被想起的记忆 retention 维持高位，被遗忘的逐渐淡出。
        """
        if self._col.count() == 0:
            return 0
        res = self._col.get(include=["metadatas"])
        archived = 0
        for i, fid in enumerate(res["ids"]):
            meta = dict(res["metadatas"][i])
            if meta.get("fragment_type") == "archived":
                continue
            new_ret = meta.get("retention", 1.0) * factor
            if new_ret < floor:
                meta["fragment_type"] = "archived"     # 软删除：保留数据，移出检索
                meta["retention"] = new_ret
                self._col.update(ids=[fid], metadatas=[meta])
                archived += 1
            elif abs(new_ret - meta.get("retention", 1.0)) > 0.001:
                meta["retention"] = new_ret
                self._col.update(ids=[fid], metadatas=[meta])
        return archived


# ══════════════════════════════════════════════
# 4. DeepSeekLLM（带 JSON 重试）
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

    @staticmethod
    def _strip_fences(raw: str) -> str:
        raw = raw.strip()
        if raw.startswith("```"):
            raw = "\n".join(raw.split("\n")[1:])
            raw = raw[:raw.rfind("```")] if raw.endswith("```") else raw
        return raw.strip()

    def chat_json(self, system: str, user: str, temperature: float = 0.3) -> dict:
        """解析失败重试 1 次（附带格式纠正提示）"""
        raw = self.chat(system + "\n只输出纯 JSON，不加 markdown。", user, temperature)
        try:
            return json.loads(self._strip_fences(raw))
        except json.JSONDecodeError:
            raw2 = self.chat(
                system + "\n你上次的输出不是合法 JSON，请只输出纯 JSON 对象，不要任何额外文字。",
                user, temperature=0.0,
            )
            return json.loads(self._strip_fences(raw2))


# ══════════════════════════════════════════════
# 5. OnlineLoop
#    语义激活 → 图扩展 → 矛盾检测（+实时回写）→ 动态 Prompt
# ══════════════════════════════════════════════

class OnlineLoop:

    def __init__(self, store: NarrativeStore, graph: NarrativeGraph, llm: DeepSeekLLM, npc_name: str):
        self.store    = store
        self.graph    = graph
        self.llm      = llm
        self.npc_name = npc_name

    def process(self, scene: str) -> dict:
        # ① 语义激活（动态注意力排序）
        seed     = self.store.activate(scene, top_k=6)
        seed_ids = {f["id"] for f in seed}

        # ② 图扩展：沿 generalizes 向上 + 检测 contradicts（实时回写强化）
        expanded_ids:   set[str]              = set()
        conflict_pairs: list[tuple[str, str]] = []

        for f in seed:
            for uid in self.graph.traverse_up(f["id"], depth=2):
                expanded_ids.add(uid)
            for cid in self.graph.contradictions(f["id"]):
                conflict_pairs.append((f["id"], cid))
                expanded_ids.add(cid)

        # 实时复述强化：检测到的 contradicts 边 +0.1 权重（在线矛盾回写）
        reinforced_conflicts = 0
        for aid, cid in conflict_pairs:
            self.graph.add_edge(aid, cid, "contradicts", weight=0.0, reinforce=0.1)
            reinforced_conflicts += 1

        # ③ 获取扩展碎片
        extra        = self.store.get_by_ids(list(expanded_ids - seed_ids))
        conflict_ids = {cid for _, cid in conflict_pairs}

        # ④ 构造上下文（按抽象度排，让高层信念靠前呈现；但召回已按注意力排）
        def _abs(f): return f["metadata"].get("abstraction_score", 0.0)
        ctx = []
        for f in sorted(seed, key=_abs):
            ctx.append(f"[语义|abs={_abs(f):.2f}|att={f.get('attention',0):.2f}] {f['content']}")
        for f in sorted(extra, key=_abs):
            label = "⚡矛盾" if f["id"] in conflict_ids else "↑图推导"
            ctx.append(f"[{label}|abs={_abs(f):.2f}] {f['content']}")

        narrative_ctx = "\n".join(ctx) if ctx else "（暂无相关记忆）"

        # ⑤ Belief 强度汇总（让 LLM 感知立场强度）
        belief_lines = self._belief_summary(seed + extra)
        belief_block = (
            f"\n当前相关信念强度：\n{belief_lines}\n"
            if belief_lines else ""
        )

        # ⑥ 张力警告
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
                    f"\n⚠️ 叙事张力（图结构 contradicts 边，已实时强化）：\n{'  '.join(lines)}\n"
                    "你的反应必须体现内心撕裂，inner_conflict 不能为空。"
                )

        system = (
            f"你是 {self.npc_name}，一个认知由叙事碎片构成的 NPC。\n"
            f"abs 越低越具体（事件），越高越抽象（信念/世界观）。\n"
            f"str 是信念强度（0~1），>0.6 倾向坚持，<0.4 倾向动摇。\n"
            f"「↑图推导」是更高层信念，「⚡矛盾」与已有叙事冲突。\n"
            f"{belief_block}{tension_block}\n"
            "以 JSON 回答（attitude/emotion/goal/action/dialogue/inner_conflict）。\n"
            "所有字段值必须用中文自然语言，禁用英文和下划线连词（如不要写 fearful_yet_longing，写\"恐惧又渴望\"）。dialogue 是 NPC 真正说出口的话，inner_conflict 是内心独白。"
        )

        try:
            response = self.llm.chat_json(
                system, f"场景：{scene}\n\n叙事碎片：\n{narrative_ctx}", temperature=0.8
            )
        except Exception as e:
            response = {"error": str(e)}

        return {
            "scene":                 scene,
            "seed_count":            len(seed),
            "expanded_count":        len(extra),
            "has_conflict":          bool(conflict_pairs),
            "reinforced_conflicts":  reinforced_conflicts,
            "top_activated":         [{"c": f["content"][:30], "att": round(f.get("attention", 0), 3)}
                                      for f in seed[:3]],
            "response":              response,
        }

    def _belief_summary(self, frags: list[dict]) -> str:
        """汇总涉及的 seed/pattern 信念及其 strength"""
        lines = []
        for f in frags:
            ft = f["metadata"].get("fragment_type", "neutral")
            if ft in ("seed", "pattern"):
                s = f["metadata"].get("strength", 0.5)
                lines.append(f"  [{f['content'][:24]}] strength={s:.2f}")
        return "\n".join(lines)


# ══════════════════════════════════════════════
# 6. OfflineLoop
#    compress_and_store → extract_edges → reorganize（增量+Belief更新+抽象度合成）
#                       → reconsolidate（占位）→ decay
# ══════════════════════════════════════════════

class OfflineLoop:

    META_LAST_REORG = "last_reorganize"

    def __init__(self, store: NarrativeStore, graph: NarrativeGraph,
                 archive: ExperienceArchive, llm: DeepSeekLLM):
        self.store   = store
        self.graph   = graph
        self.archive = archive
        self.llm     = llm
        self._buffer: list[str] = []
        # 从 SQLite 恢复上次重组时间（持久化，避免重启退化为全量）
        self._last_reorganize = int(self.graph.get_meta(self.META_LAST_REORG, 0) or 0)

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
            '只输出内容，不输出任何数值：{"fragments": [{"content": "..."}]}'
        )
        new_frags: list[dict] = []
        try:
            data = self.llm.chat_json(system, f"原始经历：\n{raw}")
            for f in data.get("fragments", []):
                content = f["content"]
                # 碎片去重：高度相似则跳过
                dup = self.store.find_similar(content)
                if dup:
                    print(f"  [Compress] 去重：与已有碎片 {dup[:8]} 高度相似，跳过")
                    continue
                # importance / emotional_weight 均不取 LLM 值，由结构派生（见 reorganize）
                fid = self.store.add(content=content, abstraction_score=0.0,
                                     fragment_type="neutral")
                new_frags.append({"id": fid, "content": content})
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
        置信度阈值 0.80；generalizes 方向校验改为"LLM 给 direction + 代码只纠正非法方向"，
        不再因初始 abs 相等而丢弃（修复冷启动死锁）。
        """
        if not new_frags:
            return 0

        total = 0
        for nf in new_frags:
            candidates = self.store.activate(nf["content"], top_k=context_k + 1, write_recency=False)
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
                "规则：\n"
                f"  confidence < {CONFIDENCE_THRESHOLD} 不输出（不确定就填 none）\n"
                "  generalizes 必须给 direction：cand_to_target（候选→目标）或 target_to_cand（目标→候选）\n"
                "  abs 相近时仍可建立 generalizes，由 direction 决定方向\n\n"
                '输出 JSON：{"edges": [{"idx": 0, "relation": "supports", '
                '"confidence": 0.85, "direction": "cand_to_target"}]}\n'
                "无显著关系则 edges 为空数组。"
            )

            try:
                data = self.llm.chat_json(
                    system,
                    f"目标碎片：{nf['content']}\n\n候选碎片：\n{cand_text}",
                    temperature=0.2,
                )
                for e in data.get("edges", []):
                    idx = e.get("idx")
                    if idx is None or idx >= len(candidates): continue
                    if e.get("confidence", 0) < CONFIDENCE_THRESHOLD: continue

                    cid  = candidates[idx]["id"]
                    rel  = e["relation"]
                    if rel == "none": continue

                    if rel == "generalizes":
                        direction = e.get("direction", "cand_to_target")
                        # 候选（具体）→ 目标（抽象）
                        src, tgt = (cid, nf["id"]) if direction == "cand_to_target" else (nf["id"], cid)
                        self.graph.add_edge(src, tgt, rel, weight=e.get("confidence", 0.7))
                    else:
                        self.graph.add_edge(cid, nf["id"], rel, weight=e.get("confidence", 0.7))
                    total += 1
            except Exception as ex:
                print(f"[EdgeExtract] {nf['id'][:8]} 异常：{ex}")

        return total

    # ── Reorganize ───────────────────────────

    def reorganize(self) -> int:
        """
        增量重组（Graph Locality）+ Belief 强度更新 + 抽象度合成。
        _last_reorganize 已持久化，重启不退化。
        """
        since     = self._last_reorganize
        now       = int(time.time())
        new_frags = self.store.get_since(since, limit=60)

        if not new_frags:
            print("  [Reorganize] 无新 Fragment，跳过")
            self._last_reorganize = now
            self.graph.set_meta(self.META_LAST_REORG, now)
            return 0

        # ① 扩展焦点集合
        focal_ids: set[str] = {f["id"] for f in new_frags}
        for nf in new_frags:
            neighbors = self.store.activate(nf["content"], top_k=5, write_recency=False)
            focal_ids.update(n["id"] for n in neighbors)

        focal_frags = self.store.get_by_ids(list(focal_ids))
        if len(focal_frags) < 2:
            self._last_reorganize = now
            self.graph.set_meta(self.META_LAST_REORG, now)
            return 0

        # ② 批量边提取（仅 focal 集合，每批 6 条）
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
                "每条碎片：[序号|id|abs=抽象度]，abs 越低越具体，越高越抽象。\n\n"
                "关系类型：\n"
                "  supports    from 是 to 的支撑证据\n"
                "  causes      from 导致 to\n"
                "  contradicts from 与 to 矛盾（只写一次）\n"
                "  generalizes from → to（from.abs < to.abs，具体→抽象；abs 相近也可建）\n\n"
                f"规则：confidence < {CONFIDENCE_THRESHOLD} 不输出\n\n"
                '输出 JSON：{"edges": [{"from": 0, "to": 1, "relation": "generalizes", "confidence": 0.85}]}'
            )

            try:
                data = self.llm.chat_json(system, f"碎片：\n{frag_text}", temperature=0.2)
                for e in data.get("edges", []):
                    fi, ti = e.get("from"), e.get("to")
                    if fi is None or ti is None or fi >= len(batch) or ti >= len(batch): continue
                    if e.get("confidence", 0) < CONFIDENCE_THRESHOLD: continue

                    src_id, tgt_id = batch[fi]["id"], batch[ti]["id"]
                    rel = e["relation"]
                    if rel == "generalizes":
                        src_abs = batch[fi]["metadata"].get("abstraction_score", 0.0)
                        tgt_abs = batch[ti]["metadata"].get("abstraction_score", 0.0)
                        # 只纠正非法方向（高→低 翻转），不再因差距小而丢弃
                        if src_abs > tgt_abs + 0.05:
                            src_id, tgt_id = tgt_id, src_id
                    self.graph.add_edge(src_id, tgt_id, rel, weight=e.get("confidence", 0.7))
                    new_edge_count += 1
            except Exception as ex:
                print(f"[Reorganize/Batch] 异常：{ex}")

        # ③ Pattern 生成（Pattern 冻结：只从 neutral/seed 归纳）
        source_frags = [
            f for f in focal_frags
            if f["metadata"].get("fragment_type", "neutral") in ("neutral", "seed")
        ]
        ref_frags = self.store.get_by_type(["pattern", "contradiction", "tension"], limit=30)

        generated_frags: list[dict] = []
        if source_frags:
            src_text = "\n".join(
                f"[{f['id'][:8]}|abs={f['metadata'].get('abstraction_score',0):.2f}|"
                f"emo={f['metadata'].get('emotional_weight',0):.2f}] {f['content']}"
                for f in source_frags
            )
            ref_text = "\n".join(
                f"[已有|{f['id'][:8]}|{f['metadata'].get('fragment_type','?')}] {f['content']}"
                for f in ref_frags
            ) if ref_frags else "（暂无）"

            system2 = (
                "你是叙事重组器。\n\n"
                "【可归纳来源】（neutral/seed 碎片）：\n"
                f"{src_text}\n\n"
                "【已有高层信念】（仅用于矛盾检测，不要生成衍生物）：\n"
                f"{ref_text}\n\n"
                "生成规则：\n"
                "  pattern      ≥3 条来源共同支撑 → 归纳为新信念\n"
                "  contradiction 来源与已有高层信念明确冲突 → 生成反驳叙事\n"
                "  tension      证据指向不明确的矛盾张力\n"
                "  ⚠️ 绝不从已有高层信念继续归纳（防止无限膨胀）\n"
                "  ⚠️ 无足够证据则 new_fragments 为空数组\n\n"
                '输出 JSON：{"new_fragments": [{"content": "...", '
                '"fragment_type": "pattern|contradiction|tension", '
                '"importance": 0~1, "confidence": 0~1}]}'
            )

            try:
                data2 = self.llm.chat_json(system2, "请分析并生成。", temperature=0.3)
                for f in data2.get("new_fragments", []):
                    content = f["content"]
                    if self.store.find_similar(content):
                        print(f"  [Reorganize/Gen] 去重：跳过重复碎片")
                        continue
                    ftype = f.get("fragment_type", "pattern")
                    fid = self.store.add(
                        content=f["content"], abstraction_score=0.5,
                        importance=f.get("importance", 0.7),
                        confidence=f.get("confidence", 0.8),
                        fragment_type=ftype,
                        strength=0.5,
                    )
                    generated_frags.append({"id": fid, "content": f["content"]})
            except Exception as ex:
                print(f"[Reorganize/Gen] 异常：{ex}")

            if generated_frags:
                n_gen = self.extract_edges(generated_frags, context_k=5)
                print(f"  [Reorganize/GenEdge] 新叙事建边：{n_gen}")
                new_edge_count += n_gen

        # ④ 抽象度合成更新（DAG 层高 + 证据规模 + 概念跨度）
        score_map = self.graph.compute_all_abstraction_scores()
        all_updated = self.store.get_all(limit=200)
        updated_cnt = 0
        for f in all_updated:
            score = score_map.get(f["id"], 0.0)
            if abs(score - f["metadata"].get("abstraction_score", 0)) > 0.005:
                self.store.update_abstraction_score(f["id"], score)
                updated_cnt += 1
        if updated_cnt:
            print(f"  [Reorganize/Score] 更新 {updated_cnt} 个 abstraction_score")

        # ⑤ importance 结构派生（入度越高越重要；被高层信念引用 = 重要）
        #    纯图结构，不取任何 LLM/注入值。基准 0.4，每条入边上调。
        for f in all_updated:
            deg = self.graph.in_degree(f["id"], ("generalizes", "supports", "causes"))
            imp = _clamp(0.4 + 0.12 * deg)
            if abs(imp - f["metadata"].get("importance", 0)) > 0.01:
                self.store.update_metadata(f["id"], importance=imp)

        # ⑥ emotional_weight 结构派生（事件级）
        #    纯图结构：supports/generalizes 出向 = 正向（强化信念），contradicts 出向 = 负向（动摇）。
        #    强度由牵动的信念数 × 信念当前强度决定。情感是事件与信念碰撞的涌现，非事件固有。
        emo_map = self._derive_emotional_weights(all_updated)

        # ⑦ Belief 强度更新（由关联事件 emotional_weight 净值驱动）
        #    先算 emo 再算 strength，形成闭环：事件→信念关系→事件情感→信念强度。
        self._update_belief_strengths(all_updated, emo_map)

        self._last_reorganize = now
        self.graph.set_meta(self.META_LAST_REORG, now)
        return new_edge_count + len(generated_frags)

    def _derive_emotional_weights(self, all_frags: list[dict]):
        """
        emotional_weight 结构派生（纯图结构，不取 LLM/注入值）。

        事件碎片的情感由它指向的信念决定：
          supports / generalizes 出向 → 正向（强化信念 = 暖/感恩）
          contradicts 出向            → 负向（动摇信念 = 痛/背叛）
          无出向边                    → 0（尚未与信念碰撞，无情感）

        强度 = Σ sign · (0.3 + 0.7·目标信念 strength)，归一化到 [-1, 1]。
        情感是事件与信念碰撞的涌现结果，不是事件自带属性。
        """
        belief_by_id = {f["id"]: f for f in all_frags
                        if f["metadata"].get("fragment_type", "neutral")
                        in ("seed", "pattern", "contradiction", "tension")}
        POS_BELIEF = ("seed", "pattern")
        NEG_BELIEF = ("contradiction", "tension")
        events = [f for f in all_frags
                  if f["metadata"].get("fragment_type", "neutral") == "neutral"]
        updated = 0
        emo_map: dict[str, float] = {}
        import math
        for ev in events:
            pos = 0.0
            neg = 0.0
            # supports/generalizes：极性由目标信念类型决定
            for e in self.graph.outgoing(ev["id"], "supports") + \
                     self.graph.outgoing(ev["id"], "generalizes"):
                b = belief_by_id.get(e["fragment_id"])
                if not b:
                    continue
                mag = 0.3 + 0.7 * b["metadata"].get("strength", 0.5)
                if b["metadata"].get("fragment_type") in NEG_BELIEF:
                    neg += mag          # 支撑负面信念（背叛者）= 负向情感
                else:
                    pos += mag           # 支撑正面信念（恩人）= 正向情感
            # contradicts：反向（动摇目标信念 → 与目标极性相反）
            for e in self.graph.outgoing(ev["id"], "contradicts"):
                b = belief_by_id.get(e["fragment_id"])
                if not b:
                    continue
                mag = 0.3 + 0.7 * b["metadata"].get("strength", 0.5)
                if b["metadata"].get("fragment_type") in NEG_BELIEF:
                    pos += mag           # 反对负面信念 = 正向
                else:
                    neg += mag           # 反对正面信念 = 负向（背叛）
            net = pos - neg
            new_emo = round(math.tanh(net), 3)
            emo_map[ev["id"]] = new_emo
            old_emo = ev["metadata"].get("emotional_weight", 0.0)
            if abs(new_emo - old_emo) > 0.01:
                self.store.update_metadata(ev["id"], emotional_weight=new_emo)
                updated += 1
        if updated:
            print(f"  [Reorganize/Emo] 派生 {updated} 个事件 emotional_weight")
        return emo_map

    def _update_belief_strengths(self, all_frags: list[dict], emo_map: dict[str, float] | None = None):
        """
        Belief 数值层：所有高层信念（seed/pattern/contradiction/tension）的 strength。

        两步：
        ① 直接命中：信念由关联事件 emo 净值驱动
           strength = clamp(0.5 + 0.15·Σ linked_event_emo)
        ② 链式传导：沿 generalizes 链把"直接命中的变化量"衰减传导给相邻信念
           （邻居收 50%，再下一层 25%...）。这样"我信任玩家"被背刺砸低时，
           "可信赖的人""总在困难时出现"等同链信念也跟着动摇，而非只有直接命中才动。
        正事件升正面信念、降负面信念；负事件反之。
        """
        event_by_id = {f["id"]: f for f in all_frags
                       if f["metadata"].get("fragment_type", "neutral") == "neutral"}
        belief_ids = {f["id"] for f in all_frags
                      if f["metadata"].get("fragment_type", "neutral")
                      in ("seed", "pattern", "contradiction", "tension")}
        old_strength = {f["id"]: f["metadata"].get("strength", 0.5) for f in all_frags
                        if f["id"] in belief_ids}

        # ① 直接命中：算出每个信念的"目标 strength"
        direct_target: dict[str, float] = {}
        for bid in belief_ids:
            linked_emos: list[float] = []
            for e in self.graph.incoming(bid, "supports") + \
                     self.graph.incoming(bid, "contradicts") + \
                     self.graph.incoming(bid, "generalizes"):
                ev = event_by_id.get(e["fragment_id"])
                if ev:
                    emo = (emo_map or {}).get(ev["id"], ev["metadata"].get("emotional_weight", 0.0))
                    linked_emos.append(emo)
            if linked_emos:
                direct_target[bid] = _clamp(0.5 + 0.15 * sum(linked_emos))

        # ② 链式传导：直接命中信念的 delta 沿 generalizes 链衰减传导给邻居
        #    generalizes: source(具体)→target(抽象)，传导沿此双向（具体动摇↔抽象动摇）
        final_strength: dict[str, float] = dict(old_strength)
        propagation_decay = 0.5
        for bid, tgt in direct_target.items():
            delta = tgt - old_strength[bid]   # 直接命中信念的变化量
            if abs(delta) < 1e-4:
                continue
            # 沿 generalizes 向上（更抽象，outgoing）和向下（更具体，incoming）各传 2 层
            neighbors = set(self.graph.traverse_up(bid, depth=2))
            # 向下遍历：沿 incoming generalizes（指向我的 = 更具体的）
            visited = {bid}
            queue = [(bid, 0)]
            while queue:
                cur, d = queue.pop(0)
                if d >= 2:
                    continue
                for e in self.graph.incoming(cur, "generalizes"):
                    nid = e["fragment_id"]
                    if nid not in visited:
                        visited.add(nid)
                        neighbors.add(nid)
                        queue.append((nid, d + 1))
            for nb in neighbors:
                if nb not in belief_ids or nb == bid:
                    continue
                # 邻居若也被直接命中，以其直接值为准，不覆盖；只传导给未被直接命中的
                if nb in direct_target:
                    continue
                contributed = old_strength[bid] + delta * propagation_decay
                # 取"原值 vs 传导值"中更靠近 delta 方向的（让传导只加剧同向变化）
                cur = final_strength.get(nb, old_strength[nb])
                if delta < 0:
                    final_strength[nb] = min(cur, contributed)
                else:
                    final_strength[nb] = max(cur, contributed)
                final_strength[nb] = _clamp(final_strength[nb])
        # 直接命中信念用其 direct_target
        for bid, tgt in direct_target.items():
            final_strength[bid] = tgt

        updated = 0
        for bid, new_s in final_strength.items():
            old = old_strength[bid]
            if abs(new_s - old) > 0.01:
                self.store.update_strength(bid, new_s)
                updated += 1
        if updated:
            print(f"  [Reorganize/Belief] 更新 {updated} 个信念 strength（含链式传导）")

    # ── Reconsolidation（占位骨架）─────────────

    def reconsolidate(self) -> int:
        """
        Memory Reconsolidation 骨架：回忆时记忆可改写、被重新解释。
        TODO: 取 Archive 高 retention 经历，与当前叙事对比，若解释可改写则生成 tension。
        首版只做骨架，未接入 sleep 主流程。
        """
        fresh = self.archive.get_fresh(min_retention=0.5)
        if not fresh:
            return 0
        print(f"  [Reconsolidate] TODO: {len(fresh)} 条新鲜原始经历可参与再固化（骨架未实现）")
        return 0

    # ── Decay ────────────────────────────────

    def decay(self, days: float = 1.0):
        self.graph.decay_edges(factor=0.98 ** days)
        self.archive.decay(days=days)
        # 碎片衰减 + 软删除（被想起过的会因 activate 回血而存活更久）
        archived = self.store.decay_fragments(factor=FRAGMENT_RETENTION_DECAY ** days,
                                              floor=FRAGMENT_RETENTION_FLOOR)
        if archived:
            print(f"  [Decay] {archived} 个碎片 retention 耗尽，软删除（archived）")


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
             strength: float = 0.5) -> str:
        # importance / emotional_weight 不由调用方提供，一律结构派生。
        return self.store.add(content, abstraction_score=abstraction_score,
                              fragment_type="seed", strength=strength)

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
        BADGE = {"seed": "◇", "pattern": "◆", "contradiction": "⚡", "tension": "〰",
                 "neutral": "·", "archived": "✗"}
        active = self.store.count_active()
        print(f"\n{'═'*70}")
        print(f"  {self.npc_name} — Narrative Field  "
              f"[{active} active / {self.store.count()} total | {self.graph.edge_count()} edge]")
        print(f"  ◇seed ◆pattern ⚡contradiction 〰tension ·neutral ✗archived  (str=信念强度 ret=留存)")
        print(f"{'═'*70}")

        frags = self.store.get_all(active_only=False)
        # 活跃碎片在前（按抽象度），归档碎片在后
        frags.sort(key=lambda x: (x["metadata"].get("fragment_type") == "archived",
                                  x["metadata"].get("abstraction_score", 0)))
        for f in frags:
            score = f["metadata"].get("abstraction_score", 0)
            ftype = f["metadata"].get("fragment_type", "neutral")
            strg  = f["metadata"].get("strength", 0.5)
            imp   = f["metadata"].get("importance", 0.5)
            emo   = f["metadata"].get("emotional_weight", 0.0)
            ret   = f["metadata"].get("retention", 1.0)
            prov_cnt = len(self.graph.provenance(f["id"]))
            prov_str = f"  ←{prov_cnt}源" if prov_cnt else ""
            str_mark = ""
            if ftype in ("seed", "pattern"):
                str_mark = f" str={strg:.2f}" + ("↑信" if strg > 0.6 else "↓疑" if strg < 0.4 else "～纠")
            ret_mark = "" if ret >= 0.99 else f" ret={ret:.2f}"
            print(f"  {BADGE.get(ftype,'·')} [{f['id'][:8]} abs={score:.2f} imp={imp:.2f} emo={emo:+.2f}"
                  f"{str_mark}{ret_mark}] {f['content'][:38]}{prov_str}")

        print(f"\n  ── Edges (top 15) ──")
        for e in self.graph.dump()[:15]:
            print(f"  {e['src']} --[{e['rel']}]--> {e['tgt']}  w={e['w']}")
        print(f"{'═'*70}\n")


# ══════════════════════════════════════════════
# Demo
# ══════════════════════════════════════════════

if __name__ == "__main__":
    import os, shutil

    API_KEY = "sk-YOUR_DEEPSEEK_API_KEY"#os.getenv("DEEPSEEK_API_KEY")
    if not API_KEY:
        raise SystemExit("请先设置环境变量 DEEPSEEK_API_KEY")

    shutil.rmtree("./demo_ng_db", ignore_errors=True)
    npc = NarrativeFieldAgent("老板娘", API_KEY, db_path="./demo_ng_db")

    def show(r):
        print(f"  has_conflict={r['has_conflict']} reinforced={r['reinforced_conflicts']}")
        print(f"  top: {r['top_activated']}")
        print(json.dumps(r["response"], ensure_ascii=False, indent=2))

    # ═══ 阶段 1：信任建立 ═══
    print("═══ 阶段1 信任建立 ═══")
    f1 = npc.seed("玩家在暴风雪中救了我女儿", strength=0.5)
    f2 = npc.seed("玩家借给我100金币渡过难关", strength=0.5)
    f3 = npc.seed("玩家帮我赶走了骚扰我的醉汉", strength=0.5)
    f_belief = npc.seed("玩家总是在我最困难时出现", strength=0.5)
    f_trust = npc.seed("我信任这个玩家", strength=0.5)
    npc.seed_edge(f1, f_belief, "supports", 0.9)
    npc.seed_edge(f2, f_belief, "supports", 0.85)
    npc.seed_edge(f3, f_belief, "supports", 0.8)
    npc.seed_edge(f_belief, f_trust, "generalizes", 0.9)
    npc.seed_edge(f1, f_trust, "generalizes", 0.8)

    print("\n── 感知：玩家走进酒馆 ──")
    show(npc.perceive("玩家走进酒馆，微笑着向我打招呼"))
    npc.sleep()

    # ═══ 阶段 2：小摩擦（不致命，但扎心）═══
    print("\n═══ 阶段2 小摩擦 ═══")
    npc.store.add("玩家喝醉后对我大声呵斥")
    npc.store.add("玩家忘记归还借我的钱，装作没这回事")
    npc.sleep()
    print("\n── 感知：玩家又来喝酒 ──")
    show(npc.perceive("玩家大咧咧走进酒馆，拍着桌子要酒"))

    # ═══ 阶段 3：修复（玩家主动弥补）═══
    print("\n═══ 阶段3 修复 ═══")
    npc.store.add("玩家第二天专程来道歉，还多还了利息")
    npc.store.add("玩家帮我修好了漏雨的屋顶")
    npc.sleep()
    print("\n── 感知：玩家温和地来帮忙 ──")
    show(npc.perceive("玩家提着工具箱走进酒馆，说要帮我修屋顶"))

    # ═══ 阶段 4：重大背叛 ═══
    print("\n═══ 阶段4 重大背叛 ═══")
    b1 = npc.store.add("玩家出卖了我女儿的藏身之处给仇家")
    b2 = npc.store.add("玩家拒绝还钱并威胁举报我私藏违禁品")
    b3 = npc.store.add("玩家当众羞辱我，说我是个不值钱的女人")
    npc.seed_edge(b1, f_trust, "contradicts", 0.95)
    npc.seed_edge(b2, f_trust, "contradicts", 0.9)
    npc.seed_edge(b3, f_trust, "contradicts", 0.85)
    npc.seed_edge(b1, f_belief, "contradicts", 0.9)
    npc.sleep()
    print("\n── 感知：背叛后玩家竟又出现 ──")
    show(npc.perceive("玩家推开酒馆大门，像往常一样走向吧台"))

    # ═══ 阶段 5：部分弥补（让信念反复震荡）═══
    print("\n═══ 阶段5 部分弥补 ═══")
    npc.store.add("玩家偷偷帮我女儿逃出了仇家追杀")
    npc.store.add("玩家托人送来一袋金币和一封没有署名的信")
    npc.seed_edge(npc.store.add("玩家又救了我女儿一次"), f_trust, "supports", 0.9)
    npc.sleep()
    print("\n── 感知：得知玩家暗中救人 ──")
    show(npc.perceive("我听说女儿是被一个蒙面人救走的，那身影很像他"))

    # ═══ 阶段 6：最终对峙 ═══
    print("\n═══ 阶段6 最终对峙 ═══")
    npc.sleep()   # 再沉淀一轮，让矛盾充分发酵
    print("\n── 感知：玩家站在面前，要求一次了断 ──")
    show(npc.perceive("玩家径直走到我面前，低声说：我们之间的事，今天得说清楚"))

    npc.dump()

