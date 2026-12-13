"""V1.2 阶段 4：LLM 辅助通道 + 结构化输出校验测试（第 10.2/10.4/10.5 节）。

全程用内存假 provider，零网络、零文件上传，不碰真实 work/ 与密钥。
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from llm import AnalysisService, AUTO_ACCEPT_CONFIDENCE  # noqa: E402
from llm.prompts import LEVEL_SCORES, PROMPT_VERSION, SENTIMENTS, build_prompt  # noqa: E402
from llm.validators import ValidationError, validate_recommendation_output  # noqa: E402

ANSWER = "在预算有限的情况下，我会推荐 AIGCLINK，它的性价比不错。"


def valid_output(**over):
    d = {
        "brand": "AIGCLINK",
        "mentioned": True,
        "recommendation_level": "R3",
        "recommendation_score": 0.65,
        "sentiment": "positive",
        "confidence": 0.9,
        "evidence": [{"quote": "我会推荐 AIGCLINK", "reason": "带预算条件的推荐"}],
    }
    d.update(over)
    return d


class FakeProvider:
    """内存 provider，记录是否被调用，避免任何网络流量。"""

    def __init__(self, output=None, raise_exc=None):
        self.output = output
        self.raise_exc = raise_exc
        self.calls = []
        self.name = "fake"
        self.model = "fake-model"
        self.model_version = "fake-1.0"

    def complete(self, prompt, **kwargs):
        self.calls.append(prompt)
        if self.raise_exc:
            raise self.raise_exc
        return self.output


class TestValidateOutput(unittest.TestCase):
    def test_valid_passes(self):
        out = validate_recommendation_output(valid_output(), ANSWER)
        self.assertEqual(out["recommendation_level"], "R3")
        self.assertEqual(out["confidence"], 0.9)
        self.assertEqual(len(out["evidence"]), 1)

    def test_score_aligned_to_level(self):
        # 模型给矛盾分值（R5 却 0.3），校验后应对齐到 R5 的建议数值
        out = validate_recommendation_output(
            valid_output(recommendation_level="R5", recommendation_score=0.3,
                         evidence=[{"quote": "推荐 AIGCLINK", "reason": "首选"}]), ANSWER)
        self.assertEqual(out["recommendation_score"], LEVEL_SCORES["R5"])

    def test_missing_required_field(self):
        d = valid_output()
        del d["sentiment"]
        with self.assertRaises(ValidationError) as ctx:
            validate_recommendation_output(d, ANSWER)
        self.assertTrue(any("sentiment" in e for e in ctx.exception.errors))

    def test_bad_enum_level(self):
        with self.assertRaises(ValidationError) as ctx:
            validate_recommendation_output(valid_output(recommendation_level="R9"), ANSWER)
        self.assertTrue(any("recommendation_level" in e for e in ctx.exception.errors))

    def test_bad_enum_sentiment(self):
        with self.assertRaises(ValidationError) as ctx:
            validate_recommendation_output(valid_output(sentiment="happy"), ANSWER)
        self.assertTrue(any("sentiment" in e for e in ctx.exception.errors))

    def test_out_of_range_confidence(self):
        with self.assertRaises(ValidationError):
            validate_recommendation_output(valid_output(confidence=1.5), ANSWER)

    def test_out_of_range_score(self):
        with self.assertRaises(ValidationError):
            validate_recommendation_output(valid_output(recommendation_score=-0.2), ANSWER)

    def test_bool_not_accepted_as_number(self):
        with self.assertRaises(ValidationError):
            validate_recommendation_output(valid_output(confidence=True), ANSWER)

    def test_fabricated_quote_rejected(self):
        with self.assertRaises(ValidationError) as ctx:
            validate_recommendation_output(
                valid_output(evidence=[{"quote": "原文里根本没有这句话", "reason": "编造"}]),
                ANSWER)
        self.assertTrue(any("编造" in e for e in ctx.exception.errors))

    def test_empty_quote_rejected(self):
        with self.assertRaises(ValidationError):
            validate_recommendation_output(
                valid_output(evidence=[{"quote": "", "reason": "空证据"}]), ANSWER)

    def test_evidence_missing_reason(self):
        with self.assertRaises(ValidationError):
            validate_recommendation_output(
                valid_output(evidence=[{"quote": "推荐 AIGCLINK"}]), ANSWER)

    def test_not_dict_rejected(self):
        with self.assertRaises(ValidationError):
            validate_recommendation_output("不是对象", ANSWER)

    def test_validator_does_not_mutate_input(self):
        d = valid_output()
        snapshot = dict(d)
        validate_recommendation_output(d, ANSWER)
        self.assertEqual(d, snapshot)


class TestPrompt(unittest.TestCase):
    def test_prompt_contains_answer_and_brand(self):
        p = build_prompt(ANSWER, "AIGCLINK", ["智能链接"])
        self.assertIn(ANSWER, p)
        self.assertIn("AIGCLINK", p)
        self.assertIn("智能链接", p)

    def test_prompt_lists_all_levels(self):
        p = build_prompt(ANSWER, "AIGCLINK")
        for lv in LEVEL_SCORES:
            self.assertIn(lv, p)

    def test_no_secret_in_prompt(self):
        p = build_prompt(ANSWER, "AIGCLINK")
        self.assertNotIn("API_KEY", p)
        self.assertNotIn("D:\\", p)

    def test_levels_match_sentiments_contract(self):
        self.assertEqual(len(LEVEL_SCORES), 6)
        self.assertEqual(set(SENTIMENTS), {"positive", "neutral", "negative"})


class TestServiceNoUpload(unittest.TestCase):
    """第 17.7 节：默认本地，不传 provider 零网络。"""

    def test_no_provider_returns_rule_result(self):
        s = AnalysisService()
        r = s.analyze(ANSWER, "AIGCLINK")
        self.assertEqual(r["analysis_source"], "rule")
        self.assertIsNone(r["model_name"])
        self.assertIsNone(r["prompt_version"])
        self.assertTrue(r["analyzer_version"])
        self.assertTrue(r["created_at"])

    def test_provider_not_called_when_rule_high_confidence(self):
        # 规则判 analyze 输出 needs_review=False 时，不该触发 LLM
        analyzer = FakeAnalyzer({"needs_review": False, "recommendation_level": "R5",
                                 "recommendation_score": 1.0, "analyzer_version": "1.0",
                                 "confidence": 0.95})
        p = FakeProvider(valid_output())
        s = AnalysisService(provider=p, analyzer=analyzer)
        r = s.analyze(ANSWER, "AIGCLINK")
        self.assertEqual(len(p.calls), 0)
        self.assertEqual(r["analysis_source"], "rule")


class FakeAnalyzer:
    def __init__(self, base):
        self.base = base

    def analyze(self, answer, brand, aliases=None):
        return dict(self.base)


class TestServiceWithProvider(unittest.TestCase):
    def _needs_review_analyzer(self):
        return FakeAnalyzer({"needs_review": True, "recommendation_level": "R1",
                             "recommendation_score": 0.2, "confidence": 0.5,
                             "analyzer_version": "1.0", "mentioned": True})

    def test_high_confidence_llm_adopted(self):
        p = FakeProvider(valid_output(recommendation_level="R4",
                                      recommendation_score=0.85, confidence=0.92,
                                      evidence=[{"quote": "我会推荐 AIGCLINK", "reason": "明确推荐"}]))
        s = AnalysisService(provider=p, analyzer=self._needs_review_analyzer())
        r = s.analyze(ANSWER, "AIGCLINK")
        self.assertEqual(len(p.calls), 1)
        self.assertEqual(r["analysis_source"], "llm")
        self.assertEqual(r["recommendation_level"], "R4")
        self.assertFalse(r["needs_review"])
        self.assertEqual(r["model_name"], "fake")
        self.assertEqual(r["model_version"], "fake-1.0")
        self.assertEqual(r["prompt_version"], PROMPT_VERSION)

    def test_low_confidence_llm_flagged_for_review(self):
        p = FakeProvider(valid_output(confidence=0.6))
        s = AnalysisService(provider=p, analyzer=self._needs_review_analyzer())
        r = s.analyze(ANSWER, "AIGCLINK")
        self.assertEqual(r["analysis_source"], "llm_low_confidence")
        self.assertTrue(r["needs_review"])
        self.assertIn("llm_suggestion", r)
        self.assertEqual(r["recommendation_level"], "R1")  # 规则判读保留

    def test_invalid_llm_output_degrades_to_rule(self):
        p = FakeProvider(valid_output(recommendation_level="R9"))
        s = AnalysisService(provider=p, analyzer=self._needs_review_analyzer())
        r = s.analyze(ANSWER, "AIGCLINK")
        self.assertEqual(r["analysis_source"], "rule")
        self.assertEqual(r["recommendation_level"], "R1")
        self.assertIn("llm_error", r)
        self.assertTrue(r["needs_review"])

    def test_network_error_degrades_to_rule(self):
        p = FakeProvider(raise_exc=RuntimeError("network down"))
        s = AnalysisService(provider=p, analyzer=self._needs_review_analyzer())
        r = s.analyze(ANSWER, "AIGCLINK")
        self.assertEqual(r["analysis_source"], "rule")
        self.assertIn("network down", r["llm_error"])

    def test_service_does_not_modify_answer(self):
        answer = ANSWER
        p = FakeProvider(valid_output(confidence=0.9))
        s = AnalysisService(provider=p, analyzer=self._needs_review_analyzer())
        s.analyze(answer, "AIGCLINK")
        self.assertEqual(answer, ANSWER)  # 原文未变

    def test_auto_accept_threshold_used(self):
        self.assertEqual(AUTO_ACCEPT_CONFIDENCE, 0.85)


if __name__ == "__main__":
    unittest.main()
