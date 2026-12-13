"""BGS：品牌生成式搜索表现评分（方案第 11.2 节）。

维度与权重：V 可见度 20% / R 推荐表现 20% / C 引用质量 20% /
A 事实准确性 20% / K 跨平台一致性 10% / S 时间稳定性 10%。
纯函数，不读写文件；维度观测来自 aggregate / factcheck 的既有口径。
"""

from __future__ import annotations

from . import versions as V

ANALYZER_VERSION = "1.0"


def dims_from_observations(agg_by_platform: dict | None = None,
                           factcheck: list | None = None,
                           multi_period_rates: list | None = None) -> dict:
    """把既有派生指标映射成 BGS 六维观测（0–100，缺失为 None）。

    映射口径（比例型一律 Observed/Target×100，见第 11.6 节）：
      V = 非点名样本的品牌提及率
      R = 基于 R0–R5 的推荐率（recommend_rate）；旧样本无标注则 None
      C = 自有域名被引用率
      A = 人工 factcheck 中「一致」占比（无记录则 None，不臆造）
      K = 跨平台提及率的极差一致性：100×(1−(max−min))，仅 ≥2 平台可测
      S = 多期提及率的极差稳定性：100×(1−(max−min))，仅 ≥2 期可测
    """
    dims = {k: None for k in V.BGS_WEIGHTS}
    plat = agg_by_platform or {}
    rates = [p["mention_rate"] for p in plat.values()
             if isinstance(p, dict) and p.get("mention_rate") is not None]
    if rates:
        dims["V"] = V.pct(sum(rates) / len(rates) * 100)

        rec = [p["recommend_rate"] for p in plat.values()
               if isinstance(p, dict) and p.get("recommend_rate") is not None]
        if rec:
            dims["R"] = V.pct(sum(rec) / len(rec) * 100)

        own = [p["own_domain_cite_rate"] for p in plat.values()
               if isinstance(p, dict) and p.get("own_domain_cite_rate") is not None]
        if own:
            dims["C"] = V.pct(sum(own) / len(own) * 100)

    checked = [f for f in (factcheck or []) if f.get("state") in ("一致", "被说错", "缺失")]
    if checked:
        dims["A"] = V.pct(sum(1 for f in checked if f["state"] == "一致") / len(checked) * 100)

    if len(rates) >= 2:
        dims["K"] = V.pct((1 - (max(rates) - min(rates))) * 100)
    if multi_period_rates and len(multi_period_rates) >= 2:
        vals = [r for r in multi_period_rates if r is not None]
        if len(vals) >= 2:
            dims["S"] = V.pct((1 - (max(vals) - min(vals))) * 100)
    return dims


def compute(dims: dict, sample_count: int = 0, **meta) -> dict:
    """按第 11.2 节公式计算 BGS。dims 为六维观测（0–100 或 None）。"""
    values = {k: dims.get(k) for k in V.BGS_WEIGHTS}
    return V.make_result("bgs", values, V.BGS_WEIGHTS, sample_count,
                         analyzer_version=meta.pop("analyzer_version", ANALYZER_VERSION), **meta)
