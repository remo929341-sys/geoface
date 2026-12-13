"""实验指标口径注册表（V1.2 第 12.4 节）。

第 12.4 节要求「所有指标必须有明确的计算口径」。本模块只声明口径并从既有
数据结构取值——采样指标取 sample.aggregate 输出，评分取 scoring/ScoreService
输出，引用质量取 Evidence，事实准确率取 factcheck。不发明新的采集逻辑，
不读写文件。缺失返回 None（未测），不自动填 0（第 11.7 / 20.4 节诚实纪律）。
"""

from __future__ import annotations

# 第 12.4 节建议的九类指标。
# source 指明取值来源；kind=rate 为 0-1 比率，kind=score 为 0-100 分。
METRIC_DEFINITIONS: dict[str, dict] = {
    "brand_mention_rate": {
        "label": "品牌提及率",
        "kind": "rate",
        "source": "sample.aggregate[*].mention_rate",
        "definition": "各平台聚合的品牌提及率按平台样本数加权平均；排除点名品牌题与 excluded 样本。",
    },
    "brand_recommend_rate": {
        "label": "品牌推荐率",
        "kind": "rate",
        "source": "sample.aggregate[*].recommend_rate",
        "definition": "各平台 R4/R5 推荐占比按平台样本数加权平均；旧样本未标注时该平台记未测。",
    },
    "first_choice_rate": {
        "label": "首选推荐率",
        "kind": "rate",
        "source": "sample.aggregate[*].first_choice_rate",
        "definition": "各平台 R5 首选推荐占比按平台样本数加权平均。",
    },
    "citation_coverage": {
        "label": "引用覆盖率",
        "kind": "rate",
        "source": "sample.aggregate[*].own_domain_cite_rate",
        "definition": "回答中引用自有域名的样本占比，按平台样本数加权平均；未配置站点记未测。",
    },
    "citation_quality": {
        "label": "引用质量",
        "kind": "score",
        "source": "evidence[*].evidence_grade",
        "definition": "证据等级 A/B/C/D/E 映射 100/80/60/40/20 后取算术平均；无证据记未测。",
    },
    "fact_accuracy": {
        "label": "事实准确率",
        "kind": "rate",
        "source": "factcheck[*].passed",
        "definition": "事实核对通过项 / 核对项总数；无核对项记未测。",
    },
    "bgs": {
        "label": "BGS",
        "kind": "score",
        "source": "score.bgs",
        "definition": "品牌可见性评分（第 11.2 节），取该窗口/分组内评分记录的算术平均。",
    },
    "grs": {
        "label": "GRS",
        "kind": "score",
        "source": "score.grs",
        "definition": "站点质量评分（第 11.3 节），取该窗口/分组内评分记录的算术平均。",
    },
    "gas": {
        "label": "GAS",
        "kind": "score",
        "source": "score.gas",
        "definition": "答案质量评分（第 11.4 节），取该窗口/分组内评分记录的算术平均。",
    },
}

_GRADE_SCORE = {"A": 100.0, "B": 80.0, "C": 60.0, "D": 40.0, "E": 20.0}


def metric_names() -> list[str]:
    return list(METRIC_DEFINITIONS)


def definition_of(name: str) -> dict | None:
    return METRIC_DEFINITIONS.get(name)


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 6) if values else None


def _weighted_from_aggregate(agg: dict, field: str) -> float | None:
    """按平台样本数对某聚合字段加权平均；字段为 None 的平台视为未测、排除。"""
    num = den = 0.0
    for plat in agg.values():
        if not isinstance(plat, dict):
            continue
        val = plat.get(field)
        n = plat.get("samples", 0) or 0
        if val is None or n <= 0:
            continue
        num += float(val) * n
        den += n
    return round(num / den, 6) if den else None


def compute(name: str, *, aggregate: dict | None = None,
            evidence: list[dict] | None = None,
            factcheck: list[dict] | None = None,
            scores: list[dict] | None = None) -> float | None:
    """按 12.4 口径计算单个指标值；数据缺失返回 None（未测）。

    aggregate : sample.aggregate(rows, cfg) 的输出（按平台）
    evidence  : Evidence 记录列表
    factcheck : 事实核对记录列表（每项含 passed 布尔）
    scores    : Score 记录列表（含 bgs/grs/gas）
    """
    if name not in METRIC_DEFINITIONS:
        raise KeyError(f"未定义的实验指标：{name}")

    if name == "brand_mention_rate":
        return _weighted_from_aggregate(aggregate or {}, "mention_rate")
    if name == "brand_recommend_rate":
        return _weighted_from_aggregate(aggregate or {}, "recommend_rate")
    if name == "first_choice_rate":
        return _weighted_from_aggregate(aggregate or {}, "first_choice_rate")
    if name == "citation_coverage":
        return _weighted_from_aggregate(aggregate or {}, "own_domain_cite_rate")
    if name == "citation_quality":
        vals = [_GRADE_SCORE[e["evidence_grade"]] for e in (evidence or [])
                if isinstance(e, dict) and e.get("evidence_grade") in _GRADE_SCORE]
        return _mean(vals)
    if name == "fact_accuracy":
        items = [f for f in (factcheck or []) if isinstance(f, dict) and "passed" in f]
        if not items:
            return None
        return round(sum(1 for f in items if f.get("passed")) / len(items), 6)
    if name in ("bgs", "grs", "gas"):
        vals = [float(s[name]) for s in (scores or [])
                if isinstance(s, dict) and s.get(name) is not None]
        return _mean(vals)
    return None
