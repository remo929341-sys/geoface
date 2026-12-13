"""V1.2 阶段 3 下半段：Evidence 数据模型 + verify 数据校验契约测试。"""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import geolib as G
import geo as GE
import sample as S
import verify as V

REQUIRED_EVIDENCE = ("evidence_id", "sample_id", "evidence_type", "content",
                     "source_url", "evidence_grade", "confidence", "created_at")


class _FakeRepo:
    def __init__(self):
        self.calls = []

    def append(self, slug, date, rows):
        self.calls.append((slug, date, rows))


class TestEvidenceModel(unittest.TestCase):
    def _sample(self):
        return S.make_sample(platform="deepseek", question_id="Q1",
                             question="推荐品牌？", answer="推荐AIGCLINK")

    def test_fields_match_v12_schema(self):
        ev = S.make_evidence(self._sample(), {
            "url": "https://example.com/a", "title": "来源A", "snippet": "摘要",
        })
        for k in REQUIRED_EVIDENCE:
            self.assertIn(k, ev, f"缺少 Evidence 字段 {k}")
        self.assertRegex(ev["evidence_id"], r"^evidence_[0-9a-f]{16}$")
        self.assertRegex(ev["sample_id"], r"^sample_[0-9a-f]{16}$")
        self.assertEqual(ev["evidence_grade"], "B")
        self.assertEqual(ev["confidence"], 0.0)
        self.assertEqual(ev["source_url"], "https://example.com/a")
        self.assertEqual(ev["source_name"], "来源A")

    def test_evidence_links_to_sample(self):
        s = self._sample()
        ev = S.make_evidence(s, {"url": "https://example.com/a"})
        self.assertEqual(ev["sample_id"], s["sample_id"])

    def test_grade_enum_is_valid(self):
        schema = json.loads((Path(__file__).parent.parent / "schemas" /
                             "evidence.schema.json").read_text(encoding="utf-8"))
        grades = schema["properties"]["evidence_grade"]["enum"]
        self.assertEqual(grades, ["A", "B", "C", "D", "E"])
        self.assertIn(S.make_evidence(self._sample(), {})["evidence_grade"], grades)

    def test_store_evidence_skips_legacy_and_urlless(self):
        repo = _FakeRepo()
        new = self._sample()
        new["citations"] = [{"url": "https://example.com/a"}, {"title": "没有链接"}]
        legacy = {"date": G.today(), "citations": [{"url": "https://example.com/b"}]}
        n = S.store_evidence("demo", [new, legacy], repo=repo)
        self.assertEqual(n, 1)
        self.assertEqual(len(repo.calls), 1)
        self.assertEqual(repo.calls[0][0], "demo")
        self.assertEqual(repo.calls[0][1], new["date"])
        self.assertEqual(repo.calls[0][2][0]["sample_id"], new["sample_id"])

    def test_local_evidence_repository_satisfies_protocol(self):
        from repositories import LocalEvidenceRepository
        from repositories.protocols import EvidenceRepository
        self.assertIsInstance(LocalEvidenceRepository(), EvidenceRepository)


class _TmpProject(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "samples").mkdir()
        (self.root / "geo.json").write_text("{}", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def _patch(self):
        p = mock.patch.object(V.G, "project_dir", return_value=self.root)
        p.start()
        self.addCleanup(p.stop)

    def _write(self, rows, sub="samples", name=None):
        d = self.root / sub
        d.mkdir(exist_ok=True)
        path = d / (name or f"{G.today()}.jsonl")
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                        encoding="utf-8")
        return path


class TestCheckData(_TmpProject):
    def test_clean_sample_passes(self):
        self._patch()
        self._write([S.make_sample(platform="deepseek", question_id="Q1",
                                   question="推荐品牌？", answer="推荐AIGCLINK")])
        report = V.check_data("demo")
        self.assertTrue(report["passed"])
        self.assertEqual(report["error_count"], 0)
        self.assertEqual(report["sample_count"], 1)

    def test_tampered_answer_is_error(self):
        self._patch()
        r = S.make_sample(platform="deepseek", question_id="Q1",
                          question="推荐品牌？", answer="推荐AIGCLINK")
        r["answer"] = "被改写"
        self._write([r])
        report = V.check_data("demo")
        self.assertFalse(report["passed"])
        self.assertTrue(any(i["check"] == "answer_hash" for i in report["issues"]))

    def test_orphan_evidence_is_error(self):
        self._patch()
        self._write([S.make_sample(platform="deepseek", question_id="Q1",
                                   question="推荐品牌？", answer="推荐AIGCLINK")])
        ev = S.make_evidence({"sample_id": "sample_" + "f" * 16},
                             {"url": "https://example.com/a"})
        self._write([ev], sub="evidence")
        report = V.check_data("demo")
        self.assertFalse(report["passed"])
        self.assertTrue(any(i["check"] == "evidence_link" for i in report["issues"]))
        self.assertEqual(report["evidence_count"], 1)

    def test_legacy_sample_is_warn_not_error(self):
        self._patch()
        self._write([{"date": "2026-01-01", "platform": "deepseek", "answer": "旧样本",
                      "analysis": {}}], name="2026-01-01.jsonl")
        report = V.check_data("demo")
        self.assertTrue(report["passed"])
        self.assertEqual(report["error_count"], 0)
        self.assertEqual(report["warn_count"], 1)

    def test_date_filter_only_checks_named_day(self):
        self._patch()
        r = S.make_sample(platform="deepseek", question_id="Q1",
                          question="推荐品牌？", answer="推荐AIGCLINK")
        self._write([r], name=f"{G.today()}.jsonl")
        self._write([{"answer": "被篡改", "raw_answer": "原文",
                      "answer_hash": "bad"}], name="2026-01-01.jsonl")
        report = V.check_data("demo", date=G.today())
        self.assertTrue(report["passed"])
        self.assertEqual(report["sample_count"], 1)


class TestVerifyCli(unittest.TestCase):
    def test_data_flag_routes_to_check_data(self):
        args = SimpleNamespace(slug="demo", data=True, date=None)
        expected = {"passed": True, "sample_count": 0}
        with mock.patch.object(V, "check_data", return_value=expected) as m, \
             mock.patch("builtins.print"):
            out = GE.cmd_verify(args)
        self.assertEqual(out, expected)
        m.assert_called_once_with("demo", None)

    def test_regular_verify_unchanged(self):
        args = SimpleNamespace(slug="demo", data=False, date=None, no_recrawl=True)
        with mock.patch.object(V, "run") as m:
            GE.cmd_verify(args)
        m.assert_called_once_with("demo", recrawl=False)


if __name__ == "__main__":
    unittest.main()
