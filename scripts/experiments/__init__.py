"""experiments：实验设计与效果分析（V1.2 第 12 章）。

- design：Experiment 数据结构与 12.7 假设披露
- groups：处理组/对照组与前后窗口
- did：DID 双重差分（第 12.3 节）
"""

from .design import (
    DISCLOSURE_ASSUMPTIONS,
    make_experiment,
    validate_experiment,
    assumptions,
)
from . import groups, did

__all__ = [
    "DISCLOSURE_ASSUMPTIONS", "make_experiment", "validate_experiment", "assumptions",
    "groups", "did",
]
