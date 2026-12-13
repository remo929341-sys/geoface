"""V1.2 阶段 5：GEO 评分版本、权重与通用计算规则（方案第 11 章）。

纯函数层：不读写文件、不调用仓库、不采样。三套评分（BGS/GRS/GAS）与综合分
共用同一套权重与缺失处理规则，保证「同版本 + 同输入 → 同分数」，
使历史评分复算一致率可达 100%（第 11.8 节）。

诚实纪律（第 11.1 / 11.7 节）：
- 缺失维度记 None，不自动当 0；
- 加权时只对已测维度重新归一权重；
- 全部未测 → NOT_MEASURED；样本不足或部分未测 → PROVISIONAL。
"""

from __future__ import annotations

SCORE_VERSION = "1.0"
WEIGHT_VERSION = "1.0"
ANALYZER_VERSION = "1.0"

STATUS_SCORED = "SCORED"
STATUS_PROVISIONAL = "PROVISIONAL"
STATUS_NOT_MEASURED = "NOT_MEASURED"

# 第 11.2 节 BGS：V/R/C/A 各 20%，K/S 各 10%
BGS_WEIGHTS = {"V": 0.20, "R": 0.20, "C": 0.20, "A": 0.20, "K": 0.10, "S": 0.10}
# 第 11.3 节 GRS
GRS_WEIGHTS = {
    "Crawl": 0.15, "Content": 0.20, "Semantic": 0.20,
    "FactConsistency": 0.20, "Sources": 0.15, "Technical": 0.10,
}
# 第 11.4 节 GAS
GAS_WEIGHTS = {
    "SourceQuality": 0.25, "Coverage": 0.20, "Position": 0.15,
    "FactConsistency": 0.15, "Freshness": 0.10, "Independence": 0.15,
}
# 第 11.5 节 综合 GEO 指数
OVERALL_WEIGHTS = {"bgs": 0.60, "grs": 0.25, "gas": 0.15}

# 第 11.7 节要求「样本充分 → SCORED」，但方案未规定具体数值。
# 这是可覆盖的工程默认值，不是方案给定的硬门槛。
MIN_SAMPLES_DEFAULT = 30


def clamp(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    """把结果限制在规定范围内（第 11.6 节）。"""
    return max(lo, min(hi, float(value)))


def pct(value: float) -> float:
    """把观测归一结果限制在 0–100 并保留两位，避免浮点尾差扩散到评分。"""
    return round(clamp(value), 2)


def proportion(observed: float | None, target: float | None) -> float | None:
    """第 11.6 节比例型标准化：Observed / Target × 100，越界截断到 0–100。

    观测值或目标缺失、目标 <= 0 时返回 None（未测），绝不当作 0 分。
    """
    if observed is None or target is None or target <= 0:
        return None
    return round(clamp(observed / target * 100.0), 2)


def weighted_score(values: dict, weights: dict) -> tuple:
    """对已测维度加权平均；缺失维度的权重重新归一摊到已测维度。

    返回 (score | None, measured: list, missing: list, weight_sum: float)。
    全部未测时 score 为 None（不是 0）。
    """
    measured: list[str] = []
    missing: list[str] = []
    parts: list[tuple[float, float]] = []
    for name in weights:
        v = values.get(name)
        if v is None:
            missing.append(name)
            continue
        measured.append(name)
        parts.append((clamp(v), float(weights[name])))
    if not parts:
        return None, measured, missing, 0.0
    wsum = sum(w for _, w in parts)
    if wsum <= 0:
        return None, measured, missing, 0.0
    score = clamp(sum(v * w for v, w in parts) / wsum)
    return round(score, 2), measured, missing, round(wsum, 6)


def determine_status(score, measured: list, missing: list,
                     sample_count: int, min_samples: int = MIN_SAMPLES_DEFAULT) -> str:
    """第 11.7 节评分状态：全测且样本足 SCORED；部分测或样本不足 PROVISIONAL；全未测 NOT_MEASURED。"""
    if score is None or not measured:
        return STATUS_NOT_MEASURED
    if missing or sample_count < min_samples:
        return STATUS_PROVISIONAL
    return STATUS_SCORED


def make_result(key: str, values: dict, weights: dict, sample_count: int,
                *, min_samples: int = MIN_SAMPLES_DEFAULT,
                score_version: str = SCORE_VERSION,
                weight_version: str = WEIGHT_VERSION,
                analyzer_version: str = ANALYZER_VERSION,
                sample_set_version: str | None = None,
                calculated_at: str | None = None) -> dict:
    """组装一份可复算的评分结果：分数 + 状态 + 维度 + 权重 + 版本元数据。"""
    score, measured, missing, wsum = weighted_score(values, weights)
    return {
        key: score,
        "status": determine_status(score, measured, missing, sample_count, min_samples),
        "dimensions": {
            name: (round(clamp(values[name]), 2) if values.get(name) is not None else None)
            for name in weights
        },
        "weights": dict(weights),
        "weight_sum_used": wsum,
        "measured": measured,
        "missing": missing,
        "sample_count": int(sample_count),
        "min_samples": int(min_samples),
        "score_version": score_version,
        "weight_version": weight_version,
        "analyzer_version": analyzer_version,
        "sample_set_version": sample_set_version,
        "calculated_at": calculated_at,
    }
