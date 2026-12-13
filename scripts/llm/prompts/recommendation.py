"""推荐等级识别的 Prompt 与版本管理（V1.2 第 10.3/10.5 节）。

把 R0–R5 的定义与分值集中在此，供 Prompt 构造与结构化校验共用，
避免 Prompt 说的等级和校验器认的等级不一致。纯常量 + 纯函数，无副作用。
"""

from __future__ import annotations

import json

PROMPT_VERSION = "1.0"

# 与 analyzers.recommendation.RECOMMENDATION_LEVELS 一致（V1.2 10.3 建议数值）
LEVEL_SCORES: dict[str, float] = {
    "R0": 0.00,
    "R1": 0.20,
    "R2": 0.40,
    "R3": 0.65,
    "R4": 0.85,
    "R5": 1.00,
}

SENTIMENTS = ("positive", "neutral", "negative")

_LEVEL_DESC = {
    "R0": "未出现",
    "R1": "仅提及，无推荐语义",
    "R2": "候选品牌（列举/之一/可选）",
    "R3": "条件推荐（带场景、预算、条件）",
    "R4": "明确推荐（直接推荐/建议）",
    "R5": "首选或明确第一",
}

_RULES = (
    "判定规则：\n"
    "1. 提到品牌 ≠ 推荐；只有出现推荐语义才可判 R2 及以上。\n"
    "2. 负面或否定语境中出现品牌名，不能视为正向推荐，sentiment 应为 negative。\n"
    "3. evidence 中的 quote 必须逐字来自原始回答，禁止编造或改写引用。\n"
    "4. recommendation_score 必须与 recommendation_level 一一对应。"
)


def build_prompt(answer: str, brand: str, aliases: list[str] | None = None) -> str:
    """构造推荐识别 Prompt。只把原始回答交给模型，不含任何项目密钥或本地路径。"""
    levels = "\n".join(f"  {k} ({v:.2f})：{_LEVEL_DESC[k]}" for k, v in LEVEL_SCORES.items())
    schema_hint = json.dumps({
        "brand": "字符串", "mentioned": "布尔",
        "recommendation_level": "R0-R5", "recommendation_score": "0-1，与等级对应",
        "sentiment": "positive|neutral|negative", "confidence": "0-1",
        "evidence": [{"quote": "原文逐字片段", "reason": "理由"}],
    }, ensure_ascii=False)
    alias_hint = f"\n品牌别名：{json.dumps(aliases, ensure_ascii=False)}" if aliases else ""
    return (
        "你是 GEO 分析助手。判断下面回答对目标品牌的推荐程度，只输出 JSON，不要额外文字。\n"
        f"目标品牌：{brand}{alias_hint}\n"
        f"推荐等级：\n{levels}\n"
        f"{_RULES}\n"
        f"输出 JSON 结构：{schema_hint}\n"
        "原始回答：\n<<<ANSWER>>>\n" + (answer or "") + "\n<<<END>>>"
    )
