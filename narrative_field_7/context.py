"""叙事上下文：对图扩展的双轴调制（情感轴 + 语义轴）。"""
from dataclasses import dataclass

import numpy as np
from .config import CONFIG
from .utils import _clamp

# ══════════════════════════════════════════════════════════════
# NarrativeContext
# ══════════════════════════════════════════════════════════════

@dataclass
class NarrativeContext:
    """
    当前叙事状态：对图扩展的边激活进行双轴调制。

    来源
      activate() 返回的 top-k 种子碎片的加权统计。

    情感轴（emotional_tone）
      当前情绪极性与目标碎片 emotional_weight 同号 → 边激活放大。
      异号 → 压缩。
      效果：悲伤/恐惧状态下更容易联想到其他负面记忆（mood-congruent retrieval）。

    语义轴（semantic_center）
      目标碎片 embedding 与当前语义中心越接近 → 额外放大。
      效果：当前关注"女儿安危"时，相关记忆的边激活强于无关记忆。

    contradicts 边不受任何轴调制——矛盾是客观图结构，不应被情绪屏蔽。
    """
    emotional_tone:  float               # [-1, +1]  负=恐惧/愤怒  正=信任/感激
    semantic_center: np.ndarray | None   # 当前语义中心（激活碎片 embedding 的 attention 加权均值）

    def emo_modulation(self, target_emo: float) -> float:
        """情感对齐系数：同极性放大，异极性压缩。"""
        m = CONFIG.modulation
        return _clamp(1.0 + m.emo_coef * self.emotional_tone * target_emo,
                      lo=m.emo_lo, hi=m.emo_hi)

    def sem_alignment(self, target_emb: np.ndarray | None) -> float:
        """语义对齐系数：与当前语义中心 cosine 越高，系数越大。"""
        if self.semantic_center is None or target_emb is None:
            return 1.0
        m = CONFIG.modulation
        return _clamp(1.0 + m.sem_coef * float(np.dot(target_emb, self.semantic_center)),
                      lo=m.sem_lo, hi=m.sem_hi)

    def __str__(self) -> str:
        label = ("负向" if self.emotional_tone < -0.2
                 else "正向" if self.emotional_tone > 0.2 else "中性")
        return f"tone={self.emotional_tone:+.2f}({label})"


