"""ReviewService：人工审核编排（V1.3 方案 14 章 / 15.2）。

职责严格限定：待审核查询、审核提交、Annotation 保存（14 章）。
- 复用现有 AnalysisRepository（读待审核分析）与 AnnotationRepository（追加审核留痕），
  不新建仓储、不改原始 Sample/Analysis、不负责评分（方案 13.1 / 数据保护）。
- 幂等：同一 (analysis_id, field, new_value) 已存在 Annotation 时不重复追加（11.7）。
- Annotation 字段按 annotation.schema.json：保留修改前后值、审核人、原因、时间。
  历史字段不丢失，只追加，不覆盖。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path

from repositories import (
    AnalysisRepository,
    AnnotationRepository,
    LocalAnalysisRepository,
    LocalAnnotationRepository,
)


class ReviewServiceError(Exception):
    """审核服务失败（缺字段、目标不存在等）。"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


# 低置信度阈值：用于从 Analysis 判定是否进入人工审核（方案 5.5 confidence）。
DEFAULT_CONFIDENCE_THRESHOLD = 0.6


class ReviewService:
    def __init__(self,
                 analysis_repo: AnalysisRepository | None = None,
                 annotation_repo: AnnotationRepository | None = None,
                 *,
                 root: Path | None = None,
                 confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD):
        self.analyses = analysis_repo or LocalAnalysisRepository(root)
        self.annotations = annotation_repo or LocalAnnotationRepository(root)
        self._threshold = confidence_threshold

    def list_pending(self, slug: str, *, limit: int | None = None) -> list[dict]:
        """待审核列表：从 Analysis 取低置信度或失败/部分状态的分析记录。

        判定口径：confidence < 阈值，或 status 属 partial/failed（方案 5.5）。
        不读取或修改原始 Sample；返回项带 sample_id/analysis_id 供提交时定位。
        """
        pending_status = {"partial", "failed"}
        out: list[dict] = []
        for a in self.analyses.read_all(slug):
            conf = a.get("confidence")
            status = a.get("status")
            low_conf = isinstance(conf, (int, float)) and conf < self._threshold
            if low_conf or status in pending_status:
                out.append({
                    "analysis_id": a.get("analysis_id"),
                    "sample_id": a.get("sample_id"),
                    "status": status,
                    "confidence": conf,
                })
        return out[:limit] if limit is not None else out

    def submit_review(self, slug: str, payload: dict) -> dict:
        """提交审核：校验必填字段，追加 Annotation（幂等），返回审核留痕。

        必填：analysis_id（或 sample_key）、field、old_value、new_value、reason。
        reviewer_id 单用户模式可为 null（annotation.schema.json）。
        """
        required = ("field", "old_value", "new_value", "reason")
        missing = [k for k in required if k not in payload]
        analysis_id = payload.get("analysis_id")
        sample_key = payload.get("sample_key")
        if not analysis_id and not sample_key:
            missing.append("analysis_id 或 sample_key")
        if missing:
            raise ReviewServiceError("缺参数：" + ", ".join(missing))

        # 幂等：已存在相同 (analysis_id/sample_key, field, new_value) 的审核记录则复用，不重复追加
        for existing in self.annotations.list(slug):
            if (existing.get("analysis_id") == analysis_id
                    and existing.get("sample_key") == sample_key
                    and existing.get("field") == payload["field"]
                    and existing.get("new_value") == payload["new_value"]):
                return existing

        annotation = {
            "annotation_id": "annotation_" + uuid.uuid4().hex[:16],
            "analysis_id": analysis_id,
            "sample_key": sample_key,
            "reviewer_id": payload.get("reviewer_id"),
            "field": payload["field"],
            "old_value": payload["old_value"],
            "new_value": payload["new_value"],
            "reason": payload["reason"],
            "reviewed_at": payload.get("reviewed_at") or _now_iso(),
        }
        self.annotations.append(slug, annotation)
        return annotation
