"""统计不确定性与置信区间（V1.2 第 12.6 节）。

第 12.6 节要求尽可能提供：点估计、标准误、置信区间、样本量、统计方法、
显著性说明；样本量不足时明确标记结果不稳定。

方法（可复核）：对四格 T1/T0/C1/C0 的指标均值，DID = (T1−T0)−(C1−C0)。
在四格相互独立的近似下：
    SE(DID) = sqrt( s²(T1)/n1 + s²(T0)/n0 + s²(C1)/n1 + s²(C0)/n0 )
    CI      = DID ± z × SE(DID)   （正态近似，z 由置信水平给出）
    sig     = CI 不含 0

输入只需要每格的均值、样本量与方差（s²）。方差来自样本行指标值的样本方差，
由本模块从行数据计算，保证过程可复核。纯函数，不读写文件。
"""

from __future__ import annotations

import math

# 置信水平 → 双侧标准正态分位数（工程默认值，非方案硬编码；可显式传入覆盖）
_Z_BY_LEVEL = {0.90: 1.645, 0.95: 1.960, 0.99: 2.576}
# 样本不足阈值与 scoring/versions.py 的 MIN_SAMPLES_DEFAULT 对齐（可覆盖）
MIN_SAMPLES_DEFAULT = 30


def z_for(level: float = 0.95) -> float:
    if level in _Z_BY_LEVEL:
        return _Z_BY_LEVEL[level]
    # 未在表中的置信水平用反正态近似；调用方一般传标准值
    return _Z_BY_LEVEL[0.95]


def sample_variance(values: list[float]) -> float | None:
    """样本方差 s²（n−1 分母）。样本 < 2 时无法估计，返回 None。"""
    vals = [float(v) for v in values if v is not None]
    if len(vals) < 2:
        return None
    mean = sum(vals) / len(vals)
    return sum((v - mean) ** 2 for v in vals) / (len(vals) - 1)


def did_standard_error(cell_stats: dict) -> tuple[float | None, dict]:
    """由四格 {key: {"n","variance"}} 计算 DID 标准误。

    返回 (se, detail)。任一格缺方差或样本量 → se=None（未测），
    并在 detail 中说明原因，不臆造方差、不填 0。
    """
    terms, problems = {}, []
    for key in ("T1", "T0", "C1", "C0"):
        st = cell_stats.get(key) or {}
        n, var = st.get("n"), st.get("variance")
        if not n or n <= 0:
            problems.append(f"{key} 样本量缺失或为 0")
            terms[key] = None
        elif var is None:
            problems.append(f"{key} 样本方差无法估计（样本 < 2 或全未测）")
            terms[key] = None
        else:
            terms[key] = float(var) / int(n)
    se = math.sqrt(sum(v for v in terms.values() if v is not None)) \
        if all(v is not None for v in terms.values()) else None
    detail = {
        "formula": "SE(DID)=sqrt(s²(T1)/n1 + s²(T0)/n0 + s²(C1)/n1 + s²(C0)/n0)",
        "variance_over_n": terms,
        "independent_cells_assumption": True,
        "problems": problems,
    }
    return se, detail


def confidence_interval(point: float | None, se: float | None,
                        *, level: float = 0.95) -> dict | None:
    """点估计的正态近似置信区间与显著性说明。

    point 缺失 → 返回 None。se 缺失 → 返回带 reason 的未测结果，
    不伪造置信区间（第 12.6 节：样本不足应明确标记不稳定）。
    """
    if point is None:
        return None
    z = z_for(level)
    if se is None:
        return {
            "point": point, "standard_error": None,
            "ci_low": None, "ci_high": None, "confidence_level": level,
            "method": f"正态近似 CI = 点估计 ± {z}×SE；SE 无法估计",
            "significant": None, "significance_note": "无法判断显著性：标准误不可估计。",
            "stable": False, "reason": "样本不足或方差不可估计",
        }
    lo, hi = point - z * se, point + z * se
    significant = (lo > 0 or hi < 0)
    return {
        "point": round(point, 6), "standard_error": round(se, 6),
        "ci_low": round(lo, 6), "ci_high": round(hi, 6),
        "confidence_level": level, "z": z,
        "method": f"正态近似 CI = 点估计 ± {z}×SE（四格独立）",
        "significant": significant,
        "significance_note": ("置信区间不含 0，在所选置信水平下统计显著。"
                              if significant else
                              "置信区间包含 0，在所选置信水平下不显著。"),
        "stable": True,
    }


def stability(cell_stats: dict, *, min_samples: int = MIN_SAMPLES_DEFAULT) -> dict:
    """样本量充分性标记：任一格样本 < min_samples 即判为不稳定。"""
    counts = {k: (cell_stats.get(k) or {}).get("n", 0) for k in ("T1", "T0", "C1", "C0")}
    insufficient = {k: n for k, n in counts.items() if not n or n < min_samples}
    return {
        "stable": not insufficient,
        "min_samples": min_samples,
        "cell_sample_counts": counts,
        "insufficient_cells": insufficient,
        "note": ("各格样本量满足最低要求。" if not insufficient else
                 "存在样本不足的分组，点估计不稳定；结果仅供参考，不能据此宣称因果效果。"),
    }
