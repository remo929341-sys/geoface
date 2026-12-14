"""本地 JSON/JSONL Repository 实现（V1.2 阶段 2，第一阶段唯一正式实现）。

不改变现有数据布局：项目配置仍在 work/<slug>/geo.json，样本仍在
work/<slug>/samples/<date>.jsonl。这样旧项目无需迁移即可被读取。
"""

from __future__ import annotations

import json
from pathlib import Path

from core import storage
from core.exceptions import ProjectNotFoundError
from core.paths import PathResolver, resolver

from repositories.protocols import (
    AnalysisRepository,
    AnnotationRepository,
    EvidenceRepository,
    ExperimentRepository,
    ProjectRepository,
    SampleRepository,
    ScoreRepository,
)


def _make_resolver(root: Path | None) -> PathResolver:
    return PathResolver(root) if root is not None else resolver()


class LocalProjectRepository:
    def __init__(self, root: Path | None = None):
        self._resolver = _make_resolver(root)

    def _dir(self, slug: str) -> Path:
        return self._resolver.project_dir(slug)

    def get(self, slug: str) -> dict:
        p = self._dir(slug) / "geo.json"
        if not p.exists():
            raise ProjectNotFoundError(f"找不到项目配置 {p}")
        return json.loads(p.read_text("utf-8"))

    def save(self, slug: str, project: dict) -> None:
        storage.write_json(self._dir(slug) / "geo.json", project)

    def exists(self, slug: str) -> bool:
        return (self._dir(slug) / "geo.json").exists()

    def list(self) -> list[str]:
        work = self._resolver.work
        if not work.exists():
            return []
        return sorted(p.name for p in work.iterdir()
                      if p.is_dir() and (p / "geo.json").exists())


class LocalSampleRepository:
    def __init__(self, root: Path | None = None):
        self._resolver = _make_resolver(root)

    def append(self, slug: str, date: str, rows: list[dict]) -> None:
        storage.append_jsonl(self._resolver.project_file(slug, f"samples/{date}.jsonl"), rows)

    def read(self, slug: str, date: str) -> list[dict]:
        return storage.read_jsonl(self._resolver.project_file(slug, f"samples/{date}.jsonl"))

    def read_all(self, slug: str) -> list[dict]:
        d = self._resolver.project_dir(slug) / "samples"
        if not d.exists():
            return []
        rows = []
        for f in sorted(d.glob("*.jsonl")):
            rows.extend(storage.read_jsonl(f))
        return rows


class LocalEvidenceRepository:
    def __init__(self, root: Path | None = None):
        self._resolver = _make_resolver(root)

    def save_raw(self, slug: str, rel_path: str, content: str) -> Path:
        p = self._resolver.project_file(slug, rel_path)
        storage.atomic_write_text(p, content)
        return p

    def hash_of(self, path: Path) -> str:
        return storage.sha256_file(path)

    def append(self, slug: str, date: str, rows: list[dict]) -> None:
        """V1.2 阶段 3：结构化 Evidence 落到 work/<slug>/evidence/<date>.jsonl。"""
        storage.append_jsonl(self._resolver.project_file(slug, f"evidence/{date}.jsonl"), rows)

    def read(self, slug: str, date: str) -> list[dict]:
        return storage.read_jsonl(self._resolver.project_file(slug, f"evidence/{date}.jsonl"))


class LocalAnalysisRepository:
    """V1.3 阶段 2：Analysis 结果落盘到 work/<slug>/analyses/<date>.jsonl。

    追加式写入，分析版本升级/重复执行只新增记录，不覆盖历史；与样本/证据布局一致。
    本仓储只存 V1.3 结构化 Analysis，不解析 V1.2 样本里内嵌的 analysis 字段
    （那部分由读取兼容层/AnalysisService 处理，读取过程不回写原始样本）。
    """

    def __init__(self, root: Path | None = None):
        self._resolver = _make_resolver(root)

    def append(self, slug: str, date: str, rows: list[dict]) -> None:
        storage.append_jsonl(self._resolver.project_file(slug, f"analyses/{date}.jsonl"), rows)

    def read(self, slug: str, date: str) -> list[dict]:
        return storage.read_jsonl(self._resolver.project_file(slug, f"analyses/{date}.jsonl"))

    def read_all(self, slug: str) -> list[dict]:
        d = self._resolver.project_dir(slug) / "analyses"
        if not d.exists():
            return []
        rows: list[dict] = []
        for f in sorted(d.glob("*.jsonl")):
            rows.extend(storage.read_jsonl(f))
        return rows


class LocalAnnotationRepository:
    def __init__(self, root: Path | None = None):
        self._resolver = _make_resolver(root)

    def append(self, slug: str, annotation: dict) -> None:
        storage.append_jsonl(self._resolver.project_file(slug, "annotations/reviewed.jsonl"),
                             [annotation])

    def list(self, slug: str) -> list[dict]:
        return storage.read_jsonl(self._resolver.project_file(slug, "annotations/reviewed.jsonl"))


class LocalScoreRepository:
    def __init__(self, root: Path | None = None):
        self._resolver = _make_resolver(root)

    def save(self, slug: str, score: dict) -> None:
        sid = score.get("score_id") or score.get("score_version") or "latest"
        storage.write_json(self._resolver.project_file(slug, f"scores/{sid}.json"), score)

    def get(self, slug: str, score_id: str) -> dict | None:
        return storage.read_json(self._resolver.project_file(slug, f"scores/{score_id}.json"))

    def list(self, slug: str) -> list[dict]:
        d = self._resolver.project_dir(slug) / "scores"
        if not d.exists():
            return []
        return [storage.read_json(f) for f in sorted(d.glob("*.json"))]


class LocalExperimentRepository:
    """Experiment 本地仓储：work/<slug>/experiments/<experiment_id>.json。

    结果内嵌在实验主体 result 字段（10.5），不拆 ExperimentResultRepository（15.3）。
    save 按 experiment_id 定点写，不改动其它实验文件；历史实验不被删除。
    """

    def __init__(self, root: Path | None = None):
        self._resolver = _make_resolver(root)

    def save(self, slug: str, experiment: dict) -> None:
        eid = experiment.get("experiment_id") or "latest"
        storage.write_json(
            self._resolver.project_file(slug, f"experiments/{eid}.json"), experiment)

    def get(self, slug: str, experiment_id: str) -> dict | None:
        return storage.read_json(
            self._resolver.project_file(slug, f"experiments/{experiment_id}.json"))

    def list(self, slug: str) -> list[dict]:
        d = self._resolver.project_dir(slug) / "experiments"
        if not d.exists():
            return []
        return [storage.read_json(f) for f in sorted(d.glob("*.json"))]


# 接口一致性自检（运行时断言实现满足 Protocol）
assert isinstance(LocalProjectRepository(), ProjectRepository)
assert isinstance(LocalSampleRepository(), SampleRepository)
assert isinstance(LocalEvidenceRepository(), EvidenceRepository)
assert isinstance(LocalAnalysisRepository(), AnalysisRepository)
assert isinstance(LocalAnnotationRepository(), AnnotationRepository)
assert isinstance(LocalScoreRepository(), ScoreRepository)
assert isinstance(LocalExperimentRepository(), ExperimentRepository)
