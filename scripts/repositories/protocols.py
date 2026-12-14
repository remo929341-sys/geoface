"""Repository 端口定义（V1.2 阶段 2）。

业务服务只依赖这些 Protocol，不关心底层是本地 JSON 还是未来的 PostgreSQL。
所有读写契约以领域对象（dict）为单位，接口保持最小。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class ProjectRepository(Protocol):
    def get(self, slug: str) -> dict: ...
    def save(self, slug: str, project: dict) -> None: ...
    def exists(self, slug: str) -> bool: ...
    def list(self) -> list[str]: ...


@runtime_checkable
class SampleRepository(Protocol):
    def append(self, slug: str, date: str, rows: list[dict]) -> None: ...
    def read(self, slug: str, date: str) -> list[dict]: ...
    def read_all(self, slug: str) -> list[dict]: ...


@runtime_checkable
class EvidenceRepository(Protocol):
    def save_raw(self, slug: str, rel_path: str, content: str) -> Path: ...
    def hash_of(self, path: Path) -> str: ...
    # V1.2 阶段 3：结构化 Evidence（第 7.5 节）按日期存储与读取
    def append(self, slug: str, date: str, rows: list[dict]) -> None: ...
    def read(self, slug: str, date: str) -> list[dict]: ...


@runtime_checkable
class AnnotationRepository(Protocol):
    def append(self, slug: str, annotation: dict) -> None: ...
    def list(self, slug: str) -> list[dict]: ...


@runtime_checkable
class AnalysisRepository(Protocol):
    """V1.3 阶段 2：Analysis 结构化结果存取（方案 7.5 / 15.1 按真实缺口补方法）。

    按日期 JSONL 追加，历史 Analysis 不可覆盖；读取兼容 V1.2 内嵌分析，不回写原始样本。
    """
    def append(self, slug: str, date: str, rows: list[dict]) -> None: ...
    def read(self, slug: str, date: str) -> list[dict]: ...
    def read_all(self, slug: str) -> list[dict]: ...


@runtime_checkable
class ScoreRepository(Protocol):
    def save(self, slug: str, score: dict) -> None: ...
    def get(self, slug: str, score_id: str) -> dict | None: ...
    def list(self, slug: str) -> list[dict]: ...


@runtime_checkable
class ExperimentRepository(Protocol):
    """V1.3 阶段 4：Experiment 存取（方案 10.5 / 15.1 按真实缺口补方法）。

    实验结果继续内嵌在 Experiment 的 result 字段，不拆独立结果表（15.3）。
    按 experiment_id 存取，历史实验不被覆盖。
    """
    def save(self, slug: str, experiment: dict) -> None: ...
    def get(self, slug: str, experiment_id: str) -> dict | None: ...
    def list(self, slug: str) -> list[dict]: ...


@runtime_checkable
class LockProvider(Protocol):
    """锁端口（与 core.locking 的实现对齐，接口在此声明供上层依赖）。"""

    def acquire(self, fh, timeout: float) -> None: ...
    def release(self, fh) -> None: ...


@runtime_checkable
class LLMProvider(Protocol):
    """LLM 端口：规则分析器之外的语义判断走此接口，模型可替换。"""

    def complete(self, prompt: str, **kwargs: Any) -> dict: ...
