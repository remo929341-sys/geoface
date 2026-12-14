"""V1.3 阶段 4：实验数据读取、DID 与结果内嵌持久化测试（方案 10 / 20.4）。

覆盖方案 20.4：正常 DID、样本不足、置信区间含 0 / 不含 0、异常输入、
缺处理组、缺对照组、结果持久化（内嵌 result 不拆表）、实验查询、
不虚构 p-value、历史实验不覆盖。

全部使用临时目录，不触碰真实 work/ 数据。
"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from evaluation import metrics as M  # noqa: E402
from experiments.design import make_experiment  # noqa: E402
from repositories import LocalExperimentRepository  # noqa: E402
from services import EvaluationService, EvaluationServiceError  # noqa: E402


def _exp(**kw):
    base = dict(
        project_id="p", experiment_name="效果实验",
        treatment_group=["t"], control_group=["c"],
        before_window={"start": "2026-01", "end": "2026-03"},
        after_window={"start": "2026-04", "end": "2026-06"},
        metric_definition={"brand_mention_rate": M.METRIC_DEFINITIONS["brand_mention_rate"]},
    )
    base.update(kw)
    return make_experiment(**base)


def binary(n, mean):
    k = round(n * mean)
    return [1.0] * k + [0.0] * (n - k)


def cells(t0, t1, c0, c1, n=40):
    return {
        "T0": {"brand_mention_rate": binary(n, t0)},
        "T1": {"brand_mention_rate": binary(n, t1)},
        "C0": {"brand_mention_rate": binary(n, c0)},
        "C1": {"brand_mention_rate": binary(n, c1)},
    }


class _Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        (self.root / "work" / "p").mkdir(parents=True)
        from core import configure
        configure(self.root)
        self.repo = LocalExperimentRepository(self.root)
        self.svc = EvaluationService(experiment_repo=self.repo)

    def tearDown(self):
        from core import configure
        configure(ROOT / "scripts")
        self.td.cleanup()

    def _save(self, exp=None):
        exp = exp or _exp()
        self.repo.save("p", exp)
        return exp


class TestExperimentReadQuery(_Base):
    def test_load_experiment(self):
        exp = self._save()
        got = self.svc.load_experiment("p", exp["experiment_id"])
        self.assertEqual(got["experiment_id"], exp["experiment_id"])
        self.assertEqual(got["status"], "draft")

    def test_load_missing_raises(self):
        with self.assertRaises(EvaluationServiceError):
            self.svc.load_experiment("p", "experiment_" + "0" * 16)

    def test_list_experiments(self):
        self._save(_exp(experiment_name="A"))
        self._save(_exp(experiment_name="B"))
        rows = self.svc.list_experiments("p")
        self.assertEqual(len(rows), 2)

    def test_list_empty_project(self):
        self.assertEqual(self.svc.list_experiments("p"), [])


class TestEvaluateAndSave(_Base):
    def test_normal_did_persists_embedded(self):
        exp = self._save()
        saved = self.svc.evaluate_and_save(
            "p", exp["experiment_id"], cells(0.20, 0.35, 0.22, 0.25),
            metric_names=["brand_mention_rate"])
        self.assertEqual(saved["status"], "analyzed")
        self.assertIn("result", saved)
        self.assertIn("analyzed_at", saved)
        r = saved["result"]["results"]["brand_mention_rate"]
        self.assertAlmostEqual(r["did"]["point"], 0.125, places=3)
        # 内嵌结构不拆表：仓储里同一文件含 result
        reloaded = self.repo.get("p", exp["experiment_id"])
        self.assertIn("result", reloaded)
        self.assertEqual(reloaded["status"], "analyzed")

    def test_original_definition_fields_preserved(self):
        exp = self._save()
        saved = self.svc.evaluate_and_save(
            "p", exp["experiment_id"], cells(0.20, 0.35, 0.22, 0.25),
            metric_names=["brand_mention_rate"])
        for k in ("treatment_group", "control_group", "before_window",
                  "after_window", "metric_definition"):
            self.assertEqual(saved[k], exp[k])

    def test_no_fabricated_p_value(self):
        exp = self._save()
        saved = self.svc.evaluate_and_save(
            "p", exp["experiment_id"], cells(0.20, 0.35, 0.22, 0.25),
            metric_names=["brand_mention_rate"])
        self.assertNotIn("p_value", saved["result"])
        r = saved["result"]["results"]["brand_mention_rate"]
        self.assertNotIn("p_value", r)

    def test_ci_not_containing_zero_significant(self):
        exp = self._save()
        saved = self.svc.evaluate_and_save(
            "p", exp["experiment_id"], cells(0.20, 0.60, 0.21, 0.22),
            metric_names=["brand_mention_rate"])
        ci = saved["result"]["results"]["brand_mention_rate"]["confidence_interval"]
        self.assertTrue(ci["significant"])
        self.assertTrue(ci["ci_low"] > 0 or ci["ci_high"] < 0)

    def test_ci_containing_zero_not_significant(self):
        exp = self._save()
        saved = self.svc.evaluate_and_save(
            "p", exp["experiment_id"], cells(0.20, 0.21, 0.20, 0.21),
            metric_names=["brand_mention_rate"])
        ci = saved["result"]["results"]["brand_mention_rate"]["confidence_interval"]
        self.assertFalse(ci["significant"])
        self.assertLessEqual(ci["ci_low"], 0)
        self.assertGreaterEqual(ci["ci_high"], 0)

    def test_insufficient_samples_flagged(self):
        exp = self._save()
        saved = self.svc.evaluate_and_save(
            "p", exp["experiment_id"], cells(0.20, 0.35, 0.22, 0.25, n=2),
            metric_names=["brand_mention_rate"])
        stab = saved["result"]["results"]["brand_mention_rate"]["stability"]
        self.assertFalse(stab["stable"])
        self.assertTrue(saved["result"]["limitations"])

    def test_missing_cell_not_zero(self):
        exp = self._save()
        partial = {"T0": {"brand_mention_rate": [0.2, 0.2]}}
        saved = self.svc.evaluate_and_save(
            "p", exp["experiment_id"], partial, metric_names=["brand_mention_rate"])
        r = saved["result"]["results"]["brand_mention_rate"]
        self.assertIsNone(r["did"]["point"])
        self.assertTrue(saved["result"]["limitations"])

    def test_missing_treatment_group_raises(self):
        exp = _exp(treatment_group=[])
        self._save(exp)
        with self.assertRaises(EvaluationServiceError):
            self.svc.evaluate_and_save(
                "p", exp["experiment_id"], cells(0.2, 0.35, 0.22, 0.25))

    def test_missing_control_group_raises(self):
        exp = _exp(control_group=[])
        self._save(exp)
        with self.assertRaises(EvaluationServiceError):
            self.svc.evaluate_and_save(
                "p", exp["experiment_id"], cells(0.2, 0.35, 0.22, 0.25))

    def test_abnormal_input_unknown_metric_raises(self):
        exp = self._save()
        with self.assertRaises(EvaluationServiceError):
            self.svc.evaluate_and_save(
                "p", exp["experiment_id"], cells(0.2, 0.35, 0.22, 0.25),
                metric_names=["bogus_metric"])

    def test_history_experiment_not_overwritten(self):
        e1 = self._save(_exp(experiment_name="实验1"))
        e2 = self._save(_exp(experiment_name="实验2"))
        self.svc.evaluate_and_save(
            "p", e1["experiment_id"], cells(0.2, 0.35, 0.22, 0.25),
            metric_names=["brand_mention_rate"])
        # 评估实验1不删除/破坏实验2
        other = self.repo.get("p", e2["experiment_id"])
        self.assertIsNotNone(other)
        self.assertEqual(other["status"], "draft")
        self.assertNotIn("result", other)

    def test_did_recomputable(self):
        exp = self._save()
        c = cells(0.20, 0.35, 0.22, 0.25)
        a = self.svc.evaluate(exp, c, metric_names=["brand_mention_rate"])
        b = self.svc.evaluate(exp, c, metric_names=["brand_mention_rate"])
        self.assertEqual(
            a["results"]["brand_mention_rate"]["did"]["point"],
            b["results"]["brand_mention_rate"]["did"]["point"])


if __name__ == "__main__":
    unittest.main()
