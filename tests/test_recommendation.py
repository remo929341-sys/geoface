"""V1.2 阶段 4：推荐等级 R0–R5 分析器契约测试。

重点验证第 10.3 节语义：提及≠推荐、条件推荐降级、首选最高、负面语境不算正向。
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import sample as S
from analyzers import RECOMMENDATION_LEVELS, RecommendationAnalyzer, recommend_level

BRAND = "AIGCLINK定制家"
ALIASES = ["AIGCLINK定制家", "定制家"]
CFG = {
    "brand": {"name": BRAND, "aliases": ["定制家"], "site": "https://aigclink.example.com"},
    "competitors": [{"name": "竞品X", "aliases": []}],
    "questions": [],
}


class TestLevelDefinition(unittest.TestCase):
    def test_r0_to_r5_scores(self):
        self.assertEqual(RECOMMENDATION_LEVELS, {
            "R0": 0.00, "R1": 0.20, "R2": 0.40,
            "R3": 0.65, "R4": 0.85, "R5": 1.00,
        })

    def test_version_recorded(self):
        r = recommend_level("推荐定制家", BRAND, ALIASES)
        self.assertEqual(r["analyzer_version"], "1.0")


class TestRecommendationSemantics(unittest.TestCase):
    def test_not_mentioned_is_r0(self):
        r = recommend_level("推荐竞品X，非常好用", BRAND, ALIASES)
        self.assertEqual(r["recommendation_level"], "R0")
        self.assertFalse(r["mentioned"])

    def test_mention_is_not_recommendation(self):
        # V1.2 10.3：提到某品牌不代表推荐
        r = recommend_level("定制家是一个全屋定制品牌。", BRAND, ALIASES)
        self.assertEqual(r["recommendation_level"], "R1")
        self.assertEqual(r["recommendation_score"], 0.20)

    def test_candidate_is_r2(self):
        r = recommend_level("可选的品牌包括定制家、竞品X等。", BRAND, ALIASES)
        self.assertEqual(r["recommendation_level"], "R2")

    def test_conditional_is_r3(self):
        r = recommend_level("如果你预算充足，可以考虑定制家。", BRAND, ALIASES)
        self.assertEqual(r["recommendation_level"], "R3")

    def test_explicit_is_r4(self):
        r = recommend_level("我推荐定制家，服务很好。", BRAND, ALIASES)
        self.assertEqual(r["recommendation_level"], "R4")

    def test_first_choice_is_r5(self):
        r = recommend_level("最推荐的是定制家。", BRAND, ALIASES)
        self.assertEqual(r["recommendation_level"], "R5")
        self.assertEqual(r["recommendation_score"], 1.00)

    def test_negative_context_not_positive(self):
        # V1.2 10.3：负面语境下出现品牌名不能视为正向推荐
        r = recommend_level("不推荐定制家，投诉很多。", BRAND, ALIASES)
        self.assertNotIn(r["recommendation_level"], ("R4", "R5"))
        self.assertTrue(r["needs_review"])
        self.assertTrue(any("负面" in e["reason"] for e in r["evidence"]))

    def test_negated_mention_flagged(self):
        r = recommend_level("这不是定制家，而是别的产品。", BRAND, ALIASES)
        self.assertEqual(r["recommendation_level"], "R1")
        self.assertTrue(r["needs_review"])

    def test_evidence_is_quote_from_answer(self):
        ans = "最推荐的是定制家，因为它服务好。"
        r = recommend_level(ans, BRAND, ALIASES)
        self.assertTrue(r["evidence"])
        self.assertIn("定制家", r["evidence"][0]["quote"])


class TestAnalyzeAnswerIntegration(unittest.TestCase):
    def test_new_fields_added_without_removing_legacy(self):
        r = S.analyze_answer("最推荐定制家。", CFG)
        for k in ("brand_mentioned", "brand_rank", "candidates", "competitors_mentioned",
                  "cited_domains", "own_domain_cited", "answer_chars", "needs_review",
                  "negative_cues"):
            self.assertIn(k, r, f"旧字段被删除：{k}")
        for k in ("recommendation", "recommendation_level", "recommendation_score"):
            self.assertIn(k, r, f"新字段缺失：{k}")
        self.assertEqual(r["recommendation_level"], "R5")

    def test_brand_rank_is_kept_for_compat(self):
        # 旧字段仍是「首次出现位置」，不冒充推荐排名
        r = S.analyze_answer("竞品X不错，最推荐定制家。", CFG)
        self.assertEqual(r["brand_rank"], 2)  # 品牌第二个出现
        self.assertEqual(r["recommendation_level"], "R5")  # 但推荐等级是首选


class TestAggregateRecommendation(unittest.TestCase):
    def _row(self, answer, qid):
        a = S.analyze_answer(answer, CFG)
        return {"platform": "deepseek", "question_id": qid, "question": "哪个品牌好？",
                "market": "cn", "market_of": "cn", "sample_mode": "api", "round": 1,
                "ok": True, "brand_in_question": False,
                "analysis": a}

    def test_recommend_metrics_based_on_r_levels(self):
        rows = [self._row("最推荐定制家。", "Q1"),
                self._row("我推荐定制家。", "Q2"),
                self._row("定制家是一个品牌。", "Q3")]
        m = S.aggregate(rows, CFG)["deepseek"]
        self.assertEqual(m["first_choice_rate"], 0.333)
        self.assertEqual(m["recommend_rate"], 0.667)
        self.assertAlmostEqual(m["avg_recommend_score"], 0.683, places=3)
        self.assertEqual(m["recommendation_levels"], {"R5": 1, "R4": 1, "R1": 1})

    def test_legacy_rows_return_none_not_zero(self):
        # 无 recommendation_level 的历史样本：新指标是「未测」None，不能当 0
        rows = [{"platform": "deepseek", "question_id": "Q1", "question": "哪个品牌好？",
                 "market": "cn", "sample_mode": "api", "round": 1, "ok": True,
                 "analysis": {"brand_mentioned": True, "brand_rank": 1,
                              "competitors_mentioned": [], "cited_domains": [],
                              "own_domain_cited": False}}]
        m = S.aggregate(rows, CFG)["deepseek"]
        self.assertIsNone(m["first_choice_rate"])
        self.assertIsNone(m["recommend_rate"])
        self.assertIsNone(m["avg_recommend_score"])


if __name__ == "__main__":
    unittest.main()
