"""阶段 6：现有 UI 数据升级 —— 静态契约测试。

方案 20.6 / 阶段 6 验收：
- 17 个视图 / 16 个导航入口 / onboard 页面 ID 与阶段 0 一致；
- 11 核心页按 11.4 对照表接入真实 /api/v1/ 数据；
- 6 辅助页保留；
- 复用现有请求封装（不建 apiRequest）；
- 前端不计算评分；双状态维度同时展示；真实零值与空值区分；
- 6 态数据状态（loading/success/empty/partial/error/pending）；
- 不重复建页、不改 VIEWS/NAV 定义。
"""
import re
import unittest
from pathlib import Path

UI = Path(__file__).parent.parent / "scripts" / "ui.html"


class Phase6UIPageInventory(unittest.TestCase):
    """页面清单与 ID 必须与阶段 0 核验一致，不得新增/删除/改名。"""

    @classmethod
    def setUpClass(cls):
        cls.html = UI.read_text(encoding="utf-8")

    def _views(self):
        m = re.search(r"const VIEWS=\{[\s\S]*?\};", self.html)
        self.assertIsNotNone(m, "VIEWS 定义缺失")
        return re.findall(r"(\w+):v[A-Z]", m.group(0))

    def _nav(self):
        m = re.search(r"const NAV=\[[\s\S]*?\n\];", self.html)
        self.assertIsNotNone(m, "NAV 定义缺失")
        return re.findall(r"\['(\w+)','[^']+'\]", m.group(0))

    def test_17_views_exact(self):
        views = self._views()
        self.assertEqual(len(views), 17)
        expected = {"overview", "engines", "competitors", "questions", "samples",
                    "siteaudit", "assets", "gaps", "channels", "facts", "plan",
                    "workbench", "verify", "report", "settings", "publishing", "onboard"}
        self.assertEqual(set(views), expected)

    def test_16_nav_exact(self):
        nav = self._nav()
        self.assertEqual(len(nav), 16)
        self.assertEqual(set(nav), {
            "overview", "engines", "competitors", "questions", "samples",
            "siteaudit", "gaps", "channels", "facts", "plan", "workbench",
            "assets", "verify", "report", "settings", "publishing",
        })

    def test_onboard_only_in_views(self):
        self.assertIn("onboard", self._views())
        self.assertNotIn("onboard", self._nav())

    def test_no_duplicate_views(self):
        views = self._views()
        self.assertEqual(len(views), len(set(views)), "VIEWS 存在重复页面 ID")


class Phase6UIApiWiring(unittest.TestCase):
    """11.4 对照表：核心页接入真实 /api/v1/，复用现有封装。"""

    @classmethod
    def setUpClass(cls):
        cls.html = UI.read_text(encoding="utf-8")

    def test_no_new_request_wrapper(self):
        # 11.6：复用现有 api()/post()/runAction()/pollJob()，不另建 apiRequest()
        self.assertNotIn("apiRequest", self.html)
        self.assertIn("const api=async", self.html)
        self.assertIn("const post=", self.html)

    def test_v1_get_post_reuse_api(self):
        # v1Get/v1Post 必须调用现有 api()/post()，仅做业务响应解包
        self.assertRegex(self.html, r"async function v1Get\(path,q\)\{[\s\S]{0,200}await api\('/api/v1/'")
        self.assertRegex(self.html, r"async function v1Post\(path,body\)\{[\s\S]{0,120}await post\('/api/v1/'")

    def test_all_v1_endpoints_from_11_4_referenced(self):
        # 11.4 对照表规划的新增接口均在前端有接入点
        for token in (
            "dashboard/overview", "dashboard/trends",
            "analyses", "reviews/pending", "'reviews'",
            "scores/latest", "scores/run", "experiments", "tasks/",
        ):
            self.assertIn(token, self.html, f"缺少 11.4 接口接入：{token}")

    def test_page_block_mapping_covers_core_pages(self):
        m = re.search(r"const V1_PAGE_BLOCKS=\{[\s\S]*?\n\};", self.html)
        self.assertIsNotNone(m, "页面→接口区块映射缺失")
        block = m.group(0)
        for page in ("overview", "engines", "competitors", "gaps", "facts", "verify", "report"):
            self.assertIn(page + ":", block, f"核心页未接入 v1 区块：{page}")

    def test_render_injects_block_without_new_page(self):
        self.assertIn("V1_PAGE_BLOCKS[R]", self.html, "render 未按页注入真实数据区块")
        self.assertIn("loadAllV1(slug)", self.html, "load 未并行拉取 v1 数据")


class Phase6UIScoreContract(unittest.TestCase):
    """评分红线：前端不算分、双状态维度、零值与空值区分。"""

    @classmethod
    def setUpClass(cls):
        cls.html = UI.read_text(encoding="utf-8")

    def test_no_front_end_score_formula(self):
        # 前端不得出现 0.60/0.25/0.15 加权计算或 BGS/GRS/GAS 再计算
        self.assertNotRegex(self.html, r"0\.60\s*\*\s*\w*[Bb][Gg][Ss]")
        self.assertNotRegex(self.html, r"0\.25\s*\*\s*\w*[Gg][Rr][Ss]")
        self.assertNotRegex(self.html, r"0\.15\s*\*\s*\w*[Gg][Aa][Ss]")
        self.assertIn("后端计算，前端不参与", self.html)

    def test_dual_status_dimensions_displayed(self):
        # 规则 4/5：status 与 input_completeness_status 两维度同时展示
        self.assertIn("计算状态 status", self.html)
        self.assertIn("输入完整性 input_completeness_status", self.html)
        self.assertIn("SCORE_VIEW", self.html)
        self.assertIn("SCORE_LABEL", self.html)
        self.assertIn("scoreStateOf", self.html)

    def test_zero_vs_missing_distinguished(self):
        # 真实 0 值照显，仅 null/undefined 显示“未测”
        self.assertIn("const num=v=>(v==null?'未测':v)", self.html)
        self.assertIn("暂无数据（不显示 0 分）", self.html)

    def test_score_state_mapping_12_2(self):
        self.assertIn("SCORED:'success'", self.html)
        self.assertIn("PROVISIONAL:'partial'", self.html)
        self.assertIn("NOT_MEASURED:'empty'", self.html)

    def test_job_five_states_from_source(self):
        # D2：job 五态保留源码原值，不出现 pending/partial 作为 job 状态
        self.assertIn("running:'loading'", self.html)
        self.assertIn("done:'success'", self.html)
        self.assertIn("failed:'error'", self.html)
        self.assertIn("stopped:'cancelled'", self.html)
        self.assertIn("interrupted:'error'", self.html)


class Phase6UIDataStates(unittest.TestCase):
    """6 态数据状态展示组件。"""

    @classmethod
    def setUpClass(cls):
        cls.html = UI.read_text(encoding="utf-8")

    def test_six_states_present(self):
        self.assertIn("function v1State(", self.html)
        for state in ("loading", "empty", "error", "pending", "partial", "success"):
            self.assertIn(f"state==='{state}'", self.html, f"缺少状态分支：{state}")

    def test_semantic_404_as_empty(self):
        self.assertIn("V1_EMPTY_CODES", self.html)
        self.assertIn("SCORE_NOT_FOUND:1", self.html)

    def test_dynamic_data_escaped(self):
        # 16.4：动态数据不直接进 HTML 执行上下文；v1 区块渲染均经 esc()
        self.assertRegex(self.html, r"(const|function)\s+esc\s*=")
        for token in ("esc(SCORE_LABEL[calc]||calc)", "esc(num(d.overall))",
                      "esc(a.sample_id", "esc(e.experiment_name"):
            self.assertIn(token, self.html, f"动态数据未转义：{token}")

    def test_score_task_uses_v1_task_endpoint(self):
        self.assertIn("v1Get('tasks/'", self.html)


if __name__ == "__main__":
    unittest.main()
