"""通用工具：clamp、Chroma 类型窄化包装、集合名安全映射。"""
import hashlib
import re
from typing import Any

# ══════════════════════════════════════════════════════════════
# 工具
# ══════════════════════════════════════════════════════════════

def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _get(col, **kwargs: Any) -> dict:
    """Chroma collection.get 的类型窄化包装：stub 标返回 Optional，实际恒非 None。"""
    res = col.get(**kwargs)
    assert res is not None
    return res


def _query(col, **kwargs: Any) -> dict:
    """Chroma collection.query 的类型窄化包装：stub 标返回 Optional，实际恒非 None。"""
    res = col.query(**kwargs)
    assert res is not None
    return res


def _safe_chroma_name(raw: str) -> str:
    """Chroma 集合名只允许 [a-zA-Z0-9._-]，中文名做 MD5 映射。"""
    import hashlib, re
    slug = re.sub(r"[^a-zA-Z0-9._-]", "_", raw.lower().strip())
    slug = re.sub(r"^[^a-zA-Z0-9]+|[^a-zA-Z0-9]+$", "", slug)
    if 3 <= len(slug) <= 512:
        return slug
    digest = hashlib.md5(raw.encode()).hexdigest()[:16]
    return f"npc_{digest}"


