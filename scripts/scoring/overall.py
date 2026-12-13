"""综合 GEO 指数 = 0.60 BGS + 0.25 GRS + 0.15 GAS（方案第 11.5 节）。

综合分不能替代三个分项：结果同时回带三个分项值，供报告展示。
任一分项为 NOT_MEASURED 时，其权重重新归一（缺失不填 0）。
"""

from __future__ import annotations

from . import versions as V

SCORE_VERSION = "1.0"
WEIGHT_VERSION = "1.0"


def compute(bgs: dict | None, grs: dict | None, gas: dict | None,
            *, sample_set_version: str | None = None,
            calculated_at: str | None = None,
            score_version: str = SCORE_VERSION,
            weight_version: str = WEIGHT_VERSION) -> dict:
    """按第 11.5 节公式计算综合分。输入为 bgs/grs/gas 各自的 compute() 结果。"""
    parts = {"bgs": bgs, "grs": grs, "gas": gas}
    values = {k: (p.get(k) if isinstance(p, dict) else None) for k, p in parts.items()}
    scores, measured, missing, wsum = V.weighted_score(values, V.OVERALL_WEIGHTS)

    counts = [p.get("sample_count", 0) for p in parts.values() if isinstance(p, dict)]
    sample_count = min(counts) if counts else 0
    status = V.determine_status(scores, measured, missing, sample_count)

    return {
        "overall": scores,
        "status": status,
        "components": {k: values[k] for k in V.OVERALL_WEIGHTS},
        "dimensions": dict(values),
        "weights": dict(V.OVERALL_WEIGHTS),
        "weight_sum_used": wsum,
        "measured": measured,
        "missing": missing,
        "sample_count": int(sample_count),
        "min_samples": V.MIN_SAMPLES_DEFAULT,
        "score_version": score_version,
        "weight_version": weight_version,
        "sample_set_version": sample_set_version,
        "calculated_at": calculated_at,
    }
