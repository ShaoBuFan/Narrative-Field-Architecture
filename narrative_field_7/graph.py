"""关系边层：SQLite 有向带权边 + 图算法（抽象度合成等）。"""
import math
import sqlite3
import time
import uuid
from .config import CONFIG

# ══════════════════════════════════════════════════════════════
# 2. NarrativeGraph  ──  关系边层
# ══════════════════════════════════════════════════════════════

class NarrativeGraph:
    """
    叙事关系图（SQLite）。存储碎片间的有向带权边，并提供图算法。

    边类型语义：
      supports    from 是 to 的支撑证据
      causes      from 直接导致 to
      contradicts from 与 to 矛盾（视为无向，防止双向重复）
      generalizes from（具体）→ to（抽象），抽象度低→高
      motivates   from（信念/事件）→ to（Goal），驱动目标强度

    abstraction_score 计算（三维合成）：
      score = 0.4 × 层高 + 0.4 × 证据规模 + 0.2 × 概念跨度
      层高     沿 generalizes 的拓扑深度
      证据规模 log(1 + generalizes入度 + supports入度)，归一化
      概念跨度 沿 generalizes 向下可达的叶节点数，归一化
      supports 也贡献证据 → 修复"全画 supports 时抽象度为 0"的二值坍塌。
    """

    def __init__(self, db_path: str):
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS edges (
                id              TEXT PRIMARY KEY,
                source_id       TEXT NOT NULL,
                target_id       TEXT NOT NULL,
                relation        TEXT NOT NULL,
                weight          REAL DEFAULT 1.0,
                created_at      INTEGER,
                last_reinforced INTEGER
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

    # ── 元数据 KV ────────────────────────────

    def get_meta(self, key: str, default=None):
        row = self._conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_meta(self, key: str, value):
        self._conn.execute(
            "INSERT INTO meta(key, value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value))
        )
        self._conn.commit()

    # ── 写入 ─────────────────────────────────

    def add_edge(self, source_id: str, target_id: str, relation: str,
                 weight: float = 1.0, reinforce: float = 0.0) -> str:
        """
        新增或强化边。

        若同类型、同方向（contradicts 为双向）的边已存在：
          weight += 0.2 + reinforce，上限 3.0。
        否则新建边。
        reinforce 参数供在线循环的矛盾回写使用（每次复述 +0.1）。
        """
        now = int(time.time())

        if relation == "contradicts":
            # contradicts 视为无向：双向都命中，避免 A→B 和 B→A 分别建边
            existing = self._conn.execute(
                "SELECT id, weight FROM edges "
                "WHERE ((source_id=? AND target_id=?) OR (source_id=? AND target_id=?)) "
                "AND relation=?",
                (source_id, target_id, target_id, source_id, relation)
            ).fetchone()
        else:
            existing = self._conn.execute(
                "SELECT id, weight FROM edges "
                "WHERE source_id=? AND target_id=? AND relation=?",
                (source_id, target_id, relation)
            ).fetchone()

        if existing:
            new_w = min(existing[1] + CONFIG.edges.reinforce_step + reinforce,
                        CONFIG.edges.weight_cap)
            self._conn.execute(
                "UPDATE edges SET weight=?, last_reinforced=? WHERE id=?",
                (new_w, now, existing[0])
            )
            self._conn.commit()
            return existing[0]

        eid = str(uuid.uuid4())
        self._conn.execute(
            "INSERT INTO edges VALUES (?,?,?,?,?,?,?)",
            (eid, source_id, target_id, relation, weight, now, now)
        )
        self._conn.commit()
        print(f"  [Edge {relation}] {source_id[:8]} → {target_id[:8]}  w={weight:.2f}")
        return eid

    # ── 查询 ─────────────────────────────────

    def outgoing(self, fid: str, relation: str | None = None) -> list[dict]:
        q = "SELECT id, target_id, relation, weight FROM edges WHERE source_id=?"
        args: tuple = (fid,)
        if relation:
            q += " AND relation=?"; args = (fid, relation)
        return [{"edge_id": r[0], "fragment_id": r[1], "relation": r[2], "weight": r[3]}
                for r in self._conn.execute(q, args).fetchall()]

    def incoming(self, fid: str, relation: str | None = None) -> list[dict]:
        q = "SELECT id, source_id, relation, weight FROM edges WHERE target_id=?"
        args: tuple = (fid,)
        if relation:
            q += " AND relation=?"; args = (fid, relation)
        return [{"edge_id": r[0], "fragment_id": r[1], "relation": r[2], "weight": r[3]}
                for r in self._conn.execute(q, args).fetchall()]

    def in_degree(self, fid: str, relations: tuple[str, ...]) -> int:
        ph = ",".join("?" * len(relations))
        return self._conn.execute(
            f"SELECT COUNT(*) FROM edges WHERE target_id=? AND relation IN ({ph})",
            (fid, *relations)
        ).fetchone()[0]

    def contradictions(self, fid: str) -> list[str]:
        """返回与 fid 存在 contradicts 边的所有碎片 ID（双向）。"""
        out = {e["fragment_id"] for e in self.outgoing(fid, "contradicts")}
        inc = {e["fragment_id"] for e in self.incoming(fid, "contradicts")}
        return list(out | inc)

    def provenance(self, fid: str) -> list[str]:
        """返回通过 generalizes 指向 fid 的碎片 ID（= fid 的具体来源）。"""
        rows = self._conn.execute(
            "SELECT source_id FROM edges WHERE target_id=? AND relation='generalizes'",
            (fid,)
        ).fetchall()
        return [r[0] for r in rows]

    def traverse_up(self, fid: str, depth: int = 3) -> list[str]:
        """沿 generalizes 向上（具体→抽象）BFS，返回所有可达节点 ID。"""
        visited, queue, result = {fid}, [(fid, 0)], []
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

    # ── 图算法 ───────────────────────────────

    def compute_all_abstraction_scores(self) -> dict[str, float]:
        """
        为所有出现在图中的节点计算 abstraction_score。

        只使用 generalizes / supports 边（不含 motivates，
        避免 Goal 节点被错误纳入并得到 score=0 的计算结果）。

        返回 {fragment_id: score}，调用方负责跳过 goal 类型的碎片。
        """
        # 只取 generalizes/supports 边，排除 motivates（Goal 不参与抽象度算法）
        rows = self._conn.execute(
            "SELECT DISTINCT source_id FROM edges WHERE relation != 'motivates' "
            "UNION "
            "SELECT DISTINCT target_id FROM edges WHERE relation != 'motivates'"
        ).fetchall()
        all_nodes: set[str] = {r[0] for r in rows}
        if not all_nodes:
            return {}

        # generalizes 子图：source(具体) → target(抽象)
        gen_edges = self._conn.execute(
            "SELECT source_id, target_id FROM edges WHERE relation='generalizes'"
        ).fetchall()
        # parents[target] = [source, ...]（指向 target 的更具体节点列表）
        parents: dict[str, list[str]] = {}
        for src, tgt in gen_edges:
            parents.setdefault(tgt, []).append(src)

        # 层高：迭代收敛（处理可能存在的环）
        level: dict[str, int] = {n: 0 for n in all_nodes}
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

        # 证据规模 & 概念跨度
        evidence = {n: self.in_degree(n, ("generalizes", "supports")) for n in all_nodes}
        span     = {n: self._leaf_descendants(n, parents) for n in all_nodes}
        max_ev   = max(evidence.values()) if evidence else 0
        max_span = max(span.values()) if span else 0

        scores: dict[str, float] = {}
        for n in all_nodes:
            depth_term = (level[n] / max_lvl) if max_lvl > 0 else 0.0
            ev_term    = (math.log1p(evidence[n]) / math.log1p(max_ev)) if max_ev > 0 else 0.0
            span_term  = (span[n] / max_span) if max_span > 0 else 0.0
            a = CONFIG.abstraction
            scores[n]  = round(a.depth_weight * depth_term
                               + a.evidence_weight * ev_term
                               + a.span_weight * span_term, 4)
        return scores

    def _leaf_descendants(self, root: str, parents: dict[str, list[str]]) -> int:
        """
        概念跨度：沿 generalizes 向下（抽象→具体方向）可达的叶节点数。
        叶节点 = 没有更具体节点指向它的节点（即具体事件）。
        generalizes 是具体→抽象，所以"向下"= 沿 parents 反向遍历。
        """
        visited: set[str] = {root}
        stack = [root]
        leaves = 0
        while stack:
            cur = stack.pop()
            more_specific = parents.get(cur, [])
            if not more_specific:
                if cur != root:
                    leaves += 1
                continue
            for s in more_specific:
                if s not in visited:
                    visited.add(s)
                    stack.append(s)
        return leaves

    # ── 衰减 & 工具 ──────────────────────────

    def decay_edges(self, factor: float | None = None):
        """所有边权重乘以 factor，低于 delete_floor 的边删除。"""
        if factor is None:
            factor = CONFIG.edges.decay_factor
        self._conn.execute("UPDATE edges SET weight = weight * ?", (factor,))
        self._conn.execute("DELETE FROM edges WHERE weight < ?",
                           (CONFIG.edges.delete_floor,))
        self._conn.commit()

    def edge_count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]

    def dump(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT source_id, target_id, relation, weight FROM edges ORDER BY weight DESC"
        ).fetchall()
        return [{"src": r[0][:8], "tgt": r[1][:8], "rel": r[2], "w": round(r[3], 2)}
                for r in rows]

    def all_edges(self) -> list[dict]:
        """返回全部边（完整 id，不截断），供图谱可视化使用。"""
        rows = self._conn.execute(
            "SELECT source_id, target_id, relation, weight FROM edges"
        ).fetchall()
        return [{"src": r[0], "tgt": r[1], "rel": r[2], "w": float(r[3])}
                for r in rows]


