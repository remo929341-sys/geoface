"""LLM 辅助分析通道（V1.2 第 10 章）。

默认规则通道、零网络；显式注入 provider 才启用 LLM 辅助。
"""

from .service import AnalysisService, AUTO_ACCEPT_CONFIDENCE

__all__ = ["AnalysisService", "AUTO_ACCEPT_CONFIDENCE"]
