"""向量层：Chroma 存储 + 动态注意力检索。"""
import time
import uuid
import chromadb
import numpy as np
from sentence_transformers import SentenceTransformer

try:
    import torch
    _TORCH_AVAILABLE = True
except ImportError:
    _TORCH_AVAILABLE = False

from .config import (CONFIG, EMBED_MODEL, DEDUP_SIMILARITY_THRESHOLD,
                     RECENCY_DECAY_PER_HOUR, FRAGMENT_DECAY_FACTOR,
                     FRAGMENT_ARCHIVE_FLOOR, FRAGMENT_REACTIVATION_BOOST)
from .utils import _clamp, _get, _query
from .context import NarrativeContext

# encoder 单例缓存：多 NPC 共享同一 bge-m3，避免每个实例各加载一份（10-30s + 大内存）
_ENCODER_CACHE: dict[tuple[str, str], SentenceTransformer] = {}


def _get_encoder(model_path: str) -> SentenceTransformer:
    key = (model_path, "cuda" if _TORCH_AVAILABLE and __import__("torch").cuda.is_available() else "cpu")
    enc = _ENCODER_CACHE.get(key)
    if enc is None:
        device = key[1]
        print(f"[Store] 加载 {model_path} …")
        enc = SentenceTransformer(model_path, device=device)
        _ENCODER_CACHE[key] = enc
        print(f"[Store] encoder 就绪 | device={device}")
    return enc


# ══════════════════════════════════════════════════════════════
# 3. NarrativeStore  ──  向量层 + 动态注意力
# ══════════════════════════════════════════════════════════════

class NarrativeStore:
    """
    碎片向量存储（Chroma）+ 动态注意力检索。

    碎片元数据字段：
      abstraction_score  抽象度 [0,1]，由图结构派生（reorganize ④ 步）
      importance         重要度 [0,1]，由入度派生（reorganize ⑤ 步）
      emotional_weight   情感权重 [-1,1]，由事件-信念边方向派生（reorganize ⑥ 步）
      confidence         置信度 [0,1]，仅在生成时由 LLM 提供
      fragment_type      neutral / seed / pattern / contradiction / tension / goal / archived
      strength           信念/目标强度 [0,1]（neutral 碎片无意义）
      valence            "pursue" / "avoid"（仅 goal 有意义）
      retention          留存率 [0,1]，衰减后耗尽则软删除
      created_at         UNIX 时间戳
      last_activated     上次被 activate 的时间戳（用于 recency 计算）

    注意力公式：
      attention = relevance
                × (1 + 0.5·importance)
                × (1 + 0.8·|emotional_weight|)
                × (1 + recency_bonus)
                × retention
    """

    def __init__(self, name: str, persist_path: str):
        self._chroma = chromadb.PersistentClient(path=persist_path)
        self._col    = self._chroma.get_or_create_collection(
            name=name, metadata={"hnsw:space": "cosine"}
        )
        self._enc = _get_encoder(EMBED_MODEL)
        print(f"[Store] 就绪 | Fragment={self._col.count()}")

    # ── 写入 ─────────────────────────────────

    def add(
        self,
        content:           str,
        abstraction_score: float = 0.0,
        importance:        float = 0.5,
        emotional_weight:  float = 0.0,
        confidence:        float = 1.0,
        fragment_type:     str   = "neutral",
        strength:          float = 0.5,
        valence:           str   = "",        # "pursue" / "avoid"，仅 goal 有效
    ) -> str:
        """
        添加碎片并存入向量库。

        importance / emotional_weight / strength 初始值仅作占位；
        真实值由 reorganize 循环的结构派生步骤覆写。
        LLM 不直接注入这些数值（confidence 除外）。
        """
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
                "valence":           valence,
                "retention":         1.0,
                "created_at":        now,
                "last_activated":    now,
            }],
        )
        _BADGE = {"contradiction": "⚡", "tension": "〰", "pattern": "◆",
                  "seed": "◇", "goal": "◎"}
        print(f"  [{_BADGE.get(fragment_type,'·')} "
              f"abs={abstraction_score:.2f} str={strength:.2f}] {content[:60]}")
        return fid

    def update_metadata(self, fid: str, **patch):
        """部分更新 metadata（embedding 和 document 不变）。"""
        res = _get(self._col, ids=[fid], include=["metadatas"])
        if not res["ids"]:
            return
        meta = dict(res["metadatas"][0])
        meta.update(patch)
        self._col.update(ids=[fid], metadatas=[meta])

    def update_abstraction_score(self, fid: str, score: float):
        self.update_metadata(fid, abstraction_score=score)

    def update_strength(self, fid: str, strength: float):
        self.update_metadata(fid, strength=_clamp(strength))

    # ── 向量工具 ─────────────────────────────

    def get_embeddings_batch(self, ids: list[str]) -> dict[str, np.ndarray]:
        """批量拉取 embedding（用于 NarrativeContext 语义中心计算和图扩展语义轴打分）。"""
        if not ids:
            return {}
        res = _get(self._col, ids=ids, include=["embeddings"])
        return {fid: np.array(e, dtype=np.float32)
                for fid, e in zip(res["ids"], res["embeddings"])}

    def build_context(self, frags: list[dict]) -> NarrativeContext:
        """
        从激活碎片集合构建当前叙事上下文。

        emotional_tone  = Σ(emo × weight) / Σ(weight)
        semantic_center = normalize(Σ(embedding × weight))

        weight 取 field_activation（ActivationRuntime.activation_snapshot
        产出的键名）优先，取不到则退回遗留键名 attention（NarrativeStore.activate
        产出的键名），两者都取不到才用 1.0。

        v8.0 修正：此前只认 attention 键，但唯一调用方 ActivationRuntime.mood()
        传入的 frags 用的是 field_activation 键，键名不匹配导致静默 fallback
        成所有碎片权重均为 1.0——mood() 从 v7.4 引入起就没有真正按激活强度
        加权过，是未加权平均，而非文档声称的"激活强度加权"。
        """
        if not frags:
            return NarrativeContext(0.0, None)

        def _w(f: dict) -> float:
            return f.get("field_activation", f.get("attention", 1.0))

        total_w = sum(_w(f) for f in frags)
        tone = sum(
            f["metadata"].get("emotional_weight", 0.0) * _w(f)
            for f in frags
        ) / max(total_w, 1e-6)

        emb_map = self.get_embeddings_batch([f["id"] for f in frags])
        embs, weights = [], []
        for f in frags:
            e = emb_map.get(f["id"])
            if e is not None:
                embs.append(e)
                weights.append(_w(f))

        center = None
        if embs:
            w   = np.array(weights, dtype=np.float32)
            raw = (np.stack(embs) * w[:, None]).sum(axis=0)
            nrm = np.linalg.norm(raw)
            center = raw / nrm if nrm > 1e-6 else raw

        return NarrativeContext(float(tone), center)

    def find_similar(self, content: str, threshold: float = DEDUP_SIMILARITY_THRESHOLD) -> str | None:
        """碎片去重：返回高度相似已有碎片的 id，无则 None。"""
        if self._col.count() == 0:
            return None
        emb = self._enc.encode(content, normalize_embeddings=True).tolist()
        res = _query(self._col, query_embeddings=[emb], n_results=1, include=["distances"])
        if res["ids"][0] and (1.0 - res["distances"][0][0]) >= threshold:
            return res["ids"][0][0]
        return None

    # ── 检索 ─────────────────────────────────

    def activate(self, query: str, top_k: int = 8, write_recency: bool = True) -> list[dict]:
        """
        动态注意力检索（Focus Engine）。

        先用 Chroma 向量检索拉取候选集（top_k × 3 以补偿归档碎片的缺口），
        过滤 archived 碎片，按注意力公式重新排序后返回 top_k。

        write_recency=True 时：被命中的碎片 last_activated 更新，retention 回血。
        write_recency=False 时：只读，用于离线分析场景（不污染 recency 状态）。
        """
        if self._col.count() == 0:
            return []
        emb     = self._enc.encode(query, normalize_embeddings=True).tolist()
        fetch_k = min(top_k * 3, self._col.count())
        res = _query(self._col,
            query_embeddings=[emb],
            n_results=fetch_k,
            include=["documents", "metadatas", "distances"],
        )
        now = int(time.time())
        fragments: list[dict] = []
        for i, doc in enumerate(res["documents"][0]):
            fid  = res["ids"][0][i]
            meta = dict(res["metadatas"][0][i])
            if meta.get("fragment_type") == "archived":
                continue
            rel = 1.0 - res["distances"][0][i]
            fragments.append({"id": fid, "content": doc, "metadata": meta, "relevance": rel})
            if write_recency:
                meta["last_activated"] = now
                meta["retention"] = min(1.0, meta.get("retention", 1.0)
                                        + FRAGMENT_REACTIVATION_BOOST)
                self._col.update(ids=[fid], metadatas=[meta])
            if len(fragments) >= top_k:
                break

        for f in fragments:
            m = f["metadata"]
            hours = max(0.0, (now - m.get("last_activated", now)) / 3600.0)
            att = CONFIG.attention
            f["attention"] = (
                max(f["relevance"], 0.0)
                * (1 + att.importance_coef * m.get("importance", 0.5))
                * (1 + att.emotion_coef   * abs(m.get("emotional_weight", 0.0)))
                * (1 + RECENCY_DECAY_PER_HOUR ** hours)
                * max(m.get("retention", 1.0), att.min_retention)
            )
        return sorted(fragments, key=lambda x: x["attention"], reverse=True)

    # ── 批量读取 ─────────────────────────────

    def get_by_ids(self, ids: list[str]) -> list[dict]:
        if not ids:
            return []
        res = _get(self._col, ids=ids, include=["documents", "metadatas"])
        return [{"id": res["ids"][i], "content": res["documents"][i],
                 "metadata": res["metadatas"][i]}
                for i in range(len(res["ids"]))]

    def get_since(self, timestamp: int, limit: int = 60) -> list[dict]:
        res = _get(self._col,
            where={"created_at": {"$gte": timestamp}},
            include=["documents", "metadatas"],
            limit=limit,
        )
        items = [{"id": res["ids"][i], "content": res["documents"][i],
                  "metadata": res["metadatas"][i]}
                 for i in range(len(res["ids"]))]
        if len(items) >= limit:
            print(f"  [Store] get_since 命中 limit={limit}，可能有碎片被截断")
        return items

    def get_by_type(self, types: list[str], limit: int = 40) -> list[dict]:
        res = _get(self._col,
            where={"fragment_type": {"$in": types}},
            include=["documents", "metadatas"],
            limit=limit,
        )
        return [{"id": res["ids"][i], "content": res["documents"][i],
                 "metadata": res["metadatas"][i]}
                for i in range(len(res["ids"]))]

    def get_all(self, limit: int = 200, active_only: bool = True) -> list[dict]:
        total = self._col.count()
        res   = _get(self._col, include=["documents", "metadatas"], limit=limit)
        items = [{"id": res["ids"][i], "content": res["documents"][i],
                  "metadata": res["metadatas"][i]}
                 for i in range(len(res["ids"]))]
        if active_only:
            items = [it for it in items if it["metadata"].get("fragment_type") != "archived"]
        if total > limit:
            print(f"  [Store] get_all 截断：共 {total}，仅返回 {limit}")
        return items

    def count(self) -> int:
        return self._col.count()

    def count_active(self) -> int:
        if self._col.count() == 0:
            return 0
        all_meta = _get(self._col, include=["metadatas"])["metadatas"]
        return sum(1 for m in all_meta if m.get("fragment_type") != "archived")

    # ── 衰减 ─────────────────────────────────

    def decay_fragments(self, factor: float = FRAGMENT_DECAY_FACTOR,
                        floor: float = FRAGMENT_ARCHIVE_FLOOR) -> int:
        """
        碎片衰减：所有未归档碎片 retention × factor。
        低于 floor 时软删除（fragment_type → "archived"），移出检索，保留数据。

        常被 activate 命中的碎片会因 FRAGMENT_REACTIVATION_BOOST 回血而长期留存；
        被遗忘的碎片 retention 逐渐归零后淡出（但 ExperienceArchive 中的原文仍在）。
        返回本次归档的碎片数。
        """
        if self._col.count() == 0:
            return 0
        res      = _get(self._col, include=["metadatas"])
        archived = 0
        for i, fid in enumerate(res["ids"]):
            meta = dict(res["metadatas"][i])
            if meta.get("fragment_type") == "archived":
                continue
            new_ret = meta.get("retention", 1.0) * factor
            if new_ret < floor:
                meta["fragment_type"] = "archived"
            meta["retention"] = new_ret
            self._col.update(ids=[fid], metadatas=[meta])
            if meta["fragment_type"] == "archived":
                archived += 1
        return archived
