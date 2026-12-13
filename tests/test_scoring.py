"""阶段 5a：评分引擎测试（V1.2 第 11 章）。

覆盖：权重公式、缺失不填 0、状态判定、复算一致、真实数据映射、综合分不替代分项。
"""
import sys
import unittest

sys.path.insert(0, "D:/geolook-main/scripts")

from scoring import bgs, gas, grs, overall, versions as V


class TestWeights(unittest.TestCase):
    def test_weights_sum_to_one(self):
        for w in (V.BGS_WEIGHTS, V.GRS_WEIGHTS, V.GAS_WEIGHTS, V.OVERALL_WEIGHTS):
            self.assertAlmostEqual(sum(w.values()), 1.0, places=6)

    def test_weights_match_v12_spec(self):
        self.assertEqual(V.BGS_WEIGHTS, {"V": .2, "R": .2, "C": .2, "A": .2, "K": .1, "S": .1})
        self.assertEqual(V.GRS_WEIGHTS, {"Crawl": .15, "Content": .2, "Semantic": .2,
                                         "FactConsistency": .2, "Sources": .15, "Technical": .1})
        self.assertEqual(V.GAS_WEIGHTS, {"SourceQuality": .25, "Coverage": .2, "Position": .15,
                                         "FactConsistency": .15, "Freshness": .1, "Independence": .15})
        self.assertEqual(V.OVERALL_WEIGHTS, {"bgs": .6, "grs": .25, "gas": .15})


class TestProportionAndClamp(unittest.TestCase):
    def test_proportion(self):
        self.assertEqual(V.proportion(8, 10), 80.0)
        self.assertEqual(V.proportion(1, 0), None)  # 目标为 0 → 未测，不当 0 或除零
        self.assertEqual(V.proportion(None, 10), None)
        self.assertEqual(V.proportion(15, 10), 100.0)  # 越界截断到 100

    def test_clamp_range(self):
        self.assertEqual(V.clamp(-5), 0.0)
        self.assertEqual(V.clamp(150), 100.0)


class TestWeightedScore(unittest.TestCase):
    def test_all_measured_weighted_average(self):
        score, measured, missing, wsum = V.weighted_score(
            {"V": 100.0, "R": 60.0}, {"V": .6, "R": .4})
        self.assertEqual(score, 84.0)
        self.assertEqual(set(measured), {"V", "R"})
        self.assertEqual(missing, [])

    def test_missing_redistributes_weights_not_zero(self):
        # 缺 R：只剩 V=100，权重重新归一 → 100，不是 60（把缺失当 0）
        score, _, missing, wsum = V.weighted_score(
            {"V": 100.0, "R": None}, {"V": .6, "R": .4})
        self.assertEqual(score, 100.0)
        self.assertEqual(missing, ["R"])
        self.assertAlmostEqual(wsum, 0.6)

    def test_all_missing_returns_none(self):
        score, measured, missing, _ = V.weighted_score(
            {"V": None, "R": None}, {"V": .6, "R": .4})
        self.assertIsNone(score)
        self.assertEqual(measured, [])
        self.assertEqual(set(missing), {"V", "R"})


class TestBGS(unittest.TestCase):
    def test_all_measured_scored(self):
        dims = {k: 80.0 for k in V.BGS_WEIGHTS}
        r = bgs.compute(dims, sample_count=100)
        self.assertEqual(r["bgs"], 80.0)
        self.assertEqual(r["status"], V.STATUS_SCORED)

    def test_missing_not_filled_with_zero(self):
        dims = {k: 100.0 for k in V.BGS_WEIGHTS}
        dims["A"] = None
        r = bgs.compute(dims, sample_count=100)
        self.assertEqual(r["bgs"], 100.0)  # 缺 A 不拉低为 80
        self.assertEqual(r["status"], V.STATUS_PROVISIONAL)
        self.assertIn("A", r["missing"])

    def test_all_missing_not_measured(self):
        r = bgs.compute({}, sample_count=100)
        self.assertIsNone(r["bgs"])
        self.assertEqual(r["status"], V.STATUS_NOT_MEASURED)

    def test_insufficient_samples_provisional(self):
        dims = {k: 90.0 for k in V.BGS_WEIGHTS}
        r = bgs.compute(dims, sample_count=3)  # < MIN_SAMPLES_DEFAULT
        self.assertEqual(r["bgs"], 90.0)
        self.assertEqual(r["status"], V.STATUS_PROVISIONAL)

    def test_recompute_deterministic(self):
        dims = {k: i * 10 for i, k in enumerate(V.BGS_WEIGHTS)}
        a = bgs.compute(dims, sample_count=100)
        b = bgs.compute(dims, sample_count=100)
        self.assertEqual(a, b)  # 同版本同输入 → 完全一致（第 11.8 节）

    def test_version_metadata_recorded(self):
        r = bgs.compute({k: 80.0 for k in V.BGS_WEIGHTS}, sample_count=100)
        for k in ("score_version", "weight_version", "analyzer_version"):
            self.assertIn(k, r)
            self.assertTrue(r[k])


class TestBGSMapping(unittest.TestCase):
    def test_dims_from_aggregation(self):
        agg = {
            "deepseek": {"mention_rate": 0.5, "recommend_rate": 0.4,
                         "own_domain_cite_rate": 0.2},
            "doubao": {"mention_rate": 0.3, "recommend_rate": 0.2,
                       "own_domain_cite_rate": 0.0},
        }
        d = bgs.dims_from_observations(agg)
        self.assertEqual(d["V"], 40.0)  # 平均提及率 0.4
        self.assertEqual(d["R"], 30.0)
        self.assertEqual(d["C"], 10.0)
        self.assertEqual(d["K"], 80.0)  # 极差 0.2 → 1-0.2
        self.assertIsNone(d["A"])  # 无 factcheck → 未测

    def test_old_sample_no_recommendation_returns_none(self):
        # 旧样本只有 top1_rate，没有 recommend_rate → R 未测，不拿 brand_rank 冒充
        agg = {"deepseek": {"mention_rate": 0.5, "top1_rate": 0.3}}
        d = bgs.dims_from_observations(agg)
        self.assertIsNone(d["R"])

    def test_factcheck_maps_to_accuracy(self):
        fc = [{"state": "一致"}, {"state": "被说错"}, {"state": "一致"}, {"state": "缺失"}]
        d = bgs.dims_from_observations({}, factcheck=fc)
        self.assertEqual(d["A"], 50.0)


class TestGRS(unittest.TestCase):
    def test_dims_from_audit(self):
        audit = {"pages": [
            {"dimensions": {"可抓取性": 10, "内容长度": 12, "结构规范": 15,
                            "可抽取块": 20, "权威信号": 10, "对题性": 8}},
            {"dimensions": {"可抓取性": 5, "内容长度": 6, "结构规范": 10,
                            "可抽取块": 10, "权威信号": 5, "对题性": 4}},
        ]}
        d = grs.dims_from_audit(audit)
        self.assertEqual(d["Crawl"], 50.0)  # 平均 7.5/15
        self.assertEqual(d["Content"], 60.0)  # 平均 9/15
        self.assertEqual(d["Semantic"], 60.0)  # 平均 15/25
        self.assertEqual(d["Sources"], 50.0)
        self.assertEqual(d["Technical"], 62.5)  # 平均 12.5/20
        self.assertIsNone(d["FactConsistency"])

    def test_compute(self):
        r = grs.compute({k: 70.0 for k in V.GRS_WEIGHTS}, sample_count=50)
        self.assertEqual(r["grs"], 70.0)
        self.assertEqual(r["status"], V.STATUS_SCORED)


class TestGAS(unittest.TestCase):
    def test_dims_from_evidence(self):
        ev = [{"evidence_grade": "A"}, {"evidence_grade": "C"}, {"evidence_grade": "B"}]
        agg = {"p1": {"own_domain_cite_rate": 0.5}, "p2": {"own_domain_cite_rate": 0.0}}
        d = gas.dims_from_evidence(ev, agg)
        self.assertEqual(d["SourceQuality"], 80.0)  # (100+60+80)/3
        self.assertEqual(d["Coverage"], 50.0)  # 1/2 平台有自有域名引用
        self.assertIsNone(d["Position"])  # 无位置观测 → 未测，不臆造
        self.assertIsNone(d["Freshness"])
        self.assertIsNone(d["Independence"])

    def test_compute(self):
        r = gas.compute({k: 60.0 for k in V.GAS_WEIGHTS}, sample_count=50)
        self.assertEqual(r["gas"], 60.0)
        self.assertEqual(r["status"], V.STATUS_SCORED)


class TestOverall(unittest.TestCase):
    def test_formula_060_025_015(self):
        b = bgs.compute({k: 100.0 for k in V.BGS_WEIGHTS}, sample_count=100)
        g = grs.compute({k: 0.0 for k in V.GRS_WEIGHTS}, sample_count=100)
        a = gas.compute({k: 0.0 for k in V.GAS_WEIGHTS}, sample_count=100)
        r = overall.compute(b, g, a)
        self.assertEqual(r["overall"], 60.0)  # 0.6*100+0.25*0+0.15*0
        self.assertEqual(r["status"], V.STATUS_SCORED)

    def test_components_not_replaced(self):
        b = bgs.compute({k: 80.0 for k in V.BGS_WEIGHTS}, sample_count=100)
        g = grs.compute({k: 70.0 for k in V.GRS_WEIGHTS}, sample_count=100)
        a = gas.compute({k: 60.0 for k in V.GAS_WEIGHTS}, sample_count=100)
        r = overall.compute(b, g, a)
        # 综合分不能替代三个分项（第 11.5 节）
        self.assertEqual(r["components"], {"bgs": 80.0, "grs": 70.0, "gas": 60.0})
        self.assertAlmostEqual(r["overall"], 74.5, places=1)  # 0.6*80+0.25*70+0.15*60

    def test_missing_component_redistributes(self):
        b = bgs.compute({k: 80.0 for k in V.BGS_WEIGHTS}, sample_count=100)
        r = overall.compute(b, None, None)
        self.assertEqual(r["overall"], 80.0)  # 只剩 BGS，权重归一 → 80
        self.assertEqual(r["status"], V.STATUS_PROVISIONAL)

    def test_no_component_not_measured(self):
        r = overall.compute(None, None, None)
        self.assertIsNone(r["overall"])
        self.assertEqual(r["status"], V.STATUS_NOT_MEASURED)


if __name__ == "__main__":
    unittest.main()
