"""LLM 推荐识别输出的结构化校验（V1.2 第 10.4 节）。

校验规则（全部本地、纯函数、无副作用）：
  - 必填字段齐全、类型正确；
  - 枚举值合法（recommendation_level ∈ R0–R5，sentiment ∈ 三类）；
  - 数值在允许范围（0–1），且 recommendation_score 与 level 对应建议数值；
  - evidence 每条 quote 必须能在原始回答中定位（子串匹配），不允许编造引用；
  - 不写回、不覆盖原始回答——本模块只返回规范化结果，绝不改 raw_answer。

设计取舍：不引入 jsonschema 依赖（requirements 只声明真实 import 的库），
用等价的手写校验对齐 schemas/llm_output.schema.json，避免为校验器增加新依赖。
"""

from __future__ import annotations

from ..prompts.recommendation import LEVEL_SCORES, SENTIMENTS

REQUIRED_FIELDS = ("brand", "mentioned", "recommendation_level", "recommendation_score",
                   "sentiment", "confidence", "evidence")


class ValidationError(ValueError):
    """结构化输出未通过校验，携带全部失败原因。"""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _locatable(quote: str, answer: str) -> bool:
    """证据句必须能在原文中定位。先精确子串，再忽略首尾空白。"""
    if not isinstance(quote, str) or not quote.strip():
        return False
    return quote in answer or quote.strip() in answer


def validate_recommendation_output(raw: dict, answer: str) -> dict:
    """校验 LLM 原始输出，通过则返回规范化结果，否则抛 ValidationError。

    原样保留模型给出的 evidence.reason，但把 score 对齐到 level 的建议数值，
    避免模型给出「R5 但 0.3」这类自相矛盾的结果进入评分。
    """
    errors: list[str] = []

    if not isinstance(raw, dict):
        raise ValidationError(["输出不是 JSON 对象"])

    for f in REQUIRED_FIELDS:
        if f not in raw:
            errors.append(f"缺少必填字段：{f}")

    brand = raw.get("brand")
    if "brand" in raw and not isinstance(brand, str):
        errors.append("brand 必须是字符串")

    mentioned = raw.get("mentioned")
    if "mentioned" in raw and not isinstance(mentioned, bool):
        errors.append("mentioned 必须是布尔值")

    level = raw.get("recommendation_level")
    if "recommendation_level" in raw and level not in LEVEL_SCORES:
        errors.append(f"recommendation_level 非法：{level!r}")

    sentiment = raw.get("sentiment")
    if "sentiment" in raw and sentiment not in SENTIMENTS:
        errors.append(f"sentiment 非法：{sentiment!r}")

    score = raw.get("recommendation_score")
    if "recommendation_score" in raw and not (
        _is_number(score) and 0.0 <= float(score) <= 1.0
    ):
        errors.append("recommendation_score 必须是 0–1 的数值")

    confidence = raw.get("confidence")
    if "confidence" in raw and not (
        _is_number(confidence) and 0.0 <= float(confidence) <= 1.0
    ):
        errors.append("confidence 必须是 0–1 的数值")

    evidence = raw.get("evidence")
    if "evidence" in raw:
        if not isinstance(evidence, list):
            errors.append("evidence 必须是数组")
        else:
            for i, ev in enumerate(evidence):
                if not isinstance(ev, dict):
                    errors.append(f"evidence[{i}] 不是对象")
                    continue
                if not isinstance(ev.get("quote"), str) or not isinstance(ev.get("reason"), str):
                    errors.append(f"evidence[{i}] 缺少 quote/reason 字符串")
                    continue
                if not _locatable(ev["quote"], answer or ""):
                    errors.append(f"evidence[{i}].quote 无法在原文定位（疑似编造）：{ev['quote'][:40]!r}")

    if errors:
        raise ValidationError(errors)

    # 通过校验：把 score 对齐到 level 的建议数值，消除模型自相矛盾。
    level = raw["recommendation_level"]
    return {
        "brand": raw["brand"],
        "mentioned": raw["mentioned"],
        "recommendation_level": level,
        "recommendation_score": LEVEL_SCORES[level],
        "sentiment": raw["sentiment"],
        "confidence": round(float(raw["confidence"]), 2),
        "evidence": [
            {"quote": ev["quote"], "reason": ev["reason"]} for ev in raw["evidence"]
        ],
    }
