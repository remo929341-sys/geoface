"""引用与信源识别分析器（方案 7.2 CitationAnalyzer）。

职责：从回答文本与采样阶段携带的 citation 结构中抽取引用/信源，输出可进入统一
Evidence 流程的 citation 列表。纯函数、独立版本（1.0）、不读写文件、不写回原始回答。

设计要点：
  - 两个来源：回答正文里的 URL（URL_RE 口径），以及采样阶段外部携带的 citations。
  - 域名归一化：去 www.、去端口，供自有域名引用率等 GRS 指标使用。
  - 证据定位失败不编造：正文 URL 可定位；外部 citation 若无可定位片段，标注
    source='external'、locatable=False，不伪造 quote。
  - 自身不判定证据等级（A–E 由统一 Evidence 流程/人工给出），只给出候选与置信度。
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

ANALYZER_VERSION = "1.0"

URL_RE = re.compile(r"https?://[^\s\)\]\"'，。；]+")
_QUOTE_LIMIT = 240


def _domain(url: str) -> str:
    try:
        return urlparse(url).netloc.lower().split("@")[-1].split(":")[0].removeprefix("www.")
    except Exception:  # noqa: BLE001
        return ""


class CitationAnalyzer:
    """规则通道引用/信源识别器（独立版本 1.0，无 LLM、无文件系统）。"""

    version = ANALYZER_VERSION

    def analyze(self, answer: str, citations: list | None = None, cfg: dict | None = None) -> dict:
        """抽取回答中的引用与信源。

        返回：{citations, confidence, needs_review, analyzer_version}
        citations 每项保留 url/domain/source/snippet/locatable，不写 raw_answer。
        """
        answer = answer or ""
        found: list[dict] = []
        seen: set[str] = set()

        # 来源一：正文 URL（可在原文定位）
        for url in URL_RE.findall(answer):
            url = url.rstrip(".,;)）】")
            if url in seen:
                continue
            seen.add(url)
            found.append({
                "url": url,
                "domain": _domain(url),
                "source_name": "",
                "snippet": url[:_QUOTE_LIMIT],
                "source": "answer",
                "locatable": True,
                "confidence": 0.95,
                "reason": "回答正文中的 URL",
            })

        # 来源二：采样阶段外部携带的 citations（可能只有片段没有 URL）
        for c in citations or []:
            if not isinstance(c, dict):
                continue
            url = str(c.get("url") or c.get("link") or "")
            snippet = str(c.get("snippet") or c.get("content") or c.get("text") or "")[:_QUOTE_LIMIT]
            locatable = bool(snippet and snippet in answer)
            key = url or snippet
            if not key or key in seen:
                continue
            seen.add(key)
            found.append({
                "url": url,
                "domain": _domain(url) if url else "",
                "source_name": str(c.get("title") or c.get("name") or "")[:200],
                "snippet": snippet,
                "source": "external",
                "locatable": locatable,
                "confidence": 0.80 if url else 0.60,
                "reason": ("外部引用，片段可在回答中定位" if locatable
                           else "外部引用，回答中无可定位片段"),
            })

        for item in found:
            item["confidence"] = round(item["confidence"], 2)
            item["analyzer_version"] = self.version

        confidence = round(sum(i["confidence"] for i in found) / len(found), 2) if found else 1.0
        return {
            "citations": found,
            "confidence": confidence,
            "needs_review": any(not i["locatable"] for i in found),
            "analyzer_version": self.version,
        }

    def own_domain_cited(self, citations: list[dict], cfg: dict | None = None) -> bool | None:
        """自有域名是否被引用；品牌无公开站点时返回 None（未测，不能算 0）。"""
        cfg = cfg or {}
        site = (cfg.get("brand") or {}).get("site", "") if cfg else ""
        own = _domain(site) if site else ""
        if not own:
            return None
        return any(c.get("domain") and (c["domain"] == own or c["domain"].endswith("." + own))
                   for c in citations)


_ANALYZER = CitationAnalyzer()


def analyze_citations(answer: str, citations: list | None = None, cfg: dict | None = None) -> dict:
    """便捷入口：用默认分析器抽取引用与信源。"""
    return _ANALYZER.analyze(answer, citations, cfg)
