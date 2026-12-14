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
            # 两个独立维度（用户不可变更规则 2/4）：
            # status = 评分计算状态，仍由现有 compute()/overall 按方案 11.7 判定（规则 3 不变）；
            # input_completeness_status = 输入完整性状态，取自 computability_report，两者不得混为一个字段。
            "status": o["status"],
            "input_completeness_status": self.computability_report(project_id)["status"],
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

    # -- V1.3 阶段 3：评分输入完整性检查与可计算性报告（方案 8.6 / 9.1）--
    # 只读检查，不写任何分数；输入缺失按 8.6 标记，绝不臆造数据或以 0 替代。
    def computability_report(self, project_id: str) -> dict:
        """检查 BGS/GRS/GAS 三路输入是否齐备，返回结构化可计算性报告。

        判定口径完全复用本服务现有输入读取链路（compute 所用同一批 loader/repo），
        不新增数据源、不调用评分公式。每路独立判定：
          - BGS：需去重后的样本聚合（agg）产生观测；factcheck 缺失→A 维未测（PROVISIONAL）。
          - GRS：需 audit.json 的 pages[].dimensions；factcheck 缺失→FactConsistency 未测。
          - GAS：需 evidence 证据等级或 agg 的引用聚合；factcheck 缺失→FactConsistency 未测。
        整体 computable=任一路至少有一维可测；全部不可测→NOT_MEASURED，不可评分。
        """
        if not self.projects.exists(project_id):
            return {
                "project_id": project_id, "computable": False,
                "status": V.STATUS_NOT_MEASURED, "reasons": [f"项目不存在：{project_id}"],
                "inputs": {}, "bgs": {"status": V.STATUS_NOT_MEASURED, "reasons": ["项目不存在"]},
                "grs": {"status": V.STATUS_NOT_MEASURED, "reasons": ["项目不存在"]},
                "gas": {"status": V.STATUS_NOT_MEASURED, "reasons": ["项目不存在"]},
            }

        cfg = self.projects.get(project_id)
        rows = S.dedup_rows(self.samples.read_all(project_id))
        agg = S.aggregate(rows, cfg) if rows else {}
        audit = self._audit_loader(project_id) or {}
        factcheck = self._factcheck_loader(project_id) or []
        evidence = self._read_all_evidence(project_id)

        has_samples = bool(rows) and any(
            isinstance(p, dict) and p.get("mention_rate") is not None for p in agg.values())
        has_audit = any(isinstance(p, dict) and isinstance(p.get("dimensions"), dict)
                        for p in (audit.get("pages") or []))
        has_evidence = any(isinstance(e, dict) and e.get("evidence_grade") in
                           ("A", "B", "C", "D", "E") for e in evidence)
        has_cite_agg = any(isinstance(p, dict) and p.get("own_domain_cite_rate") is not None
                           for p in agg.values())
        has_factcheck = any(f.get("state") in ("一致", "被说错", "缺失") for f in factcheck)

        inputs = {
            "samples": {"available": bool(rows), "count": len(rows)},
            "aggregate": {"available": bool(agg)},
            "audit": {"available": has_audit},
            "factcheck": {"available": has_factcheck, "count": len(factcheck)},
            "evidence": {"available": has_evidence, "count": len(evidence)},
        }

        def dims_status(has_required: bool, has_fc: bool) -> dict:
            if not has_required:
                return {"status": V.STATUS_NOT_MEASURED}
            return {"status": V.STATUS_SCORED if has_fc else V.STATUS_PROVISIONAL}

        bgs = dims_status(has_samples, has_factcheck)
        bgs["reasons"] = ([] if has_samples else ["缺少有效样本聚合（BGS 无可观测维度）"]) + \
            ([] if has_factcheck else ["缺少 factcheck，事实准确性 A 维未测"])
        grs = dims_status(has_audit, has_factcheck)
        grs["reasons"] = ([] if has_audit else ["缺少 audit.json 页面诊断（GRS 无可观测维度）"]) + \
            ([] if has_factcheck else ["缺少 factcheck，事实一致性维未测"])
        gas_required = has_evidence or has_cite_agg
        gas = dims_status(gas_required, has_factcheck)
        gas["reasons"] = ([] if gas_required else ["缺少 evidence 证据等级或引用聚合（GAS 无可观测维度）"]) + \
            ([] if has_factcheck else ["缺少 factcheck，事实一致性维未测"])

        statuses = [bgs["status"], grs["status"], gas["status"]]
        if all(s == V.STATUS_NOT_MEASURED for s in statuses):
            overall = V.STATUS_NOT_MEASURED
        elif any(s == V.STATUS_PROVISIONAL for s in statuses) or not has_factcheck or len(rows) < V.MIN_SAMPLES_DEFAULT:
            overall = V.STATUS_PROVISIONAL
        else:
            overall = V.STATUS_SCORED

        reasons: list[str] = []
        for name, part in (("BGS", bgs), ("GRS", grs), ("GAS", gas)):
            for r in part["reasons"]:
                reasons.append(f"{name}：{r}")

        return {
            "project_id": project_id,
            "computable": overall != V.STATUS_NOT_MEASURED,
            "status": overall,
            "inputs": inputs,
            "bgs": bgs, "grs": grs, "gas": gas,
            "reasons": reasons,
        }

    def score_project(self, project_id: str, score_version: str = V.SCORE_VERSION,
                      sample_set: str | None = None) -> dict:
        """评分编排（方案 8.7 / 阶段 3）：先检查输入，可算则调 compute 落盘，
        不可算则返回带原因的报告，不写任何分数、不伪造零分。

        返回 {computable, status, project_id, reasons, score|None}。
        compute() 原契约不变（无样本仍抛 ScoreServiceError），本方法在上游拦截。
        """
        report = self.computability_report(project_id)
        if not report["computable"]:
            return {
                "computable": False, "status": V.STATUS_NOT_MEASURED,
                "project_id": project_id, "reasons": report["reasons"], "score": None,
            }
        try:
            score = self.compute(project_id, score_version=score_version, sample_set=sample_set)
        except ScoreServiceError as exc:
            return {
                "computable": False, "status": V.STATUS_NOT_MEASURED,
                "project_id": project_id, "reasons": [str(exc)], "score": None,
            }
        return {
            "computable": True, "status": score["status"], "project_id": project_id,
            "reasons": report["reasons"], "score": score,
        }
