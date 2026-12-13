"""LLM 辅助分析服务（V1.2 第 10.2 节三通道机制）。

    原始回答 → 规则分析器 → LLM 辅助 → 结构化校验 → 置信度判断
                                                  ├─ 高置信度 → 采用
                                                  └─ 低置信度 → 人工审核

隐私与不可篡改约束（第 17.7/10.4 节）：
  - 默认不传 provider：只走规则通道，零网络请求，绝不自动上传；
  - provider 必须由调用方显式构造并注入；
  - LLM 输出只作为「辅助判读」返回，service 不写样本、不覆盖 raw_answer/answer；
  - 每条结果记录 model_name/model_version/prompt_version/analyzer_version/created_at。
"""

from __future__ import annotations

import geolib as G

from .prompts import PROMPT_VERSION, build_prompt
from .validators import validate_recommendation_output

# 低于此置信度交人工审核，不直接采用（第 10.2 节置信度判断）
AUTO_ACCEPT_CONFIDENCE = 0.85


class AnalysisService:
    """规则优先、LLM 可选的推荐等级分析服务。无状态、可测试注入。"""

    def __init__(self, provider=None, analyzer=None, auto_accept: float = AUTO_ACCEPT_CONFIDENCE):
        self.provider = provider          # None = 规则通道-only，不联网
        self.analyzer = analyzer          # 默认在 analyze() 内延迟导入，避免循环依赖
        self.auto_accept = auto_accept

    def analyze(self, answer: str, brand: str, aliases: list[str] | None = None) -> dict:
        """返回带 llm 元信息的推荐判读；规则结果始终是基线。"""
        if self.analyzer is None:
            from analyzers import RecommendationAnalyzer
            analyzer = RecommendationAnalyzer()
        else:
            analyzer = self.analyzer

        rule = analyzer.analyze(answer, brand, aliases)
        # 默认路径：无 provider，直接返回规则判读，不产生任何网络流量。
        if self.provider is None:
            return self._finalize(rule, source="rule")

        # 只有规则结果需要复核时才调用 LLM（省成本，且低置信度才需要语义判断）。
        if not rule.get("needs_review"):
            return self._finalize(rule, source="rule")

        prompt = build_prompt(answer, brand, aliases)
        try:
            raw = self.provider.complete(prompt)
            validated = validate_recommendation_output(raw, answer)
        except Exception as exc:  # noqa: BLE001 - 网络/校验失败一律降级规则判读 + 人工
            return self._finalize(rule, source="rule", llm_error=self._err(exc))

        # 校验通过：高置信度采用 LLM 的等级，低置信度标人工审核。
        if validated["confidence"] >= self.auto_accept:
            merged = dict(rule)
            merged.update({
                "recommendation_level": validated["recommendation_level"],
                "recommendation_score": validated["recommendation_score"],
                "sentiment": validated["sentiment"],
                "confidence": validated["confidence"],
                "evidence": validated["evidence"],
                "needs_review": False,
                "llm_evidence": validated["evidence"],
            })
            return self._finalize(merged, source="llm")

        # LLM 仍低置信度：保留规则判读，标人工，附 LLM 建议供审核参考。
        merged = dict(rule)
        merged["needs_review"] = True
        merged["llm_suggestion"] = validated
        return self._finalize(merged, source="llm_low_confidence")

    def _finalize(self, result: dict, source: str, llm_error: str = "") -> dict:
        """注入版本与审计元信息（第 10.5 节），不触碰任何样本原文。"""
        out = dict(result)
        provider = self.provider
        out["analysis_source"] = source
        out["prompt_version"] = PROMPT_VERSION if source != "rule" else None
        out["model_name"] = getattr(provider, "name", None) if provider else None
        out["model_version"] = getattr(provider, "model_version", None) if provider else None
        out["analyzer_version"] = out.get("analyzer_version", "1.0")
        out["created_at"] = G.now_iso()
        if llm_error:
            out["llm_error"] = llm_error
        return out

    @staticmethod
    def _err(exc: Exception) -> str:
        return f"{type(exc).__name__}: {str(exc)[:200]}"
