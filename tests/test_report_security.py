"""阶段 7：报告安全与 V1.2 章节测试（V1.2 第 13 章）。

全部纯函数，不写 work/。覆盖：
- 13.4 html.escape 保留 + XSS/HTML 注入防护 + 密钥/本地路径不泄露
- 安全链接协议白名单
- 14.8 评分/证据/推荐/实验/限制章节展示（只读，不计算）
- 历史数据兼容：无评分/无实验/无证据时标注未测而非崩溃
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import report as R


class TestHtmlSecurity(unittest.TestCase):
    def test_html_escape_preserved_script_tag(self):
        out = R.build_html("<script>alert(1)</script>", "# t", [])
        self.assertNotIn("<script>alert(1)</script>", out)
        self.assertIn("&lt;script&gt;", out)

    def test_xss_in_markdown_text_is_escaped(self):
        md = "# 标题\n\n<script>alert('xss')</script>\n\n- <img src=x onerror=alert(1)>\n"
        out = R.build_html("t", md, [])
        self.assertNotIn("<script>", out)
        self.assertNotIn("<img src=x", out)
        self.assertIn("&lt;script&gt;", out)
        self.assertIn("&lt;img", out)

    def test_xss_in_heading_and_card(self):
        md = "# <svg onload=alert(1)>\n"
        out = R.build_html("<b>title</b>", md, [("<img src=x>", "<script>bad()</script>")])
        self.assertNotIn("<svg", out)
        self.assertNotIn("<script>bad", out)
        self.assertIn("&lt;svg", out)

    def test_javascript_link_is_neutralized(self):
        md = "[点我](javascript:alert(1))\n"
        out = R.build_html("t", md, [])
        self.assertNotIn('href="javascript:', out)
        self.assertIn("点我", out)  # 文本保留，只是不生成危险链接

    def test_safe_https_link_kept(self):
        md = "[官网](https://example.com/a?b=1)\n"
        out = R.build_html("t", md, [])
        self.assertIn('href="https://example.com/a?b=1"', out)

    def test_safe_url_whitelist(self):
        self.assertTrue(R.safe_url("https://x.com"))
        self.assertTrue(R.safe_url("/local/path"))
        self.assertTrue(R.safe_url("#anchor"))
        self.assertFalse(R.safe_url("javascript:alert(1)"))
        self.assertFalse(R.safe_url("data:text/html,<script>"))
        self.assertFalse(R.safe_url("vbscript:msgbox(1)"))

    def test_secret_not_leaked_in_report(self):
        # 品牌名/证据里出现密钥形态 → 报告中不得出现原文
        md = "# 报告\n\nsk-abcdefgh12345678\n"
        out = R.build_html("t", md, [])
        self.assertNotIn("sk-abcdefgh12345678", out)
        self.assertIn("[REDACTED]", out)

    def test_secret_in_card_redacted(self):
        out = R.build_html("t", "", [("token", "api_key=secretpassword123")])
        self.assertNotIn("secretpassword123", out)
        self.assertIn("[REDACTED]", out)

    def test_no_local_abs_path_in_sections(self):
        sec = R.build_v12_sections(
            score={"bgs": 70, "score_version": "1.0", "status": "SCORED",
                   "sample_count": 40, "dimensions": {}},
            evidence=[{"evidence_grade": "A", "source_url": "D:/geolook-main/work/x"}])
        html = R.build_html("t", sec, [])
        self.assertNotIn("D:/geolook-main", html)


class TestV12Sections(unittest.TestCase):
    def test_score_section_shows_all_dimensions(self):
        score = {
            "score_id": "score_x", "project_id": "p", "score_version": "1.0",
            "bgs": 72, "grs": 65, "gas": 80, "overall": 71.5,
            "status": "SCORED", "sample_count": 40,
            "sample_set_version": "set1", "weight_version": "1.0",
            "dimensions": {"bgs": {"V": 80, "R": None}},
        }
        sec = R.build_v12_sections(score=score)
        for token in ("BGS", "GRS", "GAS", "综合 GEO 指数", "72", "65", "80",
                      "SCORED", "set1", "追溯链", "V=80"):
            self.assertIn(token, sec)

    def test_score_section_missing_shows_no_score_notes(self):
        sec = R.build_v12_sections()
        self.assertIn("尚无落盘评分", sec)
        self.assertIn("尚无实验结果", sec)
        self.assertIn("暂无结构化证据", sec)
        self.assertIn("无采样聚合数据", sec)

    def test_provisional_status_disclosed(self):
        score = {"bgs": None, "status": "PROVISIONAL", "sample_count": 5}
        sec = R.build_v12_sections(score=score)
        self.assertIn("暂定", sec)
        self.assertIn("未测", sec)


    def test_recommendation_section(self):
        metrics = {"platforms": {
            "ds": {"label": "深度求索", "samples": 10, "mention_rate": 0.2,
                   "recommend_rate": 0.1, "first_choice_rate": 0.05,
                   "own_domain_cite_rate": None},
        }}
        sec = R.build_v12_sections(metrics=metrics)
        self.assertIn("深度求索", sec)
        self.assertIn("20%", sec)
        self.assertIn("未测", sec)

    def test_evidence_section_grade_distribution(self):
        ev = [{"evidence_grade": "A", "source_url": "https://a.com"},
              {"evidence_grade": "C", "source_url": "https://c.com"}]
        sec = R.build_v12_sections(evidence=ev)
        self.assertIn("证据等级分布", sec)
        self.assertIn("https://a.com", sec)

    def test_experiment_section_shows_did_ci_assumptions(self):
        exp = {
            "conditions": {"treatment_group": ["t"], "control_group": ["c"]},
            "results": {"brand_mention_rate": {
                "did": {"point": 0.12},
                "effect_size": {"treatment_absolute": {"delta": 15.0, "unit": "pp"},
                                "control_absolute": {"delta": 3.0, "unit": "pp"}},
                "confidence_interval": {"ci_low": -0.09, "ci_high": 0.33,
                                        "significant": False},
                "stability": {"stable": True},
            }},
            "assumptions": [{"id": "parallel_trend", "description": "平行趋势假设：..."}],
            "limitations": ["样本不足"],
            "causal_disclaimer": "DID 为观察性估计，不能宣称因果。",
        }
        sec = R.build_v12_sections(experiment=exp)
        for token in ("0.12", "15.0pp", "[-0.09, 0.33]", "不显著", "稳定",
                      "平行趋势", "样本不足", "不能宣称因果"):
            self.assertIn(token, sec)

    def test_all_sections_escape_user_content(self):
        sec = R.build_v12_sections(
            metrics={"platforms": {"<img>": {"label": "<script>x</script>",
                                             "samples": 1, "mention_rate": 0.1,
                                             "recommend_rate": None,
                                             "first_choice_rate": None,
                                             "own_domain_cite_rate": None}}},
            evidence=[{"evidence_grade": "A", "source_url": "javascript:alert(1)"}])
        html = R.build_html("t", sec, [])
        self.assertNotIn("<script>", html)
        self.assertNotIn('href="javascript:', html)


class TestRule5DualStatus(unittest.TestCase):
    """不可变更规则 5：报告与导出须同时展示计算态与输入完整性态（只读展示）。"""

    def test_both_status_dimensions_shown(self):
        score = {"status": "SCORED", "input_completeness_status": "PROVISIONAL",
                 "bgs": 26.89, "grs": 26.09, "gas": 60.0, "overall": 31.66,
                 "sample_count": 90}
        sec = R.build_v12_sections(score=score)
        self.assertIn("计算状态 status", sec)
        self.assertIn("SCORED", sec)
        self.assertIn("输入完整性状态 input_completeness_status", sec)
        self.assertIn("PROVISIONAL", sec)

    def test_scored_with_incomplete_evidence_warns(self):
        # 这正是规则 5 要防止的误解：SCORED 但证据不完整必须显式提示
        score = {"status": "SCORED", "input_completeness_status": "PROVISIONAL",
                 "overall": 31.66, "sample_count": 90}
        sec = R.build_v12_sections(score=score)
        self.assertIn("不代表证据完整", sec)

    def test_limitations_disclose_incompleteness_separately(self):
        score = {"status": "SCORED", "input_completeness_status": "PROVISIONAL",
                 "overall": 31.66, "sample_count": 90}
        sec = R.build_v12_sections(score=score)
        self.assertIn("输入完整性状态为 PROVISIONAL", sec)

    def test_backward_compat_no_ic_field(self):
        # 历史报告无 input_completeness_status 字段：显示"—"，不崩溃、不伪造状态
        score = {"status": "SCORED", "overall": 71.5, "sample_count": 40}
        sec = R.build_v12_sections(score=score)
        self.assertIn("输入完整性状态 input_completeness_status", sec)
        self.assertIn("—", sec)


class TestComputeNotInReport(unittest.TestCase):
    def test_report_does_not_import_scoring(self):
        # 14.8：report 不负责评分计算；模块源码不应 import scoring 引擎
        src = (Path(__file__).parent.parent / "scripts" / "report.py").read_text("utf-8")
        self.assertNotIn("from scoring", src)
        self.assertNotIn("import scoring", src)


if __name__ == "__main__":
    unittest.main()
