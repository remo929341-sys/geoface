"""V1.3 阶段 3：评分输入、可计算性报告与首次评分测试。

覆盖方案 20.3 与阶段 3 验收：
- 可计算性报告：三路输入齐备/缺失/部分、status 三态、不足显示原因、不伪造零分
- 首次评分编排 score_project：可计算则落盘、不可计算则 score=None 且不落盘
- BGS/GRS/GAS/综合分公式不变、项目级聚合、版本字段完整
- 历史评分不覆盖、复算一致

全部使用临时目录 + 内存 loader，不触碰真实 work/ 数据。
"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from repositories import (  # noqa: E402
    LocalAnnotationRepository, LocalEvidenceRepository, LocalProjectRepository,
    LocalSampleRepository, LocalScoreRepository,
)
from scoring import versions as V  # noqa: E402
from services import ScoreService, ScoreServiceError  # noqa: E402


def _cfg():
    return {"slug": "demo", "brand": {"name": "测试品牌", "site": "https://example.com"},
            "questions": [], "competitors": []}


def _row(level="R5"):
    return {
        "date": "2026-12-14", "platform": "deepseek", "question": "推荐?",
        "ok": True, "answer": "推荐测试品牌 https://example.com",
        "analysis": {
            "brand_mentioned": True, "brand_rank": 1, "recommendation_level": level,
            "recommendation_score": {"R5": 1.0, "R1": 0.2}.get(level),
            "competitors_mentioned": [], "cited_domains": ["example.com"],
            "own_domain_cited": True,
        },
    }


def _evidence():
    return {"evidence_id": "evidence_" + "a" * 16, "sample_id": "sample_" + "b" * 16,
            "evidence_type": "citation", "content": "来源片段", "source_url": "https://example.com",
            "evidence_grade": "A", "confidence": 0.9, "created_at": "2026-12-14T00:00:00+08:00"}


class _Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.pr = LocalProjectRepository(self.root)
        self.sr = LocalSampleRepository(self.root)
        self.er = LocalEvidenceRepository(self.root)
        self.ar = LocalAnnotationRepository(self.root)
        self.scores = LocalScoreRepository(self.root)

    def tearDown(self):
        self.td.cleanup()

    def svc(self, audit=None, factcheck=None, evidence=None):
        return ScoreService(
            self.pr, self.sr, self.er, self.ar, self.scores,
            audit_loader=lambda s: audit if audit is not None else {"pages": []},
            factcheck_loader=lambda s: factcheck if factcheck is not None else [],
        )


class TestComputability(_Base):
    def test_missing_project_is_not_measured(self):
        r = self.svc().computability_report("nope")
        self.assertFalse(r["computable"])
        self.assertEqual(r["status"], V.STATUS_NOT_MEASURED)
        self.assertTrue(r["reasons"])

    def test_no_samples_reports_all_three_inputs_missing(self):
        self.pr.save("demo", _cfg())
        r = self.svc().computability_report("demo")
        self.assertFalse(r["computable"])
        self.assertEqual(r["status"], V.STATUS_NOT_MEASURED)
        joined = " ".join(r["reasons"])
        self.assertIn("BGS", joined)
        self.assertIn("GRS", joined)
        self.assertIn("GAS", joined)
        self.assertFalse(r["inputs"]["samples"]["available"])

    def test_samples_only_computable_with_partial_reasons(self):
        self.pr.save("demo", _cfg())
        self.sr.append("demo", "2026-12-14", [_row()])
        r = self.svc().computability_report("demo")
        self.assertTrue(r["computable"])  # BGS 有观测可测
        self.assertTrue(r["inputs"]["samples"]["available"])
        self.assertFalse(r["inputs"]["audit"]["available"])
        self.assertFalse(r["inputs"]["factcheck"]["available"])
        joined = " ".join(r["reasons"])
        self.assertIn("GRS", joined)  # 不足原因披露，不静默
        self.assertIn("factcheck", joined)

    def test_full_inputs_scored_status(self):
        self.pr.save("demo", _cfg())
        self.sr.append("demo", "2026-12-14", [_row()])
        self.er.append("demo", "2026-12-14", [_evidence()])
        audit = {"pages": [{"dimensions": {"可抓取性": 12, "内容长度": 12, "结构规范": 16,
                                            "可抽取块": 20, "权威信号": 12, "对题性": 8}}]}
        factcheck = [{"state": "一致"}, {"state": "一致"}]
        r = self.svc(audit=audit, factcheck=factcheck).computability_report("demo")
        self.assertTrue(r["computable"])
        self.assertTrue(r["inputs"]["audit"]["available"])
        self.assertTrue(r["inputs"]["factcheck"]["available"])
        self.assertTrue(r["inputs"]["evidence"]["available"])
        # 三路输入齐备但样本数(1) < MIN_SAMPLES_DEFAULT(30)：按方案 11.7 为 PROVISIONAL，
        # 样本不足不伪造 SCORED（SCORED 判定已由 test_scoring.py 覆盖）。
        self.assertEqual(r["status"], V.STATUS_PROVISIONAL)


class TestScoreProject(_Base):
    def test_not_computable_returns_none_and_no_persist(self):
        self.pr.save("demo", _cfg())
        res = self.svc().score_project("demo")
        self.assertFalse(res["computable"])
        self.assertIsNone(res["score"])
        self.assertEqual(self.scores.list("demo"), [])  # 不落盘、不伪造零分

    def test_computable_persists_project_level_score(self):
        self.pr.save("demo", _cfg())
        self.sr.append("demo", "2026-12-14", [_row()])
        res = self.svc().score_project("demo")
        self.assertTrue(res["computable"])
        score = res["score"]
        self.assertEqual(score["project_id"], "demo")
        for k in ("score_version", "weight_version", "analyzer_version", "sample_set_version"):
            self.assertIn(k, score)
        self.assertEqual(len(self.scores.list("demo")), 1)

    def test_history_not_overwritten(self):
        self.pr.save("demo", _cfg())
        self.sr.append("demo", "2026-12-14", [_row()])
        s1 = self.svc().score_project("demo")["score"]
        s2 = self.svc().score_project("demo")["score"]
        self.assertNotEqual(s1["score_id"], s2["score_id"])
        self.assertEqual(len(self.scores.list("demo")), 2)  # 历史保留，新记录不覆盖

    def test_recompute_consistent(self):
        self.pr.save("demo", _cfg())
        self.sr.append("demo", "2026-12-14", [_row()])
        a = self.svc().score_project("demo")["score"]
        b = self.svc().score_project("demo")["score"]
        for k in ("bgs", "grs", "gas", "overall"):
            self.assertEqual(a[k], b[k], msg=f"{k} 复算不一致")

    def test_original_compute_contract_unchanged(self):
        """原 compute 契约不变：无样本仍抛 ScoreServiceError。"""
        self.pr.save("demo", _cfg())
        with self.assertRaises(ScoreServiceError):
            self.svc().compute("demo")

    def test_two_independent_status_dimensions(self):
        """不可变更规则 2/4：评分计算态与输入完整性态是两个独立字段。"""
        self.pr.save("demo", _cfg())
        self.sr.append("demo", "2026-12-14", [_row()])
        score = self.svc().score_project("demo")["score"]
        # 两个字段都存在且互不混淆
        self.assertIn("status", score)
        self.assertIn("input_completeness_status", score)
        # 完整性态必须等于同项目 computability_report 的判定（单一来源）
        report_status = self.svc().computability_report("demo")["status"]
        self.assertEqual(score["input_completeness_status"], report_status)
        # 缺 factcheck → 完整性态 PROVISIONAL；计算态仍按既有 11.7 规则（样本不足亦 PROVISIONAL）
        self.assertEqual(score["input_completeness_status"], V.STATUS_PROVISIONAL)

    def test_two_status_fields_can_differ(self):
        """规则 2：两维度可合法不同（此处样本足够但输入不全，验证字段独立不串写）。"""
        self.pr.save("demo", _cfg())
        many = []
        for i in range(V.MIN_SAMPLES_DEFAULT):
            r = _row()
            r["question_id"] = f"Q{i}"  # 去重键之一，确保 30 条不被合并
            many.append(r)
        self.sr.append("demo", "2026-12-14", many)
        self.er.append("demo", "2026-12-14", [_evidence()])  # GAS 有实测
        audit = {"pages": [{"dimensions": {"可抓取性": 12, "内容长度": 12, "结构规范": 16,
                                            "可抽取块": 20, "权威信号": 12, "对题性": 8}}]}
        score = self.svc(audit=audit).score_project("demo")["score"]  # GRS 有实测；factcheck 仍缺
        # 计算态：样本达标且三分项有实测 → SCORED（既有规则不变）
        self.assertEqual(score["status"], V.STATUS_SCORED)
        # 完整性态：仍缺 factcheck → PROVISIONAL，两字段确实分离
        self.assertEqual(score["input_completeness_status"], V.STATUS_PROVISIONAL)
        self.assertNotEqual(score["status"], score["input_completeness_status"])

    def test_formula_and_project_granularity(self):
        """综合分公式 0.60/0.25/0.15 不变；Score 归属项目级。"""
        from scoring.overall import compute as overall_compute
        b = {"bgs": 80.0, "dimensions": {}, "status": V.STATUS_SCORED}
        g = {"grs": 70.0, "dimensions": {}, "status": V.STATUS_SCORED}
        a = {"gas": 60.0, "dimensions": {}, "status": V.STATUS_SCORED}
        o = overall_compute(b, g, a)
        self.assertAlmostEqual(o["overall"], 0.60 * 80 + 0.25 * 70 + 0.15 * 60, places=2)


if __name__ == "__main__":
    unittest.main()
