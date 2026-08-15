"""fakes.py —— 确定性的 FakeStore / FakeGraph，供 ActivationRuntime / OfflineLoop 单测。

设计要点（迁自 v8.2 蓝图 test/fakes.py 的设计意图）：
  · embedding 是纯 content 的确定性哈希向量（md5→seed→RNG→单位向量）。
    FakeStore._enc.encode(新文本) 与已存碎片 embedding 用同一条路径，
    避免"新文本 vs 已存"相似度比较的系统性偏差（v8.2 修过的那个 fake 坑）。
  · build_context 不重新实现——直接绑定真实 NarrativeStore.build_context，
    测的是真实算法（build_context 只依赖 get_embeddings_batch + NarrativeContext）。
  · FakeGraph 是内存边表，复刻 NarrativeGraph 的语义（contradicts 无向、reinforce 上限等）。
"""
import hashlib
import uuid

import numpy as np

from narrative_field_8.utils import _clamp
from narrative_field_8.context import NarrativeContext


# ══════════════════════════════════════════════════════════════
# 确定性 encoder
# ══════════════════════════════════════════════════════════════

class _FakeEncoder:
    """纯 content 的 64-d 单位向量。同 content → 同向量；不同 content → 近正交。"""
    DIM = 64

    def encode(self, text, normalize_embeddings=True):
        h = hashlib.md5(str(text).encode("utf-8")).digest()
        seed = int.from_bytes(h[:8], "big")
        rng = np.random.default_rng(seed)
        v = rng.standard_normal(self.DIM).astype(np.float32)
        v /= (np.linalg.norm(v) + 1e-9)
        return v


# ══════════════════════════════════════════════════════════════
# FakeStore
# ══════════════════════════════════════════════════════════════

class FakeStore:
    """内存 store，实现 ActivationRuntime / OfflineLoop 用到的 NarrativeStore 接口。"""

    def __init__(self):
        self._frags: dict[str, dict] = {}   # id → {content, metadata}
        self._emb_cache: dict[str, np.ndarray] = {}
        self._enc = _FakeEncoder()

    # ── embedding ───────────────────────────
    def _emb(self, content: str) -> np.ndarray:
        if content not in self._emb_cache:
            self._emb_cache[content] = self._enc.encode(content)
        return self._emb_cache[content]

    # ── 写入 ─────────────────────────────────
    def add(self, content, abstraction_score=0.0, importance=0.5, emotional_weight=0.0,
            confidence=1.0, fragment_type="neutral", strength=0.5, valence=""):
        fid = str(uuid.uuid4())
        self._frags[fid] = {
            "id": fid,
            "content": content,
            "metadata": {
                "abstraction_score": abstraction_score,
                "importance": importance,
                "emotional_weight": emotional_weight,
                "confidence": confidence,
                "fragment_type": fragment_type,
                "strength": strength,
                "valence": valence,
                "retention": 1.0,
                "created_at": 0,
                "last_activated": 0,
            },
        }
        return fid

    def update_metadata(self, fid, **patch):
        if fid in self._frags:
            self._frags[fid]["metadata"].update(patch)

    def update_abstraction_score(self, fid, score):
        self.update_metadata(fid, abstraction_score=score)

    def update_strength(self, fid, strength):
        self.update_metadata(fid, strength=_clamp(strength))

    # ── 读取 ─────────────────────────────────
    def count(self) -> int:
        return len(self._frags)

    def count_active(self) -> int:
        return sum(1 for f in self._frags.values()
                   if f["metadata"].get("fragment_type") != "archived")

    def get_by_ids(self, ids):
        return [dict(self._frags[i]) for i in ids if i in self._frags]

    def get_by_type(self, types, limit=40):
        out = [f for f in self._frags.values()
               if f["metadata"].get("fragment_type") in types]
        return [dict(f) for f in out[:limit]]

    def get_all(self, limit=200, active_only=True):
        out = list(self._frags.values())
        if active_only:
            out = [f for f in out if f["metadata"].get("fragment_type") != "archived"]
        return [dict(f) for f in out[:limit]]

    def get_since(self, timestamp, limit=60):
        out = [f for f in self._frags.values()
               if f["metadata"].get("created_at", 0) >= timestamp]
        return [dict(f) for f in out[:limit]]

    def get_embeddings_batch(self, ids):
        return {i: self._emb(self._frags[i]["content"])
                for i in ids if i in self._frags}

    # ── 检索 ─────────────────────────────────
    def activate(self, query, top_k=8, write_recency=True):
        qv = self._emb(query)
        scored = []
        for f in self._frags.values():
            if f["metadata"].get("fragment_type") == "archived":
                continue
            rel = float(np.dot(qv, self._emb(f["content"])))
            f2 = dict(f)
            f2["relevance"] = rel
            f2["attention"] = rel   # 简化：attention = relevance（测试不依赖完整注意力公式）
            scored.append(f2)
        scored.sort(key=lambda x: x["attention"], reverse=True)
        return scored[:top_k]

    def find_similar(self, content, threshold=0.92):
        cv = self._emb(content)
        best, best_sim = None, 0.0
        for f in self._frags.values():
            sim = float(np.dot(cv, self._emb(f["content"])))
            if sim > best_sim:
                best, best_sim = f["id"], sim
        return best if best_sim >= threshold else None

    # ── 衰减 ─────────────────────────────────
    def decay_fragments(self, factor=0.97, floor=0.10):
        n = 0
        for f in self._frags.values():
            m = f["metadata"]
            if m.get("fragment_type") == "archived":
                continue
            m["retention"] = m.get("retention", 1.0) * factor
            if m["retention"] < floor:
                m["fragment_type"] = "archived"
                n += 1
        return n

    # ── build_context：绑定真实 NarrativeStore 实现 ──
    def build_context(self, frags):
        from narrative_field_8.store import NarrativeStore
        return NarrativeStore.build_context(self, frags)


# ══════════════════════════════════════════════════════════════
# FakeGraph
# ══════════════════════════════════════════════════════════════

class FakeGraph:
    """内存边表，复刻 NarrativeGraph 的查询/写入语义。"""

    def __init__(self):
        self._edges: list[dict] = []
        self._meta: dict[str, str] = {}

    def add_edge(self, source_id, target_id, relation, weight=1.0, reinforce=0.0):
        for e in self._edges:
            if relation == "contradicts":
                same = ((e["source_id"] == source_id and e["target_id"] == target_id)
                        or (e["source_id"] == target_id and e["target_id"] == source_id))
                if same and e["relation"] == relation:
                    e["weight"] = min(e["weight"] + 0.2 + reinforce, 3.0)
                    return e["edge_id"]
            else:
                if (e["source_id"] == source_id and e["target_id"] == target_id
                        and e["relation"] == relation):
                    e["weight"] = min(e["weight"] + 0.2 + reinforce, 3.0)
                    return e["edge_id"]
        eid = str(uuid.uuid4())
        self._edges.append({"edge_id": eid, "source_id": source_id,
                            "target_id": target_id, "relation": relation,
                            "weight": weight})
        return eid

    def outgoing(self, fid, relation=None):
        return [{"edge_id": e["edge_id"], "fragment_id": e["target_id"],
                 "relation": e["relation"], "weight": e["weight"]}
                for e in self._edges
                if e["source_id"] == fid and (relation is None or e["relation"] == relation)]

    def incoming(self, fid, relation=None):
        return [{"edge_id": e["edge_id"], "fragment_id": e["source_id"],
                 "relation": e["relation"], "weight": e["weight"]}
                for e in self._edges
                if e["target_id"] == fid and (relation is None or e["relation"] == relation)]

    def in_degree(self, fid, relations):
        return sum(1 for e in self._edges
                   if e["target_id"] == fid and e["relation"] in relations)

    def contradictions(self, fid):
        out = {e["target_id"] for e in self._edges
               if e["source_id"] == fid and e["relation"] == "contradicts"}
        inc = {e["source_id"] for e in self._edges
               if e["target_id"] == fid and e["relation"] == "contradicts"}
        return list(out | inc)

    def traverse_up(self, fid, depth=3):
        visited, result, queue = {fid}, [], [(fid, 0)]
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

    def provenance(self, fid):
        return [e["source_id"] for e in self._edges
                if e["target_id"] == fid and e["relation"] == "generalizes"]

    def compute_all_abstraction_scores(self):
        # 单测不依赖 FakeGraph 的抽象度算法（runtime 不用它）；返回空映射。
        return {}

    def decay_edges(self, factor=0.98):
        for e in self._edges:
            e["weight"] *= factor
        self._edges = [e for e in self._edges if e["weight"] >= 0.1]

    def edge_count(self):
        return len(self._edges)

    def dump(self):
        return [{"src": e["source_id"][:8], "tgt": e["target_id"][:8],
                 "rel": e["relation"], "w": round(e["weight"], 2)}
                for e in self._edges]

    def all_edges(self):
        return [{"src": e["source_id"], "tgt": e["target_id"],
                 "rel": e["relation"], "w": e["weight"]} for e in self._edges]

    def get_meta(self, key, default=None):
        return self._meta.get(key, default)

    def set_meta(self, key, value):
        self._meta[key] = str(value)
