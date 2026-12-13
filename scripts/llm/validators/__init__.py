"""LLM 结构化输出校验器（V1.2 第 10.4 节）。

所有校验为纯函数，不联网、不读写文件、不改动原始回答。
"""

from .recommendation import (
    REQUIRED_FIELDS,
    ValidationError,
    validate_recommendation_output,
)

__all__ = [
    "REQUIRED_FIELDS",
    "ValidationError",
    "validate_recommendation_output",
]
