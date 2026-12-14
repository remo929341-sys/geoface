"""V1.3 阶段 1：Schema 识别、字段/枚举映射、迁移与回滚（方案 14 章 MigrationService）。

职责严格限定为：Schema 识别、映射、迁移和回滚。对齐方案：
- 第 6 章：字段映射表、枚举兼容原则（LegacyStatusAdapter）、版本管理（manifest）、读取/写入兼容策略。
- 第 16 章：迁移对象、原则、流程、回滚条件与执行约束。
- 13.4：原子写入与并发保护（复用 core.storage / core.locking）。

关键红线：
- 历史记录无 schema_version 字段，版本识别靠字段结构 + 文件位置 + 格式特征（6.3）。
- 读取不修改原始数据（6.4）。
- 迁移默认写入独立目标目录，未通过校验和用户确认前不切换正式读取位置、不覆盖源文件（16.5）。
- 未知枚举值原样保留并映射为 unknown_legacy，不静默转为成功（6.2）。
"""
from __future__ import annotations

import json
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core import storage
from core.exceptions import MigrationError, ValidationError
from core.locking import file_lock
from core.paths import PathResolver, resolver

# ---------------------------------------------------------------------------
# 第 6 章：字段映射与枚举映射（显式定义，集中于此，供 Service 复用）
# ---------------------------------------------------------------------------

# 6.1 V1.2 → V1.3 字段映射：全部为“保留”，不改名、不删字段。
# 值 = (V1.2 字段, 处理) ；新增字段仅可选，不要求历史数据补齐。
FIELD_MAP: dict[str, dict[str, str]] = {
    "Project": {
        "project_id": "保留", "name": "保留", "status": "保留",
        "slug": "保留（兼容标识）",
    },
    "Evidence": {
        "sample_id": "保留（必要关联）", "evidence_grade": "保留 A–E",
        "evidence_type": "保留原语义", "content": "保留", "source_url": "保留",
    },
    "Analysis": {
        "analysis_id": "保留", "sample_id": "保留",
        "created_at": "保留", "status": "保留", "confidence": "保留",
    },
    "Annotation": {
        "field": "保留", "old_value": "保留", "new_value": "保留",
        "reason": "保留", "reviewer_id": "保留", "sample_key": "保留（旧样本回填）",
    },
    "Score": {
        "project_id": "保留（项目级归属）", "bgs": "保留", "grs": "保留",
        "gas": "保留", "overall": "保留", "status": "保留",
        "sample_count": "保留", "calculated_at": "保留",
        "score_version": "保留（可复算依据）", "weight_version": "保留",
        "analyzer_version": "保留", "sample_set_version": "保留",
        "dimensions": "保留（分项明细不删减）", "components": "保留",
        "sub_scores": "保留",
    },
    "Experiment": {
        "experiment_id": "保留", "status": "保留原有枚举（含 analyzed）",
        "result": "保留内嵌结构",
    },
}

# 6.2 LegacyStatusAdapter：原始值 → 内部标准值 → 前端展示值 → 是否允许反向写回。
# 未知值不得静默转换为成功；unknown_legacy 保留原值，展示为 unknown。
SCORE_STATUS_MAP: dict[str, dict[str, Any]] = {
    "SCORED": {"internal": "scored", "frontend": "success", "write_back": False},
    "PROVISIONAL": {"internal": "provisional", "frontend": "partial", "write_back": False},
    "NOT_MEASURED": {"internal": "not_measured", "frontend": "empty", "write_back": False},
}

# 分析结果状态（7.6）：源码内容状态，非 Job 状态。
ANALYSIS_STATUS_MAP: dict[str, dict[str, Any]] = {
    "pending": {"internal": "pending", "frontend": "pending", "write_back": False},
    "processing": {"internal": "processing", "frontend": "loading", "write_back": False},
    "completed": {"internal": "completed", "frontend": "success", "write_back": False},
    "partial": {"internal": "partial", "frontend": "partial", "write_back": False},
    "failed": {"internal": "failed", "frontend": "error", "write_back": False},
}


def map_status(raw: str | None, kind: str = "score") -> dict[str, Any]:
    """LegacyStatusAdapter：把原始状态映射为内部值 + 前端值 + 写回标志。

    未知值返回 unknown_legacy，保留原始值，前端显示 unknown，禁止静默成功。
    """
    table = SCORE_STATUS_MAP if kind == "score" else ANALYSIS_STATUS_MAP
    entry = table.get(raw or "")
    if entry is None:
        return {
            "raw": raw, "internal": "unknown_legacy", "frontend": "unknown",
            "write_back": False, "known": False,
        }
    return {
        "raw": raw, "internal": entry["internal"], "frontend": entry["frontend"],
        "write_back": entry["write_back"], "known": True,
    }


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class MigrationService:
    def __init__(self, root: Path | str | None = None, *, schema_resolver: PathResolver | None = None):
        self._resolver = schema_resolver or resolver()
        self._root = Path(root).resolve() if root is not None else self._resolver.root

    # -- 版本管理：读取 manifest（6.3） --
    def manifest(self) -> dict:
        p = self._resolver.schema_path("manifest.json")
        if not p.exists():
            raise MigrationError(f"缺少 Schema manifest：{p}")
        return storage.read_json(p, None) or {}

    def schema_for(self, entity: str) -> dict:
        """按 manifest 返回某实体的 schema 定义（6.3 校验规则来源）。"""
        m = self.manifest()
        entry = m.get("schemas", {}).get(entity)
        if not entry:
            raise MigrationError(f"manifest 未登记实体：{entity}")
        p = self._resolver.schema_path(entry["file"])
        data = storage.read_json(p, None)
        if not data:
            raise MigrationError(f"schema 文件缺失或损坏：{p}")
        return data

    # -- Schema 识别：字段结构 + 文件位置 + 格式特征（6.3/6.4），只读 --
    def identify(self, slug: str) -> dict:
        """只读识别项目下各实体文件与字段结构，不修改原始数据。"""
        self._resolver.check_slug(slug)
        project_dir = self._resolver.project_dir(slug)
        found: dict[str, dict] = {}
        file_markers = {
            "project": "geo.json",
            "samples": "samples",
            "evidence": "evidence",
            "scores": "scores",
            "annotations": "annotations",
        }
        for name, marker in file_markers.items():
            p = project_dir / marker
            exists = p.exists()
            count = 0
            if exists and p.is_dir():
                count = sum(1 for f in p.iterdir() if f.is_file())
            elif exists:
                count = 1
            found[name] = {"path": str(p), "exists": exists, "file_count": count}
        return {"slug": slug, "project_dir": str(project_dir), "entities": found,
                "identified_at": _now_iso()}

    # -- 字段映射预览：按 FIELD_MAP 列出保留字段，不写任何文件（6.1/16.3） --
    def field_mapping_preview(self, entity: str) -> dict:
        if entity not in FIELD_MAP:
            raise MigrationError(f"未定义字段映射的实体：{entity}")
        return {"entity": entity, "fields": dict(FIELD_MAP[entity]), "action": "preserve_only"}

    # -- 迁移预览：只读，生成源清单与哈希，绝不覆盖（16.3/16.5） --
    def preview(self, slug: str) -> dict:
        """迁移预览：只读识别 + 字段映射清单 + 源文件哈希。不写目标、不切换读取位置。"""
        identified = self.identify(slug)
        project_dir = Path(identified["project_dir"])
        source_files: list[dict] = []
        for p in sorted(project_dir.rglob("*")):
            if p.is_file() and p.name != ".lock":  # 锁文件不是业务数据，不迁移/不哈希
                source_files.append({
                    "path": str(p.relative_to(project_dir)),
                    "sha256": storage.sha256_file(p),
                    "size": p.stat().st_size,
                })
        return {
            "preview_id": "mig_" + uuid.uuid4().hex[:12],
            "slug": slug,
            "identified": identified,
            "source_files": source_files,
            "field_maps": {e: dict(f) for e, f in FIELD_MAP.items()},
            "target": "独立临时目录（未创建）",
            "read_location_switched": False,
            "requires_user_confirmation": True,
            "created_at": _now_iso(),
        }

    # -- 迁移执行：写入独立目标目录，不覆盖源、不切换正式读取位置（16.5） --
    def migrate_to_copy(self, slug: str, target_dir: Path | str) -> dict:
        """把项目复制到独立目标目录并校验哈希；源目录只读，读取位置不变。

        未通过校验或用户未确认前，调用方不得把正式读取指向 target_dir。
        """
        self._resolver.check_slug(slug)
        source = self._resolver.project_dir(slug)
        if not source.exists():
            raise MigrationError(f"项目目录不存在：{source}")
        target = Path(target_dir).resolve()
        if target == source or source in target.parents or target in source.parents:
            raise MigrationError("迁移目标不得与源目录相同、互为父子，避免覆盖原始数据")
        if target.exists() and any(target.iterdir()):
            raise MigrationError(f"迁移目标目录非空，拒绝覆盖：{target}")

        # 锁源项目目录本身（与正式 project_lock 同一文件），保证临时 root 测试不触碰真实 work
        with file_lock(source / ".lock"):
            target.mkdir(parents=True, exist_ok=True)
            manifest_rows: list[dict] = []
            try:
                for p in sorted(source.rglob("*")):
                    if not p.is_file() or p.name == ".lock":  # 锁文件不迁移
                        continue
                    rel = p.relative_to(source)
                    dst = target / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, dst)
                    manifest_rows.append({
                        "path": str(rel),
                        "source_sha256": storage.sha256_file(p),
                        "target_sha256": storage.sha256_file(dst),
                    })
                # 校验：哈希一致、无半完成状态
                bad = [r for r in manifest_rows if r["source_sha256"] != r["target_sha256"]]
                if bad:
                    raise MigrationError(f"迁移后哈希不一致：{[r['path'] for r in bad]}")
            except Exception:
                # 失败不留半完成状态：清理本次目标内容，源文件从未被写
                if target.exists():
                    shutil.rmtree(target, ignore_errors=True)
                raise

        log = {
            "migration_id": "mig_" + uuid.uuid4().hex[:12],
            "slug": slug,
            "source_dir": str(source),
            "target_dir": str(target),
            "source_files": manifest_rows,
            "file_count": len(manifest_rows),
            "read_location_switched": False,
            "result": "copied_and_verified",
            "version": self.manifest().get("schema_set_version"),
            "created_at": _now_iso(),
        }
        # 迁移日志写入目标目录（独立目录内），不触碰源数据
        storage.write_json(target / "migration_log.json", log)
        return log

    # -- 回滚：校验备份哈希后按清单恢复；本实现不切换正式读取位置，故回滚=废弃副本 --
    def rollback(self, migration_log_path: Path | str) -> dict:
        """回滚一次副本迁移。

        正式读取位置从未切换，因此回滚只需校验副本哈希完整性后删除副本目录；
        任何哈希异常都停止并保留现场日志，禁止自动清理（16.5）。
        """
        p = Path(migration_log_path).resolve()
        log = storage.read_json(p, None)
        if not log or "target_dir" not in log:
            raise MigrationError(f"回滚日志缺失或损坏：{p}")
        target = Path(log["target_dir"])
        # 先校验迁移后哈希仍与清单一致，防止副本在迁移后被篡改
        for row in log.get("source_files", []):
            f = target / row["path"]
            if not f.exists() or storage.sha256_file(f) != row["target_sha256"]:
                raise MigrationError(
                    f"回滚前校验失败，保留现场不清理：{row['path']}（日志 {p}）")
        shutil.rmtree(target, ignore_errors=True)
        return {"migration_id": log.get("migration_id"),
                "rollback_at": _now_iso(), "target_removed": str(target),
                "read_location_was_switched": False}
