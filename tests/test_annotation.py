"""V1.2 阶段 4：人工审核留痕测试。

覆盖第 10.6 节：原始分析结果只读保留、修改前后值/审核人/原因/时间留痕、
软删除不丢原始行、审核后口径进入指标。全程内存 repo，不写真实 work/。
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import sample as S  # noqa: E402


def _sample(key="k1", **over):
    r = {
        "date": "2026-12-14", "platform": "deepseek", "question_id": "Q1",
        "round": 1, "sample_mode": "api", "ok": True,
        "answer": "原文", "raw_answer": "原文", "sample_id": "sample_" + "0" * 16,
        "analysis": {
            "brand_mentioned": False, "brand_rank": 0,
            "competitors_mentioned": [], "cited_domains": [],
            "own_domain_cited": False, "recommendation_level": "R1",
        },
    }
    r.update(over)
    return r


class MemAnnotationRepo:
    def __init__(self):
        self.rows = []

    def append(self, slug, annotation):
        self.rows.append(annotation)

    def list(self, slug):
        return list(self.rows)


class TestMakeAnnotation(unittest.TestCase):
    def test_fields_per_v12_7_7(self):
        a = S.make_annotation(_sample(), "analysis.brand_mentioned", False, True,
                              reason="人工确认", reviewer_id="u1")
        self.assertTrue(a["annotation_id"].startswith("annotation_"))
        self.assertEqual(a["field"], "analysis.brand_mentioned")
        self.assertEqual(a["old_value"], False)
        self.assertEqual(a["new_value"], True)
        self.assertEqual(a["reason"], "人工确认")
        self.assertEqual(a["reviewer_id"], "u1")
        self.assertTrue(a["reviewed_at"])
        self.assertEqual(a["sample_key"], S.sample_key(_sample()))

    def test_reason_truncated(self):
        a = S.make_annotation(_sample(), "f", 0, 1, reason="x" * 900)
        self.assertEqual(len(a["reason"]), 500)


class TestEffectiveAnalysis(unittest.TestCase):
    def test_no_overlay_returns_original(self):
        r = _sample()
        self.assertIs(S.effective_analysis(r), r["analysis"])

    def test_overlay_wins_without_mutating_original(self):
        r = _sample(reviewed_analysis={"brand_mentioned": True, "brand_rank": 2})
        eff = S.effective_analysis(r)
        self.assertTrue(eff["brand_mentioned"])
        self.assertEqual(eff["brand_rank"], 2)
        self.assertFalse(r["analysis"]["brand_mentioned"])  # 原始只读
        self.assertEqual(r["analysis"]["brand_rank"], 0)


class TestPatchSample(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = MemAnnotationRepo()

    def tearDown(self):
        self.tmp.cleanup()

    def _files(self, row):
        d = Path(self.tmp.name) / "samples"
        d.mkdir(exist_ok=True)
        f = d / f"{row['date']}.jsonl"
        f.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
        return f

    def test_patch_keeps_original_and_logs_annotations(self):
        row = _sample()
        f = self._files(row)
        with mock.patch.object(S.G, "project_lock", return_value=mock.MagicMock()), \
             mock.patch.object(S, "_sample_files", return_value=[f]), \
             mock.patch.object(S.G, "load_config", return_value={"questions": []}), \
             mock.patch.object(S, "recompute_metrics", return_value={"sample_count": 1}):
            res = S.patch_sample("x", S.sample_key(row),
                                 {"brand_mentioned": True, "brand_rank": 2,
                                  "review_note": "人工确认", "needs_review": False},
                                 reviewer_id="u1", repo=self.repo)
        self.assertTrue(res["ok"])
        saved = json.loads(f.read_text(encoding="utf-8").strip())
        # 原始判读一字未改
        self.assertFalse(saved["analysis"]["brand_mentioned"])
        self.assertEqual(saved["analysis"]["brand_rank"], 0)
        # 修订落到独立字段
        self.assertTrue(saved["reviewed_analysis"]["brand_mentioned"])
        self.assertEqual(saved["reviewed_analysis"]["brand_rank"], 2)
        # 审核元信息
        self.assertTrue(saved["manual_override"])
        self.assertTrue(saved["reviewed_at"])
        # 留痕：3 条字段变更，各含修改前后值/原因/时间/审核人
        self.assertEqual(len(self.repo.rows), 3)
        fields = {a["field"] for a in self.repo.rows}
        self.assertEqual(fields, {"analysis.brand_mentioned", "analysis.brand_rank", "needs_review"})
        for a in self.repo.rows:
            self.assertEqual(a["reason"], "人工确认")
            self.assertEqual(a["reviewer_id"], "u1")
            self.assertTrue(a["reviewed_at"])
            self.assertIn("old_value", a)
            self.assertIn("new_value", a)

    def test_delete_is_soft_no_row_pop(self):
        row = _sample()
        f = self._files(row)
        with mock.patch.object(S.G, "project_lock", return_value=mock.MagicMock()), \
             mock.patch.object(S, "_sample_files", return_value=[f]), \
             mock.patch.object(S.G, "load_config", return_value={"questions": []}), \
             mock.patch.object(S, "recompute_metrics", return_value={"sample_count": 0}):
            res = S.patch_sample("x", S.sample_key(row),
                                 {"delete": True, "review_note": "坏样本"}, repo=self.repo)
        self.assertTrue(res["ok"])
        lines = f.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 1)  # 原始行仍在，没被 pop
        saved = json.loads(lines[0])
        self.assertEqual(saved["status"], "excluded")
        self.assertEqual(saved["raw_answer"], "原文")  # 原始回答保留
        self.assertEqual(len(self.repo.rows), 1)
        self.assertEqual(self.repo.rows[0]["field"], "status")
        self.assertEqual(self.repo.rows[0]["new_value"], "excluded")

    def test_delete_idempotent_no_extra_annotation(self):
        row = _sample(status="excluded")
        f = self._files(row)
        with mock.patch.object(S.G, "project_lock", return_value=mock.MagicMock()), \
             mock.patch.object(S, "_sample_files", return_value=[f]), \
             mock.patch.object(S.G, "load_config", return_value={"questions": []}), \
             mock.patch.object(S, "recompute_metrics", return_value={"sample_count": 0}):
            S.patch_sample("x", S.sample_key(row), {"delete": True}, repo=self.repo)
        self.assertEqual(len(self.repo.rows), 0)  # 已是 excluded，不重复留痕

    def test_missing_key_returns_error(self):
        with mock.patch.object(S.G, "project_lock", return_value=mock.MagicMock()), \
             mock.patch.object(S, "_sample_files", return_value=[]), \
             mock.patch.object(S.G, "load_config", return_value={}):
            res = S.patch_sample("x", "nope", {"brand_mentioned": True}, repo=self.repo)
        self.assertFalse(res["ok"])


class TestAggregateAuditView(unittest.TestCase):
    def _cfg(self):
        return {"brand": {"name": "AIGCLINK"}, "site": "aigclink.com"}

    def test_audit_overlay_changes_metric(self):
        rows = [_sample(
            platform="deepseek", brand_in_question=False,
            analysis={"brand_mentioned": False, "brand_rank": 0,
                      "competitors_mentioned": [], "cited_domains": [],
                      "own_domain_cited": False},
            reviewed_analysis={"brand_mentioned": True})]
        out = S.aggregate(rows, self._cfg())
        self.assertEqual(out["deepseek"]["mention_rate"], 1.0)

    def test_soft_deleted_excluded_from_metric(self):
        rows = [
            _sample(platform="deepseek", brand_in_question=False,
                    analysis={"brand_mentioned": True, "brand_rank": 1,
                              "competitors_mentioned": [], "cited_domains": [],
                              "own_domain_cited": False}),
            _sample(platform="deepseek", question_id="Q2", status="excluded",
                    brand_in_question=False,
                    analysis={"brand_mentioned": False, "brand_rank": 0,
                              "competitors_mentioned": [], "cited_domains": [],
                              "own_domain_cited": False}),
        ]
        out = S.aggregate(rows, self._cfg())
        self.assertEqual(out["deepseek"]["samples"], 1)
        self.assertEqual(out["deepseek"]["mention_rate"], 1.0)


if __name__ == "__main__":
    unittest.main()
