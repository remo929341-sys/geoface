"""V1.2/V1.3 独立分析器包。

每个分析器独立测试、独立版本管理，不负责文件读写（架构约束 5.3）。
V1.3 阶段 2：补齐品牌、引用、事实三类分析器；推荐等级分析器保留不变。
"""

from .recommendation import (
    ANALYZER_VERSION,
    RECOMMENDATION_LEVELS,
    RecommendationAnalyzer,
    recommend_level,
)
from .brand import BrandAnalyzer, analyze_brands
from .citation import CitationAnalyzer, analyze_citations
from .fact import FactAnalyzer, analyze_facts

__all__ = [
    "ANALYZER_VERSION",
    "RECOMMENDATION_LEVELS",
    "RecommendationAnalyzer",
    "recommend_level",
    "BrandAnalyzer", "analyze_brands",
    "CitationAnalyzer", "analyze_citations",
    "FactAnalyzer", "analyze_facts",
]
