"""桌面版阶段5：Application Facade 薄适配层契约测试（方案 04.1 / 07.3）。

覆盖：
- 项目上下文校验走真实 ProjectService.resolve
- 只读方法委托现有函数（注入 mock，不触碰真实数据）
- 任务动作白名单来自 jobs.ACTIONS，非法动作拒绝
- facts/report 路径穿越拒绝（限定 project_dir）
不依赖真实任务、不写任何用户数据。
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_ROOT / "scripts"))

from desktop.facade import DesktopFacade


class TestFacadeDelegation(unittest.TestCase):
    def setUp(self):
        self.f = DesktopFacade(root=_ROOT)

    def test_projects_delegates_dashboard(self):
        with mock.patch("dashboard.list_projects", return_value=[{"slug": "x"}]) as m:
            self.assertEqual(self.f.projects(), [{"slug": "x"}])
        m.assert_called_once()

    def test_score_returns_two_status_fields(self):
        score = {"status": "SCORED", "input_completeness_status": "PROVISIONAL"}
        # resolve 走真实 ProjectService，需一并 mock，否则未命中项目会抛错
        with mock.patch("services.ProjectService") as ps, \
             mock.patch("services.ScoreService") as ss:
            ps.return_value.resolve.return_value = "x"
            ss.return_value.latest.return_value = score
            got = self.f.score("x")
        self.assertEqual(got["status"], "SCORED")
        self.assertEqual(got["input_completeness_status"], "PROVISIONAL")

    def test_task_actions_from_jobs_whitelist(self):
        with mock.patch("jobs.ACTIONS", {"score": {}, "verify": {}}):
            self.assertEqual(set(self.f.actions()), {"score", "verify"})

    def test_illegal_task_action_rejected(self):
        with mock.patch("services.ProjectService") as ps, \
             mock.patch("jobs.ACTIONS", {"score": {}}):
            ps.return_value.resolve.return_value = "x"
            with self.assertRaises(ValueError):
                self.f.start_task("x", "not_allowed", {})

    def test_config_delegates_project_service(self):
        with mock.patch("services.ProjectService") as cls:
            cls.return_value.resolve.return_value = "x"
            cls.return_value.get.return_value = {"brand": {"name": "N"}}
            got = self.f.config("x")
        self.assertEqual(got["brand"]["name"], "N")


class TestFacadePathSafety(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "work" / "p1").mkdir(parents=True)
        (self.root / "work" / "p2").mkdir(parents=True)
        (self.root / "work" / "p2" / "secret.md").write_text("SECRET", "utf-8")
        self.f = DesktopFacade(root=self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_resolve_via_project_service(self):
        with mock.patch("services.ProjectService") as cls:
            cls.return_value.resolve.return_value = "p1"
            self.assertEqual(self.f._resolve("alias"), "p1")

    def test_path_traversal_rejected(self):
        with mock.patch("services.ProjectService") as cls:
            cls.return_value.resolve.return_value = "p1"
            self.assertIsNone(self.f._safe_text("p1", "../p2/secret.md"))

    def test_report_preview_only_allowed_prefix(self):
        with mock.patch("services.ProjectService") as cls:
            cls.return_value.resolve.return_value = "p1"
            self.assertIsNone(self.f.report_preview("p1", "geo.json"))
            self.assertIsNone(self.f.report_preview("p1", "../../.env"))

    def test_facts_text_within_project(self):
        with mock.patch("services.ProjectService") as cls:
            cls.return_value.resolve.return_value = "p1"
            target = self.root / "work" / "p1" / "content"
            target.mkdir(exist_ok=True)
            (target / "facts.md").write_text("FACTS", "utf-8")
            self.assertEqual(self.f.facts_text("p1"), "FACTS")


if __name__ == "__main__":
    unittest.main()
