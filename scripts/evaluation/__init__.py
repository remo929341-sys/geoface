"""evaluation：实验指标与统计评估（V1.2 第 12 章）。

- metrics：第 12.4 节指标口径与取值
- statistics：第 12.5 节效果量（百分点 vs 百分比）
- confidence：第 12.6 节点估计/标准误/置信区间/显著性
"""

from . import metrics, statistics, confidence

__all__ = ["metrics", "statistics", "confidence"]
