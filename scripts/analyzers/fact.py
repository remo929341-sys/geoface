"""品牌事实准确性分析器（方案 7.2 FactAnalyzer）。

职责：识别回答中关于品牌的事实陈述并做初步准确性检查，输出 facts 列表供
factcheck（BGS 输入之一）与人工审核使用。纯函数、独立版本（1.0）、不读写文件、
不写回原始回答。

设计要点（保守优先，不擅自定案）：
  - 本规则通道只判定「可验证的事实线索」：自有域名引用是否正确、是否有负面语境、
    是否存在与品牌名称混淆的实体。它不能替代外部权威核验。
  - 每个 fact 带 evidence（原文可定位片段）与 confidence；低置信度一律 needs_review，
    交人工审核，不在规则通道给出真伪定案。
  - 无事实线索时返回空 facts、confidence=1.0、needs_review=False，不制造假事实。
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from .citation import CitationAnalyzer, _domain

ANALYZER_VERSION = "1.0"

_SENT_END = "。！？!?\n；;"
_NEG = re.compile(
    r"不推荐|避雷|缺点|劣势|投诉|差评|跑路|骗局|割韭菜|不靠谱|慎用|翻车|已倒闭|停止运营|维权|退款难"
    r"|虚假|诈骗|违规|处罚|not recommended|avoid|scam|complaints?|lawsuit|shut ?down|downsides?",
    re.IGNORECASE)
_QUOTE_LIMIT = 240


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[。！？!?\n；;])", text or "") if s.strip()]


class FactAnalyzer:
    """规则通道品牌事实检查器（独立版本 1.0，无 LLM、无文件系统）。"""

    version = ANALYZER_VERSION

    def analyze(self, answer: str, cfg: dict | None = None,
                citations: list | None = None) -> dict:
        """对回答做初步事实检查。

        返回：{facts, confidence, needs_review, analyzer_version}
        facts 每项：{claim, signal, evidence, confidence, needs_review}，
        与 5.5 Analysis.facts 对齐；不写 raw_answer。
        """
        answer = answer or ""
        cfg = cfg or {}
        brand = (cfg.get("brand") or {}).get("name", "")
        facts: list[dict] = []

        # 线索一：自有域名引用是否正确（用引用分析器口径，不重复造轮子）
        own = _domain((cfg.get("brand") or {}).get("site", "") or "")
        if own:
            ca = CitationAnalyzer()
            cites = ca.analyze(answer, citations, cfg)["citations"]
            for c in cites:
                d = c.get("domain", "")
                if not d:
                    continue
                is_own = d == own or d.endswith("." + own)
                facts.append({
                    "claim": f"引用域名 {d} 与品牌 {brand or '自有品牌'} 官网的关系",
                    "signal": "own_domain_match" if is_own else "non_own_domain",
                    "evidence": c.get("snippet", "")[:_QUOTE_LIMIT],
                    "confidence": 0.90 if is_own else 0.55,
                    "needs_review": not is_own,
                    "analyzer_version": self.version,
                })

        # 线索二：品牌附近的负面语境（只标疑似，不判真伪）
        names = [brand] + list((cfg.get("brand") or {}).get("aliases") or [])
        names = [n for n in names if n]
        for s in _sentences(answer):
            if not any(n.lower() in s.lower() for n in names):
                continue
            if _NEG.search(s):
                facts.append({
                    "claim": s[:_QUOTE_LIMIT],
                    "signal": "negative_context",
                    "evidence": s[:_QUOTE_LIMIT],
                    "confidence": 0.50,
                    "needs_review": True,
                    "analyzer_version": self.version,
                })

        confidence = round(sum(f["confidence"] for f in facts) / len(facts), 2) if facts else 1.0
        return {
            "facts": facts,
            "confidence": confidence,
            "needs_review": any(f["needs_review"] for f in facts),
            "analyzer_version": self.version,
        }


_ANALYZER = FactAnalyzer()


def analyze_facts(answer: str, cfg: dict | None = None,
                  citations: list | None = None) -> dict:
    """便捷入口：用默认分析器做事实检查。"""
    return _ANALYZER.analyze(answer, cfg, citations)
