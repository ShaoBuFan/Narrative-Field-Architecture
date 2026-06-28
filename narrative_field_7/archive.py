"""原始经历层：SQLite 持久化 + 衰减。"""
import sqlite3
import time
import uuid
from .config import CONFIG

# ══════════════════════════════════════════════════════════════
# 1. ExperienceArchive  ──  原始经历层
# ══════════════════════════════════════════════════════════════

class ExperienceArchive:
    """
    原始经历的持久化存储（SQLite）。

    压缩后不删除原文——这是 Memory Reconsolidation 的存储前提：
    已被压缩的原始经历在高 retention 时仍可被重新激活并重新解读。

    衰减逻辑：retention 以 0.95^days 指数下降，低于 0.05 硬删除。
    """

    def __init__(self, db_path: str):
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS experiences (
                id         TEXT PRIMARY KEY,
                content    TEXT NOT NULL,
                retention  REAL DEFAULT 1.0,
                created_at INTEGER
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
        factor = CONFIG.archive.decay_factor ** days
        self._conn.execute("UPDATE experiences SET retention = retention * ?", (factor,))
        self._conn.execute("DELETE FROM experiences WHERE retention < ?",
                           (CONFIG.archive.delete_floor,))
        self._conn.commit()

    def get_fresh(self, min_retention: float | None = None) -> list[dict]:
        """取 retention 高于阈值的新鲜经历（可参与再固化）。"""
        if min_retention is None:
            min_retention = CONFIG.archive.fresh_min_retention
        rows = self._conn.execute(
            "SELECT id, content, retention FROM experiences "
            "WHERE retention >= ? ORDER BY created_at DESC",
            (min_retention,)
        ).fetchall()
        return [{"id": r[0], "content": r[1], "retention": r[2]} for r in rows]

    def count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM experiences").fetchone()[0]


