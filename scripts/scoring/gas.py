"""GAS：生成式权威信源评分（方案第 11.4 节）。

维度与权重：SourceQuality 25% / Coverage 20% / Position 15% /
FactConsistency 15% / Freshness 10% / Independence 15%。
纯函数，不读写文件；维度观测来自 evidence 证据等级与 aggregate 引用口径。
"""

from __future__ import annotations

from . import versions as V

ANALYZER_VERSION = "1.0"

# 第 9.4 节证据等级 → 0–100 分映射（A 可直接验证 → E 无法独立验证）
_GRADE_SCORE = {"A": 100.0, "B": 80.0, "C": 60.0, "D": 40.0, "E": 20.0}


def dims_from_evidence(evidence: list | None = None,
                       agg_by_platform: dict | None = None,
                       factcheck: list | None = None) -> dict:
    """把证据记录映射成 GAS 六维观测（0–100，缺失为 None）。

    映射口径（比例型见第 11.6 节）：
      SourceQuality   = 证据等级得分均值（A–E → 100/80/60/40/20）
      Coverage        = 有自有域名被引用的平台占比
      Position        = 暂无可定位的引用位置观测 → None（不臆造）
      FactConsistency = 人工 factcheck 一致率（无记录 None）
      Freshness       = evidence 仅当前日期文件，无可比时效口径 → None
      Independence    = 需人工判定信源独立性 → None（不臆造）
    """
    dims = {k: None for k in V.GAS_WEIGHTS}
    evs = [e for e in (evidence or []) if isinstance(e, dict)
           and e.get("evidence_grade") in _GRADE_SCORE]
    if evs:
        dims["SourceQuality"] = V.pct(
            sum(_GRADE_SCORE[e["evidence_grade"]] for e in evs) / len(evs))

    plat = agg_by_platform or {}
    if plat:
        cov = [p for p in plat.values() if isinstance(p, dict)
               and p.get("own_domain_cite_rate") is not None]
        if cov:
            dims["Coverage"] = V.pct(
                sum(1 for p in cov if p["own_domain_cite_rate"] > 0) / len(cov) * 100)

    checked = [f for f in (factcheck or []) if f.get("state") in ("一致", "被说错", "缺失")]
    if checked:
        dims["FactConsistency"] = V.pct(
            sum(1 for f in checked if f["state"] == "一致") / len(checked) * 100)
    return dims


def compute(dims: dict, sample_count: int = 0, **meta) -> dict:
    """按第 11.4 节公式计算 GAS。dims 为六维观测（0–100 或 None）。"""
    values = {k: dims.get(k) for k in V.GAS_WEIGHTS}
    return V.make_result("gas", values, V.GAS_WEIGHTS, sample_count,
                         analyzer_version=meta.pop("analyzer_version", ANALYZER_VERSION), **meta)
