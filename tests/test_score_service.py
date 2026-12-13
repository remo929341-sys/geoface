"""阶段 5b：ScoreService 评分落盘服务测试（V1.2 第 16.3 节契约）。

全部使用临时目录 + 内存 loader，不触碰真实 work/ 数据。
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, "D:/geolook-main/scripts")

from repositories import (
    LocalAnnotationRepository,
    LocalEvidenceRepository,
    LocalProjectRepository,
    LocalSampleRepository,
    LocalScoreRepository,
)
from scoring import versions as V
from services import ScoreService, ScoreServiceError


def _cfg():
    return {"brand": {"name": "测试品牌", "site": "example.com"},
            "questions": [], "competitors": []}


def _row(level="R5", *, excluded=False, reviewed=None):
    r = {
        "date": "2026-12-14", "platform": "deepseek", "question": "推荐?",
        "ok": True, "answer": "推荐测试品牌",
        "analysis": {
            "brand_mentioned": True, "brand_rank": 1,
            "recommendation_level": level,
            "recommendation_score": {"R5": 1.0, "R1": 0.2}.get(level),
            "competitors_mentioned": [], "cited_domains": [],
            "own_domain_cited": True,
        },
    }
    if excluded:
        r["status"] = "excluded"
    if reviewed:
        r["reviewed_analysis"] = reviewed
    return r


class TestScoreServiceContract(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.pr = LocalProjectRepository(self.root)
        self.sr = LocalSampleRepository(self.root)
        self.er = LocalEvidenceRepository(self.root)
        self.ar = LocalAnnotationRepository(self.root)
        self.scorerepo = LocalScoreRepository(self.root)
        self.pr.save("demo", _cfg())

    def tearDown(self):
        self.td.cleanup()

    def svc(self, **kw):
        kw.setdefault("audit_loader", lambda s: {"pages": []})
        kw.setdefault("factcheck_loader", lambda s: [])
        return ScoreService(self.pr, self.sr, self.er, self.ar, self.scorerepo, **kw)

    def test_compute_returns_full_contract(self):
        self.sr.append("demo", "2026-12-14", [_row()])
        rec = self.svc().compute("demo")
        for k in ("score_id", "project_id", "score_version", "bgs", "grs", "gas",
                  "overall", "status", "sample_count", "calculated_at"):
            self.assertIn(k, rec)
        self.assertTrue(rec["score_id"].startswith("score_"))
        self.assertEqual(rec["project_id"], "demo")
        self.assertIn(rec["status"], (V.STATUS_SCORED, V.STATUS_PROVISIONAL, V.STATUS_NOT_MEASURED))
        # 版本元数据（第 11.8 节）
        for k in ("weight_version", "analyzer_version", "sample_set_version"):
            self.assertIn(k, rec)

    def test_project_not_found_raises(self):
        with self.assertRaises(ScoreServiceError):
            self.svc().compute("nope")

    def test_no_samples_raises(self):
        with self.assertRaises(ScoreServiceError):
            self.svc().compute("demo")

    def test_persisted_via_repository(self):
        self.sr.append("demo", "2026-12-14", [_row()])
        rec = self.svc().compute("demo")
        saved = self.scorerepo.get("demo", rec["score_id"])
        self.assertEqual(saved["bgs"], rec["bgs"])
        self.assertEqual(saved["score_id"], rec["score_id"])

    def test_history_not_overwritten(self):
        # 两次评分生成不同 score_id，旧记录仍在（第 11.7 节：不覆盖旧评分）
        self.sr.append("demo", "2026-12-14", [_row()])
        a = self.svc().compute("demo")["score_id"]
        b = self.svc().compute("demo")["score_id"]
        self.assertNotEqual(a, b)
        self.assertEqual(len(self.scorerepo.list("demo")), 2)
        self.assertIsNotNone(self.scorerepo.get("demo", a))

    def test_latest(self):
        self.sr.append("demo", "2026-12-14", [_row()])
        rec = self.svc().compute("demo")
        self.assertEqual(self.svc().latest("demo")["score_id"], rec["score_id"])


class TestScoreServiceDataFlow(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.pr = LocalProjectRepository(self.root)
        self.sr = LocalSampleRepository(self.root)
        self.pr.save("demo", _cfg())

    def tearDown(self):
        self.td.cleanup()

    def svc(self, audit=None, factcheck=None, evidence_repo=None):
        er = evidence_repo or LocalEvidenceRepository(self.root)
        return ScoreService(self.pr, self.sr, er,
                            score_repo=LocalScoreRepository(self.root),
                            audit_loader=lambda s: audit or {"pages": []},
                            factcheck_loader=lambda s: factcheck or [])

    def test_audit_and_factcheck_flow_into_scores(self):
        self.sr.append("demo", "2026-12-14", [_row()])
        audit = {"pages": [{"dimensions": {"可抓取性": 15, "内容长度": 15,
                                           "结构规范": 20, "可抽取块": 25,
                                           "权威信号": 15, "对题性": 10}}]}
        fc = [{"state": "一致"}]
        rec = self.svc(audit=audit, factcheck=fc).compute("demo")
        self.assertEqual(rec["grs"], 100.0)  # audit 全满分 → GRS 100
        self.assertEqual(rec["dimensions"]["bgs"]["A"], 100.0)  # factcheck → BGS.A

    def test_evidence_flows_into_gas(self):
        self.sr.append("demo", "2026-12-14", [_row()])
        er = LocalEvidenceRepository(self.root)
        er.append("demo", "2026-12-14", [{"evidence_grade": "A"}])
        rec = self.svc(evidence_repo=er).compute("demo")
        self.assertEqual(rec["dimensions"]["gas"]["SourceQuality"], 100.0)

    def test_review_view_used_not_raw(self):
        # 4b 审核口径：raw=R1，reviewed=R5 → 评分应读到 R5（审核后）
        raw = _row(level="R1")
        raw["reviewed_analysis"] = {"recommendation_level": "R5", "recommendation_score": 1.0}
        self.sr.append("demo", "2026-12-14", [raw])
        rec = self.svc().compute("demo")
        levels = rec["dimensions"]["bgs"]
        # BGS.R 来自 aggregate.recommend_rate；审核后 R5 → 推荐率 100
        self.assertEqual(levels["R"], 100.0)

    def test_excluded_sample_not_counted(self):
        live = _row(level="R5")
        live["question_id"] = "Q1"
        dead = _row(level="R1", excluded=True)
        dead["question_id"] = "Q2"  # 不同问题键，避免被 dedup 合并
        self.sr.append("demo", "2026-12-14", [live, dead])
        rec = self.svc().compute("demo")
        self.assertEqual(rec["sample_count"], 1)  # 软删除不计入

    def test_dedup_applied(self):
        r1 = _row(level="R5")
        r2 = dict(r1)
        r2["answer"] = "重复回答"
        self.sr.append("demo", "2026-12-14", [r1, r2])
        rec = self.svc().compute("demo")
        self.assertEqual(rec["sample_count"], 1)  # 同键去重

    def test_missing_audit_grs_none_not_zero(self):
        self.sr.append("demo", "2026-12-14", [_row()])
        rec = self.svc(audit={"pages": []}).compute("demo")
        self.assertIsNone(rec["grs"])  # 无页面诊断 → 未测，不是 0


if __name__ == "__main__":
    unittest.main()
