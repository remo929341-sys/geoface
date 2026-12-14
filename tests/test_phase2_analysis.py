"""V1.3 阶段 2：分析数据生产测试。

覆盖方案 20.2 分析器测试与阶段 2 验收：
- 四类分析器独立测试（品牌/推荐/引用/事实）
- 低置信度、证据定位失败、分析失败、重复执行
- Analysis 按 analysis.schema.json 手写校验可持久化
- Evidence 可追溯（保留 sample_id 与 A-E 等级，可选 analysis_id）
- 原始回答不覆盖；失败原因可记录

全部使用临时目录 + tempfile，不触碰真实 work/ 数据。
"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from analyzers import (  # noqa: E402
    BrandAnalyzer, CitationAnalyzer, FactAnalyzer, RecommendationAnalyzer,
)
from core import configure  # noqa: E402
from repositories import LocalAnalysisRepository, LocalEvidenceRepository  # noqa: E402
from services import AnalysisService, AnalysisServiceError, validate_analysis  # noqa: E402

CFG = {
    "brand": {"name": "测试品牌", "aliases": ["TB", "测试牌"],
              "site": "https://tb.example.com"},
    "competitors": [{"name": "竞品甲", "aliases": ["JPin"]}],
}


class _TempMixin:
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "work").mkdir()
        self._saved = configure(self.root)

    def tearDown(self):
        configure(ROOT)
        self._tmp.cleanup()
        super().tearDown()

    @staticmethod
    def _sid(c):
        return "sample_" + c * 16


class TestBrandAnalyzer(unittest.TestCase):
    def setUp(self):
        self.a = BrandAnalyzer()

    def test_own_and_competitor_brands(self):
        r = self.a.analyze("首选测试品牌，也看过竞品甲。", CFG)
        by = {m["brand"]: m for m in r["brand_mentions"]}
        self.assertTrue(by["测试品牌"]["mentioned"])
        self.assertTrue(by["测试品牌"]["is_own_brand"])
        self.assertTrue(by["竞品甲"]["mentioned"])
        self.assertFalse(by["竞品甲"]["is_own_brand"])

    def test_alias_boundary_no_false_hit(self):
        cfg = {"brand": {"name": "AIGC", "aliases": []}, "competitors": []}
        self.assertFalse(self.a.analyze("AIGCLINK 很好用", cfg)["brand_mentions"][0]["mentioned"])

    def test_negation_low_confidence_review(self):
        r = self.a.analyze("这个不是测试品牌，别搞错。", CFG)
        m = r["brand_mentions"][0]
        self.assertFalse(m["mentioned"])
        self.assertTrue(m["needs_review"])

    def test_no_mention_is_not_false_positive(self):
        m = self.a.analyze("今天天气很好。", CFG)["brand_mentions"][0]
        self.assertFalse(m["mentioned"])
        self.assertEqual(m["hit_count"], 0)
        self.assertEqual(m["confidence"], 1.0)


class TestRecommendationAnalyzer(unittest.TestCase):
    """推荐等级识别（保留的分析器，独立回归）。"""

    def setUp(self):
        self.a = RecommendationAnalyzer()

    def test_levels(self):
        self.assertEqual(self.a.analyze("首选测试品牌", "测试品牌", ["TB"])["recommendation_level"], "R5")
        self.assertEqual(self.a.analyze("推荐测试品牌", "测试品牌", ["TB"])["recommendation_level"], "R4")
        self.assertEqual(self.a.analyze("测试品牌之一", "测试品牌", ["TB"])["recommendation_level"], "R2")

    def test_r0_and_negative(self):
        self.assertEqual(self.a.analyze("无关内容", "测试品牌")["recommendation_level"], "R0")
        neg = self.a.analyze("不推荐测试品牌，避雷", "测试品牌")
        self.assertIn(neg["recommendation_level"], ("R1", "R0"))
        self.assertTrue(neg["needs_review"])


class TestCitationAnalyzer(unittest.TestCase):
    def test_answer_url_locatable(self):
        r = self.cite().analyze("详见 https://tb.example.com/docs 说明。")
        self.assertEqual(len(r["citations"]), 1)
        self.assertTrue(r["citations"][0]["locatable"])
        self.assertEqual(r["citations"][0]["domain"], "tb.example.com")

    def test_external_citation_not_locatable_flagged(self):
        r = self.cite().analyze("没有正文链接", [{"url": "https://x.org/a", "snippet": "外部片段"}])
        self.assertFalse(r["citations"][0]["locatable"])
        self.assertTrue(r["needs_review"])  # 证据定位失败要标记，不编造引用

    def test_own_domain_cite_and_not_measured(self):
        cites = self.cite().analyze("https://tb.example.com")["citations"]
        self.assertTrue(self.cite().own_domain_cited(cites, CFG))
        self.assertIsNone(self.cite().own_domain_cited(cites, {"brand": {}}))  # 无站点=未测

    @staticmethod
    def cite():
        return CitationAnalyzer()


class TestFactAnalyzer(unittest.TestCase):
    def test_own_domain_match(self):
        r = FactAnalyzer().analyze("官网 https://tb.example.com", CFG)
        self.assertTrue(any(f["signal"] == "own_domain_match" for f in r["facts"]))

    def test_negative_context_needs_review(self):
        r = FactAnalyzer().analyze("测试品牌存在投诉和差评。", CFG)
        self.assertTrue(r["needs_review"])
        self.assertTrue(any(f["signal"] == "negative_context" for f in r["facts"]))

    def test_no_signal_empty(self):
        r = FactAnalyzer().analyze("今天天气不错", {"brand": {}})
        self.assertEqual(r["facts"], [])
        self.assertFalse(r["needs_review"])


class TestValidateAnalysis(unittest.TestCase):
    def test_required_and_enum(self):
        good = {"analysis_id": "analysis_" + "a" * 16,
                "sample_id": "sample_" + "b" * 16,
                "status": "completed", "created_at": "2026-12-15T00:00:00+08:00"}
        self.assertEqual(validate_analysis(good), [])
        self.assertTrue(validate_analysis({**good, "status": "done"}))
        self.assertTrue(validate_analysis({k: v for k, v in good.items() if k != "sample_id"}))

    def test_confidence_range_and_arrays(self):
        good = {"analysis_id": "analysis_" + "a" * 16,
                "sample_id": "sample_" + "b" * 16,
                "status": "completed", "created_at": "x"}
        self.assertTrue(validate_analysis({**good, "confidence": 1.5}))
        self.assertTrue(validate_analysis({**good, "facts": "not-a-list"}))


class TestAnalysisService(_TempMixin, unittest.TestCase):
    def _svc(self):
        return AnalysisService(root=self.root)

    def test_end_to_end_persist_and_evidence(self):
        svc = self._svc()
        sample = {"sample_id": self._sid("c"), "answer": "首选测试品牌，官网 https://tb.example.com",
                  "citations": [], "date": "2026-12-15"}
        analysis = svc.analyze_sample("demo", sample, CFG)
        self.assertEqual(analysis["status"], "completed")
        self.assertEqual(validate_analysis(analysis), [])
        persisted = LocalAnalysisRepository(self.root).read("demo", "2026-12-15")
        self.assertEqual(len(persisted), 1)
        # Evidence 可追溯：保留 sample_id、A-E 等级，可选 analysis_id
        ev = LocalEvidenceRepository(self.root).read("demo", "2026-12-15")
        self.assertTrue(ev)
        self.assertTrue(all(e["sample_id"] == sample["sample_id"] for e in ev))
        self.assertTrue(all(e["evidence_grade"] in "ABCDE" for e in ev))
        self.assertTrue(all(e.get("analysis_id") == analysis["analysis_id"] for e in ev))

    def test_raw_answer_not_mutated(self):
        svc = self._svc()
        sample = {"sample_id": self._sid("d"), "answer": "测试品牌不错",
                  "citations": [], "date": "2026-12-15"}
        before = dict(sample)
        svc.analyze_sample("demo", sample, CFG)
        self.assertEqual(sample, before)  # 原始回答只读，服务不写回

    def test_duplicate_run_is_idempotent(self):
        svc = self._svc()
        sample = {"sample_id": self._sid("e"), "answer": "推荐测试品牌",
                  "citations": [], "date": "2026-12-15"}
        a1 = svc.analyze_sample("demo", sample, CFG)
        ev_after_first = len(LocalEvidenceRepository(self.root).read("demo", "2026-12-15"))
        a2 = svc.analyze_sample("demo", sample, CFG)
        self.assertEqual(a1["analysis_id"], a2["analysis_id"])
        self.assertEqual(len(LocalAnalysisRepository(self.root).read_all("demo")), 1)
        self.assertEqual(len(LocalEvidenceRepository(self.root).read("demo", "2026-12-15")),
                         ev_after_first)

    def test_invalid_sample_id_rejected(self):
        svc = self._svc()
        with self.assertRaises(AnalysisServiceError):
            svc.analyze_sample("demo", {"sample_id": "bad-id", "answer": "x"}, CFG)

    def test_analyzer_failure_recorded_and_partial(self):
        class Boom:
            def analyze(self, *a, **k):
                raise RuntimeError("boom")

        svc = AnalysisService(root=self.root, analyzers={"fact": Boom()})
        sample = {"sample_id": self._sid("f"), "answer": "测试品牌",
                  "citations": [], "date": "2026-12-15"}
        analysis = svc.analyze_sample("demo", sample, CFG)
        self.assertEqual(analysis["status"], "partial")
        self.assertTrue(any("fact" in e for e in analysis["analyzer_errors"]))

    def test_all_failure_records_reason(self):
        class Boom:
            def analyze(self, *a, **k):
                raise RuntimeError("boom")

        boom = Boom()
        svc = AnalysisService(root=self.root, analyzers={
            "brand": boom, "citation": boom, "fact": boom, "recommendation": boom,
        })
        with self.assertRaises(AnalysisServiceError):
            svc.analyze_sample("demo", {"sample_id": self._sid("a"),
                                        "answer": "x", "date": "2026-12-15"}, CFG)
        failed = [r for r in LocalAnalysisRepository(self.root).read_all("demo")
                  if r["status"] == "failed"]
        self.assertEqual(len(failed), 1)
        self.assertTrue(failed[0]["analyzer_errors"])


if __name__ == "__main__":
    unittest.main()
