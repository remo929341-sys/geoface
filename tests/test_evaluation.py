"""阶段 6：实验评估测试（V1.2 第 12 章 + 7.9 数据模型）。

全部纯数据/临时目录，不触碰真实 work/。覆盖：
- 7.9 实验结构与校验、12.7 假设披露
- 12.2 四格分组与前后窗口
- 12.4 指标口径（加权、未测不填 0）
- 12.3 DID 公式、12.5 效果量、12.6 置信区间
- 第 5 章 EvaluationService 编排
"""
import sys
import unittest

sys.path.insert(0, "D:/geolook-main/scripts")

from evaluation import confidence as C
from evaluation import metrics as M
from evaluation import statistics as ST
from experiments import did as DID
from experiments import groups as G
from experiments.design import (
    DISCLOSURE_ASSUMPTIONS,
    assumptions,
    make_experiment,
    validate_experiment,
)
from services import EvaluationService, EvaluationServiceError


def _exp(**kw):
    base = dict(
        project_id="p", experiment_name="e",
        treatment_group=["t"], control_group=["c"],
        before_window={"start": "2026-01", "end": "2026-03"},
        after_window={"start": "2026-04", "end": "2026-06"},
    )
    base.update(kw)
    return make_experiment(**base)


class TestDesign(unittest.TestCase):
    def test_make_experiment_matches_79(self):
        e = _exp()
        for k in ("experiment_id", "project_id", "experiment_name", "treatment_group",
                  "control_group", "before_window", "after_window",
                  "metric_definition", "status", "created_at"):
            self.assertIn(k, e)
        self.assertTrue(e["experiment_id"].startswith("experiment_"))
        self.assertEqual(e["status"], "draft")

    def test_validate_ok_and_errors(self):
        ok, err = validate_experiment(_exp())
        self.assertTrue(ok, err)
        ok, err = validate_experiment({"experiment_id": "x", "status": "draft"})
        self.assertFalse(ok)
        self.assertTrue(any("缺少必填字段" in e for e in err))

    def test_validate_rejects_group_overlap(self):
        e = _exp(treatment_group=["x"], control_group=["x"])
        ok, err = validate_experiment(e)
        self.assertFalse(ok)
        self.assertTrue(any("重叠" in e for e in err))

    def test_validate_rejects_missing_window_bounds(self):
        e = _exp(before_window={"start": "2026-01"})
        ok, err = validate_experiment(e)
        self.assertFalse(ok)
        self.assertTrue(any("start/end" in e for e in err))

    def test_assumptions_has_seven_items(self):
        self.assertEqual(len(DISCLOSURE_ASSUMPTIONS), 7)
        ids = {a["id"] for a in assumptions()}
        self.assertIn("parallel_trend", ids)


class TestGroups(unittest.TestCase):
    def test_build_cells_four_groups(self):
        e = _exp()
        rows = [
            {"group_key": "t", "date": "2026-02", "v": 1},
            {"group_key": "t", "date": "2026-05", "v": 2},
            {"group_key": "c", "date": "2026-02", "v": 3},
            {"group_key": "c", "date": "2026-05", "v": 4},
            {"group_key": "x", "date": "2026-02"},
            {"group_key": "t", "date": "2026-12"},
        ]
        out = G.build_cells(e, rows)
        self.assertEqual(out["unassigned"], 2)
        self.assertEqual([out["cells"][k]["sample_count"] for k in G.CELL_KEYS], [1, 1, 1, 1])

    def test_out_of_window_not_assigned(self):
        e = _exp()
        out = G.build_cells(e, [{"group_key": "t", "date": "2026-12"}])
        self.assertEqual(out["unassigned"], 1)
        self.assertEqual(sum(c["sample_count"] for c in out["cells"].values()), 0)

    def test_cell_windows_traceable(self):
        cw = G.cell_windows(_exp())
        self.assertEqual(cw["T0"]["group"], "treatment")
        self.assertEqual(cw["C1"]["window"], "after")
        self.assertEqual(cw["T0"]["period"]["start"], "2026-01")


class TestMetrics(unittest.TestCase):
    def test_weighted_mention_rate(self):
        agg = {
            "ds": {"samples": 10, "mention_rate": 0.2},
            "kimi": {"samples": 30, "mention_rate": 0.4},
        }
        self.assertEqual(M.compute("brand_mention_rate", aggregate=agg), 0.35)

    def test_unmeasured_platform_excluded_not_zero(self):
        agg = {
            "ds": {"samples": 10, "own_domain_cite_rate": 0.3},
            "kimi": {"samples": 30, "own_domain_cite_rate": None},
        }
        # 未测平台被排除，不能当 0 拉低均值
        self.assertEqual(M.compute("citation_coverage", aggregate=agg), 0.3)

    def test_all_unmeasured_returns_none(self):
        agg = {"ds": {"samples": 10, "mention_rate": None}}
        self.assertIsNone(M.compute("brand_mention_rate", aggregate=agg))

    def test_citation_quality_grade_mapping(self):
        got = M.compute("citation_quality", evidence=[{"evidence_grade": "A"},
                                                       {"evidence_grade": "C"}])
        self.assertEqual(got, 80.0)  # (100+60)/2

    def test_fact_accuracy_and_scores(self):
        self.assertEqual(M.compute("fact_accuracy", factcheck=[{"passed": True},
                                                                {"passed": False}]), 0.5)
        self.assertEqual(M.compute("bgs", scores=[{"bgs": 70}, {"bgs": 80}]), 75.0)
        self.assertIsNone(M.compute("grs"))

    def test_unknown_metric_raises(self):
        with self.assertRaises(KeyError):
            M.compute("nope")

    def test_12_4_has_nine_metrics(self):
        self.assertEqual(len(M.metric_names()), 9)


class TestDidAndStats(unittest.TestCase):
    def test_did_formula(self):
        r = DID.did_point(0.35, 0.20, 0.25, 0.22)
        self.assertEqual(r["point"], 0.12)
        self.assertEqual(r["difference_treatment"], 0.15)
        self.assertEqual(r["difference_control"], 0.03)
        self.assertEqual(r["formula"], "DID=(T1−T0)−(C1−C0)")

    def test_did_missing_cell(self):
        r = DID.did_point(0.35, None, 0.25, 0.22)
        self.assertIsNone(r["point"])
        self.assertIn("T0", r["missing"])

    def test_effect_size_pp_vs_pct(self):
        self.assertEqual(ST.absolute_change(0.20, 0.35, kind="rate")["delta"], 15.0)
        self.assertEqual(ST.relative_change(0.20, 0.35)["delta_pct"], 75.0)
        self.assertEqual(ST.absolute_change(20, 35, kind="score")["delta"], 15.0)
        self.assertEqual(ST.absolute_change(20, 35, kind="score")["unit"], "point")

    def test_relative_change_zero_base_is_unmeasured(self):
        self.assertIsNone(ST.relative_change(0.0, 0.35))

    def test_standard_error_formula(self):
        stats = {"T1": {"n": 40, "variance": 0.16}, "T0": {"n": 40, "variance": 0.16},
                 "C1": {"n": 40, "variance": 0.16}, "C0": {"n": 40, "variance": 0.16}}
        se, detail = C.did_standard_error(stats)
        self.assertAlmostEqual(se, 0.12649, places=5)
        self.assertIn("n1", detail["formula"])

    def test_confidence_interval_significance(self):
        ci = C.confidence_interval(0.5, 0.05, level=0.95)
        self.assertTrue(ci["significant"])
        self.assertFalse(ci["stable"] is False)
        ci2 = C.confidence_interval(0.01, 0.05)
        self.assertFalse(ci2["significant"])

    def test_ci_without_se_is_flagged_unstable(self):
        ci = C.confidence_interval(0.12, None)
        self.assertIsNone(ci["ci_low"])
        self.assertFalse(ci["stable"])
        self.assertIn("无法", ci["significance_note"])

    def test_stability_flags_small_cells(self):
        stats = {"T1": {"n": 5}, "T0": {"n": 40}, "C1": {"n": 40}, "C0": {"n": 40}}
        st = C.stability(stats)
        self.assertFalse(st["stable"])
        self.assertIn("T1", st["insufficient_cells"])

    def test_sample_variance_needs_two(self):
        self.assertIsNone(C.sample_variance([0.2]))
        self.assertAlmostEqual(C.sample_variance([0.2, 0.4]), 0.02, places=6)


class TestEvaluationService(unittest.TestCase):
    def test_full_evaluate_chain(self):
        exp = _exp(metric_definition={"brand_mention_rate": M.METRIC_DEFINITIONS["brand_mention_rate"]})
        # 每格 40 行：T0 均值 0.2、T1 均值 0.35、C0 0.22、C1 0.25（用 0/1 模拟）
        def binary(n, mean):
            k = round(n * mean)
            return [1.0] * k + [0.0] * (n - k)
        cells = {
            "T0": {"brand_mention_rate": binary(40, 0.20)},
            "T1": {"brand_mention_rate": binary(40, 0.35)},
            "C0": {"brand_mention_rate": binary(40, 0.22)},
            "C1": {"brand_mention_rate": binary(40, 0.25)},
        }
        out = EvaluationService().evaluate(exp, cells, metric_names=["brand_mention_rate"])
        self.assertEqual(out["status"], "analyzed")
        self.assertEqual(len(out["assumptions"]), 7)
        self.assertIn("conditions", out)
        self.assertIn("causal_disclaimer", out)
        r = out["results"]["brand_mention_rate"]
        self.assertAlmostEqual(r["did"]["point"], 0.125, places=3)
        self.assertIsNotNone(r["confidence_interval"]["ci_low"])
        self.assertIn("method_version", out)

    def test_missing_cell_is_flagged_not_zero(self):
        exp = _exp()
        cells = {"T0": {"brand_mention_rate": [0.2, 0.2]}}
        out = EvaluationService().evaluate(exp, cells, metric_names=["brand_mention_rate"])
        r = out["results"]["brand_mention_rate"]
        self.assertIsNone(r["did"]["point"])
        self.assertTrue(out["limitations"])

    def test_invalid_experiment_raises(self):
        with self.assertRaises(EvaluationServiceError):
            EvaluationService().evaluate({"experiment_id": "x"}, {})

    def test_unknown_metric_raises(self):
        with self.assertRaises(EvaluationServiceError):
            EvaluationService().evaluate(_exp(), {}, metric_names=["bogus"])

    def test_summarize_metric(self):
        s = EvaluationService.__dict__  # ensure class loaded
        from services.evaluation_service import summarize_metric
        r = summarize_metric([0.2, 0.4, None])
        self.assertEqual(r["n"], 2)
        self.assertEqual(r["value"], 0.3)


if __name__ == "__main__":
    unittest.main()
