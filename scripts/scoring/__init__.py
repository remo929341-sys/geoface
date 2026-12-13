"""V1.2 阶段 5：GEO 评分引擎包。

BGS / GRS / GAS / 综合分均为纯函数，不读写文件、不调仓库，保证可复算。
权重、版本与状态规则集中在 versions.py（方案第 11 章）。
"""

from . import bgs, gas, grs, overall, versions
from .versions import (
    BGS_WEIGHTS, GAS_WEIGHTS, GRS_WEIGHTS, OVERALL_WEIGHTS,
    SCORE_VERSION, STATUS_NOT_MEASURED, STATUS_PROVISIONAL, STATUS_SCORED,
    WEIGHT_VERSION, clamp, determine_status, proportion, weighted_score,
)

__all__ = [
    "bgs", "grs", "gas", "overall", "versions",
    "BGS_WEIGHTS", "GRS_WEIGHTS", "GAS_WEIGHTS", "OVERALL_WEIGHTS",
    "SCORE_VERSION", "WEIGHT_VERSION",
    "STATUS_SCORED", "STATUS_PROVISIONAL", "STATUS_NOT_MEASURED",
    "clamp", "proportion", "weighted_score", "determine_status",
]
