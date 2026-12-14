"""品牌名称与实体识别分析器（方案 7.2 BrandAnalyzer）。

职责：从 AI 回答中识别自有品牌与竞品的提及情况（规范名、别名、位置、次数、语境）。
纯函数、独立版本（1.0）、不读写文件、不写回原始回答——与 recommendation.py 同构。

设计要点（沿用 V1.2 sample.py 的既有口径，但自包含以便独立测试）：
  - 别名边界：拉丁侧排除相邻字母数字，避免 "AIGC" 命中 "AIGCLINK"；CJK 侧子串匹配。
  - 否定语境："不是 X / not X" 中的命中不算正向提及，但要标 needs_review 交人工，
    不擅自把它当成品牌被识别。
  - 未命中不是错误：mentioned=False、confidence=1.0、hit_count=0，不制造假阳性。
"""
from __future__ import annotations

import re

ANALYZER_VERSION = "1.0"

_LATIN = re.compile(r"[A-Za-z0-9]")
_SENT_END = "。！？!?\n；;"
_NEG = re.compile(r"不是|并非|不属于|不同于|not |isn't|aren't", re.IGNORECASE)
_QUOTE_LIMIT = 240
_EVIDENCE_LIMIT = 4


def _alias_spans(text: str, alias: str) -> list[tuple[int, int]]:
    """别名命中区间：拉丁侧加边界，CJK 侧按子串（中文没有空格分词）。"""
    if not alias:
        return []
    left = r"(?<![A-Za-z0-9])" if _LATIN.match(alias[0]) else ""
    right = r"(?![A-Za-z0-9])" if _LATIN.match(alias[-1]) else ""
    if left or right:
        return [m.span() for m in re.finditer(left + re.escape(alias) + right, text, re.IGNORECASE)]
    return [m.span() for m in re.finditer(re.escape(alias), text)]


def _sentence_at(text: str, pos: int) -> str:
    start = max([text.rfind(c, 0, pos) for c in _SENT_END] + [-1]) + 1
    ends = [text.find(c, pos) + 1 for c in _SENT_END if text.find(c, pos) != -1]
    return text[start:min(ends) if ends else len(text)]


class BrandAnalyzer:
    """规则通道品牌实体识别器（独立版本 1.0，无 LLM、无文件系统）。"""

    version = ANALYZER_VERSION

    def analyze(self, answer: str, cfg: dict) -> dict:
        """按 cfg 的 brand/competitors 识别回答中的实体提及。

        返回：{brand_mentions, confidence, needs_review, analyzer_version}
        brand_mentions 每项与 5.5 Analysis.brand_mentions 对齐，不写 raw_answer。
        """
        cfg = cfg or {}
        brand = (cfg.get("brand") or {}).get("name", "")
        entities: dict[str, list[str]] = {}
        if brand:
            entities[brand] = [brand] + list((cfg.get("brand") or {}).get("aliases") or [])
        for comp in cfg.get("competitors") or []:
            if comp.get("name"):
                entities[comp["name"]] = [comp["name"]] + list(comp.get("aliases") or [])

        mentions: list[dict] = []
        answer = answer or ""
        for name, aliases in entities.items():
            hits: list[tuple[int, int, str]] = []
            for a in aliases:
                for s, e in _alias_spans(answer, a):
                    hits.append((s, e, a))
            hits.sort()
            if not hits:
                mentions.append(self._empty(name, name == brand))
                continue

            valid = [(s, e, a) for s, e, a in hits if not _NEG.search(_sentence_at(answer, s))]
            negated = len(valid) != len(hits)
            evidence = [
                {"quote": answer[s:e][:_QUOTE_LIMIT] if e - s <= _QUOTE_LIMIT
                 else answer[max(0, s - 20):e + 40][:_QUOTE_LIMIT],
                 "reason": "命中别名" + ("（否定语境，不计正向提及）" if negated else "")}
                for s, e, a in (valid or hits)[:_EVIDENCE_LIMIT]
            ]
            mentioned = bool(valid)
            conf = 0.90 if mentioned and not negated else (0.50 if negated else 0.0)
            mentions.append({
                "brand": name,
                "is_own_brand": name == brand,
                "mentioned": mentioned,
                "aliases_hit": sorted({a for _, _, a in (valid or hits)}),
                "hit_count": len(valid or hits),
                "first_position": (valid[0][0] if valid else -1),
                "evidence": evidence,
                "confidence": round(conf, 2),
                "needs_review": bool(negated or (mentioned and conf < 0.75)),
                "analyzer_version": self.version,
            })

        overall = min((m["confidence"] for m in mentions), default=1.0)
        return {
            "brand_mentions": mentions,
            "confidence": round(overall, 2) if mentions else 1.0,
            "needs_review": any(m["needs_review"] for m in mentions),
            "analyzer_version": self.version,
        }

    @staticmethod
    def _empty(name: str, is_own: bool) -> dict:
        return {
            "brand": name,
            "is_own_brand": is_own,
            "mentioned": False,
            "aliases_hit": [],
            "hit_count": 0,
            "first_position": -1,
            "evidence": [],
            "confidence": 1.0,
            "needs_review": False,
            "analyzer_version": ANALYZER_VERSION,
        }


_ANALYZER = BrandAnalyzer()


def analyze_brands(answer: str, cfg: dict) -> dict:
    """便捷入口：用默认分析器识别品牌实体。"""
    return _ANALYZER.analyze(answer, cfg)
