"""V1.3 阶段 1：Schema 兼容与基础服务测试。

覆盖方案阶段 1 验收：
- 历史数据可读取、新数据可写入、旧字段不覆盖
- 第 6 章字段映射与枚举映射（未知值不静默转成功）
- manifest 与分析 schema 已入库并被校验流程引用
- 迁移可预览、写独立副本、不覆盖源、可回滚
- ProjectService 标识解析、SampleService 原始回答保护

全部使用临时目录 + tempfile，不触碰真实 work/ 数据。
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from core import PathResolver, configure, read_json, write_json  # noqa: E402
from core.exceptions import MigrationError, ProjectNotFoundError  # noqa: E402
from repositories import (  # noqa: E402
    LocalProjectRepository, LocalSampleRepository, LocalScoreRepository,
)
from services import (  # noqa: E402
    MigrationService, ProjectService, SampleService,
    FIELD_MAP, SCORE_STATUS_MAP, map_status,
)


class _TempResolverMixin:
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "work").mkdir()
        (self.root / "schemas").mkdir()
        # 复制真实 schemas 到临时目录，避免改仓库文件
        for f in (ROOT / "schemas").glob("*.json"):
            (self.root / "schemas" / f.name).write_text(f.read_text("utf-8"), encoding="utf-8")
        self._saved_resolver = configure(self.root)
        self.resolver = PathResolver(self.root)

    def tearDown(self):
        configure(ROOT)
        self._tmp.cleanup()
        super().tearDown()

    def _make_project(self, slug="cnipa", extra=None):
        d = self.root / "work" / slug
        d.mkdir(parents=True, exist_ok=True)
        cfg = {"slug": slug, "name": "测试项目", "status": "active",
               "legacy_field": "V1.2 原字段值"}
        if extra:
            cfg.update(extra)
        write_json(d / "geo.json", cfg)
        return d


class TestProjectService(_TempResolverMixin, unittest.TestCase):
    def test_list_detail_and_status(self):
        self._make_project("cnipa")
        self._make_project("sotik", extra={"status": "draft"})
        svc = ProjectService()
        names = {p["name"] for p in svc.list()}
        self.assertEqual(names, {"测试项目", "测试项目"})
        self.assertEqual(svc.get("cnipa")["slug"], "cnipa")
        self.assertEqual(svc.status("cnipa"), "active")
        self.assertEqual(svc.status("sotik"), "draft")

    def test_resolve_slug_code_and_id_no_guess(self):
        self._make_project("cnipa", extra={"project_code": "cnipa", "project_id": "project_cn"})
        svc = ProjectService()
        for ident in ("cnipa", "project_cn"):
            self.assertEqual(svc.resolve(ident), "cnipa")
        with self.assertRaises(ProjectNotFoundError):
            svc.resolve("not-exist")

    def test_status_missing_is_unknown_not_fabricated(self):
        d = self.root / "work" / "cnipa"
        d.mkdir(parents=True)
        write_json(d / "geo.json", {"slug": "cnipa"})
        self.assertEqual(ProjectService().status("cnipa"), "unknown")


class TestSampleService(_TempResolverMixin, unittest.TestCase):
    def test_read_all_and_append_preserves_raw(self):
        svc = SampleService()
        row = {"sample_id": "sample_1", "answer": "原始回答不可改", "date": "2026-12-15"}
        svc.append_samples("cnipa", "2026-12-15", [row])
        svc.append_samples("cnipa", "2026-12-15",
                           [{"sample_id": "sample_2", "answer": "第二条", "date": "2026-12-15"}])
        rows = svc.read_all("cnipa")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["answer"], "原始回答不可改")

    def test_collect_delegates_to_runner(self):
        calls = []
        svc = SampleService(runner=lambda slug, **kw: calls.append((slug, kw)) or {"ok": True})
        self.assertTrue(svc.collect("cnipa", repeat=2)["ok"])
        self.assertEqual(calls, [("cnipa", {"repeat": 2})])


class TestSchemaAndMapping(_TempResolverMixin, unittest.TestCase):
    def test_manifest_and_analysis_schema_loaded_by_validation_flow(self):
        svc = MigrationService(self.root, schema_resolver=self.resolver)
        manifest = svc.manifest()
        self.assertIn("analysis", manifest["schemas"])
        schema = svc.schema_for("analysis")
        self.assertEqual(schema["title"], "Analysis")
        self.assertIn("sample_id", schema["required"])

    def test_field_map_preserves_all_v12_fields(self):
        self.assertIn("sample_id", FIELD_MAP["Evidence"])
        self.assertIn("evidence_grade", FIELD_MAP["Evidence"])
        self.assertIn("sample_set_version", FIELD_MAP["Score"])
        self.assertIn("dimensions", FIELD_MAP["Score"])

    def test_status_mapping_unknown_never_becomes_success(self):
        self.assertEqual(map_status("SCORED")["frontend"], "success")
        self.assertEqual(map_status("NOT_MEASURED")["frontend"], "empty")
        weird = map_status("SOMETHING_NEW")
        self.assertEqual(weird["internal"], "unknown_legacy")
        self.assertEqual(weird["frontend"], "unknown")
        self.assertFalse(weird["known"])
        self.assertFalse(weird["write_back"])

    def test_score_status_map_write_back_false(self):
        for entry in SCORE_STATUS_MAP.values():
            self.assertFalse(entry["write_back"])


class TestMigration(_TempResolverMixin, unittest.TestCase):
    def test_preview_is_readonly_and_shows_hashes(self):
        d = self._make_project("cnipa")
        before = (d / "geo.json").read_bytes()
        svc = MigrationService(self.root, schema_resolver=self.resolver)
        pv = svc.preview("cnipa")
        self.assertTrue(pv["requires_user_confirmation"])
        self.assertFalse(pv["read_location_switched"])
        self.assertTrue(any(r["path"] == "geo.json" and r["sha256"] for r in pv["source_files"]))
        self.assertEqual((d / "geo.json").read_bytes(), before)

    def test_migrate_to_copy_no_source_overwrite_and_rollback(self):
        d = self._make_project("cnipa")
        original = (d / "geo.json").read_bytes()
        svc = MigrationService(self.root, schema_resolver=self.resolver)
        target = self.root / "mig_target"
        log = svc.migrate_to_copy("cnipa", target)
        self.assertEqual(log["result"], "copied_and_verified")
        self.assertFalse(log["read_location_switched"])
        self.assertEqual((d / "geo.json").read_bytes(), original)  # 源未变
        self.assertEqual((target / "geo.json").read_bytes(), original)  # 副本完整
        rb = svc.rollback(target / "migration_log.json")
        self.assertTrue(rb["target_removed"].endswith("mig_target"))
        self.assertFalse(target.exists())
        self.assertEqual((d / "geo.json").read_bytes(), original)  # 回滚后源仍在

    def test_migrate_rejects_target_overlap(self):
        d = self._make_project("cnipa")
        svc = MigrationService(self.root, schema_resolver=self.resolver)
        with self.assertRaises(MigrationError):
            svc.migrate_to_copy("cnipa", d / "sub")  # 目标在源内，拒绝

    def test_rollback_blocked_on_tampered_copy(self):
        d = self._make_project("cnipa")
        svc = MigrationService(self.root, schema_resolver=self.resolver)
        target = self.root / "mig_target"
        svc.migrate_to_copy("cnipa", target)
        (target / "geo.json").write_text("{}", encoding="utf-8")  # 篡改副本
        with self.assertRaises(MigrationError):
            svc.rollback(target / "migration_log.json")
        self.assertTrue(target.exists())  # 校验失败保留现场不清理


if __name__ == "__main__":
    unittest.main(verbosity=2)
