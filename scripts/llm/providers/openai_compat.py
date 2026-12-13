"""OpenAI 兼容 HTTP provider（V1.2 第 10.5 节 providers/）。

仅在调用方显式构造并提供密钥时才联网；读取 .env 由调用方通过
geolib.load_env() 显式完成，本模块不主动读密钥、不自动上传。
复用项目已有的 requests 依赖，不新增第三方库。
"""

from __future__ import annotations

import json
import os

import requests

from .base import ProviderDisabled

_DEFAULT_TIMEOUT = 30


class OpenAICompatProvider:
    """兼容 /chat/completions 的 HTTP provider，模型可替换（base/model 可配）。"""

    def __init__(self, base_url: str, api_key: str, model: str,
                 model_version: str = "", timeout: int = _DEFAULT_TIMEOUT):
        if not base_url or not api_key:
            raise ProviderDisabled("缺少 base_url 或 api_key，provider 未启用")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.model_version = model_version or model
        self.name = "openai_compat"
        self.timeout = timeout

    @classmethod
    def from_env(cls, base_env: str, key_env: str, model_env: str,
                 default_base: str, default_model: str):
        """从环境变量构造；密钥/配置缺失时返回 None（不抛错，交由调用方决定）。"""
        base = os.environ.get(base_env, "").strip() or default_base
        key = os.environ.get(key_env, "").strip()
        model = os.environ.get(model_env, "").strip() or default_model
        if not key:
            return None
        return cls(base, key, model)

    def complete(self, prompt: str, **kwargs) -> dict:
        """发一次补全请求，要求 JSON 输出；网络/解析失败抛异常，绝不伪造成功。"""
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "只输出 JSON，不要额外文字或 Markdown 代码块。"},
                {"role": "user", "content": prompt},
            ],
            "temperature": kwargs.get("temperature", 0),
            "response_format": {"type": "json_object"},
        }
        resp = requests.post(f"{self.base_url}/chat/completions",
                             headers=headers, json=payload, timeout=self.timeout)
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        # 去掉可能的代码块包裹，再做 JSON 解析
        text = content.strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:]
        return json.loads(text)
