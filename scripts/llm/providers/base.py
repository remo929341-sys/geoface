"""LLM  provider 端口（V1.2 第 10.5/17.7 节）。

Privacy：默认本地运行，绝不自动上传项目数据。
要调用外部模型，必须由调用方显式构造 provider 并注入到 service；
没有 provider 时，service 只走规则通道，不发任何网络请求。
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class Provider(Protocol):
    """最小 LLM 端口：complete(prompt) -> dict。模型可替换、可测试注入。"""

    name: str
    model: str
    model_version: str

    def complete(self, prompt: str, **kwargs: Any) -> dict: ...


class ProviderDisabled(RuntimeError):
    """未配置任何 provider 时尝试联网，直接拒绝（默认本地优先）。"""
