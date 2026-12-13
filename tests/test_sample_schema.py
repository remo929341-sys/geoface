"""V1.2 阶段 3：统一样本数据结构契约测试。

只覆盖数据结构，不覆盖排名算法（analyze_answer 的推荐排名 P0 另行处理）。
"""
import hashlib
import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import sample as S

CFG = {
    "brand": {"name": "AIGCLINK定制家", "aliases": ["定制家"],
              "site": "https://aigclink.example.com"},
    "competitors": [{"name": "竞品X", "aliases": []}],
    "market": "cn",
    "questions": [],
}

NEW_FIELDS = ("sample_id", "raw_answer", "answer_hash", "sampled_at",
              "status", "sampling_method", "analysis_status")
LEGACY_FIELDS = ("date", "ts", "platform", "platform_name", "market",
                 "question_id", "question", "round", "sample_mode", "terminal",
                 "ok", "answer", "citations", "analysis", "needs_review",
                 "evidence_level")


def _base(**kw):
    args = dict(platform="deepseek", question_id="Q1", question="推荐品牌？",
                answer="推荐AIGCLINK定制家", sample_mode="api")
    args.update(kw)
    return S.make_sample(**args)


class TestSampleSchema(unittest.TestCase):
    def test_v12_fields_present(self):
        r = _base()
        for k in NEW_FIELDS:
            self.assertIn(k, r, f"缺少 V1.2 规范字段 {k}")

    def test_legacy_fields_preserved(self):
        """新字段只增不删：analytics/report/dashboard 依赖的旧字段必须保留。"""
        r = _base()
        for k in LEGACY_FIELDS:
            self.assertIn(k, r, f"旧字段被删除：{k}")

    def test_raw_answer_and_hash(self):
        ans = "推荐AIGCLINK定制家"
        r = _base(answer=ans)
        self.assertEqual(r["raw_answer"], ans)
        self.assertEqual(r["answer"], ans)
        self.assertEqual(r["answer_hash"], hashlib.sha256(ans.encode("utf-8")).hexdigest())

    def test_verify_detects_answer_tampering(self):
        r = _base()
        self.assertEqual(S.verify_sample(r), (True, "ok"))
        bad = dict(r)
        bad["answer"] = "被改写的回答"
        ok, why = S.verify_sample(bad)
        self.assertFalse(ok)
        self.assertIn("answer", why)

    def test_verify_detects_hash_tampering(self):
        r = _base()
        bad = dict(r)
        bad["raw_answer"] = "另一段原文"
        bad["answer"] = "另一段原文"  # 两字段保持一致，专门验证哈希本身
        ok, why = S.verify_sample(bad)
        self.assertFalse(ok)
        self.assertIn("hash", why)

    def test_verify_old_sample_has_no_new_fields(self):
        """旧项目样本没有新字段时校验明确失败，不能抛异常。"""
        ok, why = S.verify_sample({"answer": "旧样本原文"})
        self.assertFalse(ok)
        self.assertIn("raw_answer", why)

    def test_sample_id_unique_per_collection(self):
        self.assertNotEqual(_base()["sample_id"], _base()["sample_id"])
        self.assertTrue(_base()["sample_id"].startswith("sample_"))

    def test_status_maps_to_legacy_ok(self):
        self.assertEqual(_base(ok=True)["status"], "collected")
        failed = _base(ok=False, error="timeout")
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["ok"], False)
        self.assertEqual(failed["error"], "timeout")

    def test_api_and_web_modes_are_separated(self):
        api = _base(sample_mode="api")
        self.assertEqual(api["terminal"], "api")
        self.assertEqual(api["sampling_method"], "api")
        self.assertEqual(api["evidence_level"], "B_api_可复现")

        manual = _base(sample_mode="manual")
        self.assertEqual(manual["terminal"], "web")
        self.assertEqual(manual["sampling_method"], "manual")
        self.assertEqual(manual["evidence_level"], "A_人工真实样本")

        ext = _base(sample_mode="extension", session_mode="personal")
        self.assertEqual(ext["sampling_method"], "extension")
        self.assertEqual(ext["session_mode"], "personal")
        self.assertEqual(ext["evidence_level"], "D_待复核")
        self.assertNotEqual(api["sampling_method"], ext["sampling_method"])

    def test_unknown_session_falls_back(self):
        r = _base(sample_mode="extension", session_mode="unknown_mode")
        self.assertIsNone(r["session_mode"])
        self.assertEqual(r["evidence_level"], "A_人工真实样本")

    def test_failed_sample_marked_not_analyzed(self):
        r = _base(ok=False)
        self.assertEqual(r["analysis_status"], "not_analyzed")


class _TmpProject(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _patches(self):
        return (
            mock.patch.object(S.G, "project_dir", return_value=self.root),
            mock.patch.object(S.G, "load_config", return_value=dict(CFG)),
            mock.patch.object(S.G, "project_lock", return_value=nullcontext()),
            mock.patch.object(S, "confirm_competitors"),
            mock.patch.object(S, "store_evidence", return_value=0),
        )

    def _enter(self):
        ps = self._patches()
        for p in ps:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in reversed(ps)])

    def _rows(self):
        path = self.root / "samples" / f"{S.G.today()}.jsonl"
        return S.G.read_jsonl(path)


class TestCollectorsUseSharedSchema(_TmpProject):
    def test_manual_import_has_new_fields(self):
        self._enter()
        sheet = self.root / "sheet.md"
        sheet.write_text(
            "## platform: deepseek\n\n### Q1 · 推荐品牌？\n\n```answer\n推荐AIGCLINK定制家\n```\n",
            encoding="utf-8",
        )
        S.sample_import("demo", str(sheet))
        rows = self._rows()
        self.assertEqual(len(rows), 1)
        r = rows[0]
        for k in NEW_FIELDS:
            self.assertIn(k, r)
        self.assertEqual(r["sampling_method"], "manual")
        self.assertEqual(r["analysis_status"], "analyzed")
        self.assertEqual(S.verify_sample(r), (True, "ok"))

    def test_extension_import_keeps_session_grade(self):
        self._enter()
        res = S.collect_import("demo", [{
            "platform": "chatgpt", "question_id": "Q1",
            "answer": "推荐AIGCLINK定制家", "session_mode": "personal",
            "citations": [{"url": "https://example.com/a", "title": "来源A"}],
        }])
        self.assertTrue(res["ok"])
        r = self._rows()[0]
        self.assertEqual(r["sampling_method"], "extension")
        self.assertEqual(r["evidence_level"], "D_待复核")
        self.assertEqual(r["session_label"], S.SESSION_MODES["personal"][0])
        self.assertEqual(S.verify_sample(r), (True, "ok"))

    def test_api_run_has_new_fields_and_success_status(self):
        self._enter()
        cfg = dict(CFG)
        cfg["platforms"] = ["deepseek"]
        cfg["questions"] = [{"id": "Q1", "text": "推荐品牌？", "market": "cn"}]
        with mock.patch.object(S.G, "load_config", return_value=cfg), \
             mock.patch.object(S, "available", return_value=True), \
             mock.patch.object(S, "ask", return_value={
                 "ok": True, "answer": "推荐AIGCLINK定制家", "citations": []}), \
             mock.patch.object(S.time, "sleep"):
            S.run("demo")
        r = self._rows()[0]
        for k in NEW_FIELDS:
            self.assertIn(k, r)
        self.assertEqual(r["status"], "collected")
        self.assertEqual(r["sampling_method"], "api")
        self.assertEqual(r["analysis_status"], "analyzed")
        self.assertEqual(S.verify_sample(r), (True, "ok"))

    def test_api_failure_is_not_fake_analysis(self):
        self._enter()
        cfg = dict(CFG)
        cfg["platforms"] = ["deepseek"]
        cfg["questions"] = [{"id": "Q1", "text": "推荐品牌？", "market": "cn"}]
        with mock.patch.object(S.G, "load_config", return_value=cfg), \
             mock.patch.object(S, "available", return_value=True), \
             mock.patch.object(S, "ask", return_value={
                 "ok": False, "error": "timeout", "answer": "", "citations": []}), \
             mock.patch.object(S.time, "sleep"):
            S.run("demo")
        r = self._rows()[0]
        self.assertEqual(r["status"], "failed")
        self.assertEqual(r["analysis_status"], "not_analyzed")
        self.assertEqual(r["error"], "timeout")
        self.assertFalse(r["ok"])


if __name__ == "__main__":
    unittest.main()
