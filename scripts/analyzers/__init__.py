"""V1.2 阶段 4：独立分析器包。

每个分析器独立测试、独立版本管理，不负责文件读写（架构约束 5.3）。
"""

from .recommendation import (
    ANALYZER_VERSION,
    RECOMMENDATION_LEVELS,
    RecommendationAnalyzer,
    recommend_level,
)

__all__ = [
    "ANALYZER_VERSION",
    "RECOMMENDATION_LEVELS",
    "RecommendationAnalyzer",
    "recommend_level",
]
