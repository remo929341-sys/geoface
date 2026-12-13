"""推荐等级分析器（V1.2 第 10.3 节 R0–R5）。

规则通道实现：只回答「回答里有几个候选品牌、品牌被推荐到什么程度」，
不负责采样、不读写文件、不调用 LLM（语义判断是后续子任务）、不写回原始回答。

设计原则（V1.2 10.3）：
  - 提到品牌 ≠ 推荐；只有出现推荐语义才进入 R2 以上。
  - 关键词不是唯一依据：条件/候选/首选要分级，负面语境不能算正向推荐。
  - 低置信度一律 needs_review，交人工审核，规则不擅自定案。

这是纯函数式分析器：同一回答 + 同一版本 → 同一结果，可独立复算。
"""

from __future__ import annotations

import re

ANALYZER_VERSION = "1.0"

# V1.2 10.3 的 R0–R5 等级与建议数值，专家判断依据，不随单条样本变化。
RECOMMENDATION_LEVELS: dict[str, float] = {
    "R0": 0.00,  # 未出现
    "R1": 0.20,  # 仅提及
    "R2": 0.40,  # 候选品牌
    "R3": 0.65,  # 条件推荐
    "R4": 0.85,  # 明确推荐
    "R5": 1.00,  # 首选或明确第一
}

_SENT_END = "。！？!?\n；;"
_SENT_RE = re.compile(r"[^。！？!?\n；;]+[。！？!?\n；;]?")

# 首选/明确第一：最高等级。中文按「最/首/第一」+推荐语义判定。
_FIRST = re.compile(
    r"最(推荐|好|适合|优选|佳)|首选|首推|第一(选择|名|位)?|"
    r"top ?1|number one|the best|most recommend(ed)?|first choice|go-to",
    re.IGNORECASE,
)
# 明确推荐
_EXPLICIT = re.compile(
    r"推荐|建议(选择|使用|用|考虑)?|值得(选择|购买|考虑|入手)|强(烈|力)?(推荐|建议)|"
    r"优选|recommend(ed)?|suggest|would pick",
    re.IGNORECASE,
)
# 条件推荐：带条件、场景、预算等限定
_CONDITIONAL = re.compile(
    r"如果|若|在.{0,12}(情况|场景|预算|需求|条件)|适合|可以考虑|看你的|取决于|"
    r"depending on|if you|when you|suitable for|depends on",
    re.IGNORECASE,
)
# 候选：列举、之一、可选
_CANDIDATE = re.compile(
    r"之一|候选|可选|比如|例如|包括|其中|选项|among|one of|options? include|such as|"
    r"alternatives? (include|are)",
    re.IGNORECASE,
)
# 负面语境：出现这些线索时，品牌名不能被当成正向推荐
_NEGATIVE = re.compile(
    r"不推荐|不建议|避雷|缺点|劣势|投诉|差评|跑路|骗局|割韭菜|不靠谱|慎用|翻车|"
    r"已倒闭|停止运营|维权|退款难|别买|谨慎|not recommended|avoid|scam|complaints?|"
    r"lawsuit|shut ?down|worse than|downsides?|don'?t (buy|use)",
    re.IGNORECASE,
)
# 否定紧邻：品牌名所在小句内的「不是/并非/不属于」等（与 NEG_CUES 分开，
# 前者是评价性负面，后者是否定提及本身）
_NEGATE = re.compile(r"不是|并非|不属于|不同于|not |isn't|aren't", re.IGNORECASE)

_EVIDENCE_LIMIT = 4
_QUOTE_LIMIT = 240


class RecommendationAnalyzer:
    """规则通道推荐等级分析器（独立版本 1.0，不依赖 LLM 与文件系统）。"""

    version = ANALYZER_VERSION

    def analyze(self, answer: str, brand_name: str, aliases: list[str] | None = None) -> dict:
        """分析单个品牌在回答中的推荐等级。

        返回字段（V1.2 10.4 输出规范的子集，规则通道）：
          brand, mentioned, recommendation_level, recommendation_score,
          confidence, evidence[{quote, reason}], needs_review, analyzer_version
        """
        names = [n for n in ([brand_name] + list(aliases or [])) if n]
        if not answer or not names:
            return self._empty(brand_name, mentioned=False)

        sentences = [s.strip() for s in _SENT_RE.findall(answer) if s.strip()]
        hits = [s for s in sentences if self._has_alias(s, names)]
        if not hits:
            return self._empty(brand_name, mentioned=False)

        best = "R1"
        best_conf = 0.70
        evidence: list[dict] = []
        negative = False

        for s in hits:
            if _NEGATIVE.search(s):
                negative = True
                evidence.append({"quote": s[:_QUOTE_LIMIT], "reason": "负面语境，不能视为正向推荐"})
                continue
            if _NEGATE.search(s):
                # 否定提及（「不是 X」）不升级，保留在仅提及并标人工
                evidence.append({"quote": s[:_QUOTE_LIMIT], "reason": "否定语境，暂不判为推荐"})
                continue

            level, conf, reason = self._classify(s)
            evidence.append({"quote": s[:_QUOTE_LIMIT], "reason": reason})
            if _rank(level) > _rank(best):
                best, best_conf = level, conf

        if negative:
            # 负面语境命中：正向推荐一律不成立，压回 R1 并交人工复核。
            best, best_conf = "R1", 0.50
        elif len({e["reason"] for e in evidence if "quote" in e}) > 1:
            # 多个小句给出不同等级信号：置信度下调，标人工。
            best_conf = min(best_conf, 0.60)

        needs_review = negative or best_conf < 0.75 or best in ("R2", "R3")
        return {
            "brand": brand_name,
            "mentioned": True,
            "recommendation_level": best,
            "recommendation_score": RECOMMENDATION_LEVELS[best],
            "confidence": round(best_conf, 2),
            "evidence": evidence[:_EVIDENCE_LIMIT],
            "needs_review": bool(needs_review),
            "analyzer_version": self.version,
        }

    @staticmethod
    def _has_alias(sentence: str, names: list[str]) -> bool:
        return any(n and n.lower() in sentence.lower() for n in names)

    @staticmethod
    def _classify(sentence: str) -> tuple[str, float, str]:
        """按优先级判定单个含品牌小句的推荐等级（只升不降，取最强语义）。"""
        if _FIRST.search(sentence):
            return "R5", 0.90, "出现首选/明确第一表达"
        if _EXPLICIT.search(sentence) and _CONDITIONAL.search(sentence):
            return "R3", 0.65, "带条件/场景的推荐"
        if _EXPLICIT.search(sentence):
            return "R4", 0.85, "出现明确推荐表达"
        if _CONDITIONAL.search(sentence):
            return "R3", 0.60, "出现条件性推荐表达（需结合上下文）"
        if _CANDIDATE.search(sentence):
            return "R2", 0.65, "列为候选/可选品牌"
        return "R1", 0.75, "仅提及，无推荐语义"

    @staticmethod
    def _empty(brand_name: str, mentioned: bool) -> dict:
        return {
            "brand": brand_name,
            "mentioned": mentioned,
            "recommendation_level": "R0",
            "recommendation_score": RECOMMENDATION_LEVELS["R0"],
            "confidence": 1.0 if not mentioned else 0.0,
            "evidence": [],
            "needs_review": False,
            "analyzer_version": ANALYZER_VERSION,
        }


def _rank(level: str) -> int:
    return list(RECOMMENDATION_LEVELS).index(level)


_ANALYZER = RecommendationAnalyzer()


def recommend_level(answer: str, brand_name: str, aliases: list[str] | None = None) -> dict:
    """便捷入口：用默认分析器分析单个品牌的推荐等级。"""
    return _ANALYZER.analyze(answer, brand_name, aliases)
