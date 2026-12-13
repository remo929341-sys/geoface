"""GRS：生成式搜索就绪度评分（方案第 11.3 节）。

维度与权重：Crawl 15% / Content 20% / Semantic 20% /
FactConsistency 20% / Sources 15% / Technical 10%。
纯函数，不读写文件；维度观测来自 audit 页面诊断的既有六维（满分见注释）。
"""

from __future__ import annotations

from . import versions as V

ANALYZER_VERSION = "1.0"

# audit.score_page 六维的满分（来自 scripts/audit.py）
_AUDIT_MAX = {"可抓取性": 15.0, "内容长度": 15.0, "结构规范": 20.0,
              "可抽取块": 25.0, "权威信号": 15.0, "对题性": 10.0}


def dims_from_audit(audit: dict | None, factcheck: list | None = None) -> dict:
    """把 audit 页面诊断（0–100 归一）映射成 GRS 六维观测。

    映射口径（各维按 audit 满分归一到 0–100，比例型见第 11.6 节）：
      Crawl           = 可抓取性 / 15
      Content         = 内容长度 / 15
      Semantic        = 可抽取块 / 25
      FactConsistency = 人工 factcheck 一致率（无记录 None，不臆造）
      Sources         = 权威信号 / 15（外部链接与权威 schema 信号）
      Technical       = 结构规范 / 20（H1/H2/段落/列表结构）
      （audit 的「对题性」不单列 GRS 维度，避免与 Content 重复计权）
    """
    dims = {k: None for k in V.GRS_WEIGHTS}
    pages = (audit or {}).get("pages") or []
    ok = [p for p in pages if isinstance(p, dict) and isinstance(p.get("dimensions"), dict)]

    if ok:
        def avg_of(audit_key: str):
            vals = [p["dimensions"].get(audit_key) for p in ok
                    if p["dimensions"].get(audit_key) is not None]
            if not vals:
                return None
            return V.pct(sum(vals) / len(vals) / _AUDIT_MAX[audit_key] * 100)

        dims["Crawl"] = avg_of("可抓取性")
        dims["Content"] = avg_of("内容长度")
        dims["Semantic"] = avg_of("可抽取块")
        dims["Sources"] = avg_of("权威信号")
        dims["Technical"] = avg_of("结构规范")

    checked = [f for f in (factcheck or []) if f.get("state") in ("一致", "被说错", "缺失")]
    if checked:
        dims["FactConsistency"] = V.pct(
            sum(1 for f in checked if f["state"] == "一致") / len(checked) * 100)
    return dims


def compute(dims: dict, sample_count: int = 0, **meta) -> dict:
    """按第 11.3 节公式计算 GRS。dims 为六维观测（0–100 或 None）。"""
    values = {k: dims.get(k) for k in V.GRS_WEIGHTS}
    return V.make_result("grs", values, V.GRS_WEIGHTS, sample_count,
                         analyzer_version=meta.pop("analyzer_version", ANALYZER_VERSION), **meta)
