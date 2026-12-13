"""LLM provider 适配器（V1.2 第 10.5 节）。默认不实例化、不联网。"""

from .base import Provider, ProviderDisabled
from .openai_compat import OpenAICompatProvider

__all__ = ["Provider", "ProviderDisabled", "OpenAICompatProvider"]
