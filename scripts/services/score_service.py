"""ScoreService：评分编排（V1.2 第 16.3 节契约）。

只编排：读仓储 → 复用 sample 的聚合/审核口径 → 调 scoring 纯函数 → 落盘。
业务计算全在 scoring/，本服务不写评分公式、不写文件读写实现。

输入：project_id / score_version / sample_set
输出：score_id / bgs / grs / gas / overall / status（完整 Score dict）
失败：项目不存在、样本为空、存储失败 → ScoreServiceError
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import sample as S
from repositories import (
    AnnotationRepository,
    EvidenceRepository,
    LocalAnnotationRepository,
    LocalEvidenceRepository,
    LocalProjectRepository,
    LocalSampleRepository,
    LocalScoreRepository,
    ProjectRepository,
    SampleRepository,
    ScoreRepository,
)
from scoring import bgs as bgs_mod
from scoring import gas as gas_mod
from scoring import grs as grs_mod
from scoring import overall as overall_mod
from scoring import versions as V


class ScoreServiceError(Exception):
    """评分服务失败（项目不存在、无样本、存储失败等）。"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class ScoreService:
    def __init__(self,
                 project_repo: ProjectRepository | None = None,
                 sample_repo: SampleRepository | None = None,
                 evidence_repo: EvidenceRepository | None = None,
                 annotation_repo: AnnotationRepository | None = None,
                 score_repo: ScoreRepository | None = None,
                 *,
                 audit_loader: Callable[[str], dict] | None = None,
                 factcheck_loader: Callable[[str], list] | None = None,
                 root: Path | None = None):
        self.projects = project_repo or LocalProjectRepository(root)
        self.samples = sample_repo or LocalSampleRepository(root)
        self.evidence = evidence_repo or LocalEvidenceRepository(root)
        self.annotations = annotation_repo or LocalAnnotationRepository(root)
        self.scores = score_repo or LocalScoreRepository(root)
        self._root = root
        self._audit_loader = audit_loader or self._default_audit_loader
        self._factcheck_loader = factcheck_loader or self._default_factcheck_loader

    # -- 默认 loader：仅在未注入时从项目目录读，业务逻辑不直接拼路径 --
    def _project_dir(self, slug: str) -> Path:
        if self._root is not None:
            return Path(self._root) / "work" / slug
        from core.paths import project_dir
        return project_dir(slug)

    def _default_audit_loader(self, slug: str) -> dict:
        from core.storage import read_json
        return read_json(self._project_dir(slug) / "audit.json", {}) or {}

    def _default_factcheck_loader(self, slug: str) -> list:
        from core.storage import read_json
        return read_json(self._project_dir(slug) / "factcheck.json", []) or []

    # -- 契约：compute(project_id, score_version, sample_set) --
    def compute(self, project_id: str, score_version: str = V.SCORE_VERSION,
                sample_set: str | None = None) -> dict:
        """对项目计算一次评分并落盘，返回完整 Score dict。"""
        if not self.projects.exists(project_id):
            raise ScoreServiceError(f"项目不存在：{project_id}")

        cfg = self.projects.get(project_id)
        rows = self.samples.read_all(project_id)
        if not rows:
            raise ScoreServiceError(f"项目无采样数据，无法评分：{project_id}")

        # 去重 + 审核口径：复用 sample.py，不重复实现（软删除、reviewed_analysis 覆盖）
        rows = S.dedup_rows(rows)
        agg = S.aggregate(rows, cfg)

        audit = self._audit_loader(project_id) or {}
        factcheck = self._factcheck_loader(project_id) or []
        # Evidence 按全部样本日期读取，读取失败不阻断评分（证据不完整 → 维度 None）
        evidence = self._read_all_evidence(project_id)

        b_dims = bgs_mod.dims_from_observations(agg, factcheck)
        g_dims = grs_mod.dims_from_audit(audit, factcheck)
        a_dims = gas_mod.dims_from_evidence(evidence, agg, factcheck)

        sample_count = sum(p.get("samples", 0) for p in agg.values()
                           if isinstance(p, dict))
        meta = {
            "score_version": score_version,
            "weight_version": V.WEIGHT_VERSION,
            "sample_set_version": sample_set,
            "calculated_at": _now_iso(),
        }
        b = bgs_mod.compute(b_dims, sample_count, **meta)
        g = grs_mod.compute(g_dims, sample_count, **meta)
        a = gas_mod.compute(a_dims, sample_count, **meta)
        o = overall_mod.compute(b, g, a,
                                sample_set_version=sample_set,
                                calculated_at=meta["calculated_at"],
                                score_version=score_version,
                                weight_version=V.WEIGHT_VERSION)

        rec = {
            "score_id": "score_" + uuid.uuid4().hex[:16],
            "project_id": project_id,
            "score_version": score_version,
            "weight_version": V.WEIGHT_VERSION,
            "analyzer_version": V.ANALYZER_VERSION,
            "sample_set_version": sample_set,
            "bgs": b["bgs"],
            "grs": g["grs"],
            "gas": a["gas"],
            "overall": o["overall"],
            "status": o["status"],
            "sample_count": sample_count,
            "calculated_at": meta["calculated_at"],
            "dimensions": {
                "bgs": b["dimensions"], "grs": g["dimensions"], "gas": a["dimensions"],
            },
            "components": o["components"],
            "sub_scores": {"bgs": b, "grs": g, "gas": a, "overall": o},
        }
        try:
            self.scores.save(project_id, rec)
        except Exception as exc:  # noqa: BLE001 - 存储失败统一转为服务异常
            raise ScoreServiceError(f"评分落盘失败：{exc}") from exc
        return rec

    def _read_all_evidence(self, slug: str) -> list[dict]:
        """跨日期读取证据；单日读取失败跳过，不阻断评分。"""
        out: list[dict] = []
        see = getattr(self.evidence, "read_all", None)
        if callable(see):
            try:
                return see(slug) or []
            except Exception:  # noqa: BLE001
                return []
        dates = {r.get("date") for r in self.samples.read_all(slug) if r.get("date")}
        for date in sorted(dates):
            try:
                out.extend(self.evidence.read(slug, date) or [])
            except Exception:  # noqa: BLE001
                continue
        return out

    def latest(self, project_id: str) -> dict | None:
        """取该项目最近一次评分（按落盘文件的 dictionary 顺序）。"""
        rows = self.scores.list(project_id)
        return rows[-1] if rows else None
