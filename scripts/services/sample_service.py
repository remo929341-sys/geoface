"""V1.3 阶段 1：样本查询与采样编排服务（方案 14 章 SampleService）。

职责严格限定为：样本查询、采样编排、原始回答保护。
- 复用现有 SampleRepository 与 sample.py 的既有能力，不重写采样/分析逻辑（方案 13.1/15.1）。
- 原始回答保护：只读查询不修改原始样本；采样写入统一走现有 sample.run / Repository.append。
- 本服务不做分析、不评分。
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from repositories.local_json import LocalSampleRepository
from repositories.protocols import SampleRepository


class SampleServiceError(Exception):
    """SampleService 无法完成查询或编排时抛出。"""


class SampleService:
    def __init__(self,
                 repo: SampleRepository | None = None,
                 *,
                 runner: Callable[..., dict] | None = None,
                 root: Path | str | None = None):
        self._repo = repo if repo is not None else LocalSampleRepository(root)
        self._runner = runner  # 延迟注入 sample.run，避免 import 期耦合

    def _get_runner(self):
        if self._runner is not None:
            return self._runner
        import sample  # 现有采样编排入口，复用不重写
        return sample.run

    # -- 样本查询：委托现有 Repository / sample 查询函数 --
    def read(self, slug: str, date: str) -> list[dict]:
        return self._repo.read(slug, date)

    def read_all(self, slug: str) -> list[dict]:
        return self._repo.read_all(slug)

    def list_samples(self, slug: str, **kwargs) -> list[dict]:
        """按条件查询样本，复用 sample.list_samples 的既有筛选口径。"""
        import sample
        return sample.list_samples(slug, **kwargs)

    def get_sample(self, slug: str, key: str) -> dict | None:
        """按 sample_key 取单条样本，复用 sample.get_sample。"""
        import sample
        return sample.get_sample(slug, key)

    # -- 采样编排：调用现有 sample.run，不实现采样逻辑 --
    def collect(self, slug: str, **kwargs) -> dict:
        return self._get_runner()(slug, **kwargs)

    # -- 原始回答保护：写入只经 Repository.append（追加式，不覆盖已有样本） --
    def append_samples(self, slug: str, date: str, rows: list[dict]) -> None:
        """原始样本只追加，不修改/覆盖已有回答。"""
        self._repo.append(slug, date, rows)
